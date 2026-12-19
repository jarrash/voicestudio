import copy
import importlib.util
import json
from pathlib import Path
import subprocess
import sys
from tempfile import TemporaryDirectory
from types import SimpleNamespace
import unittest
import zipfile

from joushen_voice.adaptive import (CORE,HALO,RATE,ENCODER_FRAMES,short_encoder_class,stitch,
    transcribe_windows,window_plan,window_words)
from joushen_voice.zero_cost import PolicyError

ROOT=Path(__file__).resolve().parents[1]

def word(text,a,b,c=.7):
    return {"word":text,"start_s":a,"end_s":b,"confidence":c}

def sec(*rows,tokens=(1,2,3)):
    return SimpleNamespace(tokens=list(tokens),words=[SimpleNamespace(word=w["word"],start=w["start_s"],end=w["end_s"],probability=w["confidence"]) for w in rows])

class AdaptiveTests(unittest.TestCase):
    def test_window_plan_exact_coverage_and_bounds(self):
        for samples in (1,CORE,CORE+1,9*RATE,60*RATE,int(60.1*RATE)):
            p=window_plan(samples)
            self.assertEqual(p[0]["core_start"],0);self.assertEqual(p[-1]["core_end"],samples)
            self.assertEqual(sum(r["core_end"]-r["core_start"] for r in p),samples)
            for i,w in enumerate(p):
                self.assertEqual(w["index"],i+1)
                self.assertLessEqual(w["input_end"]-w["input_start"],5*RATE)
                if i: self.assertEqual(p[i-1]["core_end"],w["core_start"])
        for bad in (0,True,-1,61*RATE,4.5):
            with self.assertRaises(PolicyError):window_plan(bad)

    def test_stitch_preserves_offset_and_ownership(self):
        plan=window_plan(9*RATE)
        records=[
            {"window":plan[0],"words":[word("اختبار",.5,1),word("صوت",3.7,3.9),word("حد",4.0,4.2)]},
            {"window":plan[1],"words":[word("صوت",.2,.4),word("حد",.5,.7),word("كلمة",4.7,4.9)]},
            {"window":plan[2],"words":[word("كلمة",.7,.9)]}]
        rows,excluded=stitch(9*RATE,records)
        self.assertEqual([r["word"] for r in rows],["اختبار","صوت","حد","كلمة"])
        self.assertEqual(excluded,3)
        for r,a,b in zip(rows,[.5,3.7,4.,8.2],[1,3.9,4.2,8.4]):
            self.assertAlmostEqual(r["start_s"],a);self.assertAlmostEqual(r["end_s"],b)
        self.assertTrue(all(r["confidence"]==.7 for r in rows))

    def test_overlap_conflict_and_incomplete_plan_block(self):
        p=window_plan(8*RATE)
        rows=[{"window":p[0],"words":[word("اختبار",3.8,4.1)]},
              {"window":p[1],"words":[word("صوت",.45,.8)]}]
        with self.assertRaises(PolicyError):stitch(8*RATE,rows)
        with self.assertRaises(PolicyError):stitch(8*RATE,rows[:1])
        bad=copy.deepcopy(rows);bad[0]["window"]["index"]=True
        with self.assertRaises(PolicyError):stitch(8*RATE,bad)

    def test_window_validation_no_hallucinated_timing(self):
        self.assertEqual(window_words([],1),[])
        for rows in ([word("اختبار صوت",0,.2)],[word("اختبار",.5,1.1)],[word("اختبار",0,.4),word("صوت",.3,.5)],
                     [word("اختبار",0,.1,float("nan"))]):
            with self.assertRaises(PolicyError):window_words([sec(*rows)],1)
        stages=[]
        with self.assertRaises(PolicyError):window_words([sec(word("اختبار",0,1.1))],1,stages.append)
        self.assertEqual(stages,["validation_window_bounds"])
        stages=[]
        with self.assertRaises(PolicyError):window_words([sec(word("اختبار صوت",0,.2))],1,stages.append)
        self.assertEqual(stages,["validation_token_shape"])
        self.assertEqual(window_words([sec(word("!",0,.1))],1),[])
        with self.assertRaises(PolicyError):stitch(RATE,[{"window":window_plan(RATE)[0],"words":[]}])

    def test_short_encoder_actually_restricts_mel_frames(self):
        calls=[];stages=[]
        class FakeFeatures:
            def __init__(self,frames):self.ndim=2;self.shape=(80,frames)
            def __getitem__(self,key):
                self.assert_key(key)
                return FakeFeatures(key[1].stop)
            def assert_key(self,k):
                assert k[0] is Ellipsis and k[1].stop==ENCODER_FRAMES
            def copy(self):return self
        class Base:
            def encode(self,features):
                calls.append(features.shape[-1]);return "fake"
        engine=short_encoder_class(Base,stages.append)()
        self.assertEqual(engine.encode(FakeFeatures(3000)),"fake")
        self.assertEqual(calls,[500]);self.assertEqual(stages,["short_encode","inference"]);self.assertEqual(engine._joushen_short_encode_calls,1)
        with self.assertRaises(PolicyError):engine.encode(FakeFeatures(1000))

    def test_raw_generation_cap_before_segmentation(self):
        stages=[]
        class Base:
            def generate_with_fallback(self,encoder_output,prompt,tokenizer,options):
                return (SimpleNamespace(sequences_ids=[list(range(96))]),0,0,0)
        engine=short_encoder_class(Base,stages.append)()
        with self.assertRaises(PolicyError):engine.generate_with_fallback(None,None,None,SimpleNamespace(max_new_tokens=96))
        self.assertEqual(stages,["validation_token_cap"])

    def test_transcribe_windows_calls_bounded_profile(self):
        calls=[];stages=[];progress=[]
        class Engine:
            def transcribe(self,a,**kwargs):
                calls.append((len(a),kwargs))
                return ([sec(word("اختبار",.6,.8))] if len(calls)==1 else
                        [sec(word("صوت",.7,.9))]),None
        words,excluded=transcribe_windows([0]*8*RATE,Engine(),stages.append,lambda a,b:progress.append((a,b)))
        self.assertEqual([len_ for len_,_ in calls],[int(4.5*RATE),int(4.5*RATE)])
        self.assertEqual(progress,[(1,2),(2,2)])
        for _,kw in calls:
            self.assertEqual(kw["chunk_length"],5);self.assertEqual(kw["beam_size"],1)
            self.assertTrue(kw["word_timestamps"]);self.assertFalse(kw["vad_filter"])
            self.assertEqual(kw["temperature"],0.0)
        self.assertAlmostEqual(words[1]["start_s"],4.2);self.assertEqual(excluded,0)
        class Capped:
            def transcribe(self,a,**kwargs):return [sec(word("اختبار",.1,.2),tokens=range(96))],None
        with self.assertRaises(PolicyError):transcribe_windows([0]*RATE,Capped())

    def test_native_source_bundle_reproducible_and_tamper_guard(self):
        with TemporaryDirectory() as t:
            p=Path(t);a=p/"one.zip";b=p/"two.zip"
            for out in (a,b):
                subprocess.run([sys.executable,str(ROOT/"native/package.py"),"--output",str(out)],check=True,capture_output=True,timeout=10)
            self.assertEqual(a.read_bytes(),b.read_bytes())
            with zipfile.ZipFile(a) as z:
                self.assertIsNone(z.testzip())
                names=z.namelist()
                self.assertEqual(len(names),14)
                self.assertTrue(all(n.startswith(("joushen_voice/","native/")) or n=="MANIFEST.json" for n in names))
                self.assertFalse(any(n.endswith((".bin",".mp4",".wav",".sqlite3")) for n in names))
                z.extractall(p/"bundle")
            bundle=p/"bundle"
            r=subprocess.run(["bash",str(bundle/"native/run.sh"),"--help"],capture_output=True,text=True,timeout=10)
            self.assertEqual(r.returncode,0,r.stderr);self.assertIn("probe",r.stdout)
            rogue=bundle/"sitecustomize.py";rogue.write_text("raise RuntimeError('must not execute')\n")
            r=subprocess.run(["bash",str(bundle/"native/run.sh"),"--help"],capture_output=True,text=True,timeout=10)
            self.assertEqual(r.returncode,2);self.assertNotIn("must not execute",r.stderr)
            rogue.unlink()
            target=bundle/"joushen_voice/adaptive.py";target.write_text(target.read_text()+"\n# altered")
            r=subprocess.run(["bash",str(bundle/"native/run.sh"),"--help"],capture_output=True,text=True,timeout=10)
            self.assertEqual(r.returncode,2);self.assertIn("integrity",r.stderr)

if __name__=="__main__":unittest.main()
