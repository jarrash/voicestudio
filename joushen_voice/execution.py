"""M3.5 resumable, owner-private, Linux-only offline V5 ASR execution.

No downloaded model, provider, paid fallback, synthesis, replacement or release.
The supervisor samples resources; it is not a kernel-level resource sandbox.
"""
from __future__ import annotations

import argparse
from contextlib import contextmanager, nullcontext
import importlib.metadata
import json
import os
from pathlib import Path
import shutil
import signal
import stat
import subprocess
import sys
import tempfile
import time

from .adaptive import SUPPORTED, ENCODER_FRAMES, RATE, short_encoder_class, transcribe_windows, window_plan
from .acceptance import CLIPS, build_packet, canonical_digest, digest, exact, num, read_private, require
from .benchmark import media_files, sha_file, validate_output, write_private_json
from .direction import observed_words, validate_timed_import
from .repair import timed_words
from .studio_store import private_directory
from .zero_cost import MODEL_FILES, OFFLINE_ENV, PolicyError, authorize, enable_offline, local_path, validate_model

MIB=1024*1024
RESERVE=256*MIB
MAX_ATTEMPTS=3
TIMEOUT_S=180
INTERVAL=.2
ROOT=Path(__file__).resolve().parents[1]
STAGES=("not_started","startup","decode","model_load","short_encode","inference","validate","validation_window_bounds","validation_token_shape","validation_window_overlap","validation_token_cap","validation_stitch","verify","write","unknown")
STATES=("pending","running","deferred","failed","completed")
REASONS=("none","resource_admission","resource_floor","rss_limit","timeout","worker_exit",
         "invalid_worker_record","interrupted")
PROFILE={"device":"cpu","compute_type":"int8","threads":1,"workers":1,"beam_size":1,
         "language":"ar","vad_filter":False,"word_timestamps":True,"condition_on_previous_text":False}


ADAPTIVE_PROFILE={**PROFILE,"strategy":"experimental_short_encoder_v1","core_seconds":4,"context_seconds":0.5,
                  "encoder_frames":ENCODER_FRAMES,"temperature":0.0,"max_new_tokens":96,"best_of":1}

def profile_for(name):
    require(name in ("baseline","adaptive"),"Unsupported execution profile")
    return dict(ADAPTIVE_PROFILE if name=="adaptive" else PROFILE)


def require_linux():
    require(sys.platform.startswith("linux"),"Linux resource-supervised execution required")


def memory_available():
    """Best-effort Linux headroom: minimum of MemAvailable and readable cgroup-v2 ancestors."""
    require_linux()
    try:
        mem=next(int(line.split()[1])*1024 for line in Path("/proc/meminfo").read_text().splitlines()
                 if line.startswith("MemAvailable:"))
    except (OSError,StopIteration,ValueError,IndexError):
        raise PolicyError("Memory telemetry unavailable") from None
    require(mem>0,"No available memory")
    limits=[mem];observed=False
    root=Path("/sys/fs/cgroup")
    try:
        rel=next(line.split(":",2)[2] for line in Path("/proc/self/cgroup").read_text().splitlines() if line.startswith("0::"))
        loc=(root/rel.lstrip("/")).resolve()
        require(loc.is_relative_to(root.resolve()),"Invalid cgroup path")
        for parent in (loc,*loc.parents):
            if not parent.is_relative_to(root):break
            try:
                maximum=(parent/"memory.max").read_text().strip()
                current=int((parent/"memory.current").read_text().strip())
                require(current>=0,"Invalid cgroup usage")
                observed=True
                if maximum!="max":
                    cap=int(maximum);require(cap>0,"Invalid cgroup limit")
                    limits.append(max(0,cap-current))
            except FileNotFoundError:
                continue
    except (OSError,StopIteration,ValueError,IndexError):
        # Container may not expose cgroupfs. MemAvailable alone can overestimate usable memory.
        observed=False
    return {"available_bytes":min(limits),"cgroup_v2_observed":observed,
            "cpu_affinity_count":len(os.sched_getaffinity(0))}


def resource_budget(model_bytes):
    require(type(model_bytes) is int and 0<model_bytes<=8*1024*MIB,"Unsupported model size")
    return 2*model_bytes+512*MIB


def model_binding(model_path, expected=None):
    path=validate_model(model_path)
    require(not path.is_relative_to(ROOT),"Use existing model outside repo")
    components={}
    for name in MODEL_FILES:
        f=path/name
        require(f.stat().st_size <= (8*1024*MIB if name=="model.bin" else 64*MIB),"Model component too large")
        components[name]={"sha256":sha_file(f),"bytes":f.stat().st_size}
    if expected is not None:
        require(components["model.bin"]["sha256"]==digest(expected),"Model digest mismatch")
    return path,components


