"""Local model/quality/consent review CLI; no provider, download, or generation."""
from __future__ import annotations
import argparse
import json
from pathlib import Path
import sys
from .intelligence import (model_selection_review, pronunciation_suggestions, rank_native_evaluations,
                           voice_registry_decisions, exact_date, PURPOSES)
from .zero_cost import local_path, enable_offline, PolicyError
from .benchmark import validate_output, write_private_json


def read_local_json(value: str, limit: int = 5_000_000):
    path = local_path(value, directory=False)
    if not 0 < path.stat().st_size <= limit:
        raise PolicyError("Local evidence file too large or empty")
    try:
        return json.loads(path.read_text(encoding="utf-8"))
    except (ValueError, UnicodeError, RecursionError) as exc:
        raise PolicyError("Malformed local JSON") from exc


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--output", required=True, help="New private local file outside repository")
    sub = parser.add_subparsers(dest="operation", required=True)
    models = sub.add_parser("models")
    models.add_argument("--registry", required=True)
    models.add_argument("--evaluations", help="Optional local comparable reviewer evidence")
    ratings = sub.add_parser("ratings")
    ratings.add_argument("--evidence", required=True)
    lexicon = sub.add_parser("lexicon")
    lexicon.add_argument("--dictionary", required=True)
    lexicon.add_argument("--text-file", required=True)
    voices = sub.add_parser("voices")
    voices.add_argument("--registry", required=True)
    voices.add_argument("--purpose", required=True, choices=sorted(PURPOSES))
    voices.add_argument("--as-of", required=True)
    args = parser.parse_args(argv)
    output = validate_output(args.output)
    enable_offline()
    if args.operation == "models":
        result = model_selection_review(read_local_json(args.registry), read_local_json(args.evaluations) if args.evaluations else [])
    elif args.operation == "ratings":
        result = {"ranked_for_review": rank_native_evaluations(read_local_json(args.evidence)),
                  "generation_authorized": False}
    elif args.operation == "lexicon":
        source = local_path(args.text_file, directory=False)
        if source.stat().st_size > 80000:
            raise PolicyError("Text exceeds bound")
        result = {"suggestions": pronunciation_suggestions(source.read_text(encoding="utf-8"), read_local_json(args.dictionary)),
                  "auto_rewrite": False, "generation_authorized": False}
    else:
        result = {"as_of": args.as_of, "purpose": args.purpose, "decisions": voice_registry_decisions(read_local_json(args.registry), purpose=args.purpose,
                                                      as_of=exact_date(args.as_of)), "generation_authorized": False}
    write_private_json(output, result)
    return 0


if __name__ == "__main__":
    try:
        raise SystemExit(main())
    except (PolicyError, OSError, ValueError, TypeError, RecursionError):
        print("BLOCKED: local intelligence preflight or evidence validation failed", file=sys.stderr)
        raise SystemExit(2) from None
