"""Shared conventions. No writes and no network on import."""
import hashlib, html, json, re, unicodedata
from pathlib import Path

VERSION = "4.0"
ASIN = re.compile(r"[A-Z0-9]{10}")
def read(path):
    return json.loads(Path(path).read_text(encoding="utf-8-sig"))

def save(path, data):
    path = Path(path)
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(data, ensure_ascii=False, indent=2, allow_nan=False, default=str), encoding="utf-8")

def digest(path):
    with Path(path).open("rb") as f:
        return hashlib.file_digest(f, "sha256").hexdigest()

def norm(text):
    return " ".join(re.findall(r"[^\W_]+", unicodedata.normalize("NFKC", str(text or "")).casefold()))

def stem(t):
    irregular={"calves":"calf","shelves":"shelf","knives":"knife","feet":"foot","children":"child","teeth":"tooth","leaves":"leaf"}
    if t in irregular:
        return irregular[t]
    if len(t) > 4 and t.endswith("ies"):
        return t[:-3]+"y"
    if t.endswith(("ches","shes","xes","sses","zes")):
        return t[:-2]
    if len(t)>3 and t.endswith("s") and not t.endswith(("ss","us","is","ness","ics","ous")):
        return t[:-1]
    return t

def front(l):
    return "\n".join([l.get("title",""),l.get("item_highlights",""),*l.get("bullets",[]),l.get("description_plain","")])

def limit(d):
    cap = int(d.get("keyword_max_bytes",249))
    if cap < 1:
        raise ValueError("keyword_max_bytes 必须为正")
    return min(249,cap) if d.get("site","").upper() in ("UK","GB") else cap

def clean(d):
    l = d["listing"]
    blocked = {stem(t) for t in norm(front(l)).split()}
    brands = {stem(t) for b in d.get("brand_forbidden",[]) for t in norm(b).split()}
    chosen, removed, seen = [], [], set()
    for t in norm(l.get("search_terms","")).split():
        s = stem(t)
        reason = ("前台已覆盖" if s in blocked else "重复" if s in seen else "品牌或 ASIN"
                  if s in brands or re.fullmatch("b0[a-z0-9]{8}",t) else "字节超限"
                  if len(" ".join(chosen+[t]).encode())>limit(d) else "")
        if reason:
            removed.append([t,reason])
        else:
            chosen.append(t)
            seen.add(s)
    return " ".join(chosen), removed

def fields(d, rep):
    l = d["listing"]
    if not d.get("site"):
        rep.err("SITE","站点","缺少站点")
    if not any(isinstance(words,list) and any(norm(w) for w in words) for words in (d.get("allocation") or {}).values()):
        rep.err("ALLOCATION","词表","缺少关键词分配")
    for k in ("title","item_highlights","description_plain","description_html","search_terms"):
        if not isinstance(l.get(k),str) or not l[k].strip():
            rep.err("REQUIRED", k, "字段为空")
    if len(l.get("bullets",[]))!=5 or not all(isinstance(b,str) and b.strip() for b in l["bullets"]):
        rep.err("REQUIRED","bullets","需要五条非空内容")
    for k in ("core","long_tail"):
        words=d.get("keywords",{}).get(k,[])
        if not isinstance(words,list) or not words or not all(isinstance(x,str) and norm(x) for x in words):
            rep.err("KEYWORDS",k,"缺少真实关键词或调研待补")
    h = html.unescape(re.sub(r"<[^>]+>","",re.sub(r"<br\s*/?>|</(?:p|li|div)>"," ",l.get("description_html",""),flags=re.I)))
    if h.split()!=l.get("description_plain","").split():
        rep.err("DESC_TEXT","描述","HTML 与纯文本正文不一致")
    st = l.get("search_terms","")
    _, removed = clean(d)
    if removed:
        rep.err("ST_CONFLICT","Generic Keyword","，".join(t+" "+why for t,why in removed))
    if not re.fullmatch(r"[^\W_]+(?: [^\W_]+)*",st):
        rep.err("ST_FORMAT","Generic Keyword","仅允许单空格分隔词语")

def facts(d, rep):
    l = d["listing"]
    content = front(l)+"\n"+l.get("search_terms","")+"\n"+"\n".join(map(str,d.get("ai_readiness",{}).get("attributes",{}).values()))
    content += "\n" + "\n".join(str(m.get("copy","")) for m in d.get("modules",[]))
    fs = d.get("facts",[])
    if not fs:
        rep.err("FACTS","商品","缺少产品事实表")
    seen, approved = set(), []
    for f in fs:
        k, v = str(f.get("key","")).strip(), str(f.get("value","")).strip()
        if not k or k in seen or not norm(v) or not f.get("source") or not str(f["source"]).strip() or f.get("value") is None:
            rep.err("FACT_SCHEMA",k,"缺字段、重复事实或缺少来源")
        seen.add(k)
        status = f.get("status")
        if status=="confirmed":
            approved.append(v)
            if f.get("alternatives") and not str(f.get("resolution","")).strip():
                rep.err("FACT_RESOLUTION",k,"冲突值未记录裁定依据")
        elif status not in ("pending","conflict"):
            rep.err("FACT_STATUS",k,"未知状态")
        elif f.get("required") or status=="conflict":
            rep.err("FACT_BLOCK",k,"必填信息待确认或冲突未解决")
        for x in list(f.get("alternatives",[]))+([v] if status!="confirmed" else []):
            if norm(x) and " "+norm(x)+" " in " "+norm(content)+" ":
                rep.err("FACT_REJECTED",k,"检测到未确认或已废弃值 "+str(x))
    if not approved:
        rep.err("NO_PROOF","商品","未提供任何已确认事实")
    def quantities(t):
        return {re.sub(r"\s+","",m).replace(",",".") for m in re.findall(
            r"(?<![\d.,])\d+(?:[.,]\d+)?(?:\s*(?:mm|cm|km|kg|mg|ml|ft|oz|lbs?|inches|pcs|pack|pieces?|stück|m|g|l|w|v|%)(?![a-z]))?",t.casefold())}
    missing = quantities(content)-quantities("\n".join(approved))
    if missing:
        rep.err("FACT_NUMBER","商品","缺少对应依据的数字或单位 "+", ".join(sorted(missing)))
    for i,b in enumerate(l.get("bullets",[]),1):
        if not any(norm(v) and " "+norm(v)+" " in " "+norm(b)+" " for v in approved):
            rep.err("BULLET_PROOF",str(i),"五点未引用可核对的已确认事实短语")
