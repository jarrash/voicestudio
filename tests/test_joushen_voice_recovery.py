import copy
import json
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from joushen_voice.acceptance import CLIPS, build_packet
from joushen_voice.benchmark import private_issue_payload, sha_file
from joushen_voice.recovery import parse_raw, _recover_rows, public_summary, recover
from joushen_voice.zero_cost import PolicyError

def serialize(rows):
    return ("\n".join(json.dumps(row) for row in rows)+"\n").encode()

class RecoveryTests(unittest.TestCase):
    def setUp(self):
        self.tmp=tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.root=Path(self.tmp.name)
        self.media=self.root/"media";self.media.mkdir()
        self.rows=[];qrows=[];mrows=[]
        for i,cid in enumerate(CLIPS,1):
            p=self.media/f"diras-{i:02d}-v5.mp4";p.write_bytes(bytes([i]))
            digest=sha_file(p)
            low=[{"word":"synthetic-secret","start":.99999999999999,"end":1.3,"confidence":.2}] if i==1 else []
            self.rows.append({"clip_id":cid,"segments":[{"start":1.0,"end":2.0,"text":"synthetic private phrase","low":low}]})
            qrows.append({"clip_id":cid,"source_sha256":digest,"review_all_dialogue":True,
                          "issues":[{"word":"synthetic-secret","start_s":1.0,"end_s":1.3,"confidence":.2,
                                     "status":"needs_native_review","reason":"low_asr_confidence","confirmed_error":False}] if i==1 else []})
            mrows.append({"clip_id":cid,"media_sha256":digest})
        self.qa=private_issue_payload("v5","a"*64,qrows);self.manifest=build_packet(self.media,self.qa)["manifest"]
    def packet(self,rows=None,qa=None,allow=False):
        q=self.qa if qa is None else qa
        manifest=build_packet(self.media,q)["manifest"]
        return _recover_rows(serialize(self.rows if rows is None else rows),q,manifest,[3.]*5,allow)
    def test_correlated_segments_not_timed_asr(self):
        p=self.packet();self.assertEqual(len(p["clips"]),5)
        self.assertEqual(p["clips"][0]["association"],"qa_marker_correlated_not_authenticated")
        self.assertEqual(p["clips"][1]["association"],"clip_id_only_no_markers")
        self.assertFalse(p["full_timed_asr_ready"]);self.assertFalse(p["release_authorized"])
        self.assertEqual(p["clips"][0]["marker_outside_segment_count"],1)
        seg=p["clips"][0]["segments"][0]
        self.assertEqual(seg["observed_text"],"synthetic private phrase")
        self.assertEqual(seg["legacy_uncertainty_markers"][0]["issue_id"],"D01-U001")
        self.assertFalse(seg["legacy_uncertainty_markers"][0]["inside_legacy_segment"])
    def test_summary_redacts_text_digests_times_and_paths(self):
        s=public_summary(self.packet());self.assertEqual(s["segment_count"],5)
        self.assertEqual(s["matched_marker_count"],1);self.assertEqual(s["new_inference_calls"],0)
        serialized=json.dumps(s)
        for value in ("synthetic","sha256","start_s","end_s","observed_text","/private/","confidence"):
            self.assertNotIn(value,serialized)
    def test_redacted_summary_rejects_hostile_metadata(self):
        p=self.packet()
        for k,v in (("clip_id","PRIVATE"),("association","PRIVATE"),("matched_marker_count","PRIVATE"),
                    ("marker_outside_segment_count",True),("segments",[])):
            bad=copy.deepcopy(p);bad["clips"][0][k]=v
            with self.assertRaises(PolicyError):public_summary(bad)
        bad=copy.deepcopy(p);bad["excluded_known_diagnostic_lines"]="PRIVATE"
        with self.assertRaises(PolicyError):public_summary(bad)
    def test_inconsistent_internal_qa_manifest_rejected(self):
        bad=copy.deepcopy(self.manifest);bad["qa_sha256"]="c"*64
        with self.assertRaises(PolicyError):_recover_rows(serialize(self.rows),self.qa,bad,[3.]*5)
        bad=copy.deepcopy(self.manifest);bad["clips"][0]["media_sha256"]="c"*64
        with self.assertRaises(PolicyError):_recover_rows(serialize(self.rows),self.qa,bad,[3.]*5)
    def test_missing_added_or_changed_markers_denied(self):
        for change in ("missing","extra","word","timing","confidence"):
            rows=copy.deepcopy(self.rows);low=rows[0]["segments"][0]["low"]
            if change=="missing":low.clear()
            elif change=="extra":low.append(copy.deepcopy(low[0]))
            elif change=="word":low[0]["word"]="different"
            elif change=="timing":low[0]["start"]=.8
            else:low[0]["confidence"]=.3
            with self.subTest(change=change),self.assertRaises(PolicyError):self.packet(rows)
    def test_multiset_marker_order(self):
        rows=copy.deepcopy(self.rows);qa=copy.deepcopy(self.qa)
        more={"word":"second","start":1.5,"end":1.7,"confidence":.3}
        rows[0]["segments"][0]["low"].append(more)
        qa["clips"][0]["issues"].insert(0,{"word":"second","start_s":1.5,"end_s":1.7,"confidence":.3,
                                             "status":"needs_native_review","reason":"low_asr_confidence","confirmed_error":False})
        p=self.packet(rows,qa)
        self.assertEqual([x["issue_id"] for x in p["clips"][0]["segments"][0]["legacy_uncertainty_markers"]],["D01-U002","D01-U001"])
    def test_bad_segments_and_bounds(self):
        for change in ("overlap","outside","empty_text","bool","unknown_field"):
            rows=copy.deepcopy(self.rows);s=rows[0]["segments"][0]
            if change=="overlap":rows[0]["segments"].append(copy.deepcopy(s))
            elif change=="outside":s["end"]=3.1
            elif change=="empty_text":s["text"]="   "
            elif change=="bool":s["start"]=True
            else:s["injected"]=True
            with self.subTest(change=change),self.assertRaises(PolicyError):self.packet(rows)
    def test_strict_log_shape_and_opt_in_diagnostic(self):
        data=serialize(self.rows)
        header=b"[123.4] [abcdef:6    :f]        vfs_fuse.c:413  UCX  ERROR failed to create VFS socket: Operation not permitted\n"
        with self.assertRaises(PolicyError):parse_raw(header+data)
        self.assertEqual(parse_raw(header+data,True)[1],1)
        for corrupted in (b"untrusted\n"+data,header+header+data,serialize(self.rows[::-1]),serialize(self.rows[:-1]),
                          data.replace(b'"clip_id": "D01"',b'"clip_id": "D01", "clip_id": "D01"',1)):
            with self.subTest(corrupted=corrupted[:16]),self.assertRaises(PolicyError):parse_raw(corrupted,True)
    def test_actual_binding_source_and_duration_validation(self):
        raw=self.root/"raw.txt";raw.write_bytes(serialize(self.rows))
        qa=self.root/"qa.json";qa.write_text(json.dumps(self.qa))
        with patch("joushen_voice.recovery.decode_native",return_value=([0]*3000,1000,1)):
            p=recover(raw,qa,self.media);self.assertEqual(p["clips"][0]["decoded_duration_s"],3.0)
            (self.media/"diras-01-v5.mp4").write_bytes(b"stale")
            with self.assertRaises(PolicyError):recover(raw,qa,self.media)
    def test_detect_change_during_decode(self):
        raw=self.root/"raw.txt";raw.write_bytes(serialize(self.rows))
        qa=self.root/"qa.json";qa.write_text(json.dumps(self.qa))
        def modified(f):
            f.write_bytes(b"stale");return [0]*3000,1000,1
        with patch("joushen_voice.recovery.decode_native",side_effect=modified),self.assertRaises(PolicyError):
            recover(raw,qa,self.media)

if __name__=="__main__":unittest.main()
