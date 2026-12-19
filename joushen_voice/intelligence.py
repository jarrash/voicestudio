"""Saudi voice intelligence: review-only model, lexicon, QA and consent decisions.

No provider calls, downloads, TTS, cloning, automatic text replacement or release.
All records are local operator inputs and never self-authorize commercial use.
"""
from __future__ import annotations

from dataclasses import dataclass
from datetime import date
import math
import re
import unicodedata
from typing import Iterable

from .zero_cost import PolicyError

TTS_REVIEW_CANDIDATES = (
    "k2-fsa/OmniVoice", "FunAudioLLM/Fun-CosyVoice3-0.5B-2512",
    "openbmb/VoxCPM2", "OpenMOSS-Team/MOSS-TTS-v1.5", "rednote-hilab/dots.tts-soar",
)
DIGEST = re.compile(r"[a-f0-9]{64}\Z")
REVISION = re.compile(r"[a-f0-9]{40}\Z")
IDENTIFIER = re.compile(r"[A-Za-z0-9][A-Za-z0-9_.-]{0,79}\Z")
PURPOSES = frozenset({"internal_evaluation", "commercial_advertising", "training_content", "podcast"})


def bounded_text(value: object, *, length: int = 128) -> str:
    if not isinstance(value, str) or not value.strip() or len(value) > length or any(
            unicodedata.category(ch) in {"Cc", "Cf", "Cs"} for ch in value):
        raise PolicyError("Missing or invalid text field")
    return value


def exact_date(value: object) -> date:
    if not isinstance(value, str) or not re.fullmatch(r"\d{4}-\d{2}-\d{2}", value):
        raise PolicyError("ISO date required")
    try:
        return date.fromisoformat(value)
    except ValueError as exc:
        raise PolicyError("Invalid date") from exc


def number(value: object, lo: float, hi: float) -> float:
    if type(value) not in (int, float) or not lo <= value <= hi or not math.isfinite(value):
        raise PolicyError("Metric out of range")
    return float(value)


def model_review_queue(registry: dict, *, candidates: Iterable[str] = TTS_REVIEW_CANDIDATES) -> dict:
    """Use the current upstream licence inventory; never infer permission from labels."""
    if not isinstance(registry, dict) or type(registry.get("schema_version")) is not int or registry["schema_version"] != 2:
        raise PolicyError("Unsupported registry schema")
    rows = registry.get("models")
    if not isinstance(rows, list) or not 0 < len(rows) <= 10000:
        raise PolicyError("Invalid registry records")
    lookup = {}
    for row in rows:
        if not isinstance(row, dict):
            raise PolicyError("Malformed model entry")
        model_id = bounded_text(row.get("id"), length=300)
        if model_id in lookup or type(row.get("commercial_use")) is not bool:
            raise PolicyError("Duplicate or malformed model entry")
        status = row.get("review_status")
        if status not in ("unreviewed", "noncommercial", "cleared") or row["commercial_use"] != (status == "cleared"):
            raise PolicyError("Inconsistent commercial review flags")
        lookup[model_id] = row
    result = []
    requested = tuple(candidates)
    if len(requested) != len(set(requested)) or len(requested) > 100:
        raise PolicyError("Invalid candidate set")
    for model_id in requested:
        if model_id not in lookup:
            raise PolicyError("Candidate missing from registry")
        row = lookup[model_id]
        reasons = []
        if row["review_status"] == "noncommercial":
            reasons.append("noncommercial_terms")
        elif not row["commercial_use"]:
            reasons.append("commercial_review_missing")
        if row.get("component_closure") != "complete":
            reasons.append("component_evidence_incomplete")
        rev = row.get("runtime_revision")
        if not isinstance(rev, str) or not REVISION.fullmatch(rev):
            reasons.append("runtime_revision_unpinned")
        # Existing source schema is disclosure-only (unknown/restricted). A local planning
        # tool may never grant generation even if a future registry row is marked cleared.
        if row.get("commercial_inference") != "cleared" or row.get("commercial_outputs") != "cleared":
            reasons.append("inference_or_output_rights_not_cleared")
        reasons += ["local_artifact_not_verified", "saudi_native_quality_not_evaluated", "human_release_approval_required"]
        result.append({"model_id": model_id, "license_label": bounded_text(row.get("license"), length=300),
                       "review_status": row["review_status"], "runtime_revision": rev if isinstance(rev, str) and REVISION.fullmatch(rev) else None,
                       "commercial_status": "blocked", "quality_score": None,
                       "generation_authorized": False, "reasons": reasons})
    return {"registry_records": len(rows), "registry_commercial_flags": sum(r["commercial_use"] for r in rows),
            "candidate_count": len(result), "generation_authorized_count": 0,
            "decision": "review_only_no_generation", "candidates": result}