def runtime_versions():
    try:
        return {name:importlib.metadata.version(name) for name in ("faster-whisper","ctranslate2","numpy")}
    except importlib.metadata.PackageNotFoundError:
        raise PolicyError("Preinstalled engine unavailable; no installer") from None


def probe(candidates, expected=None,profile_name="baseline"):
    require(1<=len(candidates)<=8,"Supply at most eight local model directories")
    if expected is not None:digest(expected)
    results=[]
    telemetry=memory_available()
    for idx,path in enumerate(candidates,1):
        try:
            _,components=model_binding(path,expected)
            budget=resource_budget(components["model.bin"]["bytes"])
            results.append({"slot":idx,"status":"local_model_candidate","model_bytes":components["model.bin"]["bytes"],
                            "estimated_worker_budget_bytes":budget,"admission_memory_sufficient":
                            telemetry["available_bytes"]>=budget+RESERVE})
        except (PolicyError,OSError,ValueError):
            results.append({"slot":idx,"status":"missing_invalid_or_digest_mismatch"})
    try:
        versions=runtime_versions();engine=profile_name=="baseline" or versions==SUPPORTED
    except PolicyError:engine=False
    profile=profile_for(profile_name)
    eligible=[r for r in results if r["status"]=="local_model_candidate" and r["admission_memory_sufficient"]]
    recommended=min(eligible,key=lambda r:(r["estimated_worker_budget_bytes"],r["slot"]))["slot"] if eligible and expected and engine and shutil.which("ffmpeg") else None
    return {"schema":"joushen.voice.execution-probe.v1","mode":"zero_cost_local","candidates":results,
            "telemetry":telemetry,"engine_dependencies_available":engine,"ffmpeg_available":shutil.which("ffmpeg") is not None,
            "profile":profile,"recommended_slot":recommended,"provider_calls":0,"generation_authorized":False,"release_authorized":False}


def campaign_binding(media_dir,qa,model_dir,profile_name="baseline"):
    manifest=build_packet(media_dir,qa)["manifest"]
    files=media_files(media_dir,"v5")
    require(all(not p.is_relative_to(ROOT) for p in files),"Keep media private")
    path,components=model_binding(model_dir,qa["model_bin_sha256"])
    require(shutil.which("ffmpeg"),"Preinstalled FFmpeg required")
    versions=runtime_versions();profile=profile_for(profile_name)
    require(profile_name=="baseline" or versions==SUPPORTED,"Adaptive profile requires tested package versions")
    return files,path,{"campaign_version":"v5","qa_sha256":manifest["qa_sha256"],
                       "media":[{"clip_id":r["clip_id"],"media_sha256":r["media_sha256"]} for r in manifest["clips"]],
                       "components":components,"runtime_versions":versions,"profile":profile}


def secure_regular(path):
    s=path.lstat()
    require(stat.S_ISREG(s.st_mode) and s.st_uid==os.getuid() and s.st_nlink==1 and not s.st_mode&0o077,
            "Owner-private regular file required")
    return path


@contextmanager
def job_lock(directory):
    require_linux()
    import fcntl
    root=private_directory(directory)
    require(root.stat().st_uid==os.getuid(),"Owner-private job directory required")
    fd=os.open(root/"execution.lock",os.O_CREAT|os.O_RDWR|os.O_NOFOLLOW|os.O_NONBLOCK,0o600)
    try:
        s=os.fstat(fd)
        require(stat.S_ISREG(s.st_mode) and s.st_uid==os.getuid() and s.st_nlink==1 and not s.st_mode&0o077,
                "Invalid lock file")
        try:fcntl.flock(fd,fcntl.LOCK_EX|fcntl.LOCK_NB)
        except BlockingIOError:raise PolicyError("Another worker owns this queue") from None
        # The worker inherits the descriptor, retaining the lock if the supervisor disappears.
        yield root,fd
    finally:os.close(fd)


@contextmanager
def global_lock():
    """One M3.4 supervisor per Linux UID in this filesystem namespace."""
    path=Path("/tmp")/("joushen-voice-execution-"+str(os.getuid()))
    try:path.mkdir(mode=0o700)
    except FileExistsError:pass
    with job_lock(path) as (_,fd):
        yield fd


