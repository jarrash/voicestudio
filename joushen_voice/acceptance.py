"""V5 Saudi native-review workflow. Local records are evidence, never authorization."""
from __future__ import annotations

import argparse
import hashlib
import json
import math
from pathlib import Path
import sys
from .benchmark import media_files, sha_file, write_private_json
from .intelligence import DIGEST, IDENTIFIER
from .studio_store import private_directory
from .zero_cost import PolicyError, enable_offline, local_path

CLIPS = tuple(f"D{i:02d}" for i in range(1, 6))
DIMENSIONS = ("naturalness", "intelligibility", "saudi_fit", "brand_fidelity")
DISPOSITIONS = ("clear_as_spoken", "confirmed_error", "uncertain")
MAX_JSON = 1_000_000
QA_KEYS = {"schema", "campaign_version", "mode", "model_bin_sha256", "threshold",
           "reference_script", "human_review", "auto_repair_applied", "clips"}
ISSUE_KEYS = {"word", "start_s", "end_s", "confidence", "status", "reason", "confirmed_error"}


def require(condition, message="Invalid acceptance evidence"):
    if not condition:
        raise PolicyError(message)


def exact(value, keys):
    require(isinstance(value, dict) and set(value) == set(keys))


def digest(value):
    require(isinstance(value, str) and DIGEST.fullmatch(value), "SHA-256 required")
    return value


def identity(value):
    require(isinstance(value, str) and IDENTIFIER.fullmatch(value), "Opaque ID required")
    return value


def num(value, low, high):
    require(type(value) in (int, float) and low <= value <= high and math.isfinite(value))
    return value


def canonical_digest(value):
    return hashlib.sha256(json.dumps(value, sort_keys=True, separators=(",", ":"), ensure_ascii=False,
                                     allow_nan=False).encode("utf-8")).hexdigest()


def read_private(path):
    path = local_path(path, directory=False)
    root = Path(__file__).resolve().parents[1]
    require(not path.is_relative_to(root) and path.stat().st_size <= MAX_JSON, "Private bounded JSON required")
    return json.loads(path.read_text(encoding="utf-8"))


def reference_hashes(reference):
    if reference is None:
        return None
    exact(reference, {"schema", "campaign_version", "approval_receipt_sha256", "clips"})
    require(reference["schema"] == "joushen.voice.approved-reference.v1" and reference["campaign_version"] == "v5")
    digest(reference["approval_receipt_sha256"])
    rows = reference["clips"]
    require(isinstance(rows, list) and len(rows) == 5)
    result = {}
    for cid, row in zip(CLIPS, rows):
        exact(row, {"clip_id", "text"})
        require(row["clip_id"] == cid and isinstance(row["text"], str) and 0 < len(row["text"].strip()) <= 20000)
        result[cid] = canonical_digest({"text":row["text"],"approval_receipt_sha256":reference["approval_receipt_sha256"]})
    return result


