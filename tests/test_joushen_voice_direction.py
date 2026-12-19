import copy
import io
import json
from pathlib import Path
from tempfile import TemporaryDirectory
from types import SimpleNamespace
import unittest
from unittest.mock import patch
import sys
import wave

from joushen_voice.acceptance import build_packet, evaluate, reference_hashes
from joushen_voice.benchmark import sha_file
from joushen_voice.direction import (blank_draft, capture, inspect_stems, observed_words, recorded_reference,
    review_template, validate_direction_handoff, validate_draft, validate_review_draft, validate_timed_import)
from joushen_voice.studio import StudioApplication
from joushen_voice.studio_store import StudioStore
from joushen_voice.zero_cost import PolicyError


class DirectionTests(unittest.TestCase):
    def setUp(self):
        temp=TemporaryDirectory();self.addCleanup(temp.cleanup);self.root=Path(temp.name)
        self.store=StudioStore(self.root);self.app=StudioApplication(self.store,"x"*32,3923)
        self.project=self.store.list_projects()[0]
        self.draft=blank_draft(True)
        for row in self.draft["clips"]:row["reference_draft"]="نص اختبار"
        self.draft["dictionary"]=[{"written":"اختبار","spoken_hint":"اختبار"}]

    def call(self,path,body,**override):
        raw=json.dumps(body).encode()
        env={"HTTP_HOST":"127.0.0.1:3923","HTTP_AUTHORIZATION":"Bearer "+"x"*32,"PATH_INFO":path,
             "REQUEST_METHOD":"POST","CONTENT_LENGTH":str(len(raw)),"CONTENT_TYPE":"application/json","wsgi.input":io.BytesIO(raw)}
        env.update(override);status=[]
        result=b"".join(self.app(env,lambda s,h:status.append(s)))
        return status[0],json.loads(result)

    def req(self,project=None,**fields):
        p=project or self.project
        return dict(id=p["id"],revision=p["revision"],**fields)

    def fixture(self, reference=True):
        qa={"schema":"joushen.voice.private-qa.v1","campaign_version":"v5","mode":"zero_cost_local",
            "model_bin_sha256":"a"*64,"threshold":.5,"reference_script":"not_supplied","human_review":"pending",
            "auto_repair_applied":False,"clips":[]}
        for i in range(1,6):
            path=self.root/f"diras-{i:02d}-v5.mp4";path.write_bytes(bytes([i]))
            qa["clips"].append({"clip_id":f"D{i:02d}","source_sha256":sha_file(path),"review_all_dialogue":True,
                                "issues":[{"word":"اختبار","start_s":.1,"end_s":.2,"confidence":.1,
                                           "status":"needs_native_review","reason":"low_asr_confidence","confirmed_error":False}]})
        return build_packet(self.root,qa,recorded_reference(self.draft,"b"*64) if reference else None)

    def test_draft_validation_and_duplicate(self):
        self.assertEqual(validate_draft(self.draft,True),self.draft)
        for mutation in (lambda x:x["clips"][0].update(pace="fastest"),
                         lambda x:x["clips"][0].update(approved=True),
                         lambda x:x["clips"][0].update(reference_draft="x"*4001),
                         lambda x:x["dictionary"].append(x["dictionary"][0]),
                         lambda x:x["dictionary"][0].update(spoken_hint=" "),
                         lambda x:x["clips"].reverse()):
            draft=copy.deepcopy(self.draft);mutation(draft)
            with self.assertRaises(PolicyError):validate_draft(draft,True)
        with self.assertRaises(PolicyError):validate_draft(self.draft,False)

    def test_save_conflict_isolation_and_stale_handoff(self):
        self.assertFalse(self.call("/api/direction/load",self.req())[1]["current"])
        st,result=self.call("/api/direction/save",self.req(draft=self.draft))
        self.assertEqual(st,"200 OK");p=result["project"]
        self.assertTrue(result["direction"]["current"]);self.assertEqual(p["revision"],2)
        self.assertEqual(self.call("/api/direction/save",self.req(draft=self.draft))[0],"400 Bad Request")
        self.assertEqual(StudioStore(self.root).direction(self.req(p))["draft"],self.draft)
        st,h=self.call("/api/direction/handoff",self.req(p));self.assertEqual(st,"200 OK")
        self.assertEqual(h["reference_draft_count"],5);self.assertNotIn("نص",json.dumps(h,ensure_ascii=False))
        self.assertEqual(validate_direction_handoff(h,"ai_film_director")["checklist"][-1]["id"],"verify_shot_dialogue_sync")
        with self.assertRaises(PolicyError):validate_direction_handoff(h,"yugmah_podcast_studio")
        self.assertEqual(self.call("/api/direction/reference",self.req(p,receipt="b"*64,attested=False))[0],"400 Bad Request")
        st,r=self.call("/api/direction/reference",self.req(p,receipt="b"*64,attested=True))
        self.assertEqual(st,"200 OK");self.assertEqual(len(reference_hashes(r)),5)
        other=self.store.create({"title":"Synthetic","integration":"podcast"})
        self.assertEqual(self.store.direction(self.req(other))["draft"],blank_draft(False))
        self.assertEqual(self.call("/api/direction/save",self.req(other,draft=self.draft))[0],"400 Bad Request")
        self.assertEqual(self.call("/api/direction/reference",self.req(other,receipt="b"*64,attested=True))[0],"400 Bad Request")
        up={k:p[k] for k in ("id","title","script","integration","state","revision")};up["script"]="new project script"
        p2=self.store.update(up)
        self.assertFalse(self.store.direction(self.req(p2))["current"])
        self.assertEqual(self.call("/api/direction/handoff",self.req(p2))[0],"400 Bad Request")
        self.assertEqual(self.call("/api/direction/reference",self.req(p2,receipt="b"*64,attested=True))[0],"400 Bad Request")
        # Resave after project revision, preserving explicit draft text.
        self.draft["clips"][0]["reference_draft"]="second edit"
        st,result=self.call("/api/direction/save",self.req(p2,draft=self.draft));self.assertEqual(st,"200 OK")
        self.assertEqual(self.store.direction(self.req(result["project"]))["draft"]["clips"][0]["reference_draft"],"second edit")

    def test_auth_unknown_and_wrong_project(self):
        self.assertEqual(self.call("/api/direction/load",self.req(),HTTP_AUTHORIZATION="")[0],"403 Forbidden")
        self.assertEqual(self.call("/api/direction/load",self.req(),HTTP_ORIGIN="https://other.invalid")[0],"403 Forbidden")
        self.assertEqual(self.call("/api/direction/load",self.req(provider="paid"))[0],"400 Bad Request")
        self.assertEqual(self.call("/api/direction/synthesize",self.req())[0],"404 Not Found")
        self.assertEqual(self.call("/api/direction/load",dict(id="f"*32,revision=1))[0],"400 Bad Request")

    def test_observed_words_no_fabricated_times(self):
        def word(t,a,b,c=.3):return SimpleNamespace(word=t,start=a,end=b,probability=c)
        def segment(*w):return [SimpleNamespace(words=w)]
        rows=observed_words(segment(word(" اختبار",0,.1),word("!",.1,.2),word("صوت",.2,.4)),1)
        self.assertEqual([(r["word"],r["start_s"],r["end_s"]) for r in rows],[("اختبار",0,.1),("صوت",.2,.4)])
        for s in (segment(word("اختبار صوت",0,.1)),segment(word("اختبار",0,.5),word("صوت",.4,.7)),
                  segment(word("اختبار",0,1.1)),segment(word("اختبار",0,.5,float("nan"))),segment(word("!",0,.1))):
            with self.assertRaises(PolicyError):observed_words(s,1)

    def test_timed_import_bound_and_pending(self):
        packet={"schema":"joushen.voice.timed-asr.v1","campaign_version":"v5","mode":"zero_cost_local",
                "provider_calls":0,"model_bin_sha256":"a"*64,
                "clips":[{"clip_id":f"D{i:02d}","media_sha256":"b"*64,"words":[{"word":"اختبار","start_s":.1,"end_s":.2,"confidence":.5}]} for i in range(1,6)]}
        self.assertEqual(validate_timed_import(packet)["status"],"imported_unverified")
        self.assertEqual(self.call("/api/direction/timed",self.req(packet=packet))[0],"200 OK")
        other=self.store.create({"title":"generic","integration":"none"})
        self.assertEqual(self.call("/api/direction/timed",self.req(other,packet=packet))[0],"400 Bad Request")
        for k,v in (("provider_calls",False),("campaign_version","v6"),("model_bin_sha256","fake"),("schema","approved")):
            wrong=dict(packet,**{k:v})
            self.assertEqual(self.call("/api/direction/timed",self.req(packet=wrong))[0],"400 Bad Request")

    def test_reference_requires_complete_operator_record(self):
        incomplete=blank_draft(True)
        with self.assertRaises(PolicyError):recorded_reference(incomplete,"a"*64)
        with self.assertRaises(PolicyError):recorded_reference(self.draft,"not-receipt")

    def test_review_packet_and_export(self):
        packet=self.fixture()
        packet["review_template"]={"reviewer_id":"attacker","review_receipt_sha256":"d"*64}
        t=review_template(packet)
        self.assertIsNone(t["reviewer_id"])
        self.assertEqual(self.call("/api/direction/review/template",self.req(packet=self.fixture(False)))[0],"400 Bad Request")
        self.assertEqual(self.call("/api/direction/review/template",self.req(packet=packet))[1]["template"],t)
        self.assertEqual(self.call("/api/direction/review/check",self.req(packet=packet,review=t))[0],"400 Bad Request")
        t.update(reviewer_id="reviewer_test_1",native_ar_sa=True,independent_listening=True,review_receipt_sha256="c"*64)
        for r in t["clips"]:
            r.update(listened_all=True,reference_compared=True,additional_errors_found=False)
            r["ratings"]=dict.fromkeys(r["ratings"],4)
            for issue in r["issues"]:issue["disposition"]="clear_as_spoken"
        checked=validate_review_draft(packet,t)
        st,output=self.call("/api/direction/review/check",self.req(packet=packet,review=t))
        self.assertEqual(st,"200 OK");self.assertEqual(output["status"],"operator_recorded_unverified");self.assertFalse(output["release_authorized"])
        second=copy.deepcopy(checked);second.update(reviewer_id="reviewer_test_2",review_receipt_sha256="d"*64)
        result=evaluate(packet,[checked,second]);self.assertTrue(result["quality_threshold_met"]);self.assertFalse(result["release_authorized"])
        tampered=copy.deepcopy(checked);tampered["clips"][1]["reference_sha256"]="f"*64
        self.assertEqual(self.call("/api/direction/review/check",self.req(packet=packet,review=tampered))[0],"400 Bad Request")

    def test_capture_orchestration_with_synthetic_model(self):
        self.fixture()
        model=self.root/"model";model.mkdir()
        for name in ("model.bin","config.json","tokenizer.json","vocabulary.txt"):
            (model/name).write_bytes(b"synthetic")
        qa={"schema":"joushen.voice.private-qa.v1","campaign_version":"v5","mode":"zero_cost_local",
            "model_bin_sha256":sha_file(model/"model.bin"),"threshold":.5,"reference_script":"not_supplied",
            "human_review":"pending","auto_repair_applied":False,"clips":[]}
        for i in range(1,6):
            qa["clips"].append({"clip_id":f"D{i:02d}","source_sha256":sha_file(self.root/f"diras-{i:02d}-v5.mp4"),
                                "issues":[],"review_all_dialogue":True})
        class FakeModel:
            def __init__(self,path,**kw):
                assert path==str(model) and kw["local_files_only"] is True and kw["device"]=="cpu"
            def transcribe(self,audio,**kw):
                assert kw["language"]=="ar" and kw["word_timestamps"] is True and not kw["vad_filter"]
                return [SimpleNamespace(words=[SimpleNamespace(word="اختبار",start=.1,end=.2,probability=.6)])],None
        fake_np=SimpleNamespace(frombuffer=lambda *a,**kw:[0.0]*16000,
                                isfinite=lambda a:SimpleNamespace(all=lambda:True),max=max,abs=lambda a:a)
        def decode(args,**kw):
            assert "-enable_drefs" in args and args[args.index("-enable_drefs")+1]=="0"
            assert args[args.index("-protocol_whitelist")+1]=="file,pipe"
            assert kw["timeout"]==60 and kw["check"]
            return SimpleNamespace(stdout=b"\0"*64000)
        with patch.dict(sys.modules,{"numpy":fake_np,"faster_whisper":SimpleNamespace(WhisperModel=FakeModel)}), \
                patch("joushen_voice.direction.enable_offline"),patch("joushen_voice.direction.shutil.which",return_value="/local/ffmpeg"), \
                patch("joushen_voice.direction.subprocess.run",side_effect=decode) as ff:
            result=capture(self.root,qa,model,1)
            self.assertEqual(ff.call_count,5)
            self.assertEqual(len(result["clips"]),5)
            self.assertEqual(result["provider_calls"],0)
            self.assertEqual(validate_timed_import(result)["status"],"imported_unverified")
            wrong=dict(qa,model_bin_sha256="f"*64)
            with self.assertRaises(PolicyError):capture(self.root,wrong,model,1)
            self.assertEqual(ff.call_count,5)

    def test_stems_source_format_only(self):
        paths={}
        for i,k in enumerate(("dialogue","music","effects"),1):
            p=self.root/(k+".wav");paths[k]=str(p)
            with wave.open(str(p),"wb") as w:
                w.setparams((1,2,8000,0,"NONE","not compressed"));w.writeframes(bytes([i,0])*8000)
        result=inspect_stems(paths)
        self.assertEqual(result["status"],"format_verified_source_and_sync_unverified")
        self.assertFalse(result["source_separation_performed"])
        with self.assertRaises(PolicyError):inspect_stems(dict(paths,music=paths["dialogue"]))
        with wave.open(paths["effects"],"wb") as w:
            w.setparams((1,2,8000,0,"NONE","not compressed"));w.writeframes(b"\0\0"*4000)
        with self.assertRaises(PolicyError):inspect_stems(paths)


if __name__=="__main__":unittest.main()
