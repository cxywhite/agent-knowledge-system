"""Observe native quarantine verification on retained real-data recovery output."""
from argparse import ArgumentParser
import hashlib
import json
from pathlib import Path
import subprocess
import sys

ROOT=Path(__file__).resolve().parents[1]


def digest(raw):
    return hashlib.sha256(raw).hexdigest()


def tree(path):
    return {p.relative_to(path).as_posix():digest(p.read_bytes()) for p in path.rglob("*") if p.is_file()}


def main():
    assert sys.flags.isolated and sys.dont_write_bytecode and __debug__
    parser=ArgumentParser()
    parser.add_argument("--restored",type=Path,required=True)
    parser.add_argument("--output",type=Path,required=True)
    args=parser.parse_args()
    source,out=args.restored.resolve(),args.output.resolve()
    assert (source/"quarantine/restore.json").is_file()
    assert not out.exists() and not out.is_relative_to(ROOT) and not out.is_relative_to(source)
    frozen=tree(source)
    out.mkdir()
    calls=[]

    def save(path,value):
        raw=(json.dumps(value,ensure_ascii=False,indent=2)+"\n").encode()
        with path.open("xb") as f:f.write(raw)
        assert path.read_bytes()==raw

    def call(label,command,target,accepted):
        before=tree(target)
        p=subprocess.run([sys.executable,"-I","-X","utf8","-B",str(ROOT/"kb.py"),command,str(target)],capture_output=True,cwd=ROOT)
        row=dict(command=command,target=str(target),exit_code=p.returncode,stdout=p.stdout.decode(),stderr=p.stderr.decode())
        save(out/(label+".json"),row)
        assert tree(target)==before and not p.stderr and p.returncode==accepted
        value=json.loads(p.stdout)
        calls.append(dict(label=label,exit_code=p.returncode,state=value.get("error","verified")))
        return value

    valid=call("valid-copy","verify-restored",source,0)["result"]
    assert valid["verified"] and valid["writes"]==0 and not valid["activated"]
    # A quarantine includes a notice; ordinary package verification remains strict.
    assert call("package-rejects-quarantine","verify-recovery",source/"quarantine",2)["error"]=="integrity_error"
    files={name:(source/name).read_bytes() for name in frozen}
    manifest=json.loads(files["quarantine/manifest.json"])
    body=next(r["path"] for r in manifest["files"] if r["path"].startswith("store/objects/") and r["size"]>0)
    for label in ("missing-notice","wrong-notice","changed-object","extra-file"):
        clone=out/label
        clone.mkdir()
        planned=dict(files)
        if label=="missing-notice":
            planned={name:raw for name,raw in planned.items() if name!="quarantine/restore.json"}
        elif label=="wrong-notice":
            notice=json.loads(planned["quarantine/restore.json"])
            notice["manifest_digest"]="0"*64
            planned["quarantine/restore.json"]=json.dumps(notice).encode()
        elif label=="changed-object":
            key="quarantine/"+body
            original=planned[key]
            planned[key]=bytes([original[0]^1])+original[1:]
        else:
            planned["quarantine/unexpected-observation.txt"]=b"Labeled inventory rejection control; no source fact.\n"
        for name,raw in planned.items():
            path=clone/name
            path.parent.mkdir(parents=True,exist_ok=True)
            with path.open("xb") as f:f.write(raw)
            assert path.read_bytes()==raw
        assert call(label,"verify-restored",clone,2)["error"]=="integrity_error"
    assert tree(source)==frozen
    result=dict(state="passed",source_files_unchanged=True,verification_writes=0,
        valid_file_count=valid["file_count"],calls=calls,
        controls="Fresh corruption copies of retained real recovery output; originals preserved; no business facts invented",
        not_exercised=["default capacity","concurrent hostile mutation","all ACL combinations"])
    save(out/"acceptance.json",result)
    print(json.dumps(result))


if __name__=="__main__":
    main()
