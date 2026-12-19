"""M3.3 owner-private direction evidence; no synthesis, replacement or release."""
from __future__ import annotations

import argparse
from pathlib import Path
import shutil
import subprocess
import sys
import unicodedata
import wave

from .acceptance import (CLIPS, DIMENSIONS, DISPOSITIONS, build_packet,
                         digest, exact, identity, num, read_private, reference_hashes, require, validate_manifest)
from .benchmark import media_files, sha_file, validate_output, write_private_json
from .repair import timed_words
from .studio_store import private_directory, text_field
from .zero_cost import PolicyError, authorize, enable_offline, local_path, validate_model

STEMS = ("dialogue", "music", "effects")
ROOT = Path(__file__).resolve().parents[1]


def observed_words(segments, duration):
    """Preserve original ASR words and timings; ignore punctuation-only tokens.
    No splitting, inferred timestamps or overlap correction.
    """
    rows = []
    for section in segments:
        for word in section.words or []:
            require(isinstance(word.word, str) and len(word.word) <= 200)
            a = num(float(word.start), 0, duration)
            b = num(float(word.end), a, duration)
            c = num(float(word.probability), 0, 1)
            if not any(ch.isalnum() for ch in word.word):
                continue
            rows.append({"word": word.word.strip(), "start_s": a, "end_s": b, "confidence": c})
            require(len(rows) <= 256, "Too many observed words")
    timed_words(rows, duration)
    return rows


def capture(directory, qa, model_path, threads=4):
    authorize(operation="asr_benchmark", route="local_ct2")
    packet = build_packet(directory, qa)
    files = media_files(directory, "v5")
    require(all(not p.is_relative_to(ROOT) for p in files), "Keep media private")
    model_dir = validate_model(model_path)
    require(sha_file(model_dir / "model.bin") == qa["model_bin_sha256"], "Model digest mismatch")
    ffmpeg = shutil.which("ffmpeg")
    require(ffmpeg, "Preinstalled FFmpeg required")
    enable_offline()
    import numpy as np
    from faster_whisper import WhisperModel
    model = WhisperModel(str(model_dir), device="cpu", compute_type="int8",
                         local_files_only=True, cpu_threads=threads)
    results = []
    for expected, path in zip(packet["manifest"]["clips"], files):
        raw = subprocess.run([ffmpeg,"-nostdin","-v","error","-protocol_whitelist","file,pipe",
                              "-f","mov","-enable_drefs","0","-use_absolute_path","0","-i",str(path),
                              "-map","0:a:0","-vn","-t","61","-f","f32le","-ac","1","-ar","16000","pipe:1"],
                             check=True,capture_output=True,timeout=60).stdout
        require(0<len(raw)<=60.1*16000*4 and len(raw)%4==0)
        audio = np.frombuffer(raw, dtype="<f4")
        require(np.isfinite(audio).all() and np.max(np.abs(audio))<=8)
        sections, _ = model.transcribe(audio, language="ar", beam_size=5, vad_filter=False,
                                       word_timestamps=True, condition_on_previous_text=False)
        words = observed_words(sections, len(audio)/16000)
        require(sha_file(path)==expected["media_sha256"], "Source changed during capture")
        results.append({"clip_id":expected["clip_id"],"media_sha256":expected["media_sha256"],"words":words})
    require(sha_file(model_dir/"model.bin")==qa["model_bin_sha256"], "Model changed during capture")
    return {"schema":"joushen.voice.timed-asr.v1","campaign_version":"v5","mode":"zero_cost_local",
            "provider_calls":0,"model_bin_sha256":qa["model_bin_sha256"],"clips":results}


def validate_draft(draft, campaign):
    """Strict, bounded operator drafts; never turn an ASR observation into an approved script."""
    exact(draft, {"clips", "dictionary"})
    expected = CLIPS if campaign else ("P01",)
    require(isinstance(draft["clips"],list) and len(draft["clips"])==len(expected))
    for cid, row in zip(expected,draft["clips"]):
        exact(row, {"clip_id","reference_draft","pace","pauses","intonation"})
        require(row["clip_id"]==cid)
        text_field(row["reference_draft"], 4000)
        require(row["pace"] in ("unspecified","slow","natural","brisk"))
        text_field(row["pauses"],1000); text_field(row["intonation"],1000)
    entries=draft["dictionary"]
    require(isinstance(entries,list) and len(entries)<=50)
    seen=set()
    for row in entries:
        exact(row,{"written","spoken_hint"})
        written=text_field(row["written"],100,required=True)
        text_field(row["spoken_hint"],200,required=True)
        key=unicodedata.normalize("NFC",written).casefold()
        require(key not in seen,"Duplicate pronunciation entry")
        seen.add(key)
    return draft


