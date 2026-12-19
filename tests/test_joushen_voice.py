import os
from pathlib import Path
import socket
import subprocess
import sys
import tempfile
from types import SimpleNamespace
import unittest
from unittest.mock import patch

from joushen_voice.benchmark import EXPECTED_FILES, media_files, summarize_words, decode_pcm, validate_output
from joushen_voice.zero_cost import (MODEL_FILES, OFFLINE_ENV, PolicyError, authorize,
                                    deny_network, local_path, validate_model)


class ZeroCostTests(unittest.TestCase):
    def test_approved_local_benchmark(self):
        authorize(operation="asr_benchmark", route="local_ct2")

    def test_cloud_provider_blocked(self):
        for route in ("elevenlabs", "openai", "cloud", "http", "unknown"):
            with self.subTest(route=route), self.assertRaises(PolicyError):
                authorize(operation="asr_benchmark", route=route)

    def test_paid_fallback_blocked(self):
        with self.assertRaises(PolicyError):
            authorize(operation="asr_benchmark", route="local_ct2", fallback=True)

    def test_commercial_release_blocked(self):
        with self.assertRaises(PolicyError):
            authorize(operation="asr_benchmark", route="local_ct2", commercial_release=True)

    def test_generation_and_cloning_blocked(self):
        for op in ("tts", "voice_clone", "upload", "model_download", "publish"):
            with self.subTest(op=op), self.assertRaises(PolicyError):
                authorize(operation=op, route="local_ct2")

    def test_remote_path_blocked(self):
        for value in ("https://example.invalid/file", "//server/share/file", "\\\\server\\share"):
            with self.subTest(value=value), self.assertRaises(PolicyError):
                local_path(value, directory=False)

    def test_missing_local_model_blocked(self):
        with tempfile.TemporaryDirectory() as d, self.assertRaises(PolicyError):
            validate_model(d)

    def test_empty_model_blocked(self):
        with tempfile.TemporaryDirectory() as d:
            for name in MODEL_FILES:
                (Path(d) / name).touch()
            with self.assertRaises(PolicyError):
                validate_model(d)

    def test_complete_local_model(self):
        with tempfile.TemporaryDirectory() as d:
            for name in MODEL_FILES:
                (Path(d) / name).write_bytes(b"fixture")
            self.assertEqual(validate_model(d), Path(d).resolve())

    def test_symlinked_model_blocked(self):
        with tempfile.TemporaryDirectory() as d:
            root = Path(d)
            for name in MODEL_FILES:
                (root / name).write_bytes(b"fixture")
            (root / "target").write_bytes(b"fixture")
            (root / "model.bin").unlink()
            (root / "model.bin").symlink_to(root / "target")
            with self.assertRaises(PolicyError):
                validate_model(root)

    def test_campaign_exact_five_inputs(self):
        with tempfile.TemporaryDirectory() as d:
            for name in EXPECTED_FILES:
                (Path(d) / name).write_bytes(b"fixture")
            self.assertEqual(len(media_files(d)), 5)
            (Path(d) / EXPECTED_FILES[-1]).unlink()
            with self.assertRaises(PolicyError):
                media_files(d)

    def test_unknown_campaign_version_blocked(self):
        with tempfile.TemporaryDirectory() as d, self.assertRaises(PolicyError):
            media_files(d, "v6")

    def test_symlinked_clip_blocked(self):
        with tempfile.TemporaryDirectory() as d:
            root = Path(d)
            for name in EXPECTED_FILES:
                (root / name).write_bytes(b"fixture")
            (root / EXPECTED_FILES[-1]).unlink()
            (root / EXPECTED_FILES[-1]).symlink_to(root / EXPECTED_FILES[0])
            with self.assertRaises(PolicyError):
                media_files(root)

    def test_network_events_blocked(self):
        for event in ("socket.connect", "socket.sendto", "socket.getaddrinfo"):
            with self.subTest(event=event), self.assertRaises(PolicyError):
                deny_network(event, ())

    def test_live_guard_and_offline_overrides(self):
        code = '''import os,socket
from joushen_voice.zero_cost import enable_offline,PolicyError,OFFLINE_ENV
for key in OFFLINE_ENV: os.environ[key]='0'
enable_offline()
assert all(os.environ[k]==v for k,v in OFFLINE_ENV.items())
for action in (lambda:socket.getaddrinfo('example.invalid',443),lambda:socket.socket().connect(('127.0.0.1',9)),lambda:socket.socket(socket.AF_INET,socket.SOCK_DGRAM).sendto(b'x',('127.0.0.1',9))):
    try: action()
    except PolicyError: pass
    else: raise AssertionError('network unexpectedly allowed')
'''
        subprocess.run([sys.executable, "-c", code], check=True, timeout=10)

    def test_decoder_uses_local_protocols_and_no_shell(self):
        with patch("joushen_voice.benchmark.subprocess.run") as run:
            run.return_value.stdout = b"pcm"
            self.assertEqual(decode_pcm(Path("/local/test.mp4"), "/usr/bin/ffmpeg"), b"pcm")
            command = run.call_args.args[0]
            self.assertEqual(command[command.index("-protocol_whitelist") + 1], "file,pipe")
            self.assertFalse(run.call_args.kwargs.get("shell", False))
            self.assertEqual(command[command.index("-t") + 1], "61")

    def test_output_inside_repo_blocked(self):
        with self.assertRaises(PolicyError):
            validate_output(Path.cwd() / "private-campaign.json")

    def test_output_must_be_new(self):
        with tempfile.TemporaryDirectory() as d:
            target = Path(d) / "report.json"
            self.assertEqual(validate_output(target), target.resolve())
            target.write_text("existing")
            with self.assertRaises(PolicyError):
                validate_output(target)

    def test_word_summary_redacts_content(self):
        word = SimpleNamespace(word="private", probability=0.4)
        summary = summarize_words([SimpleNamespace(words=[word])])
        self.assertEqual(summary, {"word_count": 1, "low_confidence_words": 1,
                                   "mean_word_confidence": 0.4})
        self.assertNotIn("private", str(summary))

    def test_empty_transcription_is_not_pass(self):
        self.assertIsNone(summarize_words([])["mean_word_confidence"])


if __name__ == "__main__":
    unittest.main()