def sync_dir(root):
    fd=os.open(root,os.O_RDONLY|os.O_DIRECTORY)
    try:os.fsync(fd)
    finally:os.close(fd)


def atomic_json(path,payload,*,exclusive=False):
    """Private durable replace; exclusive final publication without overwriting.
    Caller holds the queue lock. Owner-private directory is a trust boundary.
    """
    if os.path.lexists(path):
        secure_regular(path)
        require(not exclusive,"Final output already exists")
    data=json.dumps(payload,ensure_ascii=False,allow_nan=False,sort_keys=True,indent=2).encode()+b"\n"
    require(len(data)<=1_000_000,"Record exceeds bounds")
    fd,temp=tempfile.mkstemp(prefix=".execution-",dir=path.parent)
    try:
        with os.fdopen(fd,"wb") as out:
            out.write(data);out.flush();os.fsync(out.fileno())
        if exclusive:
            # Atomic no-replace rename: no two-link crash window.
            import ctypes
            libc=ctypes.CDLL(None,use_errno=True)
            rename=getattr(libc,"renameat2",None)
            require(rename is not None,"Atomic no-replace rename unavailable")
            if rename(-100,os.fsencode(temp),-100,os.fsencode(path),1)!=0:
                code=ctypes.get_errno()
                raise OSError(code,os.strerror(code))
        else:os.replace(temp,path)
        sync_dir(path.parent)
    finally:
        if os.path.lexists(temp):os.unlink(temp)


def load_json(path):
    secure_regular(path)
    return read_private(path)


def new_state(binding):
    return {"schema":"joushen.voice.execution-queue.v1","binding":binding,"binding_sha256":canonical_digest(binding),
            "clips":[{"clip_id":cid,"status":"pending","attempts":0,"reason":"none","elapsed_ms":0,
                      "sampled_peak_rss_bytes":0,"last_stage":"not_started","last_exit_code":None,"result":None,"result_sha256":None} for cid in CLIPS]}


def validate_row(result,expected,profile=PROFILE):
    fields={"clip_id","media_sha256","duration_s","words"}
    adaptive=canonical_digest(profile)==canonical_digest(ADAPTIVE_PROFILE)
    if adaptive:fields.add("adaptive_metrics")
    exact(result,fields)
    require(result["clip_id"]==expected["clip_id"] and result["media_sha256"]==expected["media_sha256"])
    duration=num(result["duration_s"],.001,60.1);timed_words(result["words"],duration)
    if adaptive:
        m=result["adaptive_metrics"]
        exact(m,{"planned_windows","processed_windows","short_encoder_calls","context_excluded_count"})
        require(all(type(v) is int for v in m.values()),"Invalid adaptive telemetry")
        samples=round(duration*RATE);require(samples/RATE==duration,"Adaptive duration must be sample-aligned")
        planned=len(window_plan(samples))
        require(m["planned_windows"]==m["processed_windows"]==planned and planned<=m["short_encoder_calls"]<=10000
                and 0<=m["context_excluded_count"]<=planned*256,"Invalid adaptive processing counts")
    return result


def validate_state(state,binding):
    exact(state,{"schema","binding","binding_sha256","clips"})
    require(state["schema"]=="joushen.voice.execution-queue.v1" and state["binding"]==binding
            and state["binding_sha256"]==canonical_digest(binding)==canonical_digest(state["binding"]),"Changed source, model, runtime or profile")
    require(isinstance(state["clips"],list) and len(state["clips"])==5)
    unfinished=False
    for expected,row in zip(binding["media"],state["clips"]):
        exact(row,{"clip_id","status","attempts","reason","elapsed_ms","sampled_peak_rss_bytes","last_stage","last_exit_code","result","result_sha256"})
        require(row["clip_id"]==expected["clip_id"] and row["status"] in STATES and row["reason"] in REASONS)
        require(type(row["attempts"]) is int and 0<=row["attempts"]<=MAX_ATTEMPTS)
        require(type(row["elapsed_ms"]) is int and 0<=row["elapsed_ms"]<=(TIMEOUT_S+15)*1000)
        require(type(row["sampled_peak_rss_bytes"]) is int and 0<=row["sampled_peak_rss_bytes"]<=64*1024*MIB)
        require(row["last_stage"] in STAGES and (row["last_exit_code"] is None or
                type(row["last_exit_code"]) is int and -128<=row["last_exit_code"]<=255))
        if row["status"]=="completed":
            require(not unfinished,"Completed rows must be an ordered prefix")
            validate_row(row["result"],expected,binding["profile"])
            require(row["attempts"]>=1 and row["reason"]=="none" and row["last_stage"]=="write" and row["last_exit_code"]==0 and row["result_sha256"]==canonical_digest(row["result"]))
        else:
            if unfinished:require(row["status"]=="pending","Only first unfinished clip can be attempted")
            unfinished=True
            require(row["result"] is None and row["result_sha256"] is None)
            if row["status"]=="pending":require(row["attempts"]==0 and row["reason"]=="none" and row["elapsed_ms"]==0 and row["sampled_peak_rss_bytes"]==0 and row["last_stage"]=="not_started" and row["last_exit_code"] is None)
            elif row["status"]=="running":require(row["attempts"]>=1 and row["reason"]=="none")
            elif row["status"]=="failed":require(row["attempts"]>=1 and row["reason"] not in ("none","resource_admission") and (row["reason"]!="worker_exit" or row["last_exit_code"]!=0))
            elif row["status"]=="deferred":require(row["reason"]=="resource_admission")
    return state