def blank_draft(campaign):
    return {"clips":[{"clip_id":cid,"reference_draft":"","pace":"unspecified","pauses":"","intonation":""}
                     for cid in (CLIPS if campaign else ("P01",))],"dictionary":[]}


def draft_record(project, draft=None, saved_revision=None):
    return {"schema":"joushen.voice.direction-draft.v1","project_id":project["id"],
            "project_revision":project["revision"],"saved_revision":saved_revision,
            "current":saved_revision==project["revision"],"draft":draft if draft is not None else blank_draft(project["source"]=="v5_redacted"),
            "reference_status":"draft_only","review_status":"pending","generation_authorized":False,"release_authorized":False}


def recorded_reference(draft, receipt):
    """An explicit operator-recorded external approval receipt, not authentication."""
    validate_draft(draft, True)
    digest(receipt)
    reference={"schema":"joushen.voice.approved-reference.v1","campaign_version":"v5",
               "approval_receipt_sha256":receipt,
               "clips":[{"clip_id":r["clip_id"],"text":r["reference_draft"]} for r in draft["clips"]]}
    reference_hashes(reference)
    return reference


def validate_direction_handoff(payload, target):
    exact(payload,{"schema","project_id","project_revision","destination","clip_count","reference_draft_count",
                   "dictionary_entry_count","reference_status","native_review_status","stem_sync_status","mode",
                   "generation_authorized","release_authorized"})
    require(target in ("ai_film_director","yugmah_podcast_studio") and payload["destination"]==target)
    require(payload["schema"]=="joushen.voice.direction-handoff.v1" and payload["mode"]=="zero_cost_local"
            and payload["reference_status"]=="draft_only" and payload["native_review_status"]=="pending"
            and payload["stem_sync_status"]=="unverified"
            and payload["generation_authorized"] is False and payload["release_authorized"] is False)
    ident=payload["project_id"]
    require(isinstance(ident,str) and len(ident)==32 and all(c in "0123456789abcdef" for c in ident))
    require(type(payload["project_revision"]) is int and payload["project_revision"]>=1)
    require(type(payload["clip_count"]) is int and payload["clip_count"] in (1,5)
            and type(payload["reference_draft_count"]) is int and 0<=payload["reference_draft_count"]<=payload["clip_count"]
            and type(payload["dictionary_entry_count"]) is int and 0<=payload["dictionary_entry_count"]<=50)
    checks=["verify_operator_reference_receipt","verify_pronunciation_and_performance","verify_original_stem_source_and_sync",
            "verify_two_independent_native_reviewers"] if payload["clip_count"]==5 else [
            "verify_reference_and_pronunciation","verify_original_stem_source_and_sync","verify_independent_human_review"]
    checks+=["verify_shot_dialogue_sync"] if target=="ai_film_director" else ["verify_guest_names_consent_and_voice_edit"]
    return {"schema":"joushen.voice.direction-target-review.v1","project_id":ident,"project_revision":payload["project_revision"],
            "destination":target,"checklist":[{"id":c,"status":"pending"} for c in checks],
            "operator_review_required":True,"generation_authorized":False,"release_authorized":False}


def validate_timed_import(packet):
    """Schema only; source match is checked in the renderer against the selected file."""
    exact(packet,{"schema","campaign_version","mode","provider_calls","model_bin_sha256","clips"})
    require(packet["schema"]=="joushen.voice.timed-asr.v1" and packet["campaign_version"]=="v5"
            and packet["mode"]=="zero_cost_local" and type(packet["provider_calls"]) is int and packet["provider_calls"]==0)
    digest(packet["model_bin_sha256"])
    require(isinstance(packet["clips"],list) and len(packet["clips"])==5)
    for cid,row in zip(CLIPS,packet["clips"]):
        exact(row,{"clip_id","media_sha256","words"})
        require(row["clip_id"]==cid);digest(row["media_sha256"]);timed_words(row["words"],60.1)
    return {"observations":packet,"status":"imported_unverified","reference_status":"not_supplied","release_authorized":False}


def review_template(packet):
    """Reconstruct from validated manifest, never trust imported template fields."""
    manifest=validate_manifest(packet)
    require(sum(len(row["uncertainty_markers"]) for row in manifest["clips"])<=100)
    return {"schema":"joushen.voice.saudi-native-review.v1","manifest_sha256":packet["manifest_sha256"],
            "reviewer_id":None,"native_ar_sa":None,"independent_listening":None,"review_receipt_sha256":None,
            "clips":[{"clip_id":r["clip_id"],"media_sha256":r["media_sha256"],"reference_sha256":r["reference_sha256"],
                      "listened_all":None,"reference_compared":None,"additional_errors_found":None,
                      "ratings":dict.fromkeys(DIMENSIONS),"issues":[{"issue_id":u["issue_id"],"disposition":None}
                          for u in r["uncertainty_markers"]]} for r in manifest["clips"]]}


