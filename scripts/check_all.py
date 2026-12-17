"""V4.1 single entry for validation, rendering and delivery."""
import argparse, json, os, subprocess, sys, re
from pathlib import Path
from rules import read, clean, save, digest, VERSION
from render import render, identity
from delivery import publish
from conversion import audit

HERE=Path(__file__).resolve().parent

def pick_data(target):
    if target.is_file():
        return target.resolve()
    candidates=[f for f in target.glob("*.json") if f.name=="draft.json" or f.name.endswith("_listing.json") or "_文案数据_" in f.name]
    if len(candidates)!=1:
        raise ValueError("找不到唯一文案数据，请指定 JSON 文件")
    return candidates[0].resolve()

def gate(script,path):
    r=subprocess.run([sys.executable,"-B",str(HERE/(script+".py")),str(path)],capture_output=True,
                     encoding="utf-8",env=os.environ|{"PYTHONIOENCODING":"utf-8"},timeout=90)
    if r.returncode or re.findall(r"(?m)^RESULT: (\w+)\s*$",r.stdout)!=["PASS"]:
        print(r.stdout,r.stderr)
        return False
    for line in r.stdout.splitlines():
        if "WARN" in line:
            print(line.strip())
    return True

def verify(out,files):
    for name,data in files.items():
        file=out/name
        if not file.is_file() or file.is_symlink() or file.read_bytes()!=data:
            raise ValueError("缺失或与文案源不一致 "+str(file))
        if "_广告建议_" in name and not gate("check_ads_naming",file):
            raise ValueError("广告校验失败")

def sources(target):
    if target.is_dir() and (target/"batch.json").exists():
        batch=read(target/"batch.json")
        if batch.get("blocked"):
            raise ValueError("存在未解决的 ASIN 匹配冲突")
        inputs=[]
        for asin in batch["products"]:
            if not re.fullmatch("[A-Z0-9]{10}",asin):
                raise ValueError("非法 ASIN")
            path=pick_data(target/asin)
            p=read(path)["product"]
            key="|".join([p["site"],p["store"],p.get("parent","")])
            groups=[k for k,children in batch["families"].items() if asin in children]
            if p["asin"]!=asin or (groups and groups!=[key]) or (p.get("parent") and p["parent"]!=asin and groups!=[key]):
                raise ValueError("父子关系或商品身份发生变化，请重新核对")
            inputs.append(path)
        if not inputs or len(set(inputs))!=len(inputs):
            raise ValueError("空批次或重复记录")
        return inputs
    return [pick_data(target)]

def run(a):
    batch=[]
    failed=[]
    for path in sources(a.target):
        stamp=digest(path)
        d=read(path)
        if a.action=="review":
            found=audit(d)
            print(d.get("product",{}).get("asin",path.name),path)
            for level,code,msg in found:
                print(level,code,msg)
            if any(level=="ERROR" for level,_,_ in found):
                failed.append(str(path))
            continue
        if a.action=="clean":
            kw,removed=clean(d)
            print(path.name,kw,len(kw.encode()),removed)
            if a.save_clean and removed:
                d["listing"]["search_terms"]=kw
                save(path.with_name(path.stem+".clean.json"),d)
            continue
        print("审核",d.get("product",{}).get("asin",path.name),path)
        ok=[gate(x,path) for x in ("check_listing","check_ai_readiness")]
        if not all(ok) or digest(path)!=stamp:
            failed.append(str(path))
            continue
        if a.action=="audit":
            continue
        files=render(d,a.scope,a.ads,a.date)
        dest=a.out/identity(d)
        if dest.resolve().parent!=a.out.resolve() or dest.is_symlink():
            raise ValueError("非法交付目录")
        batch.append((d,dest,files))
    if failed:
        raise ValueError("以下文案需补核，本批未写入："+", ".join(failed))
    for d,dest,files in batch:
        manifest=a.out/".v4"/(dest.name+"_"+a.date+".json")
        expected={"version":VERSION,"files":list(files),"ads":a.ads,"scope":a.scope}
        if manifest.exists() and read(manifest)!=expected:
            raise ValueError("交付范围与生成时不一致，请核对 --ads 和 --scope")
        if a.action!="build" and not manifest.is_file():
            raise ValueError("缺少本地交付清单，请重新 build")
        if a.action=="build":
            dest.mkdir(parents=True,exist_ok=True)
            for name,data in files.items():
                if not (dest/name).exists():
                    with (dest/name).open("xb") as f:
                        f.write(data)
        verify(dest,files)
        if a.action=="build":
            save(manifest,expected)
        print("核验通过",dest,*files)
    if a.action=="deliver":
        if not a.commit:
            print("预检完成，未写入共享盘或登记表")
        else:
            cfg=read(a.config)
            for d,dest,files in batch:
                publish(cfg,d,files,a.date)
    print("V"+VERSION,a.action,"PASS")

def main():
    p=argparse.ArgumentParser(description=__doc__)
    p.add_argument("action",choices=["clean","review","audit","build","check","deliver"])
    p.add_argument("target",type=Path,help="具体 JSON、单品目录或含 batch.json 的批次")
    p.add_argument("--scope",choices=("listing","full"),default="listing")
    p.add_argument("--ads",action="store_true")
    p.add_argument("--date")
    p.add_argument("--out",type=Path)
    p.add_argument("--config",type=Path,default=Path("amazon-ops-v4.local.json"))
    p.add_argument("--commit",action="store_true")
    p.add_argument("--save-clean",action="store_true")
    a=p.parse_args()
    if a.action in ("build","check","deliver") and not (a.date and a.out):
        p.error("需要 --date YYYYMMDD --out 交付根目录")
    if a.commit and a.action!="deliver":
        p.error("仅 deliver 接受 --commit")
    try:
        run(a)
    except Exception as e:
        print("V"+VERSION,"FAIL",str(e),file=sys.stderr)
        return 1
    return 0

if __name__=="__main__":
    raise SystemExit(main())
