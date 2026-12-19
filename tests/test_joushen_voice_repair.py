"""M3.2 tests use synthetic signals and synthetic Arabic words only."""
from array import array
import copy
import json
import math
import os
from pathlib import Path
import shutil
import subprocess
import tempfile
import unittest
from unittest.mock import patch
import wave

from joushen_voice.repair import (analyze_campaign,analyze_samples,compare_dialogue,gain_plan,_preview_wave,
                                  redact,validate_public,validate_observations,tokens)
from joushen_voice.acceptance import CLIPS,build_packet
from joushen_voice.benchmark import sha_file
from joushen_voice.zero_cost import PolicyError

RATE=8000
def tone(amplitude=.15,seconds=1):
    return array("f",(amplitude*math.sin(2*math.pi*440*i/RATE) for i in range(round(RATE*seconds))))

def word(w,a,b,c=.9):
    return {"word":w,"start_s":a,"end_s":b,"confidence":c}

class RepairUnitTests(unittest.TestCase):
    def setUp(self):
        self.tmp=tempfile.TemporaryDirectory();self.addCleanup(self.tmp.cleanup)
        self.root=Path(self.tmp.name)
    def test_measure_level_and_duration(self):
        m=analyze_samples(tone(.2),RATE,1)
        self.assertAlmostEqual(m["peak_dbfs"],-13.979,places=2)
        self.assertAlmostEqual(m["rms_dbfs"],-16.99,places=2)
        self.assertEqual(m["duration_s"],1)
        self.assertEqual(m["full_scale_sample_count"],0)
        self.assertEqual(m["analysis_scope"],"whole_mix_not_speech_or_intonation")
    def test_quiet_spans_not_speech_pauses(self):
        a=tone(.2,.4)+array("f",[0]*3200)+tone(.2,.4)
        m=analyze_samples(a,RATE,1)
        self.assertEqual(m["quiet_span_count"],1)
        self.assertEqual(m["quiet_spans"][0],{"start_s":.4,"end_s":.8})
    def test_silence_and_clipped_block_gain(self):
        for a in (array("f",[0]*8000),array("f",[1]*8000)):
            self.assertEqual(gain_plan(analyze_samples(a,RATE,1))["status"],"manual_review_required")
    def test_gain_peak_margin_and_bounds(self):
        for a in (tone(.04),tone(.7),tone(.17)):
            m=analyze_samples(a,RATE,1);p=gain_plan(m)
            if p["gain_db"] is not None:
                self.assertLessEqual(abs(p["gain_db"]),3)
                self.assertLessEqual(m["peak_dbfs"]+p["gain_db"],-1+.001)
    def test_bad_signal_denied(self):
        for a in (array("f"),array("f",[float("nan")]),array("f",[10.0])):
            with self.assertRaises(PolicyError):analyze_samples(a,RATE,1)
        with self.assertRaises(PolicyError):analyze_samples(tone(),RATE,3)
    def test_preview_exact_frames_and_no_overwrite(self):
        a=tone(.15);p=gain_plan(analyze_samples(a,RATE,1));out=self.root/"preview.wav"
        r=_preview_wave(a,RATE,1,p,out,"a"*64)
        self.assertEqual(r["transform"],"linear_gain_only_pcm24_wav")
        self.assertEqual(r["provenance"],"caller_bound_campaign_unverified")
        self.assertFalse(r["dialogue_replaced"]);self.assertFalse(r["release_authorized"])
        self.assertEqual(r["output_sha256"],sha_file(out))
        with wave.open(str(out),"rb") as w:
            self.assertEqual(w.getnframes(),RATE);self.assertEqual(w.getsampwidth(),3);self.assertEqual(w.getframerate(),RATE)
        if os.name=="posix":self.assertEqual(out.stat().st_mode&0o777,0o600)
        old=sha_file(out)
        with self.assertRaises(PolicyError):_preview_wave(a,RATE,1,p,out,"a"*64)
        self.assertEqual(old,sha_file(out))
    def test_preview_reject_forged_plan_and_symlink(self):
        a=tone(.15);p=gain_plan(analyze_samples(a,RATE,1));out=self.root/"preview.wav"
        with self.assertRaises(PolicyError):_preview_wave(a,RATE,1,dict(p,gain_db=3),out,"a"*64)
        self.assertFalse(out.exists())
        target=self.root/"target";target.write_bytes(b"unaltered");out.symlink_to(target)
        with self.assertRaises(PolicyError):_preview_wave(a,RATE,1,p,out,"a"*64)
        self.assertEqual(target.read_bytes(),b"unaltered")
    def test_reference_normalization_without_dialect_rewrite(self):
        self.assertEqual(tokens("هَلّا، دِراس!"),["هلا","دراس"])
        self.assertNotEqual(tokens("وش"),tokens("ماذا"))
        self.assertNotEqual(tokens("أين"),tokens("اين"))
        r=compare_dialogue("هَلّا دِراس",[word("هلا",0,.2),word("دراس",.2,.5)],1)
        self.assertEqual(r["word_difference_ratio"],0)
        self.assertIsNone(r["confirmed_pronunciation_errors"])
    def test_alignment_insert_delete_substitution(self):
        r=compare_dialogue("واحد اثنين ثلاثة أربعة",[word("واحد",0,.2),word("اثنان",.2,.4),word("أربعة",.6,.8),word("خمسة",.8,1)],1.1)
        self.assertGreater(r["word_difference_ratio"],0)
        self.assertEqual(sum(r["edit_counts"].values()),len(r["candidate_edits"]))
        self.assertTrue(all(not q["confirmed_error"] for q in r["candidate_edits"]))
        self.assertEqual(compare_dialogue("هلا",[word("هلا",0,.2),word("دراس",.2,.5)],1)["edit_counts"]["insertion"],1)
        deleted=compare_dialogue("هلا دراس",[word("هلا",0,.2)],1)
        self.assertEqual(deleted["candidate_edits"][0]["timing"],"adjacent_interval_only")
    def test_alignment_rejects_bad_time_and_count(self):
        for observations,duration in (([word("هلا",0,2)],1),([word("هلا",.3,.6),word("دراس",.2,.5)],1),
                                      ([word("هلا",0,.5),word("دراس",.4,.6)],1),([word("هلا دراس",0,.2)],1),
                                      ([word("هلا",0,.2)],float("inf"))):
            with self.assertRaises(PolicyError):compare_dialogue("هلا",observations,duration)
        with self.assertRaises(PolicyError):tokens("هلا "*257)
    def test_public_evidence_schema_and_preview_measurements(self):
        p=json.loads(Path("docs/joushen/repair-evidence-m3.2.json").read_text())
        self.assertEqual(validate_public(p),p);self.assertEqual(sum(r["uncertainty_count"] for r in p["clips"]),7)
        self.assertEqual(p["preview"]["after_rms_dbfs"],-18)
        for mutation in (dict(p,provider_calls=1),dict(p,release_authorized=True),dict(p,private_hash="x")):
            with self.assertRaises(PolicyError):validate_public(mutation)
        bad=copy.deepcopy(p);bad["preview"]["after_rms_dbfs"]=-25
        with self.assertRaises(PolicyError):validate_public(bad)
        bad=copy.deepcopy(p);bad["clips"][0]["rms_dbfs"]=float("nan")
        with self.assertRaises(PolicyError):validate_public(bad)

