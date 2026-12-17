"""Read-only workbook matching and SKU-specific photo inventory."""
import re, argparse, json
from pathlib import Path
from zipfile import ZipFile
from conversion import template
from rules import ASIN, read, save, digest, VERSION

def val(x):
    return "" if x is None else str(x).strip()

def rows(path, key, ids, families=None):
    import openpyxl
    if not path.is_file():
        raise FileNotFoundError(path)
    if key=="asin":
        with ZipFile(path) as z:
            if not any(any(i.encode() in b for i in ids) for b in
                       (z.read(n).upper() for n in z.namelist() if n=="xl/sharedStrings.xml" or n.startswith("xl/worksheets/sheet"))):
                return
    w=openpyxl.load_workbook(path,read_only=True,data_only=True)
    try:
        for s in w:
            s.reset_dimensions()
            head=None
            for i,r in enumerate(s.values,1):
                if head is None:
                    cols=[val(x).casefold() for x in r]
                    if key in cols:
                        head=cols
                        pos=cols.index(key)
                    elif i>=30:
                        break
                    continue
                if families is not None and len(r)>pos and "父asin" in head:
                    def field(k):
                        j=head.index(k) if k in head else len(r)
                        return val(r[j]) if j<len(r) else ""
                    parent,child=field("父asin").upper(),val(r[pos]).upper()
                    if ASIN.fullmatch(parent) and ASIN.fullmatch(child) and child!=parent:
                        group=(field("店铺"),field("站点").upper(),parent)
                        families.setdefault(group,{}).setdefault(child,dict(asin=child,
                            name=field("商品名称"),price=field("价格"),title=field("title")))
                if len(r)>pos and val(r[pos]).upper() in ids:
                    yield {k:val(x) for k,x in zip(head,r) if k}|{"_source":f"{path}#{s.title}!{i}"}
    finally:
        w.close()

def spec_rows(path,ids):
    """Handle both flat tables and repeated label/value column pairs."""
    import openpyxl
    w=openpyxl.load_workbook(path,read_only=True,data_only=True)
    try:
        for s in w:
            s.reset_dimensions()
            pairs={}
            head=None
            for i,row in enumerate(s.values,1):
                cells=list(map(val,row))
                keys=[x.casefold() for x in cells]
                markers=[j for j,x in enumerate(keys) if x in ("sku","子代码","子sku","产品sku")]
                if markers:
                    if any(j+1<len(cells) and cells[j+1].upper() in ids for j in markers) or len(markers)>1 or pairs:
                        for j in markers:
                            if j in pairs:
                                yield pairs.pop(j)
                            if j+1<len(cells) and cells[j+1].upper() in ids:
                                pairs[j]={"sku":cells[j+1].upper(),"_source":f"{path}#{s.title}!R{i}C{j+2}"}
                        continue
                    if not pairs:
                        head=keys
                        pos=markers[0]
                        continue
                if head and pos<len(cells) and cells[pos].upper() in ids:
                    yield dict(zip(head,cells))|{"sku":cells[pos].upper(),"_source":f"{path}#{s.title}!{i}"}
                for j,rec in pairs.items():
                    if j+1<len(cells) and cells[j] and cells[j+1]:
                        key=cells[j]
                        rec[key if key not in rec else key+"@"+str(i)]=cells[j+1]
            yield from pairs.values()
    finally:
        w.close()

def photos(root, base, sku):
    if not root or not base or not sku:
        return []
    def matches(p,code):
        return p.is_dir() and re.match(re.escape(code)+r"(?:$|[_ -])",p.name,re.I)
    found=[]
    for parent in Path(root).iterdir():
        if not matches(parent,base):
            continue
        for sub in parent.iterdir():
            if matches(sub,sku):
                for f in sorted(sub.rglob("*")):
                    if f.is_file() and f.suffix.lower() in (".jpg",".jpeg",".png",".webp"):
                        found.append({"path":str(f),"sha256":digest(f)})
    return found

