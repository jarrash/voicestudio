"""M3.7 separate storyboard candidate, historical observations and approved V5 reference.

No inference, providers or synthesis. External approval and two human reviewers remain
mandatory. An operator-recorded external receipt is not an authenticated signature.
"""
from __future__ import annotations
import argparse
import hashlib
import json
from pathlib import Path
import subprocess
import sys
import unicodedata

from .acceptance import CLIPS, build_packet, canonical_digest, digest, exact, read_private, reference_hashes, require
from .benchmark import sha_file, validate_output
from .execution import atomic_json
from .recovery import recover, public_summary, unique_pairs, reject_constant
from .studio_store import private_directory
from .zero_cost import PolicyError, enable_offline, local_path

ROOT=Path(__file__).resolve().parents[1]
WINDOWS=((0,4),(4,9),(9,14),(14,20),(20,26),(26,30))
MAX_SOURCE=30*1024*1024
MAX_PRIVATE=1_000_000

def private_json(path):
    p=local_path(path,directory=False)
    require(not p.is_relative_to(ROOT) and p.stat().st_size<=MAX_PRIVATE,"Private JSON required")
    data=p.read_bytes();require(len(data)<=MAX_PRIVATE)
    return json.loads(data.decode("utf-8"),object_pairs_hook=unique_pairs,parse_constant=reject_constant)

def private_bytes(path,limit):
    p=local_path(path,directory=False)
    require(not p.is_relative_to(ROOT) and 0<p.stat().st_size<=limit,"Private source required")
    data=p.read_bytes();require(0<len(data)<=limit)
    return data

def plain_text(value,maximum,*,required=True):
    require(isinstance(value,str) and len(value)<=maximum and (not required or bool(value.strip())))
    require(all(c in "\n\r\t" or unicodedata.category(c) not in ("Cc","Cf","Cs") for c in value),"Control characters prohibited")
    return value

def validate_candidate(candidate,source_sha):
    exact(candidate,{"schema","campaign_version","source_kind","source_pdf_sha256","transcription_status","clips"})
    require(candidate["schema"]=="joushen.voice.storyboard-candidate.v1" and candidate["campaign_version"]=="v5"
            and candidate["source_kind"]=="storyboard_concept_for_approval"
            and candidate["transcription_status"]=="operator_transcribed_unapproved"
            and digest(candidate["source_pdf_sha256"])==digest(source_sha),"Candidate source mismatch")
    require(isinstance(candidate["clips"],list) and len(candidate["clips"])==5)
    for cid,c in zip(CLIPS,candidate["clips"]):
        exact(c,{"clip_id","page","title","slots"});require(c["clip_id"]==cid and type(c["page"]) is int and c["page"]==int(cid[1:]))
        plain_text(c["title"],160)
        require(isinstance(c["slots"],list) and len(c["slots"])==6)
        spoken=0
        for (start,end),s in zip(WINDOWS,c["slots"]):
            exact(s,{"planned_start_s","planned_end_s","kind","text"})
            require(type(s["planned_start_s"]) is int and type(s["planned_end_s"]) is int
                    and (s["planned_start_s"],s["planned_end_s"])==(start,end),"Storyboard plan mismatch")
            require(s["kind"] in ("dialogue_or_vo_candidate","non_dialogue_cue"))
            if s["kind"]=="dialogue_or_vo_candidate":plain_text(s["text"],800);spoken+=1
            else:require(s["text"] is None)
        require(spoken>0,"Missing planned spoken dialogue")
    return candidate

