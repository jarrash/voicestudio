import copy
import json
import tempfile
import unittest
from pathlib import Path

from joushen_voice.acceptance import build_packet,evaluate,CLIPS,canonical_digest
from joushen_voice.benchmark import sha_file
from joushen_voice.handoff import make_handoff,ingest
from joushen_voice.service import safe_report
from joushen_voice.zero_cost import PolicyError

class AcceptanceTests(unittest.TestCase):
    def setUp(self):
        self.tmp=tempfile.TemporaryDirectory();self.addCleanup(self.tmp.cleanup)
        self.root=Path(self.tmp.name)
        self.qa={"schema":"joushen.voice.private-qa.v1","campaign_version":"v5","mode":"zero_cost_local",
                 "model_bin_sha256":"a"*64,"threshold":0.5,"reference_script":"not_supplied",
                 "human_review":"pending","auto_repair_applied":False,"clips":[]}
        for i,cid in enumerate(CLIPS,1):
            p=self.root/f"diras-{i:02d}-v5.mp4";p.write_bytes(f"fixture {i}".encode())
            self.qa["clips"].append({"clip_id":cid,"source_sha256":sha_file(p),"review_all_dialogue":True,
                "issues":[{"word":"PRIVATE_WORD","start_s":0.1,"end_s":0.2,"confidence":0.3,
                 "status":"needs_native_review","reason":"low_asr_confidence","confirmed_error":False}]})
        self.reference={"schema":"joushen.voice.approved-reference.v1","campaign_version":"v5",
                        "approval_receipt_sha256":"b"*64,"clips":[{"clip_id":c,"text":"PRIVATE_REFERENCE"} for c in CLIPS]}
    def packet(self,ref=True):return build_packet(self.root,self.qa,self.reference if ref else None)
    def reviews(self,p):
        result=[]
        for slot in range(2):
            r=copy.deepcopy(p["review_template"])
            r.update(reviewer_id=f"reviewer-{slot}",native_ar_sa=True,independent_listening=True,
                     review_receipt_sha256=str(slot)*64)
            for row in r["clips"]:
                row.update(listened_all=True,reference_compared=True,additional_errors_found=False)
                row["ratings"]={k:4 for k in row["ratings"]}
                for issue in row["issues"]:issue["disposition"]="clear_as_spoken"
            result.append(r)
        return result
    def test_real_binding_and_redaction(self):
        p=self.packet(False);self.assertEqual(p["status"],"awaiting_reference_and_reviewers")
        self.assertEqual(len(p["manifest"]["clips"]),5)
        self.assertNotIn("PRIVATE_WORD",json.dumps(p));self.assertNotIn("PRIVATE_REFERENCE",json.dumps(self.packet()))
        self.assertFalse(p["release_authorized"])
    def test_no_reference_denied(self):
        p=self.packet(False)
        with self.assertRaises(PolicyError):evaluate(p,self.reviews(p))
    def test_complete_meets_threshold_not_release(self):
        p=self.packet();r=evaluate(p,self.reviews(p))
        self.assertTrue(r["quality_threshold_met"]);self.assertFalse(r["release_authorized"])
        self.assertFalse(r["generation_authorized"]);self.assertTrue(r["manual_verification_required"])
        self.assertEqual(r["mean_recorded_rating"],4);self.assertNotIn("reviewer-0",json.dumps(r))
    def test_repair_on_low_rating_or_unresolved_word(self):
        p=self.packet();reviews=self.reviews(p);reviews[0]["clips"][0]["ratings"]["saudi_fit"]=3
        reviews[1]["clips"][1]["issues"][0]["disposition"]="uncertain"
        r=evaluate(p,reviews);self.assertFalse(r["quality_threshold_met"]);self.assertEqual(len(r["repair_queue"]),2)
    def test_duplicate_reviewer_and_receipt(self):
        p=self.packet()
        for field in ["reviewer_id","review_receipt_sha256"]:
            r=self.reviews(p);r[1][field]=r[0][field]
            with self.assertRaises(PolicyError):evaluate(p,r)
    def test_wrong_manifest_media_reference_and_missing_review(self):
        p=self.packet()
        for key in ["media_sha256","reference_sha256"]:
            r=self.reviews(p);r[0]["clips"][0][key]="f"*64
            with self.assertRaises(PolicyError):evaluate(p,r)
        r=self.reviews(p);r[0]["manifest_sha256"]="e"*64
        with self.assertRaises(PolicyError):evaluate(p,r)
        with self.assertRaises(PolicyError):evaluate(p,self.reviews(p)[:1])
    def test_no_incomplete_or_fabricated_gate(self):
        p=self.packet()
        for attr,value in [("listened_all",False),("reference_compared",False),("additional_errors_found",None),("issues",[])]:
            r=self.reviews(p);r[0]["clips"][0][attr]=value
            with self.assertRaises(PolicyError):evaluate(p,r)
        r=self.reviews(p);r[0]["clips"][0]["ratings"]["saudi_fit"]=True
        with self.assertRaises(PolicyError):evaluate(p,r)
    def test_mutated_media_and_qa(self):
        p=self.root/"diras-01-v5.mp4";p.write_bytes(b"changed")
        with self.assertRaises(PolicyError):self.packet()
        p.write_bytes(b"fixture 1");self.qa["clips"][0]["issues"][0]["confirmed_error"]=True
        with self.assertRaises(PolicyError):self.packet()
    def test_mutated_manifest_even_with_recomputed_digest(self):
        p=self.packet();r=self.reviews(p)
        changed=copy.deepcopy(p);changed["manifest"]["clips"]=changed["manifest"]["clips"][:1]
        changed["manifest_sha256"]=canonical_digest(changed["manifest"])
        for review in r:review["manifest_sha256"]=changed["manifest_sha256"]
        with self.assertRaises(PolicyError):evaluate(changed,r)
        p=self.packet();r=self.reviews(p);p["manifest"]["clips"][0]["reference_sha256"]="c"*64
        with self.assertRaises(PolicyError):evaluate(p,r)
    def test_reference_change_invalidates_reviews(self):
        p=self.packet();reviews=self.reviews(p);self.reference["clips"][0]["text"]="different"
        with self.assertRaises(PolicyError):evaluate(self.packet(),reviews)
    def test_unexpected_fields(self):
        self.qa["external_provider"]="x"
        with self.assertRaises(PolicyError):self.packet()