def sampled_rss(pid):
    try:
        return next(int(line.split()[1])*1024 for line in Path(f"/proc/{pid}/status").read_text().splitlines()
                    if line.startswith("VmRSS:"))
    except (OSError,StopIteration,ValueError,IndexError):return None


def stop_group(process):
    # Fixed, isolated process group; never send signals to arbitrary user PIDs.
    try:os.killpg(process.pid,signal.SIGTERM)
    except ProcessLookupError:pass
    try:process.wait(timeout=2)
    except subprocess.TimeoutExpired:
        try:os.killpg(process.pid,signal.SIGKILL)
        except ProcessLookupError:pass
        process.wait(timeout=5)
    # Terminated parent does not prove all descendants terminated.
    try:os.killpg(process.pid,signal.SIGKILL)
    except ProcessLookupError:pass


def worker_env():
    env={k:os.environ[k] for k in ("PATH","HOME","LANG","LC_ALL","LC_CTYPE","TZ","TMPDIR") if k in os.environ}
    env.update(OFFLINE_ENV)
    env.update({"OMP_NUM_THREADS":"1","OPENBLAS_NUM_THREADS":"1","MKL_NUM_THREADS":"1",
                "NUMEXPR_NUM_THREADS":"1","TOKENIZERS_PARALLELISM":"false","CUDA_VISIBLE_DEVICES":"",
                "PYTHONDONTWRITEBYTECODE":"1"})
    # Explicit repo root, not an inherited arbitrary PYTHONPATH.
    env["PYTHONPATH"]=str(ROOT)
    return env


def run_worker(root,lock_fds,path,model_dir,expected,components,budget,runtime_digest,profile_name="baseline"):
    """One subprocess per clip. No child stdout/stderr or raw words enter diagnostics."""
    with tempfile.TemporaryDirectory(prefix=".worker-",dir=root) as tmp:
        output=Path(tmp)/"result.json";progress=Path(tmp)/"progress.json"
        cmd=[sys.executable,"-m","joushen_voice.execution","_worker","--media",str(path),
             "--clip",expected["clip_id"],"--source-digest",expected["media_sha256"],"--model-dir",str(model_dir),
             "--bundle-digest",canonical_digest(components),"--output",str(output),"--parent",str(os.getpid()),
             "--lock-fd",str(lock_fds[0]),"--global-lock-fd",str(lock_fds[1]),"--progress",str(progress),"--runtime-digest",runtime_digest,"--profile",profile_name]
        t=time.monotonic();peak=0;cause="none"
        process=subprocess.Popen(cmd,cwd=ROOT,env=worker_env(),stdin=subprocess.DEVNULL,
                                 stdout=subprocess.DEVNULL,stderr=subprocess.DEVNULL,start_new_session=True,
                                 pass_fds=lock_fds)
        try:
            while process.poll() is None:
                observed=sampled_rss(process.pid)
                if observed is not None:peak=max(peak,observed)
                if time.monotonic()-t>=TIMEOUT_S:cause="timeout";break
                if peak>budget:cause="rss_limit";break
                try:
                    if memory_available()["available_bytes"]<RESERVE:cause="resource_floor";break
                except PolicyError:cause="resource_floor";break
                time.sleep(INTERVAL)
            if cause!="none":stop_group(process)
            elif process.returncode!=0:
                cause="worker_exit"
                stop_group(process)
        finally:
            if process.poll() is None:stop_group(process)
        elapsed=min(int((time.monotonic()-t)*1000),(TIMEOUT_S+15)*1000)
        stage="unknown"
        try:
            info=load_json(progress)
            exact(info,{"stage"});require(info["stage"] in STAGES)
            stage=info["stage"]
        except (PolicyError,OSError,ValueError,TypeError):pass
        code=process.returncode
        if cause!="none":return None,cause,elapsed,peak,stage,code
        try:
            result=validate_row(load_json(output),expected,profile_for(profile_name))
            # The worker verified before/after; recheck exact bytes at handoff.
            require(sha_file(path)==expected["media_sha256"],"Source changed")
            _,now=model_binding(model_dir)
            require(now==components,"Model changed")
            require(stage=="write" and code==0,"Incomplete worker telemetry")
            return result,"none",elapsed,peak,stage,code
        except (PolicyError,OSError,ValueError,TypeError,RecursionError):
            return None,"invalid_worker_record",elapsed,peak,stage,code


