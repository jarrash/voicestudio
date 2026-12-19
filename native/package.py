"""Build a deterministic source-only native runner ZIP, no dependency downloads."""
import argparse
import hashlib
import json
from pathlib import Path
import stat
import zipfile

from verify import FILES

def build(root,output):
    root=root.resolve();output=Path(output).expanduser()
    if "://" in str(output) or output.is_symlink() or output.exists() or output.parent.resolve().is_relative_to(root):
        raise ValueError("Choose a new local output outside source tree")
    payloads={}
    for name in FILES:
        p=root/name
        if p.is_symlink() or not stat.S_ISREG(p.stat().st_mode) or not p.resolve().is_relative_to(root) or p.stat().st_size>512*1024:
            raise ValueError("Invalid package source")
        payloads[name]=p.read_bytes()
    manifest={"schema":"joushen.voice.native-source.v1","files":{k:{"bytes":len(v),"sha256":hashlib.sha256(v).hexdigest()} for k,v in payloads.items()}}
    payloads["MANIFEST.json"]=(json.dumps(manifest,indent=2,sort_keys=True)+"\n").encode()
    with output.open("xb") as f,zipfile.ZipFile(f,"w",compression=zipfile.ZIP_DEFLATED,compresslevel=9) as z:
        for name,data in sorted(payloads.items()):
            item=zipfile.ZipInfo(name,date_time=(2026,12,19,0,0,0));item.create_system=3
            item.external_attr=((stat.S_IFREG| (0o755 if name=="native/run.sh" else 0o644))<<16)
            item.compress_type=zipfile.ZIP_DEFLATED
            z.writestr(item,data,compress_type=zipfile.ZIP_DEFLATED,compresslevel=9)
    return hashlib.sha256(output.read_bytes()).hexdigest()

if __name__=="__main__":
    p=argparse.ArgumentParser(description=__doc__);p.add_argument("--output",required=True);a=p.parse_args()
    try:print("Source-only bundle SHA-256:",build(Path(__file__).resolve().parents[1],Path(a.output)))
    except (OSError,ValueError):raise SystemExit("BLOCKED: invalid package input or output") from None
