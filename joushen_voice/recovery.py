"""M3.6 recover legacy V5 segment observations without running a model.

Historical raw output lacks authenticated clip/model hashes and full word timing.
Cross-check only with current QA/source; never relabel as timed-ASR or approved text.
"""
from __future__ import annotations
import argparse
from hashlib import sha256
import json
from pathlib import Path
import re
import subprocess
import sys

from .acceptance import CLIPS, QA_KEYS, build_packet, canonical_digest, digest, exact, num, read_private, require
from .benchmark import media_files, sha_file, validate_output
from .execution import atomic_json
from .repair import decode_native
from .studio_store import private_directory
from .zero_cost import PolicyError, enable_offline, local_path

ROOT=Path(__file__).resolve().parents[1]
MAX_RAW=512*1024
MAX_SEGMENTS=128
MAX_TEXT=20000
# One known historical native runtime diagnostic, not a free-form log filter.
UCX_HEADER=re.compile(r"^\[\d+\.\d+\] \[[0-9a-f]+:\d+\s*:[0-9a-f]+\]\s+vfs_fuse\.c:\d+\s+UCX\s+ERROR failed to create VFS socket: Operation not permitted$")

def unique_pairs(pairs):
    out={}
    for k,v in pairs:
        require(k not in out,"Duplicate JSON key")
        out[k]=v
    return out

def reject_constant(_):
    raise PolicyError("Invalid JSON constant")

def parse_raw(data,allow_ucx_header=False):
    require(isinstance(data,bytes) and 0<len(data)<=MAX_RAW,"Legacy raw size limit")
    lines=data.decode("utf-8",errors="strict").splitlines()
    excluded=0
    if len(lines)==6 and allow_ucx_header and UCX_HEADER.fullmatch(lines[0]):
        lines=lines[1:];excluded=1
    require(len(lines)==5,"Exactly five legacy clip records required")
    rows=[json.loads(l,object_pairs_hook=unique_pairs,parse_constant=reject_constant) for l in lines]
    for cid,row in zip(CLIPS,rows):
        exact(row,{"clip_id","segments"});require(row["clip_id"]==cid,"Legacy clip order mismatch")
    return rows,excluded

def key(word,a,b,c):
    require(isinstance(word,str) and 0<len(word.strip())<=200,"Invalid marker word")
    # Known QA export rounded timestamps/confidence to 3 decimals, preserving text after trim.
    num(a,0,60.1);num(b,a,60.1);require(num(c,0,.5)<.5)
    return (word.strip(),round(a,3),round(b,3),round(c,3))

def _recover_rows(raw_bytes,qa,manifest,durations,allow_ucx_header=False):
    """All five exact clip IDs, all historical uncertainty markers matched as a multiset.

    Internal helper: caller recover() must establish current source hashes and native durations.
    Association remains unverified even with complete matching: legacy raw records had no
    source/model hash, and a clip with zero historical markers gets only clip-ID correlation.
    """
    raw,excluded=parse_raw(raw_bytes,allow_ucx_header)
    exact(qa,QA_KEYS)
    require(qa["schema"]=="joushen.voice.private-qa.v1" and qa["campaign_version"]=="v5"
            and qa["mode"]=="zero_cost_local" and qa["reference_script"]=="not_supplied"
            and qa["human_review"]=="pending" and qa["auto_repair_applied"] is False
            and type(qa["threshold"]) is float and qa["threshold"]==.5)
    digest(qa["model_bin_sha256"])
    require(manifest["schema"]=="joushen.voice.saudi-acceptance-manifest.v1"
            and manifest["campaign_version"]=="v5" and manifest["qa_sha256"]==canonical_digest(qa),"QA manifest mismatch")
    require(len(durations)==5 and len(manifest["clips"])==5 and len(qa["clips"])==5)
    clips=[]
    for row,q,m,duration in zip(raw,qa["clips"],manifest["clips"],durations):
        cid=row["clip_id"];require(q["clip_id"]==m["clip_id"]==cid and digest(m["media_sha256"])==q["source_sha256"],"QA source mismatch")
        d=num(duration,.001,60.1)
        expected={}
        for i,issue in enumerate(q["issues"],1):
            k=key(issue["word"],issue["start_s"],issue["end_s"],issue["confidence"])
            expected.setdefault(k,[]).append(f"{cid}-U{i:03d}")
        count=0;outside=0;previous=0.;segments=[];char_count=0
        require(isinstance(row["segments"],list) and 0<len(row["segments"])<=MAX_SEGMENTS)
        for i,s in enumerate(row["segments"],1):
            exact(s,{"start","end","text","low"})
            a=num(s["start"],0,d);b=num(s["end"],a,d)
            require(a>=previous and b>a,"Invalid legacy segment order");previous=b
            t=s["text"];require(isinstance(t,str) and 0<len(t.strip())<=MAX_TEXT)
            char_count+=len(t);require(char_count<=MAX_TEXT)
            require(isinstance(s["low"],list) and len(s["low"])<=1000)
            markers=[]
            for w in s["low"]:
                exact(w,{"word","start","end","confidence"})
                k=key(w["word"],w["start"],w["end"],w["confidence"])
                num(w["start"],0,d);num(w["end"],w["start"],d)
                require(k in expected and expected[k],"Legacy marker differs from QA")
                marker_id=expected[k].pop(0);count+=1
                inside=a<=w["start"]<=w["end"]<=b
                if not inside:outside+=1
                markers.append({"issue_id":marker_id,"start_s":w["start"],"end_s":w["end"],
                                "confidence":w["confidence"],"inside_legacy_segment":inside})
            segments.append({"segment_id":f"{cid}-S{i:03d}","start_s":a,"end_s":b,
                             "observed_text":t,"legacy_uncertainty_markers":markers})
        require(all(not v for v in expected.values()),"Missing historical QA marker")
        clips.append({"clip_id":cid,"qa_media_sha256":m["media_sha256"],"decoded_duration_s":d,
                      "association":"qa_marker_correlated_not_authenticated" if count else "clip_id_only_no_markers",
                      "matched_marker_count":count,"marker_outside_segment_count":outside,"segments":segments})
    return {"schema":"joushen.voice.legacy-segment-recovery.v1","campaign_version":"v5","mode":"zero_cost_local",
            "legacy_raw_sha256":sha256(raw_bytes).hexdigest(),"qa_sha256":canonical_digest(qa),
            "qa_expected_model_bin_sha256":qa["model_bin_sha256"],"excluded_known_diagnostic_lines":excluded,
            "provenance_status":"historical_operator_record_correlated_not_authenticated",
            "source_hash_scope":"current_media_matches_qa_legacy_raw_has_no_source_or_model_hash",
            "timing_scope":"observed_segment_boundaries_not_full_word_timings",
            "reference_status":"not_supplied","native_review_status":"pending",
            "generation_authorized":False,"release_authorized":False,"full_timed_asr_ready":False,
            "new_inference_calls":0,"provider_calls":0,"clips":clips}

