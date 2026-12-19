import copy
import hashlib
import json
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from joushen_voice.acceptance import CLIPS, build_packet, canonical_digest, evaluate
from joushen_voice.benchmark import private_issue_payload, sha_file
from joushen_voice.recovery import _recover_rows
from joushen_voice.reference_intake import WINDOWS, validate_candidate, prepare, redacted_summary, _record
from joushen_voice.zero_cost import PolicyError

class ReferenceIntakeTests(unittest.TestCase):
    def setUp(self):
        self.temp=tempfile.TemporaryDirectory();self.addCleanup(self.temp.cleanup)
        self.root=Path(self.temp.name);self.media=self.root/"media";self.media.mkdir()
        self.pdf=self.root/"draft.pdf";self.pdf.write_bytes(b"%PDF-synthetic")
        self.candidate={"schema":"joushen.voice.storyboard-candidate.v1","campaign_version":"v5",
                        "source_kind":"storyboard_concept_for_approval","source_pdf_sha256":sha_file(self.pdf),
                        "transcription_status":"operator_transcribed_unapproved","clips":[]}
        rows=[];qrows=[]
        for i,cid in enumerate(CLIPS,1):
            f=self.media/f"diras-{i:02d}-v5.mp4";f.write_bytes(bytes([i]))
            self.candidate["clips"].append({"clip_id":cid,"page":i,"title":"candidate title",
                "slots":[{"planned_start_s":a,"planned_end_s":b,"kind":"dialogue_or_vo_candidate" if j else "non_dialogue_cue",
                          "text":"candidate-only phrase" if j else None} for j,(a,b) in enumerate(WINDOWS)]})
            rows.append({"clip_id":cid,"segments":[{"start":0.0,"end":2.0,"text":"historical private phrase","low":[]}]})
            qrows.append({"clip_id":cid,"source_sha256":sha_file(f),"issues":[],"review_all_dialogue":True})
        self.qa=private_issue_payload("v5","a"*64,qrows)
        self.qfile=self.root/"qa.json";self.qfile.write_text(json.dumps(self.qa))
        self.cfile=self.root/"candidate.json";self.cfile.write_text(json.dumps(self.candidate))
        self.raw=self.root/"old.txt";self.raw.write_text("\n".join(map(json.dumps,rows))+"\n")
        m=build_packet(self.media,self.qa)["manifest"]
        self.legacy=_recover_rows(self.raw.read_bytes(),self.qa,m,[3.]*5)
    def prep(self):
        with patch("joushen_voice.reference_intake.recover",return_value=self.legacy):
            return prepare(self.cfile,self.pdf,self.raw,self.qfile,self.media)
    def approval(self,bundle):
        final=[{"clip_id":c,"text":"explicit final human reference"} for c in CLIPS]
        receipt=json.dumps({"schema":"joushen.voice.owner-reference-receipt.v1","draft_sha256":bundle["draft_sha256"],
                            "approved_text_sha256":canonical_digest(final),"owner_confirmed_exact_v5_text":True}).encode()
        approval={"schema":"joushen.voice.reference-owner-approval.v1","draft_sha256":bundle["draft_sha256"],
                  "owner_approved_exact_v5_text":True,"approval_receipt_sha256":hashlib.sha256(receipt).hexdigest(),
                  "clips":final}
        return approval,receipt
    def test_draft_separates_candidate_and_observations(self):
        b,qa=self.prep();d=b["draft"];row=d["clips"][0]
        self.assertEqual(qa,self.qa)
        self.assertIn("candidate-only phrase",row["candidate_spoken_text"])
        self.assertNotIn("historical",row["candidate_spoken_text"])
        self.assertEqual(row["legacy_segments"][0]["observed_text"],"historical private phrase")
        self.assertFalse(b["approval_template"]["owner_approved_exact_v5_text"])
        self.assertTrue(all(x["text"] is None for x in b["approval_template"]["clips"]))
        self.assertFalse(d["release_authorized"]);self.assertEqual(canonical_digest(d),b["draft_sha256"])
    def test_candidate_source_version_and_slots_strict(self):
        for change in ("bad_hash","false_approval","wrong_slot","cue_as_speech","missing","boolean","control"):
            c=copy.deepcopy(self.candidate)
            if change=="bad_hash":c["source_pdf_sha256"]="b"*64
            elif change=="false_approval":c["transcription_status"]="approved"
            elif change=="wrong_slot":c["clips"][0]["slots"][0]["planned_end_s"]=5
            elif change=="cue_as_speech":c["clips"][0]["slots"][0]["text"]="cue"
            elif change=="missing":c["clips"].pop()
            elif change=="boolean":c["clips"][0]["page"]=True
            else:c["clips"][0]["slots"][1]["text"]="text\u202e"
            with self.subTest(change=change),self.assertRaises(PolicyError):validate_candidate(c,sha_file(self.pdf))
    def test_draft_source_change_blocked(self):
        self.pdf.write_bytes(b"%PDF-different")
        with self.assertRaises(PolicyError):self.prep()
    def test_legacy_qa_mismatch_blocked(self):
        self.legacy["qa_sha256"]="b"*64
        with self.assertRaises(PolicyError):self.prep()
    def test_actual_media_mismatch_blocked(self):
        (self.media/"diras-01-v5.mp4").write_bytes(b"changed")
        with self.assertRaises(PolicyError):self.prep()
    def test_public_summary_redacts_only_counts(self):
        b,_=self.prep();s=redacted_summary(b);ss=json.dumps(s)
        self.assertEqual(s["candidate_spoken_slot_count"],25)
        self.assertEqual(s["reference_approved_count"],0);self.assertEqual(s["native_review_count"],0)
        for t in ("candidate-only","historical private","sha256","start_s","end_s","title","source_path"):
            self.assertNotIn(t,ss)
        b["draft"]["clips"][0]["matched_marker_count"]="SECRET";b["draft_sha256"]=canonical_digest(b["draft"])
        with self.assertRaises(PolicyError):redacted_summary(b)
    def test_record_requires_external_receipt_and_exact_revision(self):
        b,qa=self.prep();approval,receipt=self.approval(b)
        for change in ("owner_false","owner_integer","stale_draft","wrong_receipt","no_text","missing_clip","wrong_order","changed_text"):
            a=copy.deepcopy(approval)
            if change=="owner_false":a["owner_approved_exact_v5_text"]=False
            elif change=="owner_integer":a["owner_approved_exact_v5_text"]=1
            elif change=="stale_draft":a["draft_sha256"]="c"*64
            elif change=="wrong_receipt":a["approval_receipt_sha256"]="c"*64
            elif change=="no_text":a["clips"][0]["text"]=""
            elif change=="missing_clip":a["clips"].pop()
            elif change=="wrong_order":a["clips"].reverse()
            else:a["clips"][0]["text"]="changed after receipt"
            with self.subTest(change=change),self.assertRaises(PolicyError):_record(b,a,receipt,qa,self.media)
    def test_receipt_exact_scope_even_when_receipt_hash_matches(self):
        b,qa=self.prep();approval,receipt=self.approval(b)
        for k,v in (("draft_sha256","b"*64),("approved_text_sha256","b"*64),("owner_confirmed_exact_v5_text",False)):
            altered=json.loads(receipt);altered[k]=v
            raw=json.dumps(altered).encode();a=copy.deepcopy(approval)
            a["approval_receipt_sha256"]=hashlib.sha256(raw).hexdigest()
            with self.assertRaises(PolicyError):_record(b,a,raw,qa,self.media)
    def test_record_actual_source_stale(self):
        b,qa=self.prep();approval,receipt=self.approval(b)
        (self.media/"diras-01-v5.mp4").write_bytes(b"changed")
        with self.assertRaises(PolicyError):_record(b,approval,receipt,qa,self.media)
    def test_record_requires_two_reviewers_never_release(self):
        b,qa=self.prep();approval,receipt=self.approval(b);r=_record(b,approval,receipt,qa,self.media)
        self.assertEqual(r["reference_status"],"operator_recorded_unverified")
        self.assertEqual(r["approved_text_sha256"],canonical_digest(approval["clips"]))
        self.assertEqual(r["receipt_scope_status"],"structured_digest_bound_not_authenticated")
        self.assertEqual(r["reference"]["clips"][0]["text"],"explicit final human reference")
        self.assertFalse(r["release_authorized"]);packet=r["review_packet"]
        self.assertEqual(packet["status"],"awaiting_two_reviewers")
        self.assertTrue(all(c["ratings"]["saudi_fit"] is None for c in packet["review_template"]["clips"]))
        with self.assertRaises(PolicyError):evaluate(packet,[])

if __name__=="__main__":unittest.main()
