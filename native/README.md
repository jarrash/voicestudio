# VoiceStudio M3.5 — offline native pilot

This is the source-only Linux runner, not an installed application, signed binary, model package, or commercial release. No media, reference scripts, private QA, model weights, caches, tokens, or voice assets are included. Use only trusted preinstalled Python 3.12, FFmpeg, and engine packages; this package never installs or downloads them. Short-encoder compatibility is experimental until actual inference completes.

The adaptive profile currently requires faster-whisper 1.2.1, ctranslate2 4.9.4 and numpy 2.3.5. Trusted local model required. Prior QA identifies the expected model.bin and five exact V5 files. Other model candidates are not silently substituted; different model requires a separately recorded baseline. No synthesis, cloning or paid fallback.

Extract the archive to a new directory; compare the archive digest against the trusted distribution receipt before executing any script. Do not add files to the verified source bundle; inputs, private job state and output must be outside it. `native/verify.py` checks packaged source integrity against the included manifest (not an independent signature). `native/run.sh` is the verified-source entrypoint. Run `bash native/run.sh --help` from the unpacked bundle. In a Git checkout, use `python3 -m joushen_voice.execution` directly or build the source bundle using `python3 native/package.py --output /private/VoiceStudio-Native-M3.5.zip`. No runtime/image/model installation is performed.

Example on existing Linux host (owner-private external directories):
```sh
mkdir -m 700 /private/v5-adaptive
# Get expected model hash from actual private QA. It is not a public source.
EXPECTED=$(python3 -c 'import json,sys; print(json.load(open(sys.argv[1]))["model_bin_sha256"])' /private/qa-v5.json)
bash native/run.sh probe --profile adaptive --model-dir /local/existing-ct2 --expected-model-sha256 "$EXPECTED"
# 1 clip pilot, only if resource guard admits it:
bash native/run.sh run --profile adaptive --max-clips 1 --job-dir /private/v5-adaptive \
  --media-dir /private/ads-v5 --qa /private/qa-v5.json --model-dir /local/existing-ct2 \
  --summary-output /private/v5-adaptive/pilot-summary.json
# If actual pilot succeeded, explicitly resume remaining clips:
bash native/run.sh run --profile adaptive --max-clips 5 --job-dir /private/v5-adaptive \
  --media-dir /private/ads-v5 --qa /private/qa-v5.json --model-dir /local/existing-ct2 \
  --summary-output /private/v5-adaptive/resume-summary.json
bash native/run.sh status --profile adaptive --job-dir /private/v5-adaptive \
  --media-dir /private/ads-v5 --qa /private/qa-v5.json --model-dir /local/existing-ct2
```

Exit 0: all five complete for run; exit 3: incomplete, deferred, failed or limited pilot; exit 2: invalid/preflight. Status/probe return 0 with the actual readiness flags. The same job directory must always use the same profile, model bundle, source QA and runtime. A different profile requires a new job directory. The 4s cores, ±0.5s context, explicit 500-frame encoder cap, midpoint ownership and strict final overlap validation are experimental. Output preserves engine-observed word timing plus exact window offset; failure to reconcile stops the clip. Do not equate observations with a complete verified transcript or proper Saudi pronunciation. `timed-asr.json` and `timed-asr-provenance.json` appear only after all valid adaptive clip results. Keep both private with the queue. For an approved reference, use the existing M3.1 acceptance and M3.2 comparison workflow; native listening remains required. No release authority.
