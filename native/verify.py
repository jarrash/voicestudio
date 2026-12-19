"""Validate local packaged content integrity, not a publisher signature."""
import hashlib
import json
from pathlib import Path
import sys

FILES=("joushen_voice/__init__.py","joushen_voice/zero_cost.py","joushen_voice/benchmark.py",
       "joushen_voice/intelligence.py","joushen_voice/acceptance.py","joushen_voice/repair.py",
       "joushen_voice/studio_store.py","joushen_voice/direction.py","joushen_voice/execution.py",
       "joushen_voice/adaptive.py","native/README.md","native/run.sh","native/verify.py")

def verify(root):
    manifest=root/"MANIFEST.json"
    if manifest.is_symlink() or not manifest.is_file() or manifest.stat().st_size>65536:raise ValueError("Missing manifest")
    obj=json.loads(manifest.read_text())
    if set(obj)!={"schema","files"} or obj["schema"]!="joushen.voice.native-source.v1" or set(obj["files"])!=set(FILES):
        raise ValueError("Invalid package manifest")
    allowed=set(FILES)|{"MANIFEST.json","native","joushen_voice"}
    actual={p.relative_to(root).as_posix() for p in root.rglob("*")}
    if actual!=allowed or any(p.is_symlink() for p in root.rglob("*")):raise ValueError("Unexpected package content")
    for name in FILES:
        p=root/name
        if p.is_symlink() or not p.is_file() or not p.resolve().is_relative_to(root) or p.stat().st_size>512*1024:raise ValueError("Invalid packaged file")
        data=p.read_bytes();expected={"bytes":len(data),"sha256":hashlib.sha256(data).hexdigest()}
        if obj["files"][name]!=expected:raise ValueError("Package digest mismatch")
    return True

if __name__=="__main__":
    try:verify(Path(__file__).resolve().parents[1])
    except (OSError,ValueError,TypeError,KeyError):
        print("BLOCKED: native package integrity check failed",file=sys.stderr);raise SystemExit(2) from None
