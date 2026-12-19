"""Run a local-only Arabic ASR benchmark on exactly five approved clips.

Run: python -m joushen_voice.benchmark --model-dir /local/model --media-dir /private/ads
No provider SDK, download, voice cloning, upload, generation or paid fallback.
"""
from __future__ import annotations

import argparse
from hashlib import sha256
import json
import os
from pathlib import Path
import shutil
import subprocess
import sys

from .zero_cost import authorize, enable_offline, local_path, validate_model, PolicyError
from .intelligence import WordObservation, unclear_queue

CAMPAIGN_VERSIONS = ("v4", "v5")
EXPECTED_FILES = tuple(f"diras-{i:02d}-v4.mp4" for i in range(1, 6))


def sha_file(path: Path) -> str:
    with path.open("rb") as handle:
        return sha256_file(handle)


def sha256_file(handle) -> str:
    digest = sha256()
    for chunk in iter(lambda: handle.read(1024 * 1024), b""):
        digest.update(chunk)
    return digest.hexdigest()


def media_files(directory: str | Path, campaign: str = "v4") -> list[Path]:
    if campaign not in CAMPAIGN_VERSIONS:
        raise PolicyError("Unapproved campaign version")
    root = local_path(directory, directory=True)
    result = []
    for name in (f"diras-{i:02d}-{campaign}.mp4" for i in range(1, 6)):
        path = local_path(root / name, directory=False)
        if path.parent != root or path.stat().st_size == 0:
            raise PolicyError("Media file outside the campaign directory or empty")
        result.append(path)
    return result


def validate_output(value: str | Path) -> Path:
    raw = str(value)
    if "://" in raw or raw.startswith(("//", "\\\\")):
        raise PolicyError("Network output paths are prohibited")
    output = Path(value).expanduser()
    if output.exists() or output.is_symlink():
        raise PolicyError("Output must be a new local file")
    parent = local_path(output.parent, directory=True)
    repository = Path(__file__).resolve().parents[1]
    if parent.is_relative_to(repository):
        raise PolicyError("Keep campaign results outside the repository")
    return parent / output.name


def decode_pcm(path: Path, ffmpeg: str) -> bytes:
    # Only a trusted local executable and explicit local-path protocols. Never a shell.
    return subprocess.run(
        [ffmpeg, "-nostdin", "-v", "error", "-protocol_whitelist", "file,pipe",
         "-i", str(path), "-map", "0:a:0", "-vn", "-t", "61", "-f", "f32le", "-ac", "1",
         "-ar", "16000", "pipe:1"], check=True, capture_output=True, timeout=60,
    ).stdout


def summarize_words(segments) -> dict:
    probabilities = [float(w.probability) for s in segments for w in (s.words or [])]
    n = len(probabilities)
    return {"word_count": n, "low_confidence_words": sum(p < 0.5 for p in probabilities),
            "mean_word_confidence": round(sum(probabilities) / n, 3) if n else None}


def private_issue_payload(campaign: str, model_digest: str, rows: list[dict]) -> dict:
    return {"schema": "joushen.voice.private-qa.v1", "campaign_version": campaign,
            "mode": "zero_cost_local", "model_bin_sha256": model_digest,
            "threshold": 0.5, "reference_script": "not_supplied", "human_review": "pending",
            "auto_repair_applied": False, "clips": rows}


