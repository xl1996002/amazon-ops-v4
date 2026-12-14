"""Idempotent delivery. Called only after all release gates succeed."""
import subprocess, json, csv, io, re, hashlib
from pathlib import Path
from render import identity
from rules import digest

HEADER="交付日期,ASIN,SKU,中文名称,OP,交付物文档文件夹地址,站点,形态,文件数,主交付物,备注,店铺名".split(",")

def cli(cfg,cmd,*args):
    if cfg["sheet_name"]!="codex" or not cfg["sheet_id"]:
        raise ValueError("仅支持已确认的 codex 工作表")
    proc=subprocess.run([cfg["dws"],"sheet",cmd,"--node",cfg["node"],"--sheet-id",cfg["sheet_id"],*args,"--format","json"],
                        capture_output=True,encoding="utf8",timeout=90)
    if proc.returncode:
        raise RuntimeError("DWS "+cmd+" 执行失败，检查授权或重新回读")
    r=json.loads(proc.stdout)
    if r.get("success") is not True or r.get("hasMore") or r.get("truncationReasons"):
        raise RuntimeError("钉钉返回失败或数据截断，停止写入")
    return r

def entries(cfg):
    r=cli(cfg,"csv-get","--range","A1:L"+str(cfg.get("row_limit",1000)))
    rows=list(csv.reader(io.StringIO(re.sub(r"(?m)^\[row=\d+\] *","",r["csv"]))))
    if (not rows or rows[0]!=HEADER or len(rows)!=len(r["rowIndices"])
        or any(len(row)>12 for row in rows)
        or any(i>=cfg.get("row_limit",1000) and any(row) for i,row in zip(r["rowIndices"],rows))):
        raise ValueError("表头变化、登记区域已满或读取不完整")
    return [(row+[""]*12)[:12] for row in rows[1:] if any(row)]

def record(cfg,d,files,date,folder):
    p=d["product"]
    kind="全套" if any("_全部_" in x for x in files) else "刊登页"
    if any("_广告建议_" in x for x in files):
        kind+="+广告建议"
    row=["/".join((date[:4],date[4:6],date[6:])),p["asin"],p["sku"],p["name"],p.get("op",""),str(folder),
         "GB(UK)" if p["site"] in ("UK","GB") else p["site"],kind,str(len(files)),"、".join(files),d.get("note",""),p["store"]]
    if any(x.lstrip().startswith(("=","+","-","@")) or "\n" in x or "\r" in x for x in row):
        raise ValueError("登记字段包含公式前缀或换行")
    return row

def existing(rows,row):
    hits=[x for x in rows if all(x[i]==row[i] for i in (1,9,11))]
    if not hits:
        return False
    if len(hits)!=1 or hits[0][1:]!=row[1:]:
        raise ValueError("钉钉记录冲突，保留原表待核对")
    return True

def publish(cfg,d,files,date):
    root=Path(cfg["share"])
    if not root.is_dir():
        raise FileNotFoundError("共享根目录不可用")
    folder=root/identity(d)
    if folder.resolve().parent!=root.resolve():
        raise ValueError("目录越界")
    row=record(cfg,d,files,date,folder)
    folder.mkdir(exist_ok=True)
    for name,data in files.items():
        path=folder/name
        if path.is_symlink() or path.resolve().parent!=folder.resolve():
            raise ValueError("文件越界")
        if not path.exists():
            with path.open("xb") as f:
                f.write(data)
        if digest(path)!=hashlib.sha256(data).hexdigest():
            raise ValueError("已有同名不同内容或校验失败，未覆盖 "+str(path))
    print("共享盘已核验",folder,flush=True)
    if not existing(entries(cfg),row):
        cli(cfg,"append","--values",json.dumps([row],ensure_ascii=False))
        if not existing(entries(cfg),row):
            raise RuntimeError("共享盘已交付，钉钉回读未通过")
    print("codex 已核验",row[1])
