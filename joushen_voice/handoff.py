"""Local-only review interoperability contract; consumers never execute work."""
from __future__ import annotations
import argparse
import json
from pathlib import Path
import sys
from .acceptance import exact, require, num, read_private
from .benchmark import write_private_json
from .studio_store import private_directory, text_field
from .zero_cost import PolicyError, enable_offline

TARGETS={"film":"ai_film_director","podcast":"yugmah_podcast_studio"}


def make_handoff(project, report):
    require(project["integration"] in TARGETS, "Choose a review destination")
    metrics=None
    if project["source"]=="v5_redacted":
        rows=report["results"]
        count=sum(r["word_count"] for r in rows)
        metrics={"campaign_version":"v5","clip_count":5,
                 "mean_asr_confidence":round(sum(r["mean_word_confidence"]*r["word_count"] for r in rows if r["word_count"])/count,4) if count else None,
                 "uncertainty_count":sum(r["low_confidence_words"] for r in rows),
                 "human_review":"pending"}
    return {"schema":"joushen.voice.handoff.v2","project_id":project["id"],"project_revision":project["revision"],
            "project_title":project["title"],"project_state":project["state"],"destination":TARGETS[project["integration"]],
            "public_qa":metrics,"mode":"zero_cost_local","generation_authorized":False,
            "release_authorized":False,"purpose":"review_only"}


def ingest(payload, target):
    """Validate an explicit local JSON artifact; produce target's local review checklist."""
    exact(payload, {"schema","project_id","project_revision","project_title","project_state","destination",
                    "public_qa","mode","generation_authorized","release_authorized","purpose"})
    require(target in TARGETS.values() and payload["destination"]==target)
    require(payload["schema"]=="joushen.voice.handoff.v2" and payload["mode"]=="zero_cost_local"
            and payload["generation_authorized"] is False and payload["release_authorized"] is False
            and payload["purpose"]=="review_only" and payload["project_state"] in ("draft","review"))
    ident=payload["project_id"]
    require(isinstance(ident,str) and len(ident)==32 and all(c in "0123456789abcdef" for c in ident))
    require(type(payload["project_revision"]) is int and payload["project_revision"]>=1)
    text_field(payload["project_title"],120,required=True)
    q=payload["public_qa"]
    if q is not None:
        exact(q,{"campaign_version","clip_count","mean_asr_confidence","uncertainty_count","human_review"})
        require(q["campaign_version"]=="v5" and type(q["clip_count"]) is int and q["clip_count"]==5
                and type(q["uncertainty_count"]) is int and 0<=q["uncertainty_count"]<=50000 and q["human_review"]=="pending")
        if q["mean_asr_confidence"] is not None:num(q["mean_asr_confidence"],0,1)
    checklist=["verify_reference_script","verify_two_native_reviewers","verify_rights_and_consent"]
    if target=="ai_film_director": checklist+=["verify_dialogue_shot_sync","verify_sound_mix_and_captions","verify_final_playback"]
    else: checklist+=["verify_guest_recording_rights","verify_names_and_yughma_pronunciation","verify_voice_level_and_edit"]
    # Review metadata only. No script, source media, transcripts, paths, URLs or processing commands.
    return {"schema":"joushen.voice.target-review.v1","destination":target,"project_id":ident,
            "project_revision":payload["project_revision"],"project_title":payload["project_title"],
            "checklist":[{"id":x,"status":"pending"} for x in checklist],"public_qa":q,
            "operator_review_required":True,"generation_authorized":False,"release_authorized":False}


def main():
    p=argparse.ArgumentParser(description=__doc__)
    p.add_argument("--input",required=True);p.add_argument("--target",required=True,choices=tuple(TARGETS.values()))
    p.add_argument("--output",required=True);a=p.parse_args()
    enable_offline()
    private_directory(Path(a.output).expanduser().parent)
    write_private_json(Path(a.output),ingest(read_private(a.input),a.target))
    print("Local target review checklist saved; no integration executed.")

if __name__=="__main__":
    try:main()
    except (PolicyError,OSError,ValueError,TypeError,RecursionError,OverflowError):
        print("BLOCKED: handoff invalid",file=sys.stderr);raise SystemExit(2) from None