def process_clip(media,cid,source_digest,model_path,bundle_digest,runtime_digest,lock_fds,stage=lambda _s:None,profile_name="baseline"):
    authorize(operation="asr_benchmark",route="local_ct2")
    versions=runtime_versions()
    require(canonical_digest(versions)==digest(runtime_digest),"Worker runtime mismatch")
    profile_for(profile_name)
    require(profile_name=="baseline" or versions==SUPPORTED,"Adaptive runtime versions mismatch")
    require(cid in CLIPS and digest(source_digest)==sha_file(media),"Source mismatch")
    model,components=model_binding(model_path)
    require(canonical_digest(components)==digest(bundle_digest),"Model bundle mismatch")
    require(not media.is_relative_to(ROOT) and media.stat().st_size<=200*MIB and media.name==f"diras-{int(cid[1:]):02d}-v5.mp4")
    ffmpeg=shutil.which("ffmpeg");require(ffmpeg,"Preinstalled FFmpeg required")
    stage("decode")
    raw=subprocess.run([ffmpeg,"-nostdin","-v","error","-protocol_whitelist","file,pipe","-f","mov",
                        "-enable_drefs","0","-use_absolute_path","0","-i",str(media),"-map","0:a:0","-vn",
                        "-t","61","-f","f32le","-ac","1","-ar","16000","pipe:1"],
                       check=True,capture_output=True,timeout=60,pass_fds=lock_fds).stdout
    require(0<len(raw)<=60.1*16000*4 and len(raw)%4==0)
    stage("model_load")
    enable_offline()
    import numpy as np
    from faster_whisper import WhisperModel
    audio=np.frombuffer(raw,dtype="<f4");require(np.isfinite(audio).all() and np.max(np.abs(audio))<=8)
    cls=short_encoder_class(WhisperModel,stage) if profile_name=="adaptive" else WhisperModel
    engine=cls(str(model),device="cpu",compute_type="int8",local_files_only=True,cpu_threads=1,num_workers=1)
    adaptive_metrics=None
    if profile_name=="adaptive":
        progress_count=[0]
        def progress(count,total):
            require(count==progress_count[0]+1 and total==len(window_plan(len(audio))),"Window progress mismatch")
            progress_count[0]=count
        words,excluded=transcribe_windows(audio,engine,stage,progress)
        adaptive_metrics={"planned_windows":len(window_plan(len(audio))),"processed_windows":progress_count[0],
                          "short_encoder_calls":getattr(engine,"_joushen_short_encode_calls",0),
                          "context_excluded_count":excluded}
    else:
        stage("inference")
        segments,_=engine.transcribe(audio,language="ar",beam_size=1,vad_filter=False,
                                     word_timestamps=True,condition_on_previous_text=False)
        sections=list(segments)
        stage("validate")
        words=observed_words(sections,len(audio)/16000)
    stage("verify")
    require(sha_file(media)==source_digest and model_binding(model)[1]==components and canonical_digest(runtime_versions())==runtime_digest,"Input or runtime changed")
    result={"clip_id":cid,"media_sha256":source_digest,"duration_s":len(audio)/16000,"words":words}
    if adaptive_metrics is not None:result["adaptive_metrics"]=adaptive_metrics
    return validate_row(result,{"clip_id":cid,"media_sha256":source_digest},profile_for(profile_name))


