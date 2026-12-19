import json
from hashlib import sha256
from pathlib import Path
import unittest
from joushen_voice.intelligence import model_selection_review

ROOT = Path(__file__).resolve().parents[1]
DOCS = ROOT / "docs" / "joushen"


class IntelligenceEvidenceTests(unittest.TestCase):
    def test_model_evidence_reproduces_actual_registry(self):
        source = (ROOT / "backend/config/model_licenses.json").read_bytes()
        registry = json.loads(source)
        evidence = json.loads((DOCS / "model-review-m2.2.json").read_text())
        self.assertEqual(evidence.pop("source_sha256"), sha256(source).hexdigest())
        self.assertEqual(evidence.pop("source_registry_version"), registry["registry_version"])
        self.assertEqual(evidence.pop("schema"), "joushen.voice.model-review.v1")
        self.assertEqual(evidence, model_selection_review(registry, []))
        self.assertEqual(evidence["generation_authorized_count"], 0)
        self.assertIsNone(evidence["selected_for_generation"])

    def test_qa_evidence_has_no_private_words_or_source_hashes(self):
        evidence = json.loads((DOCS / "qa-evidence-m2.2.json").read_text())
        prior = json.loads((DOCS / "benchmark-v5-summary.json").read_text())
        self.assertEqual(set(evidence), {"schema", "campaign_version", "mode", "provider_calls", "paid_fallback", "threshold",
            "reference_script", "native_review", "auto_repair_applied", "private_queue_exported", "clip_counts",
            "verified_against_m2_1_aggregate"})
        self.assertEqual(evidence["clip_counts"], [{"clip_id":x["clip_id"],"uncertain_word_count":x["low_confidence_words"]} for x in prior["results"]])
        self.assertFalse(evidence["auto_repair_applied"])
        self.assertEqual(evidence["native_review"], "pending")
        self.assertEqual(evidence["provider_calls"], 0)

    def test_calibration_and_voice_registry_are_draft_only(self):
        calibration = json.loads((DOCS / "saudi-calibration-v0.2.json").read_text())
        self.assertEqual(calibration["status"], "draft_pending_native_review")
        self.assertFalse(calibration["generation_authorized"])
        self.assertEqual(len(calibration["clips"]), 12)
        self.assertEqual(len({r["id"] for r in calibration["clips"]}), 12)
        registry = json.loads((DOCS / "voice-registry-template.json").read_text())
        self.assertEqual(registry, {"schema":"joushen.voice.registry.v1", "voices":[]})


if __name__ == "__main__":
    unittest.main()