def build_packet(directory, qa, reference=None):
    """Bind exact media to the issue queue; do not carry any private word snippets."""
    exact(qa, QA_KEYS)
    require(qa["schema"] == "joushen.voice.private-qa.v1" and qa["campaign_version"] == "v5"
            and qa["mode"] == "zero_cost_local" and type(qa["threshold"]) is float and qa["threshold"] == 0.5
            and qa["reference_script"] == "not_supplied" and qa["human_review"] == "pending"
            and qa["auto_repair_applied"] is False)
    digest(qa["model_bin_sha256"])
    sources = media_files(directory, "v5")
    refs = reference_hashes(reference)
    rows = qa["clips"]
    require(isinstance(rows, list) and len(rows) == 5)
    result = []
    for cid, file, row in zip(CLIPS, sources, rows):
        exact(row, {"clip_id", "source_sha256", "issues", "review_all_dialogue"})
        require(row["clip_id"] == cid and row["review_all_dialogue"] is True)
        require(file.stat().st_size <= 200 * 1024 * 1024, "Media exceeds limit")
        require(digest(row["source_sha256"]) == sha_file(file), "Clip SHA-256 mismatch")
        require(isinstance(row["issues"], list) and len(row["issues"]) <= 1000)
        issues=[]; seen=set()
        for i, issue in enumerate(row["issues"], 1):
            exact(issue, ISSUE_KEYS)
            require(isinstance(issue["word"], str) and 0 < len(issue["word"].strip()) <= 200)
            a=num(issue["start_s"],0,60.1); b=num(issue["end_s"],a,60.1)
            c=num(issue["confidence"],0,0.5)
            require(c<0.5 and issue["status"]=="needs_native_review" and issue["reason"]=="low_asr_confidence"
                    and issue["confirmed_error"] is False)
            marker=(a,b,issue["word"])
            require(marker not in seen, "Duplicate QA marker")
            seen.add(marker)
            issues.append({"issue_id":f"{cid}-U{i:03d}","start_s":a,"end_s":b,"asr_confidence":c})
        result.append({"clip_id":cid,"media_sha256":row["source_sha256"],
                       "reference_sha256":refs[cid] if refs else None,"uncertainty_markers":issues})
    manifest={"schema":"joushen.voice.saudi-acceptance-manifest.v1","campaign_version":"v5",
              "qa_sha256":canonical_digest(qa), "reference_status":"operator_recorded" if refs else "not_supplied",
              "clips":result,"required_reviewers":2,"minimum_each_rating":4,
              "mode":"zero_cost_local","generation_authorized":False,"release_authorized":False}
    sha=canonical_digest(manifest)
    template={"schema":"joushen.voice.saudi-native-review.v1","manifest_sha256":sha,
              "reviewer_id":None,"native_ar_sa":None,"independent_listening":None,
              "review_receipt_sha256":None,
              "clips":[{"clip_id":r["clip_id"],"media_sha256":r["media_sha256"],
                        "reference_sha256":r["reference_sha256"],"listened_all":None,
                        "reference_compared":None,"additional_errors_found":None,
                        "ratings":dict.fromkeys(DIMENSIONS),
                        "issues":[{"issue_id":u["issue_id"],"disposition":None} for u in r["uncertainty_markers"]]} for r in result]}
    return {"manifest":manifest,"manifest_sha256":sha,"review_template":template,
            "status":"awaiting_reference_and_reviewers" if refs is None else "awaiting_two_reviewers",
            "release_authorized":False}


def validate_manifest(packet):
    exact(packet, {"manifest","manifest_sha256","review_template","status","release_authorized"})
    m=packet["manifest"]
    exact(m, {"schema","campaign_version","qa_sha256","reference_status","clips","required_reviewers",
              "minimum_each_rating","mode","generation_authorized","release_authorized"})
    require(m["schema"]=="joushen.voice.saudi-acceptance-manifest.v1" and m["campaign_version"]=="v5"
            and m["reference_status"]=="operator_recorded" and m["required_reviewers"]==2
            and m["minimum_each_rating"]==4 and m["mode"]=="zero_cost_local"
            and m["generation_authorized"] is False and m["release_authorized"] is False
            and packet["release_authorized"] is False and packet["status"]=="awaiting_two_reviewers")
    digest(m["qa_sha256"])
    require(isinstance(m["clips"],list) and len(m["clips"])==5)
    for cid,row in zip(CLIPS,m["clips"]):
        exact(row, {"clip_id","media_sha256","reference_sha256","uncertainty_markers"})
        require(row["clip_id"]==cid)
        digest(row["media_sha256"]);digest(row["reference_sha256"])
        require(isinstance(row["uncertainty_markers"],list) and len(row["uncertainty_markers"])<=1000)
        for i,mark in enumerate(row["uncertainty_markers"],1):
            exact(mark,{"issue_id","start_s","end_s","asr_confidence"})
            require(mark["issue_id"]==f"{cid}-U{i:03d}")
            a=num(mark["start_s"],0,60.1);num(mark["end_s"],a,60.1)
            require(num(mark["asr_confidence"],0,0.5)<0.5)
    require(digest(packet["manifest_sha256"])==canonical_digest(m), "Manifest SHA-256 mismatch")
    return m