def adaptive_provenance(state,payload):
    require(state["binding"]["profile"]==ADAPTIVE_PROFILE,"Expected adaptive profile")
    require(all(r["status"]=="completed" for r in state["clips"]),"All five clips required")
    return {"schema":"joushen.voice.adaptive-provenance.v1","mode":"zero_cost_local",
            "binding_sha256":state["binding_sha256"],"timed_asr_canonical_sha256":canonical_digest(payload),
            "profile":ADAPTIVE_PROFILE,"telemetry_status":"worker_reported_validated_not_independently_authenticated",
            "clip_windows":[{"clip_id":r["clip_id"],**r["result"]["adaptive_metrics"]} for r in state["clips"]],
            "reference_status":"not_supplied","native_review_status":"pending","release_authorized":False}


def publish(root,state):
    require(all(r["status"]=="completed" for r in state["clips"]),"All five clips required")
    payload={"schema":"joushen.voice.timed-asr.v1","campaign_version":"v5","mode":"zero_cost_local",
             "provider_calls":0,"model_bin_sha256":state["binding"]["components"]["model.bin"]["sha256"],
             "clips":[{k:r["result"][k] for k in ("clip_id","media_sha256","words")} for r in state["clips"]]}
    validate_timed_import(payload)
    path=root/"timed-asr.json"
    if state["binding"]["profile"]==ADAPTIVE_PROFILE:
        receipt=root/"timed-asr-provenance.json";provenance=adaptive_provenance(state,payload)
        if os.path.lexists(receipt):require(load_json(receipt)==provenance,"Adaptive provenance mismatch")
        else:atomic_json(receipt,provenance,exclusive=True)
    if os.path.lexists(path):require(load_json(path)==payload,"Existing final output mismatch")
    else:atomic_json(path,payload,exclusive=True)


def summary(state):
    rows=state["clips"]
    return {"schema":"joushen.voice.execution-summary.v1","mode":"zero_cost_local","profile":state["binding"]["profile"],
            "completed_count":sum(r["status"]=="completed" for r in rows),"clip_count":5,
            "clips":[{k:r[k] for k in ("clip_id","status","attempts","reason","elapsed_ms","sampled_peak_rss_bytes","last_stage","last_exit_code")}
                     | {"observed_word_count":len(r["result"]["words"]) if r["status"]=="completed" else None,
                        "low_confidence_word_count":sum(w["confidence"]<.5 for w in r["result"]["words"])
                        if r["status"]=="completed" else None} for r in rows],
            "full_timed_asr_ready":all(r["status"]=="completed" for r in rows),
            "provider_calls":0,"reference_status":"not_supplied","native_review_status":"pending",
            "generation_authorized":False,"release_authorized":False}


def validate_summary(report):
    """Numeric-only imported diagnostic; never proof of execution or acceptance."""
    exact(report,{"schema","mode","profile","completed_count","clip_count","clips","full_timed_asr_ready",
                  "provider_calls","reference_status","native_review_status","generation_authorized","release_authorized"})
    profile=report["profile"]
    require(isinstance(profile,dict),"Invalid report profile")
    # JS JSON has one number type, so an exact zero temperature round-trips as 0.
    # Normalize only this representation in imported summaries, not queue bindings;
    # booleans or alternative settings remain rejected by canonical comparison.
    if type(profile.get("temperature")) is int and profile["temperature"]==0:
        profile={**profile,"temperature":0.0}
    require(report["schema"]=="joushen.voice.execution-summary.v1" and report["mode"]=="zero_cost_local"
            and canonical_digest(profile) in (canonical_digest(PROFILE),canonical_digest(ADAPTIVE_PROFILE))
            and type(report["provider_calls"]) is int and report["provider_calls"]==0
            and report["reference_status"]=="not_supplied" and report["native_review_status"]=="pending"
            and report["generation_authorized"] is False and report["release_authorized"] is False
            and type(report["clip_count"]) is int and report["clip_count"]==5
            and type(report["completed_count"]) is int and type(report["full_timed_asr_ready"]) is bool)
    require(isinstance(report["clips"],list) and len(report["clips"])==5)
    count=0;unfinished=False
    for cid,row in zip(CLIPS,report["clips"]):
        exact(row,{"clip_id","status","attempts","reason","elapsed_ms","sampled_peak_rss_bytes","last_stage",
                   "last_exit_code","observed_word_count","low_confidence_word_count"})
        require(row["clip_id"]==cid and row["status"] in STATES and row["reason"] in REASONS and row["last_stage"] in STAGES)
        require(type(row["attempts"]) is int and 0<=row["attempts"]<=MAX_ATTEMPTS
                and type(row["elapsed_ms"]) is int and 0<=row["elapsed_ms"]<=(TIMEOUT_S+15)*1000
                and type(row["sampled_peak_rss_bytes"]) is int and 0<=row["sampled_peak_rss_bytes"]<=64*1024*MIB
                and (row["last_exit_code"] is None or type(row["last_exit_code"]) is int and -128<=row["last_exit_code"]<=255))
        if row["status"]=="completed":
            require(not unfinished,"Completed rows must be an ordered prefix");count+=1
            require(row["attempts"]>=1 and row["reason"]=="none" and row["last_stage"]=="write" and row["last_exit_code"]==0
                    and type(row["observed_word_count"]) is int and 1<=row["observed_word_count"]<=256
                    and type(row["low_confidence_word_count"]) is int and 0<=row["low_confidence_word_count"]<=row["observed_word_count"])
        else:
            if unfinished:require(row["status"]=="pending","Only first unfinished clip can be attempted")
            unfinished=True
            require(row["observed_word_count"] is None and row["low_confidence_word_count"] is None)
            if row["status"]=="pending":require(row["attempts"]==0 and row["reason"]=="none" and row["elapsed_ms"]==0 and row["sampled_peak_rss_bytes"]==0 and row["last_stage"]=="not_started" and row["last_exit_code"] is None)
            elif row["status"]=="running":require(row["attempts"]>=1 and row["reason"]=="none")
            elif row["status"]=="failed":require(row["attempts"]>=1 and row["reason"] not in ("none","resource_admission") and (row["reason"]!="worker_exit" or row["last_exit_code"]!=0))
            else:require(row["reason"]=="resource_admission")
    require(count==report["completed_count"] and (not report["full_timed_asr_ready"] or count==5))
    return {"status":"imported_unverified","summary":report,"release_authorized":False}