def collect(a,cfg):
    site="UK" if a.site.upper()=="GB" else a.site.upper()
    ids=list(dict.fromkeys(i.upper() for i in a.asins))
    if not all(ASIN.fullmatch(i) for i in ids):
        raise ValueError("ASIN 格式错误")
    folder=Path(cfg["downloads"]) if cfg.get("downloads") else None
    exports=a.export or sorted((p for p in folder.rglob("*AmazonListing*.xlsx") if not p.name.startswith("~")),key=lambda p:p.stat().st_mtime,reverse=True)
    if not exports:
        raise ValueError("没有找到导出表")
    channels=[a.channel] if a.channel else sorted(folder.glob("商品销售渠道管理_*.xlsx"),reverse=True)[:1] if folder else []
    markets=("UK","GB") if site=="UK" else (site,)
    candidates={i:[] for i in ids}
    warnings=[]
    for path in exports:
        siblings={}
        for r in rows(path,"asin",ids,siblings):
            store=r.get("店铺","")
            region=r.get("站点","").upper()
            market=re.search(r"[(（]([A-Z]{2})[)）]",store.upper())
            if (market and market[1] not in markets) or (not market and region not in markets) or (a.store and store!=a.store):
                continue
            code=r.get("listing","")
            sku=re.sub(r"\[1\]$","",code).strip()
            candidates[r["asin"].upper()].append(dict(sku=sku,raw=code,name=r.get("商品名称",""),store=store,
                parent=r.get("父asin","").upper(),base=r.get("母代码",""),brand=r.get("brand",""),source=r["_source"],
                _family=siblings.setdefault((store,region,r.get("父asin","").upper()),{}),
                previous={k:r.get(k,"") for k in ["title","descriptions","库存","价格","7天日均销量"]+["bullet point "+str(n) for n in range(1,6)]}))
    for asin, options in candidates.items():
        for item in options:
            item["siblings"]=[s for key,s in item.pop("_family").items() if key!=asin]
    skus={r["sku"].upper() for records in candidates.values() for r in records if r["sku"]}
    channel, specs={},{}
    for f in channels:
        for r in rows(f,"sku",skus):
            if r.get("销售平台","").lower()=="amazon" and r.get("销售站点","").upper() in markets:
                channel.setdefault(r["sku"].upper(),[]).append({k:r.get(k,"") for k in ("运营开发人名称","可销售库存","销售等级","停购原因","销售模式","_source")})
    spec_files=a.spec or (list(folder.glob("*SPEC*.xlsx")) if folder else [])
    for f in spec_files:
        if not f.name.startswith("~"):
            for r in spec_rows(f,skus):
                specs.setdefault(r["sku"].upper(),[]).append(r)
    products,blocked,families=[],{},{}
    for asin,options in candidates.items():
        identities={(r["sku"],r["name"],r["store"],r["parent"],r["base"],r["brand"]) for r in options}
        if len(identities)!=1 or not re.fullmatch(r"[\w.-]+",options[0]["sku"]) or not options[0]["name"] or not options[0]["store"]:
            blocked[asin]=options
            continue
        v=options[0]
        sku=v["sku"].upper()
        ch=channel.get(sku,[])
        ops={x["运营开发人名称"] for x in ch if x["运营开发人名称"]}
        if len(ops)>1:
            warnings.append(asin+" OP 冲突，留空待核")
        try:
            images=photos(a.design or cfg.get("design"),v["base"],v["sku"]) if not a.no_images else []
        except OSError as e:
            warnings.append(asin+" 图片目录读取失败 "+str(e))
            images=[]
        product=dict(asin=asin,site=site,op=next(iter(ops)) if len(ops)==1 else "",**v)
        products.append({"version":VERSION,"site":site,"product":product,"channel":ch,"spec":specs.get(sku,[]),
                         "images":images,"brand_forbidden":[v["brand"]] if v["brand"] else [],"facts":[],
                         "listing":{},"keywords":{},"ai_readiness":{},"other_records":options[1:]})
        products[-1]["conversion"]=template(products[-1])
        if ASIN.fullmatch(v["parent"]) and v["parent"]!=asin:
            group="|".join([site,v["store"],v["parent"]])
            families.setdefault(group,[]).append(asin)
        if not images or sku not in specs:
            warnings.append(asin+f" 匹配图片 {len(images)} 张，SPEC {len(specs.get(sku,[]))} 行，缺项需补证")
    return {"version":VERSION,"families":families,"products":products,"blocked":blocked,"warnings":warnings}

def main():
    p=argparse.ArgumentParser()
    p.add_argument("asins",nargs="+")
    p.add_argument("--site",required=True)
    p.add_argument("--store")
    p.add_argument("--config",type=Path,default=Path("amazon-ops-v4.local.json"))
    for k in ("export","spec"):
        p.add_argument("--"+k,type=Path,action="append")
    for k in ("channel","design"):
        p.add_argument("--"+k,type=Path)
    p.add_argument("--no-images",action="store_true")
    p.add_argument("--out",type=Path,required=True)
    a=p.parse_args()
    if a.out.exists():
        p.error("使用新目录以保留已有编辑")
    result=collect(a,read(a.config) if a.config.is_file() else {})
    for d in result["products"]:
        save(a.out/d["product"]["asin"]/"draft.json",d)
    result["products"]=[d["product"]["asin"] for d in result["products"]]
    save(a.out/"batch.json",result)
    print(json.dumps(result|{"blocked":list(result["blocked"])},ensure_ascii=False))
    return int(bool(result["blocked"]))

if __name__=="__main__":
    raise SystemExit(main())
