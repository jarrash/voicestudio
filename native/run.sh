#!/usr/bin/env bash
set -euo pipefail
root="$(cd -- "$(dirname -- "${BASH_SOURCE[0]}")/.." && pwd -P)"
case "${1:-}" in probe|run|status|--help|-h) ;; *) printf '%s\n' 'Use probe, run, status, or --help.' >&2; exit 2;; esac
cd -- "$root"
export HF_HUB_OFFLINE=1 TRANSFORMERS_OFFLINE=1 HF_DATASETS_OFFLINE=1 HF_HUB_DISABLE_TELEMETRY=1 OMNIVOICE_ANALYTICS_DISABLED=1
export PYTHONPATH="$root" PYTHONDONTWRITEBYTECODE=1 PYTHONSAFEPATH=1
python3 -I -B "$root/native/verify.py"
exec python3 -B -m joushen_voice.execution "$@"
