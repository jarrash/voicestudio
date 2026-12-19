import io
import json
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch

from joushen_voice.service import VoiceService, safe_report, wsgi_app, mcp_message
from joushen_voice.zero_cost import MODEL_FILES, PolicyError


class ServicePolicyTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        p = Path(self.tmp.name)
        self.model = p / "model"
        self.model.mkdir()
        self.media = p / "media"
        self.media.mkdir()
        self.report = p / "report.json"
        for name in MODEL_FILES:
            (self.model / name).write_bytes(b"fixture")
        for i in range(1, 6):
            (self.media / f"diras-{i:02d}-v5.mp4").write_bytes(b"fixture")
        self.svc = VoiceService(self.model, self.media, self.report, "v5")
        self.token = "x" * 32

    def fixture_report(self):
        p = Path(__file__).resolve().parents[1] / "docs/joushen/benchmark-summary.json"
        result = json.loads(p.read_text())
        result["campaign_version"] = "v5"
        self.report.write_text(json.dumps(result))
        return result

    def http(self, operation="voice_status", arguments=None, token=None, **overrides):
        raw = json.dumps({"operation": operation, "arguments": {} if arguments is None else arguments}).encode()
        env = {"HTTP_HOST": "127.0.0.1:3911", "HTTP_AUTHORIZATION": "Bearer " + (self.token if token is None else token),
               "REQUEST_METHOD": "POST", "PATH_INFO": "/v1/zero-cost", "CONTENT_TYPE": "application/json",
               "CONTENT_LENGTH": str(len(raw)), "wsgi.input": io.BytesIO(raw)}
        env.update(overrides)
        statuses = []
        result = wsgi_app(self.svc, self.token, 3911)(env, lambda s, h: statuses.append(s))
        return statuses[0], json.loads(b"".join(result))

    def test_local_status(self):
        status, result = self.http()
        self.assertEqual(status, "200 OK")
        self.assertEqual(result["tts"], "blocked")

    def test_token_required(self):
        self.assertEqual(self.http(token="bad")[0], "403 Forbidden")
        with self.assertRaises(PolicyError):
            wsgi_app(self.svc, "short", 3911)

    def test_dns_rebind_and_browser_origin_blocked(self):
        self.assertEqual(self.http(HTTP_HOST="evil.example")[0], "403 Forbidden")
        self.assertEqual(self.http(HTTP_ORIGIN="https://evil.example")[0], "403 Forbidden")

    def test_unknown_path_and_method(self):
        self.assertEqual(self.http(PATH_INFO="/v1/audio/speech")[0], "404 Not Found")
        self.assertEqual(self.http(REQUEST_METHOD="GET")[0], "404 Not Found")

    def test_size_and_type_limits(self):
        self.assertEqual(self.http(CONTENT_LENGTH="999999")[0], "400 Bad Request")
        self.assertEqual(self.http(CONTENT_TYPE="text/plain")[0], "415 Unsupported Media Type")

    def test_no_provider_route_or_path_override(self):
        for name in ("tts", "voice_clone", "download_model", "remote_provider", "publish"):
            self.assertEqual(self.http(operation=name)[0], "400 Bad Request")
        for arg in ({"provider": "elevenlabs"}, {"model_dir": "/tmp"}, {"fallback": True}, {"url": "https://example.invalid"}):
            self.assertEqual(self.http(arguments=arg)[0], "400 Bad Request")

    def test_redacts_model_metadata_and_rejects_unknown_fields(self):
        data = self.fixture_report()
        data["model_provenance"] = "private text"
        self.report.write_text(json.dumps(data))
        self.assertNotIn("private text", json.dumps(safe_report(self.report)))
        data["results"][0]["transcript"] = "private"
        self.report.write_text(json.dumps(data))
        self.assertEqual(self.http(operation="voice_report")[0], "400 Bad Request")

    def test_malformed_metrics_fail_closed(self):
        for key, value in (("duration_s", 10**400), ("segment_count", -1.5),
                           ("mean_word_confidence", None), ("peak_dbfs", float("nan")),
                           ("word_count", True)):
            with self.subTest(key=key, value=value):
                data = self.fixture_report()
                data["results"][0][key] = value
                self.report.write_text(json.dumps(data))
                self.assertEqual(self.http(operation="voice_report")[0], "400 Bad Request")

    def test_provider_count_requires_integer(self):
        data = self.fixture_report()
        data["provider_calls"] = False
        self.report.write_text(json.dumps(data))
        self.assertEqual(self.http(operation="voice_report")[0], "400 Bad Request")

    def test_existing_report_read_only(self):
        self.fixture_report()
        self.assertEqual(self.http(operation="voice_report")[0], "200 OK")
        with patch("joushen_voice.service.subprocess.run") as run:
            self.assertEqual(self.http(operation="voice_benchmark")[0], "400 Bad Request")
            run.assert_not_called()

    def test_mcp_tools_and_disallowed_tool(self):
        msg = {"jsonrpc": "2.0", "id": 1, "method": "tools/list"}
        result = mcp_message(self.svc, msg)
        self.assertEqual(len(result["result"]["tools"]), 3)
        msg.update(method="tools/call", params={"name": "voice_clone", "arguments": {}})
        self.assertEqual(mcp_message(self.svc, msg)["error"]["code"], -32602)
        msg["params"] = {"name": "voice_status", "arguments": {}}
        self.assertIn("result", mcp_message(self.svc, msg))

    def test_mcp_notifications_do_not_execute(self):
        req = {"jsonrpc": "2.0", "method": "tools/call", "params": {"name": "voice_benchmark", "arguments": {}}}
        with patch("joushen_voice.service.subprocess.run") as run:
            self.assertIsNone(mcp_message(self.svc, req))
            run.assert_not_called()

    def test_controlled_child_and_no_inherited_provider_credentials(self):
        with patch("joushen_voice.service.subprocess.run") as run, patch.dict("os.environ", {"OPENAI_API_KEY": "fixture"}):
            run.side_effect = lambda *a, **k: self.fixture_report()
            self.assertEqual(self.http(operation="voice_benchmark")[0], "200 OK")
            self.assertNotIn("OPENAI_API_KEY", run.call_args.kwargs["env"])
            self.assertEqual(run.call_args.kwargs["env"]["HF_HUB_OFFLINE"], "1")
            self.assertFalse(run.call_args.kwargs.get("shell", False))


if __name__ == "__main__":
    unittest.main()