def execute(job_dir,media_dir,qa,model_dir,*,status_only=False,profile_name="baseline",max_clips=5):
    """No automatic retries or parallel tasks. Explicit run resumes the first unfinished clip."""
    authorize(operation="asr_benchmark",route="local_ct2")
    require(type(max_clips) is int and 1<=max_clips<=5,"Invalid pilot limit")
    with (nullcontext(None) if status_only else global_lock()) as global_fd, job_lock(job_dir) as (root,fd):
        files,model,binding=campaign_binding(media_dir,qa,model_dir,profile_name)
        path=root/"queue.json"
        if os.path.lexists(path):state=validate_state(load_json(path),binding)
        else:
            require(not status_only,"Queue not initialized")
            state=new_state(binding);atomic_json(path,state)
        if status_only:
            # Acquired queue lock => no still-running worker holds it. Report an interrupted
            # persisted claim without mutating the state; run will durably recover it.
            for row in state["clips"]:
                if row["status"]=="running":row.update(status="failed",reason="interrupted")
        else:
            started=0
            for file,expected,row in zip(files,binding["media"],state["clips"]):
                if row["status"]=="completed":continue
                if started>=max_clips:break
                if row["status"]=="running":
                    row.update(status="failed",reason="interrupted");atomic_json(path,state)
                if row["attempts"]>=MAX_ATTEMPTS:break
                budget=resource_budget(binding["components"]["model.bin"]["bytes"])
                try:available=memory_available()["available_bytes"]
                except PolicyError:available=0
                if available<budget+RESERVE:
                    row.update(status="deferred",reason="resource_admission");atomic_json(path,state);break
                row.update(status="running",reason="none",attempts=row["attempts"]+1,
                           elapsed_ms=0,sampled_peak_rss_bytes=0,last_stage="startup",last_exit_code=None)
                atomic_json(path,state);started+=1
                try:result,reason,elapsed,peak,stage,code=run_worker(root,(fd,global_fd),file,model,expected,binding["components"],budget,canonical_digest(binding["runtime_versions"]),profile_name)
                except (OSError,PolicyError,subprocess.SubprocessError):
                    result,reason,elapsed,peak,stage,code=None,"worker_exit",0,0,"unknown",None
                row.update(elapsed_ms=elapsed,sampled_peak_rss_bytes=peak,last_stage=stage,last_exit_code=code)
                if result is None:
                    row.update(status="failed",reason=reason);atomic_json(path,state);break
                row.update(status="completed",reason="none",result=result,result_sha256=canonical_digest(result))
                atomic_json(path,state)
            if all(r["status"]=="completed" for r in state["clips"]):
                # Revalidate all bindings at final publication, including completed clips from prior runs.
                require(campaign_binding(media_dir,qa,model_dir,profile_name)[2]==binding,"Inputs changed before publication")
                publish(root,state)
        report=summary(state)
        if report["full_timed_asr_ready"]:
            # Refuse to describe a missing/mismatching final artifact as ready on status-only.
            expected={ "schema":"joushen.voice.timed-asr.v1","campaign_version":"v5","mode":"zero_cost_local",
                       "provider_calls":0,"model_bin_sha256":binding["components"]["model.bin"]["sha256"],
                       "clips":[{k:r["result"][k] for k in ("clip_id","media_sha256","words")} for r in state["clips"]]}
            report["full_timed_asr_ready"]=os.path.lexists(root/"timed-asr.json") and load_json(root/"timed-asr.json")==expected
            if binding["profile"]==ADAPTIVE_PROFILE:
                receipt=root/"timed-asr-provenance.json"
                report["full_timed_asr_ready"]=report["full_timed_asr_ready"] and os.path.lexists(receipt) and load_json(receipt)==adaptive_provenance(state,expected)
        validate_summary(report)
        return report