def evaluate(packet, reviews):
    """Evaluate complete recorded evidence; never authenticate a person or permit release."""
    m=validate_manifest(packet)
    require(isinstance(reviews,list) and len(reviews)==2, "Two independent reviewers required")
    ids=set(); receipts=set(); score_rows=[]; repair=[]; all_ratings=[]
    for r in reviews:
        exact(r, {"schema","manifest_sha256","reviewer_id","native_ar_sa","independent_listening","review_receipt_sha256","clips"})
        require(r["schema"]=="joushen.voice.saudi-native-review.v1" and r["manifest_sha256"]==packet["manifest_sha256"]
                and r["native_ar_sa"] is True and r["independent_listening"] is True)
        rid=identity(r["reviewer_id"]); receipt=digest(r["review_receipt_sha256"])
        require(rid not in ids and receipt not in receipts,"Distinct reviewer IDs and receipts required")
        ids.add(rid);receipts.add(receipt)
        require(isinstance(r["clips"],list) and len(r["clips"])==5)
        for expected, row in zip(m["clips"],r["clips"]):
            exact(row, {"clip_id","media_sha256","reference_sha256","listened_all","reference_compared",
                        "additional_errors_found","ratings","issues"})
            cid=expected["clip_id"]
            require(row["clip_id"]==cid and row["media_sha256"]==expected["media_sha256"]
                    and row["reference_sha256"]==expected["reference_sha256"]
                    and row["listened_all"] is True and row["reference_compared"] is True
                    and type(row["additional_errors_found"]) is bool)
            exact(row["ratings"], DIMENSIONS)
            fields=row["ratings"]
            require(all(type(fields[k]) is int and 1<=fields[k]<=5 for k in DIMENSIONS))
            all_ratings.extend(fields.values())
            score_rows.append({"clip_id":cid,"reviewer_slot":len(ids),"ratings":fields})
            if row["additional_errors_found"] or min(fields.values())<4:
                repair.append({"clip_id":cid,"issue_id":None,"reason":"clip_level_review_required"})
            require(isinstance(row["issues"],list) and len(row["issues"])==len(expected["uncertainty_markers"]))
            for marker, outcome in zip(expected["uncertainty_markers"], row["issues"]):
                exact(outcome, {"issue_id","disposition"})
                require(outcome["issue_id"]==marker["issue_id"] and outcome["disposition"] in DISPOSITIONS)
                if outcome["disposition"]!="clear_as_spoken":
                    repair.append({"clip_id":cid,"issue_id":marker["issue_id"],"reason":outcome["disposition"]})
    eligible=not repair
    # Outputs include no personal IDs, receipts, private words, reference text or source paths.
    return {"schema":"joushen.voice.saudi-acceptance-result.v1","campaign_version":"v5",
            "evidence_status":"operator_recorded_unverified","reviewer_count":2,"clip_count":5,
            "score_records":score_rows,"mean_recorded_rating":round(sum(all_ratings)/len(all_ratings),3),
            "quality_threshold_met":eligible,"repair_queue":repair,"provider_calls":0,
            "manual_verification_required":True,"generation_authorized":False,"release_authorized":False}


def main():
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument("operation",choices=("prepare","evaluate"))
    parser.add_argument("--media-dir",required=True)
    parser.add_argument("--qa",required=True)
    parser.add_argument("--reference")
    parser.add_argument("--review",action="append",default=[])
    parser.add_argument("--output",required=True)
    args=parser.parse_args()
    enable_offline()
    private_directory(Path(args.output).expanduser().parent)
    packet=build_packet(args.media_dir,read_private(args.qa),read_private(args.reference) if args.reference else None)
    if args.operation=="prepare":
        require(not args.review)
        result=packet
    else:
        result=evaluate(packet,[read_private(p) for p in args.review])
    write_private_json(Path(args.output),result)
    print("Local acceptance record saved; release remains blocked.")

if __name__=="__main__":
    try:
        main()
    except (PolicyError,OSError,ValueError,TypeError,RecursionError,OverflowError):
        print("BLOCKED: acceptance evidence invalid or incomplete",file=sys.stderr)
        raise SystemExit(2) from None
