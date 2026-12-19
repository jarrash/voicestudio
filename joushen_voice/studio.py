"""Launch the separate local Joushen Studio review prototype (loopback only)."""
from __future__ import annotations
import argparse
import hmac
import json
import os
import re
import sqlite3
import struct
from pathlib import Path
import sys
from socketserver import TCPServer
from wsgiref.simple_server import make_server
from .handoff import make_handoff
from .execution import validate_summary
from .direction import review_template, validate_review_draft, validate_timed_import
from .repair import validate_public
from .intelligence import model_selection_review, pronunciation_suggestions
from .service import BoundedServer, QuietHandler, safe_report
from .studio_store import StudioStore, MAX_SCRIPT
from .zero_cost import PolicyError, enable_offline, local_path

ROOT = Path(__file__).resolve().parents[1]
ASSETS = ROOT / "electron" / "joushen-studio"
DOCS = ROOT / "docs" / "joushen"
MAX_BODY = 120_000
STATIC = {"/": ("index.html", "text/html; charset=utf-8"), "/studio.css": ("studio.css", "text/css; charset=utf-8"),
          "/studio.js": ("studio.js", "application/javascript; charset=utf-8")}
CSP = "default-src 'none'; script-src 'self'; style-src 'self'; img-src 'self' blob:; media-src 'self' blob:; connect-src 'self'; font-src 'self'; base-uri 'none'; frame-ancestors 'none'; form-action 'none'; object-src 'none'"


def validate_token(token):
    if not isinstance(token, str) or not 32 <= len(token) <= 256 or not token.isascii() or any(c.isspace() for c in token):
        raise PolicyError("Set a private random local token of at least 32 characters")


def read_json(path):
    return json.loads(path.read_text(encoding="utf-8"))


def load_brand_logo(value):
    if not value:
        return None
    file = local_path(value, directory=False)
    if file.is_relative_to(ROOT) or not 33 <= file.stat().st_size <= 2_000_000:
        raise PolicyError("Brand logo must be a bounded private local PNG")
    data = file.read_bytes()
    if data[:8] != b"\x89PNG\r\n\x1a\n" or data[8:16] != b"\x00\x00\x00\x0dIHDR":
        raise PolicyError("Invalid PNG header")
    width, height = struct.unpack(">II", data[16:24])
    if not (1 <= width <= 4096 and 1 <= height <= 4096 and width*height <= 8_000_000):
        raise PolicyError("Brand logo exceeds image bounds")
    return data