def rank_native_evaluations(records: list[dict]) -> list[dict]:
    """Rank documented Saudi human ratings for review; quality does not imply rights.

    Only comparable two-reviewer MOS-like evidence on the same calibration-set ID.
    No measured scores are fabricated. Empty evidence yields an empty ranking.
    """
    if not isinstance(records, list) or len(records) > 100:
        raise PolicyError("Invalid evaluation collection")
    seen = set(); calibration = None; results = []
    for row in records:
        if not isinstance(row, dict) or set(row) != {"model_id", "runtime_revision", "calibration_id", "calibration_sha256", "reviewers", "local_only", "provider_calls"}:
            raise PolicyError("Invalid evaluation fields")
        model_id = bounded_text(row["model_id"], length=300)
        revision = row["runtime_revision"]
        cid = bounded_text(row["calibration_id"])
        corpus_digest = row["calibration_sha256"]
        if not isinstance(corpus_digest, str) or not DIGEST.fullmatch(corpus_digest):
            raise PolicyError("Exact calibration corpus digest required")
        if not isinstance(revision, str) or not REVISION.fullmatch(revision):
            raise PolicyError("Exact runtime revision required")
        key = (model_id, revision)
        if key in seen or (calibration is not None and (cid, corpus_digest) != calibration):
            raise PolicyError("Duplicate or incomparable evaluation")
        seen.add(key); calibration = (cid, corpus_digest)
        if row["local_only"] is not True or type(row["provider_calls"]) is not int or row["provider_calls"] != 0:
            raise PolicyError("Only zero-cost local evidence is accepted")
        reviews = row["reviewers"]
        if not isinstance(reviews, list) or len(reviews) != 2:
            raise PolicyError("Two independent native reviewers required")
        ids = set(); receipts = set(); totals = []; score_by_dimension = {}
        dimensions = {"naturalness", "intelligibility", "saudi_fit", "brand_fidelity"}
        for r in reviews:
            if not isinstance(r, dict) or set(r) != {"reviewer_id", "native_ar_sa", "review_receipt_sha256", "ratings"} or r["native_ar_sa"] is not True:
                raise PolicyError("Invalid native review")
            # Local evidence IDs, not personal names; trust/identity verification is external.
            reviewer = bounded_text(r["reviewer_id"], length=80)
            if not IDENTIFIER.fullmatch(reviewer) or reviewer in ids:
                raise PolicyError("Independent reviewer IDs required")
            ids.add(reviewer)
            receipt = r["review_receipt_sha256"]
            if not isinstance(receipt, str) or not DIGEST.fullmatch(receipt) or receipt in receipts:
                raise PolicyError("Distinct recorded review receipt digests required")
            receipts.add(receipt)
            ratings = r["ratings"]
            if not isinstance(ratings, dict) or set(ratings) != dimensions:
                raise PolicyError("Missing comparison dimensions")
            values = {k: number(v, 1, 5) for k, v in ratings.items()}
            totals.append(sum(values.values()) / len(dimensions))
            for k, value in values.items():
                score_by_dimension.setdefault(k, []).append(value)
        results.append({"model_id": model_id, "runtime_revision": revision, "calibration_id": cid,
                        "calibration_sha256": corpus_digest, "mean_native_score": round(sum(totals) / 2, 3),
                        "dimension_means": {k: round(sum(v)/2, 3) for k,v in sorted(score_by_dimension.items())},
                        "all_recorded_ratings_at_least_4": all(v >= 4 for values in score_by_dimension.values() for v in values),
                        "evidence_status": "operator_recorded_unverified", "generation_authorized": False})
    return sorted(results, key=lambda v: (-v["mean_native_score"], v["model_id"], v["runtime_revision"]))


def normalized_word(text: str) -> str:
    # Preserve actual Saudi vocabulary; NFC, diacritic/tatweel removal only.
    return "".join(ch for ch in unicodedata.normalize("NFC", text) if unicodedata.category(ch) != "Mn" and ch != "ـ").strip()


def pronunciation_suggestions(text: str, lexicon: dict) -> list[dict]:
    """Return word-boundary suggestions, never rewrite supplied dialogue or synthesize."""
    if not isinstance(text, str) or len(text) > 20000 or not isinstance(lexicon, dict) or lexicon.get("schema") != "joushen.voice.pronunciation.v1":
        raise PolicyError("Invalid lexicon/text")
    entries = lexicon.get("entries")
    if not isinstance(entries, list) or len(entries) > 500:
        raise PolicyError("Invalid entries")
    by_word = {}
    for e in entries:
        if not isinstance(e, dict) or type(e.get("approved")) is not bool:
            raise PolicyError("Invalid lexicon entry")
        word = normalized_word(bounded_text(e.get("written"), length=80))
        hint = bounded_text(e.get("spoken_hint"), length=160)
        if not word or any(c.isspace() for c in word) or word in by_word:
            raise PolicyError("Duplicate, empty or multiword lexicon entry")
        by_word[word] = (hint, e["approved"])
    # Include Arabic combining marks as part of tokens, not delimiters.
    word_pattern = re.compile(r"[\w\u064b-\u065f\u0670\u06d6-\u06edـ]+", re.UNICODE)
    result = []
    for match in word_pattern.finditer(text):
        found = by_word.get(normalized_word(match.group()))
        if found:
            hint, approved = found
            result.append({"start": match.start(), "end": match.end(), "written": match.group(),
                           "spoken_hint": hint, "recorded_approved": approved,
                           "action": "human_review_only", "replacement_applied": False})
    return result