def write_private_json(path: Path, payload: dict) -> None:
    # Owner-private file, never overwrite or follow a final symlink. POSIX permissions
    # are restrictive; on Windows owner must configure directory ACLs separately.
    path = validate_output(path)
    flags = os.O_WRONLY | os.O_CREAT | os.O_EXCL | getattr(os, "O_NOFOLLOW", 0)
    fd = os.open(path, flags, 0o600)
    with os.fdopen(fd, "w", encoding="utf-8") as handle:
        json.dump(payload, handle, ensure_ascii=False, indent=2)
        handle.write("\n")


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--model-dir", required=True)
    parser.add_argument("--media-dir", required=True)
    parser.add_argument("--campaign", choices=CAMPAIGN_VERSIONS, default="v4")
    parser.add_argument("--cpu-threads", type=int, default=4, choices=range(1, 17))
    parser.add_argument("--output", required=True, help="New local JSON path outside the repository")
    parser.add_argument("--private-qa", help="Optional new owner-private issue queue outside repository; contains uncertain words")
    args = parser.parse_args(argv)
    authorize(operation="asr_benchmark", route="local_ct2")
    model_dir = validate_model(args.model_dir)
    inputs = media_files(args.media_dir, args.campaign)
    ffmpeg = shutil.which("ffmpeg")
    if not ffmpeg:
        raise PolicyError("Local FFmpeg is required; automatic install is prohibited")
    output = validate_output(args.output)
    qa_output = validate_output(args.private_qa) if args.private_qa else None
    if qa_output == output:
        raise PolicyError("Private QA and aggregate report must be separate files")
    enable_offline()
    # Lazy imports: test the policy without installing ML dependencies or models.
    import numpy as np
    from faster_whisper import WhisperModel
    from importlib.metadata import version

    model = WhisperModel(str(model_dir), device="cpu", compute_type="int8",
                         local_files_only=True, cpu_threads=args.cpu_threads)
    results = []
    qa_rows = []
    for i, path in enumerate(inputs, 1):
        audio = np.frombuffer(decode_pcm(path, ffmpeg), dtype=np.float32)
        if audio.size == 0 or audio.size > 16000 * 60 or not np.isfinite(audio).all():
            raise PolicyError("Audio is missing, exceeds 60 seconds or contains invalid samples")
        peak = float(np.max(np.abs(audio)))
        rms = float(np.sqrt(np.mean(np.square(audio))))
        segments, info = model.transcribe(audio, language="ar", beam_size=5,
                                           vad_filter=False, word_timestamps=True,
                                           condition_on_previous_text=False)
        segments = list(segments)
        row = {"clip_id": f"D{i:02d}", "duration_s": round(len(audio) / 16000, 3),
               "peak_dbfs": round(20 * float(np.log10(max(peak, 1e-12))), 2),
               "rms_dbfs": round(20 * float(np.log10(max(rms, 1e-12))), 2),
               "sample_fraction_at_full_scale": round(float(np.mean(np.abs(audio) >= 1.0)), 6),
               "language_mode": "Arabic forced (not dialect detection)",
               "segment_count": len(segments), **summarize_words(segments),
               "human_dialect_review": "pending", "commercial_release": "blocked"}
        results.append(row)
        if qa_output is not None:
            observations = (WordObservation(w.word, float(w.start), float(w.end), float(w.probability))
                            for segment in segments for w in (segment.words or []))
            issues = unclear_queue(observations, duration_s=len(audio) / 16000)
            if len(issues) != row["low_confidence_words"]:
                raise PolicyError("Private queue disagrees with aggregate uncertainty count")
            qa_rows.append({"clip_id": row["clip_id"], "source_sha256": sha_file(path),
                            "issues": issues, "review_all_dialogue": True})
    report = {"schema": "joushen.voice.benchmark.v1", "mode": "zero_cost_local", "campaign_version": args.campaign,
              "provider_calls": 0, "paid_fallback": False, "route": "local_ct2_cpu_int8",
              "engine_version": version("faster-whisper"),
              "model_bin_sha256": sha_file(model_dir / "model.bin"),
              "model_provenance": "local cached artifact; identity and terms not independently cleared",
              "transcript_exported": False, "review": "provisional_automated_asr_only",
              "results": results}
    # Exclusive creation; the public-safe report never includes words, media or credentials.
    with output.open("x", encoding="utf-8") as handle:
        json.dump(report, handle, ensure_ascii=False, indent=2)
        handle.write("\n")
    if qa_output is not None:
        write_private_json(qa_output, private_issue_payload(args.campaign, report["model_bin_sha256"], qa_rows))
    return 0


if __name__ == "__main__":
    try:
        raise SystemExit(main())
    except (PolicyError, OSError, subprocess.SubprocessError, ImportError) as exc:
        print(f"BLOCKED: {exc.__class__.__name__}", file=sys.stderr)
        raise SystemExit(2) from None