class StudioApplication:
    def __init__(self, store, token, port, logo=None):
        validate_token(token)
        self.store, self.token, self.port = store, token, port
        self.logo = logo
        self.lexicon = read_json(DOCS / "saudi-pronunciation-v0.1.json")
        self.models = model_selection_review(read_json(ROOT / "backend/config/model_licenses.json"), [])
        self.report = safe_report(DOCS / "benchmark-v5-summary.json")
        self.repair_report = validate_public(read_json(DOCS / "repair-evidence-m3.2.json"))
        if [r["uncertainty_count"] for r in self.repair_report["clips"]] != [r["low_confidence_words"] for r in self.report["results"]]:
            raise PolicyError("Repair evidence does not match V5 uncertainty counts")
        self.calibration = read_json(DOCS / "saudi-calibration-v0.2.json")
        self.voice_template = read_json(DOCS / "voice-registry-template.json")
        if self.voice_template != {"schema": "joushen.voice.registry.v1", "voices": []}:
            raise PolicyError("Public voice template must remain empty")

    def __call__(self, environ, respond):
        def reply(status, payload, kind="application/json; charset=utf-8"):
            data = payload if isinstance(payload, bytes) else json.dumps(payload, ensure_ascii=False).encode("utf-8")
            respond(status, [("Content-Type", kind), ("Content-Length", str(len(data))),
                             ("Cache-Control", "no-store"), ("Content-Security-Policy", CSP),
                             ("X-Content-Type-Options", "nosniff"), ("Referrer-Policy", "no-referrer"),
                             ("X-Frame-Options", "DENY"), ("Permissions-Policy", "microphone=(), camera=(), geolocation=()")])
            return [data]
        host = f"127.0.0.1:{self.port}"
        origin = environ.get("HTTP_ORIGIN")
        if environ.get("HTTP_HOST") != host or (origin and origin != f"http://{host}"):
            return reply("403 Forbidden", {"error": "access_denied"})
        method, path = environ.get("REQUEST_METHOD"), environ.get("PATH_INFO")
        if method == "GET" and path in STATIC:
            filename, kind = STATIC[path]
            return reply("200 OK", (ASSETS / filename).read_bytes(), kind)
        if method == "GET" and path == "/api/desktop-proof":
            challenge = environ.get("HTTP_X_JOUSHEN_CHALLENGE", "")
            if not re.fullmatch(r"[a-f0-9]{64}", challenge):
                return reply("403 Forbidden", {"error": "access_denied"})
            proof = hmac.digest(self.token.encode("ascii"), f"joushen-desktop-v1:{self.port}:{challenge}".encode("ascii"), "sha256").hex()
            return reply("200 OK", {"proof": proof})
        auth = environ.get("HTTP_AUTHORIZATION", "")
        if not hmac.compare_digest(auth.encode("utf-8"), ("Bearer " + self.token).encode("utf-8")):
            return reply("403 Forbidden", {"error": "access_denied"})
        try:
            if method == "GET" and path == "/api/brand-logo" and self.logo is not None:
                return reply("200 OK", self.logo, "image/png")
            if method == "GET" and path == "/api/bootstrap":
                return reply("200 OK", {"projects": self.store.list_projects(), "models": self.models,
                    "qa": self.report, "repair":self.repair_report, "lexicon": self.lexicon, "calibration": self.calibration,
                    "voice_registry": self.voice_template, "brand": {"private_png_available": self.logo is not None}, "policy": {"mode": "zero_cost_local", "generation_authorized": False,
                    "release_authorized": False, "provider_calls_observed": 0, "integration_mode": "local_handoff_only"}})
            if method != "POST" or path not in ("/api/projects/create", "/api/projects/update", "/api/lexicon/preview", "/api/handoff", "/api/direction/load", "/api/direction/save", "/api/direction/handoff", "/api/direction/reference", "/api/direction/timed", "/api/direction/execution", "/api/direction/review/template", "/api/direction/review/check"):
                return reply("404 Not Found", {"error": "route_denied"})
            if environ.get("CONTENT_TYPE", "").split(";")[0] != "application/json":
                return reply("415 Unsupported Media Type", {"error": "json_required"})
            length = int(environ.get("CONTENT_LENGTH", "-1"))
            if not 0 < length <= MAX_BODY:
                raise PolicyError("Body outside bound")
            payload = json.loads(environ["wsgi.input"].read(length))
            if path == "/api/projects/create":
                result = self.store.create(payload)
            elif path == "/api/projects/update":
                result = self.store.update(payload)
            elif path == "/api/direction/load":
                result = self.store.direction(payload)
            elif path == "/api/direction/save":
                result = self.store.direction(payload, save=True)
            elif path == "/api/direction/reference":
                result = self.store.direction(payload, reference=True)
            elif path == "/api/direction/handoff":
                result = self.store.direction(payload, handoff=True)
            elif path in ("/api/direction/timed", "/api/direction/execution", "/api/direction/review/template", "/api/direction/review/check"):
                fields = {"id","revision","packet","review"} if path.endswith("/check") else {"id","revision","packet"}
                if not isinstance(payload,dict) or set(payload)!=fields:
                    raise PolicyError("Invalid direction import")
                record=self.store.direction({k:payload[k] for k in ("id","revision")})
                # P01 is not the V5 campaign. Imported evidence is never persisted or authenticated.
                if len(record["draft"]["clips"])!=5:
                    raise PolicyError("V5 evidence is campaign-scoped")
                if path.endswith("/timed"):
                    result=validate_timed_import(payload["packet"])
                elif path.endswith("/execution"):
                    result=validate_summary(payload["packet"])
                elif path.endswith("/template"):
                    result={"template":review_template(payload["packet"]), "status":"imported_unverified"}
                else:
                    result={"review":validate_review_draft(payload["packet"],payload["review"]),
                            "status":"operator_recorded_unverified","release_authorized":False}
            elif path == "/api/handoff":
                if not isinstance(payload, dict) or set(payload) != {"id", "revision"} or type(payload["revision"]) is not int:
                    raise PolicyError("Invalid handoff request")
                project = next((p for p in self.store.list_projects() if p["id"] == payload["id"] and p["revision"] == payload["revision"]), None)
                if project is None:
                    raise PolicyError("Project revision conflict")
                result = make_handoff(project, self.report)
            else:
                if not isinstance(payload, dict) or set(payload) != {"text"} or not isinstance(payload["text"], str) or len(payload["text"]) > MAX_SCRIPT:
                    raise PolicyError("Invalid preview")
                result = {"suggestions": pronunciation_suggestions(payload["text"], self.lexicon),
                          "generation_authorized": False, "replacement_applied": False}
            return reply("200 OK", result)
        except (PolicyError, ValueError, OSError, TypeError, RecursionError, sqlite3.Error, UnicodeError):
            return reply("400 Bad Request", {"error": "operation_blocked"})


class LocalStudioServer(BoundedServer):
    def server_bind(self):
        # Avoid WSGIServer reverse-DNS lookup: fixed numerical loopback.
        TCPServer.server_bind(self)
        self.server_name = "127.0.0.1"
        self.server_port = self.server_address[1]
        self.setup_environ()


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--state-dir", required=True)
    parser.add_argument("--port", type=int, default=3923)
    parser.add_argument("--brand-logo", default=os.environ.get("JOUSHEN_STUDIO_BRAND_LOGO"), help="Optional private PNG outside repository")
    args = parser.parse_args()
    if args.port != 0 and not 1024 <= args.port <= 65535:
        raise PolicyError("Invalid port")
    token = os.environ.get("JOUSHEN_STUDIO_TOKEN", "")
    validate_token(token)
    # The server needs only loopback bind/listen/accept. The existing offline audit hook
    # blocks outbound Python connect/DNS; native containment remains separate.
    enable_offline()
    application = StudioApplication(StudioStore(args.state_dir), token, args.port, load_brand_logo(args.brand_logo))
    with make_server("127.0.0.1", args.port, application, server_class=LocalStudioServer, handler_class=QuietHandler) as server:
        application.port = server.server_port
        print(f"Local studio: http://127.0.0.1:{server.server_port}", flush=True)
        server.serve_forever()


if __name__ == "__main__":
    try:
        main()
    except (PolicyError, OSError, ValueError, sqlite3.Error):
        print("BLOCKED: local studio preflight failed", file=sys.stderr)
        raise SystemExit(2) from None
