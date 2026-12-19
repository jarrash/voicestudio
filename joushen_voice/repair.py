"""Source-bound local dialogue review and non-generative whole-mix gain previews.

No automatic correction, synthesis, provider SDK, network route, or commercial release.
"""
from __future__ import annotations
import argparse
from array import array
import json
import math
import os
from pathlib import Path
import re
import shutil
import subprocess
import sys
import unicodedata
import wave

from .acceptance import CLIPS, build_packet, canonical_digest, digest, exact, num, read_private, require
from .benchmark import media_files, sha_file, validate_output, write_private_json
from .studio_store import private_directory
from .zero_cost import PolicyError, enable_offline

TARGET_RMS_DBFS = -18.0  # Internal review heuristic, not broadcast/loudness compliance.
PEAK_CEILING_DBFS = -1.0  # Sample peak only, not true peak.
MAX_GAIN_DB = 3.0
QUIET_DBFS = -40.0
WINDOW_MS = 20
MIN_QUIET_S = 0.26
MAX_WORDS = 256
MAX_AUDIO_BYTES = 61 * 96_000 * 2 * 4
FLOOR_DBFS = -120.0


def dbfs(value):
    return round(max(FLOOR_DBFS,20*math.log10(value)) if value>0 else FLOOR_DBFS, 3)


def audio_format(path):
    """Strict MP4 demuxer, external track references disabled, local protocols only."""
    ffprobe=shutil.which("ffprobe")
    require(ffprobe,"Preinstalled FFprobe required")
    raw=subprocess.run([ffprobe,"-v","error","-protocol_whitelist","file,pipe","-f","mov",
                        "-enable_drefs","0","-use_absolute_path","0","-select_streams","a:0",
                        "-show_entries","stream=sample_rate,channels,duration","-of","json",str(path)],
                       check=True,capture_output=True,timeout=20).stdout
    require(len(raw)<=16384,"Unexpected probe response")
    streams=json.loads(raw)["streams"]
    require(isinstance(streams,list) and len(streams)==1,"Exactly one selected audio stream required")
    row=streams[0]
    rate=int(row["sample_rate"]);channels=row["channels"];duration=float(row["duration"])
    require(type(channels) is int and channels in (1,2) and 8000<=rate<=96000 and 0<duration<=60,
            "Unsupported audio format")
    return rate,channels


def decode_native(path):
    rate,channels=audio_format(path);ffmpeg=shutil.which("ffmpeg")
    require(ffmpeg,"Preinstalled FFmpeg required")
    raw=subprocess.run([ffmpeg,"-nostdin","-v","error","-protocol_whitelist","file,pipe","-f","mov",
                        "-enable_drefs","0","-use_absolute_path","0","-i",str(path),"-map","0:a:0",
                        "-vn","-t","61","-f","f32le","-ac",str(channels),"-ar",str(rate),"pipe:1"],
                        check=True,capture_output=True,timeout=60).stdout
    require(0<len(raw)<=MAX_AUDIO_BYTES and len(raw)%(4*channels)==0)
    values=array("f");values.frombytes(raw)
    if sys.byteorder!="little":values.byteswap()
    require(0<len(values)/channels/rate<=60.1 and all(math.isfinite(x) and abs(x)<=8 for x in values),
            "Decoded audio outside bounds")
    return values,rate,channels


def analyze_samples(values,rate,channels):
    require(type(rate) is int and 8000<=rate<=96000 and type(channels) is int and channels in (1,2))
    require(len(values)>0 and len(values)%channels==0 and len(values)/channels/rate<=60.1)
    require(all(math.isfinite(x) and abs(x)<=8 for x in values))
    frames=len(values)//channels;duration=frames/rate
    peak=max(abs(x) for x in values)
    rms=math.sqrt(math.fsum(x*x for x in values)/len(values))
    samples_full=sum(abs(x)>=1 for x in values)
    frame_step=max(1,round(rate*WINDOW_MS/1000))
    levels=[]; quiet=[]; start=None
    cutoff=10**(QUIET_DBFS/20)
    for first in range(0,frames,frame_step):
        last=min(first+frame_step,frames)
        window=values[first*channels:last*channels]
        local=math.sqrt(math.fsum(x*x for x in window)/len(window))
        levels.append(dbfs(local))
        if local<=cutoff:
            if start is None:start=first
        elif start is not None:
            if (first-start)/rate>=MIN_QUIET_S:quiet.append({"start_s":round(start/rate,3),"end_s":round(first/rate,3)})
            start=None
    if start is not None and (frames-start)/rate>=MIN_QUIET_S:
        quiet.append({"start_s":round(start/rate,3),"end_s":round(duration,3)})
    ordered=sorted(levels)
    p10=ordered[math.floor((len(ordered)-1)*.1)];p90=ordered[math.floor((len(ordered)-1)*.9)]
    return {"sample_rate_hz":rate,"channels":channels,"frames":frames,"duration_s":round(duration,6),
            "peak_dbfs":dbfs(peak),"rms_dbfs":dbfs(rms),"full_scale_sample_count":samples_full,
            "envelope_p10_dbfs":p10,"envelope_p90_dbfs":p90,
            "quiet_spans":quiet,"quiet_span_count":len(quiet),
            "analysis_scope":"whole_mix_not_speech_or_intonation"}


