"""Treat pg_dump as untrusted data. Never run SQL from the dump."""
import os, hashlib, json, re, shutil, subprocess as sp
from pathlib import Path
import pyarrow as pa
import pyarrow.parquet as pq

SOURCE = "bryceweiner/fly-trader-seed"
REV = "90e6f020d2d16ba28d6e1aeb7ebdd889f43ebb07"
FILE = "fly_trader_core.dump"
ROOT = Path("data")
PG = os.environ.get("PG_RESTORE","pg_restore")
EXPECTED = "f2e7f0f8d5b80c6d57e3a2053c5e2ee8e6be4106a959481e375d8154b4d43cfa"
CURL = ["curl","-fsSL","--retry","3","--max-time","420","--proto","=https"]
def manifest(name, obj):
    (ROOT / (name+".json")).write_text(json.dumps(obj,indent=2,default=str))

def download():
    api="https://huggingface.co/api/datasets/"+SOURCE
    meta=json.loads(sp.check_output(CURL+[api+"/revision/"+REV+"?blobs=true"]))
    assert meta["sha"] == REV and not meta["private"] and meta["cardData"]["license"]=="mit"
    item=next(f for f in meta["siblings"] if f["rfilename"]==FILE)
    if "lfs" not in item:
        item=next(f for f in json.loads(sp.check_output(CURL+[api+"/tree/"+REV])) if f["path"]==FILE)
    digest=item["lfs"].get("sha256") or item["lfs"]["oid"]
    size=item["size"]
    assert digest==EXPECTED and size==2293529251 and shutil.disk_usage(".").free>size+4e9
    print("MIT",REV,size,digest,PG)
    sp.check_call(CURL+["-o",FILE,f"https://huggingface.co/datasets/{SOURCE}/resolve/{REV}/{FILE}?download=true"])
    with open(FILE,"rb") as f:
        assert f.read(5)==b"PGDMP" and Path(FILE).stat().st_size==size
        f.seek(0)
        assert hashlib.file_digest(f,"sha256").hexdigest()==digest
    toc=sp.check_output([PG,"-l",FILE],text=True)
    names=re.findall(r"TABLE DATA public (\w+)",toc)
    print("Verified archive",names[:60])
    assert {"pump_minutes","corpus_tokens"}<=set(names)
    schema=sp.check_output([PG,"-s","-f","-",FILE],text=True)
    tables=dict(re.findall(r"CREATE TABLE public\.(\w+) \(\n(.*?)\n\);",schema,re.S))
    manifest("archive",dict(source=SOURCE,revision=REV,license="mit",size=size,sha256=digest,tables=names,schema=tables))
    for table in ["pump_minutes","corpus_tokens","pump_pools","replay_hours"]:
        print(table,tables.get(table,"")[:2300])

def copy(table,pilot=False,keep=None):
    p=sp.Popen([PG,"-a","-t",table,"-f","-",FILE],stdout=sp.PIPE)
    n=part=0
    folder=ROOT/table
    folder.mkdir(exist_ok=True)
    with p:
        for line in p.stdout:
            m=re.fullmatch(rb"COPY public\."+table.encode()+rb" \((.+)\) FROM stdin;\s*",line)
            if m: break
        else: raise ValueError("No COPY "+table)
        cols=[x.strip('"') for x in m[1].decode().split(", ")]
        take=[cols.index(k) for k in keep] if keep else None
        width=len(cols)
        if keep: cols=keep
        rows=[]
        def flush():
            nonlocal part
            t=pa.Table.from_arrays([pa.array([None if v==b'\\N' else v for v in c],type=pa.binary()) for c in zip(*rows)],names=cols)
            path=Path("out/sample.parquet") if pilot else folder/f"batch-{part:05d}.parquet"
            pq.write_table(t,path,compression="zstd")
            assert pq.ParquetFile(path).metadata.num_rows==len(rows)
            if pilot:
                assert pq.read_table(path).equals(t)
                print("Pilot verified",cols,rows[0][:30])
            rows.clear()
            part+=1
        for line in p.stdout:
            if line==b'\\.\n': break
            row=line.rstrip(b"\n").split(b"\t")
            assert len(row)==width
            if take: row=[row[i] for i in take]
            rows.append(row)
            n+=1
            if pilot and n==5000:
                p.terminate()
                flush()
                return n
            if len(rows)==65000:
                flush()
                if part%20==0: print(table,n)
        else: raise ValueError("Truncated COPY")
        if rows: flush()
        assert not p.stdout.read().count(b"COPY public.") and p.wait()==0 and (n>0 or os.environ.get("EXTRA"))
    print("Finished",table,n,part)
    return n

if __name__=="__main__":
    ROOT.mkdir(exist_ok=True)
    Path("out").mkdir(exist_ok=True)
    download()
    assert copy("pump_minutes",True)==5000
    if os.environ.get("EXTRA"):
        extra={"token_stats":copy("token_stats",keep=["mint","ts","mcap","liquidity_usd","holder_count"]),
               "replay_hours":copy("replay_hours"),"mature_days":copy("mature_days")}
        manifest("extra",extra)
        Path(FILE).unlink()
        raise SystemExit
    counts={t:copy(t) for t in ("corpus_tokens","pump_minutes")}
    manifest("counts",counts)
    Path(FILE).unlink()