def prepare(candidate_path,source_pdf,raw_path,qa_path,media_dir,allow_ucx=False):
    source=private_bytes(source_pdf,MAX_SOURCE);require(source.startswith(b"%PDF-"),"Expected storyboard PDF")
    candidate=validate_candidate(private_json(candidate_path),hashlib.sha256(source).hexdigest())
    qa=private_json(qa_path)
    legacy=recover(raw_path,qa_path,media_dir,allow_ucx)
    # recover verifies QA/source/duration; a second read must agree with that local evidence.
    require(canonical_digest(qa)==legacy["qa_sha256"],"QA changed")
    pm=build_packet(media_dir,qa)["manifest"]
    clips=[]
    for c,h,m in zip(candidate["clips"],legacy["clips"],pm["clips"]):
        require(c["clip_id"]==h["clip_id"]==m["clip_id"] and h["qa_media_sha256"]==m["media_sha256"],"Source mismatch")
        clips.append({"clip_id":c["clip_id"],"qa_media_sha256":m["media_sha256"],"title":c["title"],
                      "storyboard_page":c["page"],"planned_slots":c["slots"],
                      "candidate_spoken_text":"\n".join(s["text"] for s in c["slots"] if s["kind"]=="dialogue_or_vo_candidate"),
                      "legacy_association":h["association"],"legacy_segments":h["segments"],
                      "matched_marker_count":h["matched_marker_count"],
                      "marker_outside_segment_count":h["marker_outside_segment_count"],
                      "reference_status":"awaiting_owner_exact_v5_text"})
    # Bind the evidence and the independent storyboard transcription without implying the
    # PDF is approved or that historical ASR covers all speech.
    body={"schema":"joushen.voice.reference-intake-draft.v1","campaign_version":"v5","mode":"zero_cost_local",
          "candidate_sha256":canonical_digest(candidate),"storyboard_pdf_sha256":candidate["source_pdf_sha256"],
          "qa_sha256":canonical_digest(qa),"legacy_recovery_sha256":canonical_digest(legacy),
          "reference_status":"draft_only","legacy_status":"historical_operator_record_correlated_not_authenticated",
          "comparison_status":"manual_listening_required_no_word_alignment",
          "native_review_status":"awaiting_exact_reference_and_two_reviewers",
          "generation_authorized":False,"release_authorized":False,"full_timed_asr_ready":False,
          "new_inference_calls":0,"provider_calls":0,"clips":clips}
    d=canonical_digest(body)
    return {"draft":body,"draft_sha256":d,"approval_template":{
        "schema":"joushen.voice.reference-owner-approval.v1","draft_sha256":d,
        "owner_approved_exact_v5_text":False,"approval_receipt_sha256":None,
        "clips":[{"clip_id":cid,"text":None} for cid in CLIPS]}},qa

def redacted_summary(bundle):
    body=bundle["draft"];require(body["schema"]=="joushen.voice.reference-intake-draft.v1")
    require(canonical_digest(body)==bundle["draft_sha256"])
    require(isinstance(body["clips"],list) and len(body["clips"])==5)
    rows=[]
    for cid,c in zip(CLIPS,body["clips"]):
        require(c["clip_id"]==cid and isinstance(c["planned_slots"],list) and len(c["planned_slots"])==6
                and isinstance(c["legacy_segments"],list) and 1<=len(c["legacy_segments"])<=128)
        n=sum(s["kind"]=="dialogue_or_vo_candidate" for s in c["planned_slots"]);require(1<=n<=6)
        m=c["matched_marker_count"];outside=c["marker_outside_segment_count"]
        require(type(m) is int and 0<=m<=1000 and type(outside) is int and 0<=outside<=m)
        rows.append({"clip_id":cid,"candidate_spoken_slot_count":n,"legacy_segment_count":len(c["legacy_segments"]),
                     "matched_marker_count":m,"marker_outside_segment_count":outside,
                     "reference_status":"pending_owner_approval"})
    return {"schema":"joushen.voice.reference-intake-summary.v1","campaign_version":"v5","mode":"zero_cost_local",
            "clip_count":5,"candidate_spoken_slot_count":sum(x["candidate_spoken_slot_count"] for x in rows),
            "legacy_segment_count":sum(x["legacy_segment_count"] for x in rows),
            "matched_marker_count":sum(x["matched_marker_count"] for x in rows),
            "marker_outside_segment_count":sum(x["marker_outside_segment_count"] for x in rows),
            "reference_approved_count":0,"native_review_count":0,"reference_status":"draft_only",
            "source_status":"storyboard_concept_for_approval","comparison_status":"manual_listening_required_no_word_alignment",
            "full_timed_asr_ready":False,"new_inference_calls":0,"provider_calls":0,
            "generation_authorized":False,"release_authorized":False,"clips":rows}