def gain_plan(metrics):
    """Bounded linear gain: never normalize silence, clipped input, or boost noisy material aggressively."""
    rms=metrics["rms_dbfs"];peak=metrics["peak_dbfs"]
    if rms<=-55 or metrics["full_scale_sample_count"]:
        return {"status":"manual_review_required","gain_db":None,"reason":"quiet_or_full_scale_source"}
    desired=max(-MAX_GAIN_DB,min(MAX_GAIN_DB,TARGET_RMS_DBFS-rms))
    desired=min(desired,PEAK_CEILING_DBFS-peak-.005)  # roundoff margin
    if desired < -MAX_GAIN_DB:
        return {"status":"manual_review_required","gain_db":None,"reason":"sample_peak_requires_larger_cut"}
    gain=math.floor(desired*1000)/1000
    if abs(gain)<.05:return {"status":"no_material_gain_change","gain_db":0.0,"reason":"within_preview_tolerance"}
    return {"status":"gain_preview_available","gain_db":gain,"reason":"bounded_whole_mix_rms_target_sample_peak"}


def tokens(text):
    require(isinstance(text,str) and 0<len(text.strip())<=20000)
    cleaned="".join(c for c in unicodedata.normalize("NFC",text) if unicodedata.category(c)!="Mn" and c!="ـ")
    words=re.findall(r"[^\W_]+",cleaned,flags=re.UNICODE)
    require(0<len(words)<=MAX_WORDS,"Word limit exceeded or no words")
    return words


def timed_words(rows,duration):
    require(isinstance(rows,list) and 0<len(rows)<=MAX_WORDS)
    result=[];previous=0
    for row in rows:
        exact(row,{"word","start_s","end_s","confidence"})
        ts=tokens(row["word"]);require(len(ts)==1,"One observed token per timed row")
        a=num(row["start_s"],0,duration);b=num(row["end_s"],a,duration);c=num(row["confidence"],0,1)
        require(a>=previous,"Overlapping or out-of-order observation");previous=b
        result.append((ts[0],a,b,c))
    return result


def compare_dialogue(reference,observed,duration):
    """Bounded word-level Levenshtein alignment; differences are ASR candidates, never confirmed errors."""
    num(duration,0.001,60.1)
    ref=tokens(reference);obs=timed_words(observed,duration)
    n,m=len(ref),len(obs)
    dp=[[0]*(m+1) for _ in range(n+1)]
    for i in range(n+1):dp[i][0]=i
    for j in range(m+1):dp[0][j]=j
    for i in range(1,n+1):
        for j in range(1,m+1):
            dp[i][j]=min(dp[i-1][j]+1,dp[i][j-1]+1,dp[i-1][j-1]+(ref[i-1]!=obs[j-1][0]))
    i,j=n,m;edits=[];counts={"substitution":0,"deletion":0,"insertion":0}
    while i or j:
        if i and j and ref[i-1]==obs[j-1][0] and dp[i][j]==dp[i-1][j-1]:i-=1;j-=1;continue
        if i and j and dp[i][j]==dp[i-1][j-1]+1:
            kind="substitution";a,b=obs[j-1][1:3];refidx=i;obsidx=j;i-=1;j-=1
        elif i and dp[i][j]==dp[i-1][j]+1:
            kind="deletion";a=obs[j-1][2] if j else 0.0;b=obs[j][1] if j<m else duration
            # A missing token has no observed timestamp; only approximate adjacent review interval.
            b=max(a,b);refidx=i;obsidx=None;i-=1
        else:
            kind="insertion";a,b=obs[j-1][1:3];refidx=None;obsidx=j;j-=1
        counts[kind]+=1
        edits.append({"kind":kind,"reference_token_index":refidx,"observed_token_index":obsidx,
                      "start_s":round(a,3),"end_s":round(b,3),"timing":"adjacent_interval_only" if kind=="deletion" else "asr_observed",
                      "confirmed_error":False,"action":"manual_listening"})
    edits.reverse()
    return {"status":"operator_recorded_asr_reference_alignment_unverified","reference_token_count":n,
            "observed_token_count":m,"edit_counts":counts,"word_difference_ratio":round(dp[n][m]/n,4),
            "observed_tokens_per_clip_minute":round(m/duration*60,2),"candidate_edits":edits,
            "human_dialect_review":"pending","confirmed_pronunciation_errors":None}


