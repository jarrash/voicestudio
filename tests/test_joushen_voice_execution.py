import copy
import io
import json
import os
from pathlib import Path
import subprocess
import sys
from tempfile import TemporaryDirectory
import unittest
from unittest.mock import patch

from joushen_voice.acceptance import canonical_digest
from joushen_voice.benchmark import sha_file
from joushen_voice.execution import (MIB,RESERVE,MAX_ATTEMPTS,PROFILE,ADAPTIVE_PROFILE,atomic_json,campaign_binding,execute,job_lock,global_lock,
    load_json,model_binding,new_state,probe,process_clip,resource_budget,run_worker,summary,validate_state,validate_summary,
    worker_env)
from joushen_voice.studio import StudioApplication
from joushen_voice.studio_store import StudioStore
from joushen_voice.zero_cost import MODEL_FILES,PolicyError

@unittest.skipUnless(sys.platform.startswith("linux"),"Linux execution supervisor")
class ExecutionTests(unittest.TestCase):
    def setUp(self):
        tmp=TemporaryDirectory();self.addCleanup(tmp.cleanup);self.root=Path(tmp.name)
        self.job=self.root/"job";self.job.mkdir(mode=0o700)
        self.model=self.root/"model";self.model.mkdir(mode=0o700)
        for name in MODEL_FILES:(self.model/name).write_bytes(name.encode())
        self.media=self.root/"media";self.media.mkdir()
        self.qa={"schema":"joushen.voice.private-qa.v1","campaign_version":"v5","mode":"zero_cost_local",
                 "model_bin_sha256":sha_file(self.model/"model.bin"),"threshold":.5,"reference_script":"not_supplied",
                 "human_review":"pending","auto_repair_applied":False,"clips":[]}
        for i in range(1,6):
            path=self.media/f"diras-{i:02d}-v5.mp4";path.write_bytes(bytes([i]))
            self.qa["clips"].append({"clip_id":f"D{i:02d}","source_sha256":sha_file(path),"issues":[],"review_all_dialogue":True})
        self.versions={"faster-whisper":"test","ctranslate2":"test","numpy":"test"}
        for p in (patch("joushen_voice.execution.runtime_versions",return_value=self.versions),
                  patch("joushen_voice.execution.shutil.which",return_value="/local/ffmpeg")):
            p.start();self.addCleanup(p.stop)
        self.binding=campaign_binding(self.media,self.qa,self.model)[2]

    def fake_success(self,root,fd,path,model,expected,components,budget,runtime_digest,profile_name="baseline"):
        result={"clip_id":expected["clip_id"],"media_sha256":expected["media_sha256"],"duration_s":1.,
                "words":[{"word":"اختبار","start_s":.1,"end_s":.2,"confidence":.4}]}
        if profile_name=="adaptive":result["adaptive_metrics"]={"planned_windows":1,"processed_windows":1,"short_encoder_calls":1,"context_excluded_count":0}
        return result,"none",500,64*MIB,"write",0

    def run_queue(self,*,status_only=False):
        return execute(self.job,self.media,self.qa,self.model,status_only=status_only)

    def test_full_success_resume_idempotent(self):
        with patch("joushen_voice.execution.memory_available",return_value={"available_bytes":4*1024*MIB}), \
             patch("joushen_voice.execution.run_worker",side_effect=self.fake_success) as worker:
            result=self.run_queue()
            self.assertEqual(worker.call_count,5)
            self.assertTrue(result["full_timed_asr_ready"])
            self.assertEqual(result["completed_count"],5)
            self.assertEqual([r["low_confidence_word_count"] for r in result["clips"]],[1]*5)
            output=self.job/"timed-asr.json";self.assertEqual(output.stat().st_mode&0o777,0o600)
            saved=output.read_bytes()
            self.assertEqual(self.run_queue(),result);self.assertEqual(worker.call_count,5)
            self.assertEqual(output.read_bytes(),saved)
            self.assertEqual(self.run_queue(status_only=True),result)
            self.assertNotIn("اختبار",json.dumps(result,ensure_ascii=False))
            self.assertNotIn("sha256",result)

    def test_failure_resume_completed_clip_not_reprocessed(self):
        calls=[]
        def worker(*args):
            cid=args[4]["clip_id"];calls.append(cid)
            if cid=="D02" and calls.count(cid)==1:return None,"worker_exit",200,32*MIB,"inference",-9
            return self.fake_success(*args)
        with patch("joushen_voice.execution.memory_available",return_value={"available_bytes":4*1024*MIB}), \
             patch("joushen_voice.execution.run_worker",side_effect=worker):
            first=self.run_queue()
            self.assertEqual(calls,["D01","D02"]);self.assertEqual(first["completed_count"],1)
            self.assertEqual(first["clips"][1]["last_exit_code"],-9)
            self.assertFalse((self.job/"timed-asr.json").exists())
            second=self.run_queue()
            self.assertEqual(calls,["D01","D02","D02","D03","D04","D05"])
            self.assertEqual(second["clips"][1]["attempts"],2);self.assertTrue(second["full_timed_asr_ready"])

    def test_deferral_no_attempt_and_exhausted_retry(self):
        with patch("joushen_voice.execution.memory_available",return_value={"available_bytes":RESERVE}), \
             patch("joushen_voice.execution.run_worker") as worker:
            result=self.run_queue();worker.assert_not_called()
            self.assertEqual(result["clips"][0]["status"],"deferred")
            self.assertEqual(result["clips"][0]["attempts"],0)
        with patch("joushen_voice.execution.memory_available",return_value={"available_bytes":4*1024*MIB}), \
             patch("joushen_voice.execution.run_worker",return_value=(None,"timeout",100,1,"inference",-15)) as worker:
            for _ in range(MAX_ATTEMPTS+1):self.run_queue()
            self.assertEqual(worker.call_count,MAX_ATTEMPTS)
            self.assertEqual(self.run_queue(status_only=True)["clips"][0]["attempts"],MAX_ATTEMPTS)

    def test_interrupted_recovery_and_binding_change(self):
        st=new_state(self.binding);st["clips"][0].update(status="running",attempts=1,last_stage="startup")
        atomic_json(self.job/"queue.json",st)
        report=self.run_queue(status_only=True)
        self.assertEqual(report["clips"][0]["reason"],"interrupted")
        self.assertEqual(load_json(self.job/"queue.json")["clips"][0]["status"],"running")
        with patch("joushen_voice.execution.memory_available",return_value={"available_bytes":4*1024*MIB}), \
             patch("joushen_voice.execution.run_worker",side_effect=self.fake_success):
            self.assertEqual(self.run_queue()["clips"][0]["attempts"],2)
        (self.model/"tokenizer.json").write_bytes(b"changed")
        with self.assertRaises(PolicyError):self.run_queue()
        (self.model/"tokenizer.json").write_bytes(b"tokenizer.json")
        (self.media/"diras-01-v5.mp4").write_bytes(b"changed")
        with self.assertRaises(PolicyError):self.run_queue()

    def test_prefix_state_and_runtime_guard(self):
        st=new_state(self.binding)
        st["clips"][1].update(status="failed",attempts=1,reason="worker_exit",last_stage="inference",last_exit_code=-9)
        with self.assertRaises(PolicyError):validate_state(st,self.binding)
        with self.assertRaises(PolicyError):validate_summary(summary(st))
        st=new_state(self.binding);st["clips"][0]["sampled_peak_rss_bytes"]=100
        with self.assertRaises(PolicyError):validate_state(st,self.binding)
        with self.assertRaises(PolicyError):validate_summary(summary(st))
        with self.assertRaises(PolicyError):process_clip(self.media/"diras-01-v5.mp4","D01",
            self.binding["media"][0]["media_sha256"],self.model,canonical_digest(self.binding["components"]),"a"*64,())
        with global_lock():
            with self.assertRaises(PolicyError):self.run_queue()

    def test_state_tampering_and_missing_final(self):
        st=new_state(self.binding)
        st["clips"][0].update(status="completed",attempts=1,last_stage="write",last_exit_code=0,
                             result=self.fake_success(None,None,None,None,self.binding["media"][0],None,None,None)[0])
        st["clips"][0]["result_sha256"]="f"*64
        with self.assertRaises(PolicyError):validate_state(st,self.binding)
        with patch("joushen_voice.execution.memory_available",return_value={"available_bytes":4*1024*MIB}), \
             patch("joushen_voice.execution.run_worker",side_effect=self.fake_success):
            self.run_queue();(self.job/"timed-asr.json").unlink()
            self.assertFalse(self.run_queue(status_only=True)["full_timed_asr_ready"])
            self.assertTrue(self.run_queue()["full_timed_asr_ready"])
            (self.job/"timed-asr.json").write_text("{}")
            with self.assertRaises(PolicyError):self.run_queue()

    def test_lock_and_atomic_nofollow(self):
        with job_lock(self.job):
            with self.assertRaises(PolicyError):
                with job_lock(self.job):pass
        with global_lock():
            with self.assertRaises(PolicyError):
                with global_lock():pass
        p=self.job/"queue.json";p.symlink_to(self.model/"model.bin")
        with self.assertRaises(PolicyError):atomic_json(p,{})
        p.unlink();atomic_json(p,{"a":1},exclusive=True)
        with self.assertRaises(PolicyError):atomic_json(p,{"b":2},exclusive=True)
        self.assertEqual(load_json(p),{"a":1})
        p.chmod(0o644)
        with self.assertRaises(PolicyError):load_json(p)

    def test_probe_no_download_and_child_env(self):
        with patch("joushen_voice.execution.memory_available",return_value={"available_bytes":3*1024*MIB,"cgroup_v2_observed":False,"cpu_affinity_count":1}):
            r=probe([self.model,self.root/"missing"],self.qa["model_bin_sha256"])
        self.assertEqual([c["status"] for c in r["candidates"]],
                         ["local_model_candidate","missing_invalid_or_digest_mismatch"])
        self.assertNotIn(str(self.model),json.dumps(r))
        self.assertGreater(resource_budget(100),512*MIB)
        with patch.dict(os.environ,{"OPENAI_API_KEY":"test-secret","HF_TOKEN":"test-token","HTTP_PROXY":"http://example.invalid","OMP_NUM_THREADS":"99"}):
            e=worker_env()
        self.assertNotIn("OPENAI_API_KEY",e);self.assertNotIn("HF_TOKEN",e);self.assertNotIn("HTTP_PROXY",e)
        self.assertEqual(e["HF_HUB_OFFLINE"],"1");self.assertEqual(e["OMP_NUM_THREADS"],"1")

    def test_adaptive_pilot_resume_and_profile_binding(self):
        from joushen_voice.adaptive import SUPPORTED
        with self.assertRaises(PolicyError):
            execute(self.job,self.media,self.qa,self.model,profile_name="adaptive",max_clips=1)
        with patch("joushen_voice.execution.runtime_versions",return_value=SUPPORTED), \
             patch("joushen_voice.execution.memory_available",return_value={"available_bytes":4*1024*MIB}), \
             patch("joushen_voice.execution.run_worker",side_effect=self.fake_success) as worker:
            report=execute(self.job,self.media,self.qa,self.model,profile_name="adaptive",max_clips=1)
            self.assertEqual(worker.call_count,1);self.assertEqual(report["completed_count"],1)
            self.assertEqual(report["profile"],ADAPTIVE_PROFILE)
            self.assertFalse(report["full_timed_asr_ready"])
            self.assertFalse((self.job/"timed-asr.json").exists())
            with self.assertRaises(PolicyError):self.run_queue()
            final=execute(self.job,self.media,self.qa,self.model,profile_name="adaptive",max_clips=5)
            self.assertEqual(worker.call_count,5);self.assertTrue(final["full_timed_asr_ready"])
            receipt=load_json(self.job/"timed-asr-provenance.json")
            self.assertEqual(receipt["timed_asr_canonical_sha256"],canonical_digest(load_json(self.job/"timed-asr.json")))
            self.assertEqual(len(receipt["clip_windows"]),5);self.assertEqual(receipt["profile"],ADAPTIVE_PROFILE)
            self.assertEqual(receipt["clip_windows"][0]["processed_windows"],1)
            (self.job/"timed-asr-provenance.json").unlink()
            status=execute(self.job,self.media,self.qa,self.model,profile_name="adaptive",status_only=True)
            self.assertFalse(status["full_timed_asr_ready"])
            self.assertTrue(execute(self.job,self.media,self.qa,self.model,profile_name="adaptive")["full_timed_asr_ready"])
            self.assertEqual(worker.call_count,5)

    def test_adaptive_probe_recommends_only_matching_model_and_runtime(self):
        from joushen_voice.adaptive import SUPPORTED
        telemetry={"available_bytes":4*1024*MIB,"cgroup_v2_observed":False,"cpu_affinity_count":1}
        with patch("joushen_voice.execution.memory_available",return_value=telemetry):
            self.assertIsNone(probe([self.model],self.qa["model_bin_sha256"],"adaptive")["recommended_slot"])
            with patch("joushen_voice.execution.runtime_versions",return_value=SUPPORTED):
                self.assertIsNone(probe([self.model],None,"adaptive")["recommended_slot"])
                r=probe([self.root/"missing",self.model],self.qa["model_bin_sha256"],"adaptive")
                self.assertEqual(r["recommended_slot"],2);self.assertEqual(r["profile"],ADAPTIVE_PROFILE)
                self.assertIsNone(probe([self.model],"a"*64,"adaptive")["recommended_slot"])

    def test_actual_supervisor_timeout_and_signal(self):
        real_popen=subprocess.Popen
        def spawn(cmd,**kw):
            # Real short-lived synthetic child, inheriting the queue lock, not a model.
            return real_popen([sys.executable,"-c","import time; time.sleep(30)"],**kw)
        with global_lock() as gfd, job_lock(self.job) as (root,fd), \
             patch("joushen_voice.execution.subprocess.Popen",side_effect=spawn), \
             patch("joushen_voice.execution.TIMEOUT_S",.3), \
             patch("joushen_voice.execution.INTERVAL",.05), \
             patch("joushen_voice.execution.memory_available",return_value={"available_bytes":4*1024*MIB}):
            result,reason,elapsed,rss,stage,code=run_worker(root,(fd,gfd),self.media/"diras-01-v5.mp4",self.model,
                self.binding["media"][0],self.binding["components"],resource_budget(10),canonical_digest(self.versions))
        self.assertIsNone(result);self.assertEqual(reason,"timeout");self.assertIn(code,(-15,-9))
        self.assertFalse(any(p.name.startswith(".worker-") for p in self.job.iterdir()))

    def test_summary_route_strict_and_campaign_scoped(self):
        r=summary(new_state(self.binding));self.assertEqual(validate_summary(r)["status"],"imported_unverified")
        store_dir=self.root/"studio";store_dir.mkdir(mode=0o700);store=StudioStore(store_dir)
        app=StudioApplication(store,"x"*32,3923)
        v5=store.list_projects()[0];other=store.create({"title":"Synthetic","integration":"film"})
        def call(project,packet,auth=True):
            body=json.dumps({"id":project["id"],"revision":project["revision"],"packet":packet}).encode()
            env={"HTTP_HOST":"127.0.0.1:3923","HTTP_AUTHORIZATION":"Bearer "+"x"*32 if auth else "",
                 "PATH_INFO":"/api/direction/execution","REQUEST_METHOD":"POST","CONTENT_LENGTH":str(len(body)),
                 "CONTENT_TYPE":"application/json","wsgi.input":io.BytesIO(body)}
            status=[];payload=b"".join(app(env,lambda s,h:status.append(s)))
            return status[0],json.loads(payload)
        self.assertEqual(call(v5,r)[0],"200 OK");self.assertEqual(call(other,r)[0],"400 Bad Request")
        self.assertEqual(call(v5,r,False)[0],"403 Forbidden")
        # Browser JSON.stringify turns 0.0 into 0; permit only that exact representation.
        adaptive=dict(r,profile=dict(ADAPTIVE_PROFILE,temperature=0))
        self.assertEqual(call(v5,adaptive)[0],"200 OK")
        for temperature in (False,True,1,0.1,"0",None):
            self.assertEqual(call(v5,dict(adaptive,profile=dict(ADAPTIVE_PROFILE,temperature=temperature)))[0],"400 Bad Request")
        self.assertEqual(call(v5,dict(adaptive,profile=dict(ADAPTIVE_PROFILE,threads=True)))[0],"400 Bad Request")
        for change in ({"provider_calls":False},{"full_timed_asr_ready":True},{"completed_count":1},{"release_authorized":True},
                       {"profile":dict(PROFILE,threads=True)},{"private_path":"/private/path"}):
            self.assertEqual(call(v5,dict(r,**change))[0],"400 Bad Request")
        bad=copy.deepcopy(r);bad["clips"][0]["observed_word_count"]=1
        self.assertEqual(call(v5,bad)[0],"400 Bad Request")


if __name__=="__main__":unittest.main()