def main():
    p=argparse.ArgumentParser(description=__doc__)
    sub=p.add_subparsers(dest="operation",required=True)
    a=sub.add_parser("probe");a.add_argument("--model-dir",action="append",required=True);a.add_argument("--expected-model-sha256");a.add_argument("--profile",choices=("baseline","adaptive"),default="baseline")
    for op in ("run","status"):
        a=sub.add_parser(op)
        for k in ("job-dir","media-dir","qa","model-dir"):a.add_argument("--"+k,required=True)
        a.add_argument("--summary-output");a.add_argument("--profile",choices=("baseline","adaptive"),default="baseline")
        a.add_argument("--max-clips",type=int,choices=range(1,6),default=5)
    a=sub.add_parser("_worker")
    for k in ("media","clip","source-digest","model-dir","bundle-digest","runtime-digest","output","progress"):a.add_argument("--"+k,required=True)
    a.add_argument("--profile",choices=("baseline","adaptive"),default="baseline");a.add_argument("--parent",type=int,required=True);a.add_argument("--lock-fd",type=int,required=True);a.add_argument("--global-lock-fd",type=int,required=True)
    a=p.parse_args()
    require_linux();enable_offline()
    if a.operation=="_worker":
        import ctypes
        import resource
        # Inherit queue lock; avoid an orphan model worker if parent exits.
        fds=(a.lock_fd,a.global_lock_fd)
        require(os.getppid()==a.parent and len(set(fds))==2 and all(fd>=3 and stat.S_ISREG(os.fstat(fd).st_mode) for fd in fds),"Worker supervisor required")
        require(ctypes.CDLL(None,use_errno=True).prctl(1,signal.SIGTERM,0,0,0)==0,"Parent death guard unavailable")
        require(os.getppid()==a.parent,"Supervisor disappeared")
        resource.setrlimit(resource.RLIMIT_CORE,(0,0))
        private_directory(Path(a.output).parent);validate_output(a.output)
        progress=validate_output(a.progress)
        require(progress.parent==Path(a.output).resolve().parent and progress!=Path(a.output).resolve(),"Invalid progress path")
        def stage(value):
            require(value in STAGES)
            atomic_json(progress,{"stage":value})
        stage("startup")
        result=process_clip(local_path(a.media,directory=False),a.clip,a.source_digest,a.model_dir,a.bundle_digest,a.runtime_digest,fds,stage,a.profile)
        stage("write")
        write_private_json(Path(a.output),result)
        return 0
    if a.operation=="probe":report=probe(a.model_dir,a.expected_model_sha256,a.profile)
    else:
        output=None
        if a.summary_output:
            private_directory(Path(a.summary_output).expanduser().parent)
            output=validate_output(a.summary_output)
            require(output.name not in ("queue.json","execution.lock","timed-asr.json","timed-asr-provenance.json"),"Reserved output filename")
        report=execute(a.job_dir,a.media_dir,read_private(a.qa),a.model_dir,status_only=a.operation=="status",profile_name=a.profile,max_clips=a.max_clips)
        if output:atomic_json(output,report,exclusive=True)
    print(json.dumps(report,ensure_ascii=False,indent=2))
    return 0 if a.operation!="run" or report["full_timed_asr_ready"] else 3


if __name__=="__main__":
    try:raise SystemExit(main())
    except (PolicyError,OSError,ValueError,TypeError,OverflowError,RecursionError,ImportError,subprocess.SubprocessError):
        print("BLOCKED: offline execution preflight or record invalid",file=sys.stderr);raise SystemExit(2) from None