def validate_observations(observations,manifest,qa):
    exact(observations,{"schema","campaign_version","mode","provider_calls","model_bin_sha256","clips"})
    require(observations["schema"]=="joushen.voice.timed-asr.v1" and observations["campaign_version"]=="v5"
            and observations["mode"]=="zero_cost_local" and type(observations["provider_calls"]) is int
            and observations["provider_calls"]==0 and digest(observations["model_bin_sha256"])==qa["model_bin_sha256"])
    require(isinstance(observations["clips"],list) and len(observations["clips"])==5)
    result={}
    for expected,row in zip(manifest["clips"],observations["clips"]):
        exact(row,{"clip_id","media_sha256","words"})
        require(row["clip_id"]==expected["clip_id"] and row["media_sha256"]==expected["media_sha256"])
        result[row["clip_id"]]=row["words"]
    return result


def _preview_wave(samples,rate,channels,plan,output,source_sha):
    require(plan["status"]=="gain_preview_available")
    gain=num(plan["gain_db"],-MAX_GAIN_DB,MAX_GAIN_DB);factor=10**(gain/20)
    before=analyze_samples(samples,rate,channels)
    require(gain_plan(before)==plan,"Preview plan does not match actual samples")
    output=validate_output(output);private_directory(output.parent)
    # No final output overwrite, never alter video or source file.
    require(output.suffix.lower()==".wav")
    fd=os.open(output,os.O_WRONLY|os.O_CREAT|os.O_EXCL|getattr(os,"O_NOFOLLOW",0),0o600)
    try:
        with os.fdopen(fd,"wb") as stream:
            with wave.open(stream,"wb") as w:
                w.setnchannels(channels);w.setframerate(rate);w.setsampwidth(3)
                for begin in range(0,len(samples),65536):
                    buf=bytearray()
                    for value in samples[begin:begin+65536]:
                        v=value*factor;require(abs(v)<1,"Preview would clip")
                        buf.extend(round(v*8388607).to_bytes(3,"little",signed=True))
                    w.writeframesraw(buf)
        # Re-read actual PCM24 file and measure rather than infer.
        with wave.open(str(output),"rb") as w:
            require(w.getframerate()==rate and w.getnchannels()==channels and w.getsampwidth()==3
                    and w.getnframes()==before["frames"])
            raw=w.readframes(w.getnframes())
        vals=array("f",(int.from_bytes(raw[i:i+3],"little",signed=True)/8388608 for i in range(0,len(raw),3)))
        after=analyze_samples(vals,rate,channels)
        require(after["frames"]==before["frames"] and after["full_scale_sample_count"]==0
                and after["peak_dbfs"]<=PEAK_CEILING_DBFS+.001 and abs((after["rms_dbfs"]-before["rms_dbfs"])-gain)<=.02)
        output_sha=sha_file(output)
        return {"schema":"joushen.voice.gain-preview-receipt.v1","source_media_sha256":digest(source_sha),"provenance":"caller_bound_campaign_unverified",
                "output_sha256":output_sha,"version_id":canonical_digest({"parent":source_sha,"output":output_sha,"gain_db":gain}),
                "transform":"linear_gain_only_pcm24_wav","gain_db":gain,"before":before,"after":after,
                "duration_preserved":True,"dialogue_replaced":False,"human_listening":"pending",
                "generation_authorized":False,"release_authorized":False}
    except BaseException:
        output.unlink(missing_ok=True)
        raise