class RepairCampaignChecks:
    def setUp(self):
        self.tmp=tempfile.TemporaryDirectory();self.addCleanup(self.tmp.cleanup)
        self.root=Path(self.tmp.name)
        self.qa={"schema":"joushen.voice.private-qa.v1","campaign_version":"v5","mode":"zero_cost_local",
                 "model_bin_sha256":"a"*64,"threshold":.5,"reference_script":"not_supplied","human_review":"pending",
                 "auto_repair_applied":False,"clips":[]}
        first=self.root/"diras-01-v5.mp4"
        self.make_fixture(first)
        for i,cid in enumerate(CLIPS,1):
            path=self.root/f"diras-{i:02d}-v5.mp4"
            if i>1:shutil.copyfile(first,path)
            self.qa["clips"].append({"clip_id":cid,"source_sha256":sha_file(path),"review_all_dialogue":True,
              "issues":[{"word":"SYNTHETIC","start_s":.1,"end_s":.2,"confidence":.2,
                         "status":"needs_native_review","reason":"low_asr_confidence","confirmed_error":False}]})
    def test_actual_media_analysis_preview_and_redaction(self):
        a=analyze_campaign(self.root,self.qa,preview_clip="D01",preview_path=self.root/"test.wav")
        self.assertEqual(len(a["clips"]),5)
        self.assertEqual(a["clips"][0]["alignment"]["status"],"reference_not_supplied")
        self.assertEqual(a["preview_receipt"]["after"]["frames"],a["preview_receipt"]["before"]["frames"])
        self.assertFalse(a["speech_replacement_performed"]);self.assertFalse(a["release_authorized"])
        public=redact(a);s=json.dumps(public)
        self.assertNotIn("sha256",s);self.assertNotIn("SYNTHETIC",s);self.assertNotIn("start_s",s)
        self.assertEqual(public["clips"][0]["uncertainty_count"],1)
        for row in self.qa["clips"]:
            i=int(row["clip_id"][1:]);self.assertEqual(row["source_sha256"],sha_file(self.root/f"diras-{i:02d}-v5.mp4"))
    def test_reject_wrong_hash_and_marker_outside_decoded_clip(self):
        self.qa["clips"][0]["issues"][0]["end_s"]=10
        with self.assertRaises(PolicyError):analyze_campaign(self.root,self.qa)
        self.qa["clips"][0]["issues"][0]["end_s"]=.2
        self.qa["clips"][0]["source_sha256"]="b"*64
        with self.assertRaises(PolicyError):analyze_campaign(self.root,self.qa)
    def test_bind_reference_and_observations(self):
        reference={"schema":"joushen.voice.approved-reference.v1","campaign_version":"v5","approval_receipt_sha256":"b"*64,
                   "clips":[{"clip_id":c,"text":"هلا دراس"} for c in CLIPS]}
        obs={"schema":"joushen.voice.timed-asr.v1","campaign_version":"v5","mode":"zero_cost_local","provider_calls":0,
             "model_bin_sha256":"a"*64,"clips":[{"clip_id":r["clip_id"],"media_sha256":r["source_sha256"],
             "words":[word("هلا",0,.2),word("دراس",.2,.5)]} for r in self.qa["clips"]]}
        a=analyze_campaign(self.root,self.qa,reference,obs)
        self.assertEqual(a["clips"][4]["alignment"]["word_difference_ratio"],0)
        self.assertIsNone(a["clips"][4]["alignment"]["confirmed_pronunciation_errors"])
        with self.assertRaises(PolicyError):analyze_campaign(self.root,self.qa,observations=obs)
        obs["clips"][0]["media_sha256"]="c"*64
        with self.assertRaises(PolicyError):analyze_campaign(self.root,self.qa,reference,obs)

class RepairCampaignSyntheticTests(RepairCampaignChecks,unittest.TestCase):
    """CI-safe orchestration with deterministic decoded samples; does not test FFmpeg."""
    def make_fixture(self,first):
        first.write_bytes(b"synthetic fixture, decoder mocked")
        decoder=patch("joushen_voice.repair.decode_native",side_effect=lambda _: (tone(.15),RATE,1))
        decoder.start();self.addCleanup(decoder.stop)


@unittest.skipUnless(shutil.which("ffmpeg") and shutil.which("ffprobe"),"preinstalled local FFmpeg only")
class RepairMediaIntegrationTests(RepairCampaignChecks,unittest.TestCase):
    """Real native decoder and output test, no downloads; explicitly skipped when unavailable."""
    def make_fixture(self,first):
        subprocess.run([shutil.which("ffmpeg"),"-nostdin","-v","error","-f","lavfi","-i",
                        "sine=frequency=440:sample_rate=8000:duration=1","-c:a","aac",str(first)],
                        check=True,capture_output=True,timeout=15)


if __name__=="__main__":unittest.main()
