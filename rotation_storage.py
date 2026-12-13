"""Exact historical rotation archive; latest.json and legacy observations unchanged."""
import gzip,hashlib,json,os,tempfile
from pathlib import Path

MAX_RAW=32*1024*1024

def snapshots(folder,reverse=False):
    found={}
    for path in sorted([*folder.glob("2*.json"),*folder.glob("2*.json.gz")]):
        name=path.name[:-3] if path.name.endswith(".gz") else path.name
        if name in found:
            raise ValueError("duplicate rotation archive identity: "+name)
        found[name]=path
    return [found[n] for n in sorted(found,reverse=reverse)]

def read_bytes(path):
    if path.name.endswith(".gz"):
        with gzip.open(path,"rb") as stream:raw=stream.read(MAX_RAW+1)
        if len(raw)>MAX_RAW:raise ValueError("rotation archive capacity")
        stamp=path.with_suffix(".gz.sha256")
        if stamp.read_text().strip()!=hashlib.sha256(raw).hexdigest():
            raise ValueError("rotation archive hash mismatch")
        return raw
    with path.open("rb") as stream:raw=stream.read(MAX_RAW+1)
    if len(raw)>MAX_RAW:raise ValueError("rotation archive capacity")
    return raw

def read_snapshot(path):
    return json.loads(read_bytes(path))

def write_snapshot(path,raw):
    if not 0<len(raw)<=MAX_RAW:raise ValueError("rotation archive capacity")
    json.loads(raw)
    target=path.with_suffix(".json.gz")
    stamp=target.with_suffix(".gz.sha256")
    if path.exists() or target.exists() or stamp.exists():
        raise ValueError("rotation archive already exists")
    packed=gzip.compress(raw,compresslevel=9,mtime=0)
    # A verified compressed representation is published only when it saves
    # actual active payload bytes; do not remove or rewrite any old observation.
    digest=hashlib.sha256(raw).hexdigest()
    use_packed=len(packed)+65<len(raw)*.75
    with tempfile.TemporaryDirectory(dir=path.parent) as tmp:
        folder=Path(tmp)
        if use_packed:
            candidate=folder/target.name
            candidate.write_bytes(packed)
            seal=candidate.with_suffix(".gz.sha256")
            seal.write_text(digest+"\n")
            if read_bytes(candidate)!=raw:raise ValueError("rotation archive roundtrip")
            # Workflow lock serializes publishers; no overwrite of old evidence.
            os.link(seal,stamp)
            os.link(candidate,target)
            stored=len(packed)+65
        else:
            candidate=folder/path.name
            candidate.write_bytes(raw)
            os.link(candidate,path)
            stored=len(raw)
    print("ROTATION_STORAGE",{"raw_bytes":len(raw),"stored_bytes":stored,"sha256":digest,"compressed":use_packed})
    return stored
