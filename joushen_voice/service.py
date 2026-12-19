"""Opt-in loopback API / stdio MCP for the isolated zero-cost ASR runner.

No upstream VoiceStudio routes, synthesis providers or remote model downloads.
"""
from __future__ import annotations

import argparse
import hmac
import json
import os
from pathlib import Path
import subprocess
import sys
import threading
from wsgiref.simple_server import WSGIRequestHandler, WSGIServer, make_server

from .benchmark import CAMPAIGN_VERSIONS, media_files, validate_output
from .zero_cost import OFFLINE_ENV, PolicyError, authorize, local_path, validate_model

LIMIT = 4096
TOOLS = {
    "voice_status": "Describe the isolated zero-cost service and blocked operations.",
    "voice_benchmark": "Run offline ASR on the preconfigured five local campaign clips.",
    "voice_report": "Read redacted aggregate metrics from the configured local report.",
}
ROW_KEYS = frozenset({"clip_id", "duration_s", "peak_dbfs", "rms_dbfs",
                      "sample_fraction_at_full_scale", "language_mode", "segment_count",
                      "word_count", "low_confidence_words", "mean_word_confidence",
                      "human_dialect_review", "commercial_release"})
TOP_KEYS = frozenset({"schema", "mode", "campaign_version", "provider_calls", "paid_fallback", "route",
                      "engine_version", "model_bin_sha256", "model_provenance", "transcript_exported",
                      "review", "results"})


def safe_report(path: Path) -> dict:
    """Allow only fixed, typed fields. Never relay free-form model or transcript strings."""
    path = local_path(path, directory=False)
    if path.stat().st_size > 32768:
        raise PolicyError("Report exceeds size bound")
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
    except (ValueError, OSError, RecursionError) as exc:
        raise PolicyError("Invalid report") from exc
    if not isinstance(data, dict) or not set(data) <= TOP_KEYS:
        raise PolicyError("Unknown report field")
    if (data.get("schema") != "joushen.voice.benchmark.v1" or data.get("mode") != "zero_cost_local"
            or type(data.get("provider_calls")) is not int or data.get("provider_calls") != 0
            or data.get("paid_fallback") is not False
            or data.get("transcript_exported") is not False
            or data.get("review") != "provisional_automated_asr_only"):
        raise PolicyError("Report is not a zero-cost provisional benchmark")
    version = data.get("campaign_version", "v4")
    rows = data.get("results")
    if version not in CAMPAIGN_VERSIONS or not isinstance(rows, list) or len(rows) != 5:
        raise PolicyError("Invalid report campaign")
    clean = []
    import math
    for i, row in enumerate(rows, 1):
        if not isinstance(row, dict) or set(row) != ROW_KEYS or row.get("clip_id") != f"D{i:02d}":
            raise PolicyError("Invalid result fields")
        if (row["language_mode"] != "Arabic forced (not dialect detection)"
                or row["human_dialect_review"] != "pending" or row["commercial_release"] != "blocked"):
            raise PolicyError("Invalid result approval state")
        counts = ("segment_count", "word_count", "low_confidence_words")
        if any(type(row[k]) is not int or not 0 <= row[k] <= 10000 for k in counts):
            raise PolicyError("Invalid result count")
        bounds = {"duration_s": (0, 60), "peak_dbfs": (-240, 20), "rms_dbfs": (-240, 20),
                  "sample_fraction_at_full_scale": (0, 1)}
        for k, (lower, upper) in bounds.items():
            value = row[k]
            if type(value) not in {int, float} or not lower <= value <= upper or not math.isfinite(value):
                raise PolicyError("Invalid metric bounds")
        confidence = row["mean_word_confidence"]
        if (row["duration_s"] <= 0 or row["low_confidence_words"] > row["word_count"]
                or (row["word_count"] == 0) != (confidence is None)
                or (confidence is not None and (type(confidence) not in {int, float}
                    or not 0 <= confidence <= 1 or not math.isfinite(confidence)))):
            raise PolicyError("Inconsistent metric values")
        clean.append(row)
    # Do not propagate metadata strings (paths, model versions, model provenance) from disk.
    return {"mode": "zero_cost_local", "campaign_version": version, "provider_calls": 0,
            "paid_fallback": False, "commercial_release": "blocked", "results": clean}


