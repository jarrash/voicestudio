import copy
from datetime import date
import json
from pathlib import Path
import tempfile
import unittest
from joushen_voice.intelligence import (TTS_REVIEW_CANDIDATES, WordObservation, unclear_queue,
    model_review_queue, model_selection_review, rank_native_evaluations, pronunciation_suggestions,
    voice_registry_decisions)
from joushen_voice.benchmark import private_issue_payload, write_private_json
from joushen_voice.zero_cost import PolicyError


def catalog():
    return {"schema_version": 2, "models": [{"id": model_id, "license": "fixture label",
        "commercial_use": False, "review_status": "noncommercial" if i == 0 else "unreviewed",
        "component_closure": "incomplete", "commercial_inference": "unknown", "commercial_outputs": "unknown",
        "runtime_revision": f"{i+1:040x}"} for i, model_id in enumerate(TTS_REVIEW_CANDIDATES)]}


def rating(i=1, value=4):
    return {"model_id": TTS_REVIEW_CANDIDATES[i], "runtime_revision": f"{i+1:040x}", "calibration_id": "saudi-v1", "calibration_sha256": "c"*64,
            "local_only": True, "provider_calls": 0, "reviewers": [
        {"reviewer_id": x, "native_ar_sa": True, "review_receipt_sha256": digest*64, "ratings": {k: value for k in
            ("naturalness", "intelligibility", "saudi_fit", "brand_fidelity")}} for x,digest in (("r1","d"),("r2","e"))]}


def lexicon():
    return {"schema": "joushen.voice.pronunciation.v1", "entries": [{"written": "دِراس", "spoken_hint": "دِراس", "approved": False},
            {"written": "وش", "spoken_hint": "وش", "approved": False}]}


def voice():
    return {"voice_id": "v-opaque", "kind": "human", "asset_sha256": "a"*64, "consent_receipt_sha256": "b"*64,
            "status": "reviewed", "purposes": ["internal_evaluation"], "valid_from": "2026-01-01",
            "valid_until": "2026-12-31", "reviewer_id": "r-opaque"}