def validate_review_draft(packet, review):
    template=review_template(packet)
    exact(review,set(template))
    for key in ("schema","manifest_sha256"): require(review[key]==template[key])
    identity(review["reviewer_id"]); digest(review["review_receipt_sha256"])
    require(review["native_ar_sa"] is True and review["independent_listening"] is True)
    require(isinstance(review["clips"],list) and len(review["clips"])==5)
    for expected,row in zip(template["clips"],review["clips"]):
        exact(row,set(expected))
        for key in ("clip_id","media_sha256","reference_sha256"): require(row[key]==expected[key])
        require(row["listened_all"] is True and row["reference_compared"] is True
                and type(row["additional_errors_found"]) is bool)
        exact(row["ratings"],DIMENSIONS)
        require(all(type(v) is int and 1<=v<=5 for v in row["ratings"].values()))
        require(isinstance(row["issues"],list) and len(row["issues"])==len(expected["issues"]))
        for issue,mark in zip(row["issues"],expected["issues"]):
            exact(issue,{"issue_id","disposition"})
            require(issue["issue_id"]==mark["issue_id"] and issue["disposition"] in DISPOSITIONS)
    return review


def inspect_stems(paths):
    """Read supplied original PCM WAV tracks, not mixed-source separation.
    Equal frame count/rate is not proof of synchronized timing or source identity.
    """
    exact(paths,STEMS)
    records=[]
    for kind in STEMS:
        p=local_path(paths[kind],directory=False)
        require(not p.is_relative_to(ROOT) and p.suffix.lower()==".wav" and 44<p.stat().st_size<=32*1024*1024)
        h=sha_file(p)
        with wave.open(str(p),"rb") as w:
            n,rate,channels,width=w.getnframes(),w.getframerate(),w.getnchannels(),w.getsampwidth()
            require(w.getcomptype()=="NONE" and channels in (1,2) and width in (2,3,4)
                    and 8000<=rate<=96000 and 0<n<=rate*60.1)
            actual=w.readframes(n)
            require(len(actual)==n*channels*width,"Truncated stem")
        require(sha_file(p)==h,"Stem changed")
        records.append({"kind":kind,"sha256":h,"frames":n,"sample_rate_hz":rate,"channels":channels,"sample_width_bytes":width})
    require(len({r["sha256"] for r in records})==3,"Duplicate stems")
    require(len({(r["frames"],r["sample_rate_hz"]) for r in records})==1,"Stem duration or rate mismatch")
    return {"schema":"joushen.voice.original-stems.v1","tracks":records,"status":"format_verified_source_and_sync_unverified",
            "source_separation_performed":False,"mix_or_generation_performed":False,"release_authorized":False}


def main():
    p=argparse.ArgumentParser(description=__doc__)
    sub=p.add_subparsers(dest="operation",required=True)
    a=sub.add_parser("capture")
    a.add_argument("--media-dir",required=True);a.add_argument("--qa",required=True);a.add_argument("--model-dir",required=True)
    a.add_argument("--cpu-threads",type=int,choices=range(1,17),default=4);a.add_argument("--output",required=True)
    a=sub.add_parser("stems")
    for k in STEMS:a.add_argument("--"+k,required=True)
    a.add_argument("--output",required=True)
    a=sub.add_parser("handoff")
    a.add_argument("--input",required=True);a.add_argument("--target",required=True,choices=("ai_film_director","yugmah_podcast_studio"));a.add_argument("--output",required=True)
    a=p.parse_args()
    private_directory(Path(a.output).expanduser().parent);validate_output(a.output)
    enable_offline()
    if a.operation=="capture":
        result=capture(a.media_dir,read_private(a.qa),a.model_dir,a.cpu_threads)
    elif a.operation=="stems":
        result=inspect_stems({k:getattr(a,k) for k in STEMS})
    else:
        result=validate_direction_handoff(read_private(a.input),a.target)
    write_private_json(Path(a.output),result)
    print("Private direction record saved; release remains blocked.")


if __name__=="__main__":
    try:main()
    except (PolicyError,OSError,ValueError,TypeError,OverflowError,RecursionError,ImportError,subprocess.SubprocessError,wave.Error,EOFError):
        print("BLOCKED: local direction input or evidence invalid",file=sys.stderr);raise SystemExit(2) from None