class HandoffTests(unittest.TestCase):
    def setUp(self):
        self.report=safe_report(Path("docs/joushen/benchmark-v5-summary.json"))
        self.project={"id":"a"*32,"revision":2,"title":"Review","state":"review","integration":"film","source":"v5_redacted","script":"PRIVATE"}
    def test_two_targets(self):
        for target,dest in [("film","ai_film_director"),("podcast","yugmah_podcast_studio")]:
            self.project["integration"]=target
            p=make_handoff(self.project,self.report);r=ingest(p,dest)
            self.assertEqual(len(r["checklist"]),6)
            self.assertFalse(r["generation_authorized"]);self.assertFalse(r["release_authorized"])
            self.assertNotIn("PRIVATE",json.dumps(r));self.assertEqual(r["public_qa"]["uncertainty_count"],7)
    def test_wrong_target_and_release_rejected(self):
        p=make_handoff(self.project,self.report)
        with self.assertRaises(PolicyError):ingest(p,"yugmah_podcast_studio")
        for key,value in [("release_authorized",True),("generation_authorized",True),("url","https://invalid"),("project_revision",True)]:
            bad=dict(p,**{key:value})
            with self.assertRaises(PolicyError):ingest(bad,"ai_film_director")
    def test_new_project_no_inherited_metrics(self):
        self.project["source"]="user_draft"
        self.assertIsNone(make_handoff(self.project,self.report)["public_qa"])
        self.project["integration"]="none"
        with self.assertRaises(PolicyError):make_handoff(self.project,self.report)
if __name__=="__main__":unittest.main()