def analyze_campaign(directory,qa,reference=None,observations=None,preview_clip=None,preview_path=None):
    packet=build_packet(directory,qa,reference);manifest=packet["manifest"]
    require((observations is None) or reference is not None,"Timed ASR requires an approved reference record")
    obs=validate_observations(observations,manifest,qa) if observations is not None else None
    ref={r["clip_id"]:r["text"] for r in reference["clips"]} if reference else {}
    require((preview_clip is None)==(preview_path is None),"Explicit clip and preview path required")
    require(preview_clip is None or preview_clip in CLIPS)
    result=[];receipt=None
    sources=media_files(directory,"v5")
    # Decode and plan every source before any output preview is created.
    selected=None
    for clip,path in zip(manifest["clips"],sources):
        cid=clip["clip_id"];expected=clip["media_sha256"]
        require(sha_file(path)==expected,"Source changed")
        samples,rate,channels=decode_native(path)
        require(sha_file(path)==expected,"Source changed during decoding")
        metrics=analyze_samples(samples,rate,channels);plan=gain_plan(metrics)
        require(all(0<=u["start_s"]<=u["end_s"]<=metrics["duration_s"] for u in clip["uncertainty_markers"]), "QA marker outside decoded duration")
        markers=[{"issue_id":u["issue_id"],"start_s":u["start_s"],"end_s":u["end_s"],
                  "asr_confidence":u["asr_confidence"],"confirmed_error":False,"action":"listen_against_approved_reference"}
                 for u in clip["uncertainty_markers"]]
        alignment=compare_dialogue(ref[cid],obs[cid],metrics["duration_s"]) if obs is not None else {
            "status":"reference_not_supplied" if reference is None else "timed_asr_not_supplied",
            "confirmed_pronunciation_errors":None}
        result.append({"clip_id":cid,"source_media_sha256":expected,"metrics":metrics,"gain_plan":plan,
                       "asr_review_queue":markers,"alignment":alignment,
                       "speech_pause_and_intonation":"not_measured_mixed_audio"})
        if cid==preview_clip:selected=(samples,rate,channels,plan,path,expected)
    if selected is not None:
        samples,rate,channels,plan,path,expected=selected
        require(sha_file(path)==expected,"Preview source changed")
        receipt=_preview_wave(samples,rate,channels,plan,preview_path,expected)
        receipt["clip_id"]=preview_clip
        if sha_file(path)!=expected:
            Path(preview_path).unlink(missing_ok=True)
            raise PolicyError("Preview source changed")
    return {"schema":"joushen.voice.repair-analysis.v1","campaign_version":"v5","mode":"zero_cost_local",
            "manifest_sha256":packet["manifest_sha256"],"reference_status":manifest["reference_status"],
            "clips":result,"preview_receipt":receipt,"provider_calls":0,"source_video_modified":False,
            "speech_replacement_performed":False,"generation_authorized":False,"release_authorized":False}


def redact(report):
    """Numeric-only evidence for public GitHub / Studio, no times, file names or private hashes."""
    rows=[]
    for r in report["clips"]:
        m=r["metrics"]
        rows.append({"clip_id":r["clip_id"],"duration_s":m["duration_s"],"sample_rate_hz":m["sample_rate_hz"],
                     "channels":m["channels"],"peak_dbfs":m["peak_dbfs"],"rms_dbfs":m["rms_dbfs"],
                     "quiet_span_count":m["quiet_span_count"],"full_scale_sample_count":m["full_scale_sample_count"],
                     "uncertainty_count":len(r["asr_review_queue"]),"gain_db":r["gain_plan"]["gain_db"]})
    p=report["preview_receipt"]
    preview=None if p is None else {"clip_id":p["clip_id"],"gain_db":p["gain_db"],
                                     "before_rms_dbfs":p["before"]["rms_dbfs"],"after_rms_dbfs":p["after"]["rms_dbfs"],
                                     "before_peak_dbfs":p["before"]["peak_dbfs"],"after_peak_dbfs":p["after"]["peak_dbfs"],
                                     "duration_preserved":p["duration_preserved"],"full_scale_sample_count":p["after"]["full_scale_sample_count"]}
    return validate_public({"schema":"joushen.voice.repair-public.v1","campaign_version":"v5","mode":"zero_cost_local",
                           "reference_status":report["reference_status"],"clips":rows,"preview":preview,
                           "provider_calls":0,"generation_authorized":False,"release_authorized":False})