def _record(bundle,approval,receipt_bytes,qa,media_dir):
    """Internal: bundle must come fresh from prepare(). No signature/person verification."""
    exact(approval,{"schema","draft_sha256","owner_approved_exact_v5_text","approval_receipt_sha256","clips"})
    require(approval["schema"]=="joushen.voice.reference-owner-approval.v1"
            and approval["owner_approved_exact_v5_text"] is True
            and digest(approval["draft_sha256"])==bundle["draft_sha256"]
            and canonical_digest(bundle["draft"])==bundle["draft_sha256"],"Exact external owner approval required")
    require(isinstance(receipt_bytes,bytes) and 0<len(receipt_bytes)<=MAX_PRIVATE)
    require(digest(approval["approval_receipt_sha256"])==hashlib.sha256(receipt_bytes).hexdigest(),"Receipt mismatch")
    require(canonical_digest(qa)==bundle["draft"]["qa_sha256"],"Stale QA")
    require(isinstance(approval["clips"],list) and len(approval["clips"])==5)
    for cid,c in zip(CLIPS,approval["clips"]):
        exact(c,{"clip_id","text"});require(c["clip_id"]==cid);plain_text(c["text"],4000)
    # A structured operator receipt must bind exactly the supplied final text and draft.
    # Byte/digest checks do NOT authenticate the owner or prove external approval occurred.
    receipt=json.loads(receipt_bytes.decode("utf-8"),object_pairs_hook=unique_pairs,parse_constant=reject_constant)
    exact(receipt,{"schema","draft_sha256","approved_text_sha256","owner_confirmed_exact_v5_text"})
    approved_text_sha=canonical_digest(approval["clips"])
    require(receipt["schema"]=="joushen.voice.owner-reference-receipt.v1"
            and receipt["owner_confirmed_exact_v5_text"] is True
            and digest(receipt["draft_sha256"])==bundle["draft_sha256"]
            and digest(receipt["approved_text_sha256"])==approved_text_sha,"Receipt scope mismatch")
    ref={"schema":"joushen.voice.approved-reference.v1","campaign_version":"v5",
         "approval_receipt_sha256":approval["approval_receipt_sha256"],"clips":approval["clips"]}
    reference_hashes(ref)
    review=build_packet(media_dir,qa,ref)
    require(review["manifest"]["qa_sha256"]==bundle["draft"]["qa_sha256"] and
            all(m["media_sha256"]==c["qa_media_sha256"] for m,c in zip(review["manifest"]["clips"],bundle["draft"]["clips"])),"Stale media")
    return {"schema":"joushen.voice.reference-intake-record.v1","reference_status":"operator_recorded_unverified",
            "draft_sha256":bundle["draft_sha256"],"approved_text_sha256":approved_text_sha,
            "receipt_scope_status":"structured_digest_bound_not_authenticated","reference":ref,"review_packet":review,
            "native_review_status":"awaiting_two_reviewers","generation_authorized":False,"release_authorized":False}

def main(argv=None):
    parser=argparse.ArgumentParser(description=__doc__);p=parser.add_subparsers(dest="command",required=True)
    for command in ("prepare","record"):
        q=p.add_parser(command)
        for arg in ("candidate","storyboard-pdf","raw","qa","media-dir","output"):q.add_argument("--"+arg,required=True)
        q.add_argument("--allow-legacy-ucx-header",action="store_true")
        if command=="prepare":q.add_argument("--summary-output",required=True)
        else:q.add_argument("--approval",required=True);q.add_argument("--receipt",required=True)
    a=parser.parse_args(argv)
    try:
        enable_offline()
        output=validate_output(a.output);private_directory(output.parent)
        summary=None
        if a.command=="prepare":
            summary=validate_output(a.summary_output);private_directory(summary.parent);require(output!=summary)
        draft,qa=prepare(a.candidate,a.storyboard_pdf,a.raw,a.qa,a.media_dir,a.allow_legacy_ucx_header)
        if a.command=="prepare":
            redacted=redacted_summary(draft);atomic_json(output,draft,exclusive=True);atomic_json(summary,redacted,exclusive=True)
            print(json.dumps(redacted,ensure_ascii=False,indent=2))
        else:
            approval=private_json(a.approval);receipt=private_bytes(a.receipt,MAX_PRIVATE)
            record=_record(draft,approval,receipt,qa,a.media_dir);atomic_json(output,record,exclusive=True)
            print("Recorded external approval as unverified operator evidence; two independent native reviews pending.")
        return 0
    except (PolicyError,OSError,ValueError,TypeError,KeyError,RecursionError,UnicodeError,subprocess.SubprocessError):
        print("BLOCKED: reference intake invalid, missing or stale; no acceptance",file=sys.stderr);return 2

if __name__=="__main__":raise SystemExit(main())