class VoiceService:
    def __init__(self, model_dir: Path, media_dir: Path, report: Path, campaign: str):
        self.model = validate_model(model_dir)
        self.media = local_path(media_dir, directory=True)
        media_files(self.media, campaign)
        if report.exists():
            self.report = local_path(report, directory=False)
            if self.report.is_relative_to(Path(__file__).resolve().parents[1]):
                raise PolicyError("Report must be outside repository")
        else:
            self.report = validate_output(report)
        self.campaign = campaign
        self._lock = threading.Lock()

    def dispatch(self, name: str, args: dict) -> dict:
        # Explicit allowlist; clients cannot provide a provider, model, URL, path or cost override.
        if name not in TOOLS or not isinstance(args, dict) or args:
            raise PolicyError("Operation or parameters are not permitted")
        if name == "voice_status":
            return {"mode": "zero_cost_local", "campaign_version": self.campaign,
                    "operations": list(TOOLS), "cloud": "blocked", "tts": "blocked",
                    "voice_cloning": "blocked", "commercial_release": "blocked"}
        if name == "voice_report":
            result = safe_report(self.report)
            if result["campaign_version"] != self.campaign:
                raise PolicyError("Campaign version mismatch")
            return result
        authorize(operation="asr_benchmark", route="local_ct2")
        if not self._lock.acquire(blocking=False):
            raise PolicyError("Benchmark already running")
        try:
            if self.report.exists():
                raise PolicyError("Existing report cannot be overwritten; use voice_report")
            # Fixed command, no shell, no caller-selected dependencies, no inherited provider keys.
            allowed = {"PATH", "HOME", "SYSTEMROOT", "WINDIR", "TEMP", "TMP", "TMPDIR", "LANG", "LC_ALL"}
            env = {k: v for k, v in os.environ.items() if k in allowed}
            env.update(OFFLINE_ENV)
            command = [sys.executable, "-m", "joushen_voice.benchmark", "--model-dir", str(self.model),
                       "--media-dir", str(self.media), "--campaign", self.campaign,
                       "--output", str(self.report)]
            subprocess.run(command, env=env, check=True, timeout=600, stdout=subprocess.DEVNULL,
                           stderr=subprocess.DEVNULL, cwd=Path(__file__).resolve().parents[1])
            return self.dispatch("voice_report", {})
        except (OSError, subprocess.SubprocessError) as exc:
            raise PolicyError("Local benchmark failed; no fallback") from exc
        finally:
            self._lock.release()


def wsgi_app(service: VoiceService, token: str, port: int):
    if len(token) < 32:
        raise PolicyError("A local bearer token of at least 32 characters is required")
    def app(environ, start_response):
        def response(status, payload):
            raw = json.dumps(payload, ensure_ascii=False).encode("utf-8")
            start_response(status, [("Content-Type", "application/json"),
                                    ("Content-Length", str(len(raw))), ("Cache-Control", "no-store")])
            return [raw]
        auth = environ.get("HTTP_AUTHORIZATION", "")
        if (environ.get("HTTP_HOST") != f"127.0.0.1:{port}" or environ.get("HTTP_ORIGIN")
                or not hmac.compare_digest(auth.encode(), ("Bearer " + token).encode())):
            return response("403 Forbidden", {"error": "access_denied"})
        if environ.get("REQUEST_METHOD") != "POST" or environ.get("PATH_INFO") != "/v1/zero-cost":
            return response("404 Not Found", {"error": "route_denied"})
        if environ.get("CONTENT_TYPE", "").split(";")[0] != "application/json":
            return response("415 Unsupported Media Type", {"error": "json_required"})
        try:
            length = int(environ.get("CONTENT_LENGTH", "-1"))
            if not 0 < length <= LIMIT:
                raise ValueError
            req = json.loads(environ["wsgi.input"].read(length))
            if not isinstance(req, dict) or set(req) != {"operation", "arguments"} or not isinstance(req["operation"], str):
                raise ValueError
            return response("200 OK", service.dispatch(req["operation"], req["arguments"]))
        except (ValueError, TypeError, PolicyError, OSError, RecursionError):
            return response("400 Bad Request", {"error": "operation_blocked"})
    return app