def public_summary(packet):
    """Only controlled constants and counts; never raw text, hashes, paths or times."""
    require(packet["schema"]=="joushen.voice.legacy-segment-recovery.v1")
    require(isinstance(packet["clips"],list) and len(packet["clips"])==5)
    excluded=packet["excluded_known_diagnostic_lines"]
    require(type(excluded) is int and excluded in (0,1))
    rows=[]
    for cid,c in zip(CLIPS,packet["clips"]):
        require(c["clip_id"]==cid and isinstance(c["segments"],list) and 1<=len(c["segments"])<=MAX_SEGMENTS)
        matched=c["matched_marker_count"];outside=c["marker_outside_segment_count"]
        require(type(matched) is int and 0<=matched<=1000 and type(outside) is int and 0<=outside<=matched)
        association="qa_marker_correlated_not_authenticated" if matched else "clip_id_only_no_markers"
        require(c["association"]==association)
        rows.append({"clip_id":cid,"segment_count":len(c["segments"]),"matched_marker_count":matched,
                     "marker_outside_segment_count":outside,"association":association})
    return {"schema":"joushen.voice.legacy-recovery-summary.v1","campaign_version":"v5","mode":"zero_cost_local",
            "clip_count":len(rows),"segment_count":sum(r["segment_count"] for r in rows),
            "matched_marker_count":sum(r["matched_marker_count"] for r in rows),
            "marker_outside_segment_count":sum(r["marker_outside_segment_count"] for r in rows),
            "excluded_known_diagnostic_lines":excluded,
            "provenance_status":"historical_operator_record_correlated_not_authenticated",
            "full_timed_asr_ready":False,"reference_status":"not_supplied","native_review_status":"pending",
            "new_inference_calls":0,"provider_calls":0,"generation_authorized":False,"release_authorized":False,
            "clips":rows}

def recover(raw_path,qa_path,media_dir,allow_ucx_header=False):
    raw_path=local_path(raw_path,directory=False)
    require(not raw_path.is_relative_to(ROOT) and raw_path.stat().st_size<=MAX_RAW,"Private legacy raw required")
    raw=raw_path.read_bytes();require(len(raw)<=MAX_RAW)
    qa=read_private(qa_path);manifest=build_packet(media_dir,qa)["manifest"]
    files=media_files(media_dir,"v5")
    require(all(not f.is_relative_to(ROOT) for f in files),"Keep media private")
    # Only local, native audio duration validation; no ML imports/model.
    durations=[]
    for f,m in zip(files,manifest["clips"]):
        values,rate,channels=decode_native(f)
        durations.append(len(values)/rate/channels)
        require(sha_file(f)==m["media_sha256"],"Source changed during duration validation")
    require(all(sha_file(f)==m["media_sha256"] for f,m in zip(files,manifest["clips"])),"Source changed before handoff")
    return _recover_rows(raw,qa,manifest,durations,allow_ucx_header)

def main(argv=None):
    p=argparse.ArgumentParser(description=__doc__)
    p.add_argument("--raw",required=True);p.add_argument("--qa",required=True);p.add_argument("--media-dir",required=True)
    p.add_argument("--private-output",required=True);p.add_argument("--summary-output",required=True)
    p.add_argument("--allow-legacy-ucx-header",action="store_true")
    a=p.parse_args(argv)
    try:
        enable_offline()
        private=validate_output(a.private_output);summary=validate_output(a.summary_output)
        private_directory(private.parent);private_directory(summary.parent)
        require(private!=summary,"Distinct new outputs required")
        packet=recover(a.raw,a.qa,a.media_dir,a.allow_legacy_ucx_header)
        redacted=public_summary(packet)
        atomic_json(private,packet,exclusive=True)
        atomic_json(summary,redacted,exclusive=True)
        print(json.dumps(redacted,ensure_ascii=False,indent=2));return 0
    except (PolicyError,OSError,ValueError,TypeError,KeyError,RecursionError,UnicodeError,subprocess.SubprocessError):
        print("BLOCKED: legacy recovery invalid or unavailable; no acceptance",file=sys.stderr);return 2

if __name__=="__main__":raise SystemExit(main())
