import json
from pathlib import Path
import unittest


class EvidenceTests(unittest.TestCase):
    def test_redacted_evidence_and_no_release_claim(self):
        path = Path(__file__).resolve().parents[1] / "docs/joushen/benchmark-summary.json"
        report = json.loads(path.read_text(encoding="utf-8"))
        self.assertEqual(report["mode"], "zero_cost_local")
        self.assertEqual(report["provider_calls"], 0)
        self.assertFalse(report["paid_fallback"])
        self.assertFalse(report["transcript_exported"])
        self.assertEqual(report["review"], "provisional_automated_asr_only")
        rows = report["results"]
        self.assertEqual([r["clip_id"] for r in rows], [f"D{i:02d}" for i in range(1, 6)])
        allowed = {"clip_id", "duration_s", "peak_dbfs", "rms_dbfs", "sample_fraction_at_full_scale",
                   "language_mode", "segment_count", "word_count", "low_confidence_words",
                   "mean_word_confidence", "human_dialect_review", "commercial_release"}
        for row in rows:
            self.assertEqual(set(row), allowed)
            self.assertEqual(row["human_dialect_review"], "pending")
            self.assertEqual(row["commercial_release"], "blocked")
            self.assertGreater(row["word_count"], 0)
            self.assertLessEqual(row["low_confidence_words"], row["word_count"])
            self.assertGreaterEqual(row["mean_word_confidence"], 0)
            self.assertLessEqual(row["mean_word_confidence"], 1)
            self.assertIn("not dialect detection", row["language_mode"])


if __name__ == "__main__":
    unittest.main()