@dataclass(frozen=True)
class WordObservation:
    word: str
    start: float
    end: float
    confidence: float


def unclear_queue(words: Iterable[WordObservation], *, duration_s: float, threshold: float = 0.5) -> list[dict]:
    """Timecoded uncertainty, not a confirmed pronunciation or script error."""
    duration = number(duration_s, 0.001, 60.1)
    cutoff = number(threshold, 0, 1)
    result = []
    previous = -1.0
    for index, obs in enumerate(words):
        if index >= 10000 or not isinstance(obs, WordObservation):
            raise PolicyError("Invalid ASR word observations")
        word = bounded_text(obs.word, length=200)
        start = number(obs.start, 0, duration)
        end = number(obs.end, start, duration)
        confidence = number(obs.confidence, 0, 1)
        if start < previous:
            raise PolicyError("ASR word timestamps are out of order")
        previous = start
        if confidence < cutoff:
            result.append({"word": word.strip(), "start_s": round(start, 3), "end_s": round(end, 3),
                           "confidence": round(confidence, 3), "status": "needs_native_review",
                           "reason": "low_asr_confidence", "confirmed_error": False})
    return sorted(result, key=lambda v: (v["confidence"], v["start_s"]))


def voice_registry_decisions(registry: dict, *, purpose: str, as_of: date) -> list[dict]:
    """Evaluate local metadata; never enroll, clone, or authorize a voice.

    This validates recorded consent attributes, not the identity/consent signature.
    """
    if purpose not in PURPOSES or type(as_of) is not date:
        raise PolicyError("Unsupported purpose or date")
    if not isinstance(registry, dict) or registry.get("schema") != "joushen.voice.registry.v1":
        raise PolicyError("Invalid voice registry schema")
    voices = registry.get("voices")
    if not isinstance(voices, list) or len(voices) > 5000:
        raise PolicyError("Invalid voice records")
    output = []; ids = set()
    allowed = {"voice_id", "kind", "asset_sha256", "consent_receipt_sha256", "status", "purposes", "valid_from", "valid_until", "reviewer_id"}
    for row in voices:
        if not isinstance(row, dict) or set(row) != allowed:
            raise PolicyError("Unexpected or missing voice record fields")
        voice_id = bounded_text(row["voice_id"], length=80)
        if not IDENTIFIER.fullmatch(voice_id) or voice_id in ids:
            raise PolicyError("Duplicate or invalid opaque voice ID")
        ids.add(voice_id)
        if row["kind"] not in ("human", "synthetic") or row["status"] not in ("draft", "reviewed", "revoked"):
            raise PolicyError("Invalid voice state")
        for key in ("asset_sha256", "consent_receipt_sha256"):
            if not isinstance(row[key], str) or not DIGEST.fullmatch(row[key]):
                raise PolicyError("Invalid evidence digest")
        reviewer = bounded_text(row["reviewer_id"], length=80)
        if not IDENTIFIER.fullmatch(reviewer):
            raise PolicyError("Invalid reviewer ID")
        purposes = row["purposes"]
        if not isinstance(purposes, list) or not purposes or not all(isinstance(x, str) and x in PURPOSES for x in purposes) or len(set(purposes)) != len(purposes):
            raise PolicyError("Invalid consent scope")
        start, end = exact_date(row["valid_from"]), exact_date(row["valid_until"])
        if start > end:
            raise PolicyError("Invalid consent duration")
        reasons = []
        if row["status"] != "reviewed": reasons.append("consent_not_active")
        if not start <= as_of <= end: reasons.append("consent_outside_validity")
        if purpose not in purposes: reasons.append("purpose_not_covered")
        scope_valid = not reasons
        reasons += ["identity_and_receipt_not_independently_authenticated", "model_and_human_release_gate_required"]
        output.append({"voice_id": voice_id, "purpose": purpose, "recorded_scope_valid": scope_valid,
                       "generation_authorized": False, "reasons": reasons})
    return output


def model_selection_review(registry: dict, evaluations: list[dict]) -> dict:
    """Join comparable ratings to exact pinned candidate revisions; review only."""
    plan = model_review_queue(registry)
    ranked = rank_native_evaluations(evaluations)
    candidates = {(r["model_id"], r["runtime_revision"]): r for r in plan["candidates"]}
    for rating in ranked:
        key = (rating["model_id"], rating["runtime_revision"])
        if key not in candidates:
            raise PolicyError("Rating does not match a candidate's exact runtime revision")
        candidates[key]["quality_score"] = rating["mean_native_score"]
        candidates[key]["quality_evidence"] = rating["evidence_status"]
        # Recorded evidence is not independently verified; do not erase the missing-evidence gate.
    plan["quality_ranking_for_review"] = ranked
    plan["selected_for_generation"] = None
    return plan