def validate_public(report):
    exact(report,{"schema","campaign_version","mode","reference_status","clips","preview","provider_calls",
                  "generation_authorized","release_authorized"})
    require(report["schema"]=="joushen.voice.repair-public.v1" and report["campaign_version"]=="v5"
            and report["mode"]=="zero_cost_local" and report["reference_status"] in ("not_supplied","operator_recorded")
            and type(report["provider_calls"]) is int and report["provider_calls"]==0
            and report["generation_authorized"] is False and report["release_authorized"] is False)
    require(isinstance(report["clips"],list) and len(report["clips"])==5)
    by_id={}
    for cid,r in zip(CLIPS,report["clips"]):
        exact(r,{"clip_id","duration_s","sample_rate_hz","channels","peak_dbfs","rms_dbfs","quiet_span_count",
                 "full_scale_sample_count","uncertainty_count","gain_db"})
        require(r["clip_id"]==cid and type(r["sample_rate_hz"]) is int and 8000<=r["sample_rate_hz"]<=96000
                and type(r["channels"]) is int and r["channels"] in (1,2))
        num(r["duration_s"],0.001,60.1);num(r["peak_dbfs"],-120,19);num(r["rms_dbfs"],-120,19)
        require(r["rms_dbfs"]<=r["peak_dbfs"])
        for key,limit in (("quiet_span_count",240),("full_scale_sample_count",12_000_000),("uncertainty_count",1000)):
            require(type(r[key]) is int and 0<=r[key]<=limit)
        if r["gain_db"] is not None:num(r["gain_db"],-MAX_GAIN_DB,MAX_GAIN_DB)
        by_id[cid]=r
    p=report["preview"]
    if p is not None:
        exact(p,{"clip_id","gain_db","before_rms_dbfs","after_rms_dbfs","before_peak_dbfs","after_peak_dbfs",
                 "duration_preserved","full_scale_sample_count"})
        require(p["clip_id"] in by_id and p["duration_preserved"] is True and type(p["full_scale_sample_count"]) is int
                and p["full_scale_sample_count"]==0)
        g=num(p["gain_db"],-MAX_GAIN_DB,MAX_GAIN_DB);row=by_id[p["clip_id"]]
        require(g==row["gain_db"] and p["before_rms_dbfs"]==row["rms_dbfs"] and p["before_peak_dbfs"]==row["peak_dbfs"])
        for key in ("before_rms_dbfs","after_rms_dbfs","before_peak_dbfs","after_peak_dbfs"):num(p[key],-120,19)
        require(p["after_peak_dbfs"]<=PEAK_CEILING_DBFS+.001 and abs(p["after_rms_dbfs"]-p["before_rms_dbfs"]-g)<=.02)
    return report


def main():
    p=argparse.ArgumentParser(description=__doc__)
    p.add_argument("--media-dir",required=True);p.add_argument("--qa",required=True)
    p.add_argument("--reference");p.add_argument("--timed-asr")
    p.add_argument("--preview-clip",choices=CLIPS);p.add_argument("--preview-wav")
    p.add_argument("--output",required=True);p.add_argument("--public-output")
    a=p.parse_args();enable_offline()
    # Preflight distinct private output paths before potentially writing audio.
    outputs=[Path(a.output)]+([Path(a.public_output)] if a.public_output else [])+([Path(a.preview_wav)] if a.preview_wav else [])
    resolved=[]
    for path in outputs:private_directory(path.expanduser().parent);resolved.append(validate_output(path))
    require(len(resolved)==len(set(resolved)),"Outputs must be distinct")
    report=analyze_campaign(a.media_dir,read_private(a.qa),read_private(a.reference) if a.reference else None,
                            read_private(a.timed_asr) if a.timed_asr else None,a.preview_clip,a.preview_wav)
    write_private_json(Path(a.output),report)
    if a.public_output:write_private_json(Path(a.public_output),redact(report))
    print("Local analysis saved. No voice replacement or release.")

if __name__=="__main__":
    try:main()
    except (PolicyError,OSError,ValueError,TypeError,KeyError,OverflowError,RecursionError,subprocess.SubprocessError):
        print("BLOCKED: repair analysis input or evidence invalid",file=sys.stderr);raise SystemExit(2) from None