def mcp_message(service: VoiceService, req: object) -> dict | None:
    if not isinstance(req, dict) or req.get("jsonrpc") != "2.0" or not isinstance(req.get("method"), str):
        return {"jsonrpc": "2.0", "id": None, "error": {"code": -32600, "message": "Invalid request"}}
    if "id" not in req:
        return None  # Never execute a tool via an unacknowledged notification.
    ident = req["id"]
    if type(ident) not in (str, int, type(None)):
        return {"jsonrpc": "2.0", "id": None, "error": {"code": -32600, "message": "Invalid request"}}
    method = req["method"]
    result = None
    try:
        if method == "initialize":
            result = {"protocolVersion": "2024-11-05", "serverInfo": {"name": "joushen-zero-cost", "version": "0.2.1"},
                      "capabilities": {"tools": {}}}
        elif method == "tools/list":
            result = {"tools": [{"name": n, "description": d, "inputSchema": {"type": "object", "properties": {},
                      "additionalProperties": False}} for n, d in TOOLS.items()]}
        elif method == "tools/call":
            params = req.get("params")
            if not isinstance(params, dict) or set(params) != {"name", "arguments"} or not isinstance(params["name"], str):
                raise PolicyError("Invalid tool request")
            value = service.dispatch(params["name"], params["arguments"])
            result = {"content": [{"type": "text", "text": json.dumps(value, ensure_ascii=False)}]}
        elif method == "ping":
            result = {}
        else:
            return {"jsonrpc": "2.0", "id": ident, "error": {"code": -32601, "message": "Method not found"}}
    except (PolicyError, ValueError, TypeError, OSError):
        return {"jsonrpc": "2.0", "id": ident, "error": {"code": -32602, "message": "Operation blocked"}}
    return {"jsonrpc": "2.0", "id": ident, "result": result}


def serve_stdio(service: VoiceService) -> None:
    while line := sys.stdin.buffer.readline(LIMIT + 2):
        if len(line) > LIMIT:
            raise PolicyError("MCP message exceeds limit")
        try:
            req = json.loads(line)
        except (ValueError, RecursionError):
            print(json.dumps({"jsonrpc": "2.0", "id": None, "error": {"code": -32700, "message": "Parse error"}}), flush=True)
            continue
        result = mcp_message(service, req)
        if result is not None:
            print(json.dumps(result, ensure_ascii=False), flush=True)


class BoundedServer(WSGIServer):
    def get_request(self):
        sock, addr = super().get_request()
        sock.settimeout(10)
        return sock, addr


class QuietHandler(WSGIRequestHandler):
    def log_message(self, format, *args):
        pass  # Never emit request headers, paths, arguments or credentials.


def main():
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument("--transport", choices=("stdio", "http"), required=True)
    p.add_argument("--model-dir", required=True, type=Path)
    p.add_argument("--media-dir", required=True, type=Path)
    p.add_argument("--report", required=True, type=Path)
    p.add_argument("--campaign", required=True, choices=CAMPAIGN_VERSIONS)
    p.add_argument("--port", type=int, default=3911)
    args = p.parse_args()
    service = VoiceService(args.model_dir, args.media_dir, args.report, args.campaign)
    if args.transport == "stdio":
        serve_stdio(service)
    else:
        token = os.environ.get("JOUSHEN_VOICE_LOCAL_TOKEN", "")
        if not 1024 <= args.port <= 65535:
            raise PolicyError("Invalid local port")
        with make_server("127.0.0.1", args.port, wsgi_app(service, token, args.port), server_class=BoundedServer, handler_class=QuietHandler) as http:
            http.serve_forever()


if __name__ == "__main__":
    try:
        main()
    except (PolicyError, OSError):
        print("BLOCKED: local service preflight failed", file=sys.stderr)
        raise SystemExit(2) from None