class IntelligenceTests(unittest.TestCase):
    def test_license_label_never_authorizes(self):
        plan = model_review_queue(catalog())
        self.assertEqual(plan["generation_authorized_count"], 0)
        self.assertEqual(plan["candidate_count"], 5)
        self.assertIn("noncommercial_terms", plan["candidates"][0]["reasons"])
        self.assertIsNone(plan["candidates"][1]["quality_score"])

    def test_clear_flag_still_not_generation_permission(self):
        data = catalog()
        data["models"][1].update(commercial_use=True, review_status="cleared", component_closure="complete",
                                 commercial_inference="cleared", commercial_outputs="cleared")
        self.assertFalse(model_review_queue(data)["candidates"][1]["generation_authorized"])

    def test_missing_or_inconsistent_license_fails(self):
        for mutate in (lambda d: d["models"].pop(), lambda d: d["models"][0].update(commercial_use=True),
                       lambda d: d["models"].append(d["models"][0])):
            data = catalog(); mutate(data)
            with self.assertRaises(PolicyError): model_review_queue(data)

    def test_missing_pin_remains_blocked(self):
        data = catalog(); data["models"][1]["runtime_revision"] = None
        self.assertIn("runtime_revision_unpinned", model_review_queue(data)["candidates"][1]["reasons"])

    def test_rank_two_comparable_evaluations(self):
        scored = rank_native_evaluations([rating(1, 3), rating(2, 4.5)])
        self.assertEqual(scored[0]["model_id"], TTS_REVIEW_CANDIDATES[2])
        self.assertEqual(scored[0]["mean_native_score"], 4.5)
        self.assertFalse(scored[0]["generation_authorized"])

    def test_empty_evidence_no_fake_scores(self):
        self.assertEqual(rank_native_evaluations([]), [])
        self.assertIsNone(model_selection_review(catalog(), [])["selected_for_generation"])

    def test_review_joins_exact_model_revision(self):
        result = model_selection_review(catalog(), [rating(1)])
        self.assertEqual(result["candidates"][1]["quality_score"], 4)
        self.assertIsNone(result["selected_for_generation"])
        item = rating(1); item["runtime_revision"] = "f"*40
        with self.assertRaises(PolicyError): model_selection_review(catalog(), [item])

    def test_duplicate_reviewer_blocked(self):
        item = rating(); item["reviewers"][1]["reviewer_id"] = "r1"
        with self.assertRaises(PolicyError): rank_native_evaluations([item])

    def test_non_native_and_missing_dimensions_blocked(self):
        item = rating(); item["reviewers"][0]["native_ar_sa"] = False
        with self.assertRaises(PolicyError): rank_native_evaluations([item])
        item = rating(); item["reviewers"][0]["ratings"].pop("saudi_fit")
        with self.assertRaises(PolicyError): rank_native_evaluations([item])

    def test_paid_or_remote_evaluation_rejected(self):
        for update in ({"local_only": False}, {"provider_calls": 1}, {"provider_calls": False}):
            item = rating(); item.update(update)
            with self.assertRaises(PolicyError): rank_native_evaluations([item])

    def test_incomparable_corpus_and_invalid_rating(self):
        a, b = rating(1), rating(2); b["calibration_id"] = "other"
        with self.assertRaises(PolicyError): rank_native_evaluations([a,b])
        a["reviewers"][0]["ratings"]["saudi_fit"] = 10**400
        with self.assertRaises(PolicyError): rank_native_evaluations([a])

    def test_lexicon_token_boundaries_no_rewrite(self):
        source = "دراس وش ودراس دراسات دِراس"
        results = pronunciation_suggestions(source, lexicon())
        self.assertEqual([r["written"] for r in results], ["دراس", "وش", "دِراس"])
        self.assertTrue(all(not r["replacement_applied"] for r in results))
        self.assertEqual(source[results[0]["start"]:results[0]["end"]], "دراس")

    def test_lexicon_recorded_approval_is_review_only(self):
        item = lexicon(); item["entries"][0]["approved"] = True
        row = pronunciation_suggestions("دراس", item)[0]
        self.assertEqual(row["action"], "human_review_only")
        self.assertFalse(row["replacement_applied"])

    def test_duplicate_normalized_term_blocked(self):
        item = lexicon(); item["entries"].append({"written": "دراس", "spoken_hint": "test", "approved": False})
        with self.assertRaises(PolicyError): pronunciation_suggestions("دراس", item)

    def test_empty_or_unbounded_lexicon_blocked(self):
        item = lexicon(); item["entries"][0]["written"] = "ـ"
        with self.assertRaises(PolicyError): pronunciation_suggestions("دراس", item)
        with self.assertRaises(PolicyError): pronunciation_suggestions("x"*20001, lexicon())

    def test_unclear_queue_sorting_threshold_and_unconfirmed(self):
        rows = unclear_queue([WordObservation("وش", 1, 1.5, 0.49), WordObservation("دراس", 2, 2.5, 0.2),
                              WordObservation("وين", 3, 3.6, 0.5)], duration_s=5)
        self.assertEqual([r["word"] for r in rows], ["دراس", "وش"])
        self.assertFalse(rows[0]["confirmed_error"])
        self.assertEqual(rows[0]["start_s"], 2)

    def test_unclear_queue_rejects_invalid_timestamp_confidence(self):
        for w in (WordObservation("word", -1, 1, .4), WordObservation("word", 2, 1, .4),
                  WordObservation("word", 1, 9, .4), WordObservation("word", 1, 2, float("nan")),
                  WordObservation("word", 1, 2, True), WordObservation("word", 1, 2, 10**400)):
            with self.subTest(w=w), self.assertRaises(PolicyError): unclear_queue([w], duration_s=5)

    def test_unclear_queue_rejects_out_of_order(self):
        with self.assertRaises(PolicyError):
            unclear_queue([WordObservation("a", 2, 3, .4), WordObservation("b", 1, 2, .3)], duration_s=5)

    def test_voice_empty_registry(self):
        self.assertEqual(voice_registry_decisions({"schema":"joushen.voice.registry.v1", "voices":[]},
                                                 purpose="internal_evaluation", as_of=date(2026,12,19)), [])

    def test_reviewed_consent_not_synthesis_permission(self):
        registry = {"schema":"joushen.voice.registry.v1", "voices":[voice()]}
        record = voice_registry_decisions(registry, purpose="internal_evaluation", as_of=date(2026,12,19))[0]
        self.assertTrue(record["recorded_scope_valid"])
        self.assertFalse(record["generation_authorized"])

    def test_revoked_expired_scope_and_draft_denied(self):
        for patch, purpose, as_of, reason in [({"status":"revoked"}, "internal_evaluation", date(2026,12,19), "consent_not_active"),
            ({"status":"draft"}, "internal_evaluation", date(2026,12,19), "consent_not_active"),
            ({}, "internal_evaluation", date(2027,1,1), "consent_outside_validity"),
            ({}, "commercial_advertising", date(2026,12,19), "purpose_not_covered")]:
            row=voice(); row.update(patch)
            decision=voice_registry_decisions({"schema":"joushen.voice.registry.v1", "voices":[row]}, purpose=purpose, as_of=as_of)[0]
            self.assertFalse(decision["recorded_scope_valid"])
            self.assertIn(reason, decision["reasons"])
            self.assertFalse(decision["generation_authorized"])

    def test_voice_record_rejects_raw_paths_or_bad_hash(self):
        for change in ({"voice_path":"/private/audio.wav"}, {"asset_sha256":"bad"}, {"valid_until":"2026-99-01"}):
            row=voice();row.update(change)
            with self.assertRaises(PolicyError): voice_registry_decisions({"schema":"joushen.voice.registry.v1", "voices":[row]}, purpose="internal_evaluation", as_of=date(2026,12,19))

    def test_private_issue_payload_marks_reference_and_no_repair(self):
        payload = private_issue_payload("v5", "a"*64, [])
        self.assertEqual(payload["reference_script"], "not_supplied")
        self.assertFalse(payload["auto_repair_applied"])

    def test_private_writer_rejects_repository(self):
        path = Path(__file__).resolve().parents[1] / "must-not-write-private.json"
        with self.assertRaises(PolicyError): write_private_json(path,{})
        self.assertFalse(path.exists())

    def test_corpus_digest_and_distinct_review_receipts(self):
        a,b=rating(1),rating(2); b["calibration_sha256"]="f"*64
        with self.assertRaises(PolicyError): rank_native_evaluations([a,b])
        a["reviewers"][1]["review_receipt_sha256"]=a["reviewers"][0]["review_receipt_sha256"]
        with self.assertRaises(PolicyError): rank_native_evaluations([a])

    def test_private_writer_no_overwrite(self):
        with tempfile.TemporaryDirectory() as folder:
            target=Path(folder)/"private.json"
            write_private_json(target,{"issue":"fixture"})
            self.assertEqual(json.loads(target.read_text())["issue"], "fixture")
            with self.assertRaises(PolicyError): write_private_json(target,{})
            if __import__("os").name == "posix": self.assertEqual(target.stat().st_mode & 0o777,0o600)


if __name__ == "__main__":
    unittest.main()
