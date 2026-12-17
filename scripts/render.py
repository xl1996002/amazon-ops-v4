"""Deterministic self-contained HTML. Fields always rendered as text."""
import json, re
from datetime import datetime
from html import escape
from pathlib import Path
from ads import decision, number, D
from conversion import audit
from rules import ASIN, digest, VERSION, limit

HEAD = """<!doctype html><html lang="zh-CN"><meta charset="utf-8"><meta name="viewport" content="width=device-width,initial-scale=1">
<style>
*{box-sizing:border-box}body{margin:0;background:#f1f5f6;color:#172d40;font:16px/1.65 "Segoe UI","Microsoft YaHei",sans-serif}
main{max-width:980px;margin:auto;padding:4vw 18px}header{padding:30px;border-radius:18px;background:#103e49;color:#fff}
small{color:#91e6d8;letter-spacing:1px}h1{margin:12px 0;font-size:clamp(22px,4vw,34px)}h2{font-size:20px;margin:28px 0 10px}
article{margin:10px 0;background:white;padding:20px;border:1px solid #dbe4e8;border-radius:12px;break-inside:avoid}
b{font-size:14px;color:#25636a}pre{white-space:pre-wrap;overflow-wrap:anywhere;font:inherit;margin:12px 0 0}
button{cursor:pointer;float:right;color:#105553;border:1px solid #9bc7bf;background:#edf8f6;padding:6px 15px;border-radius:7px}
button:focus,button:hover{background:#195862;color:white}header,article{overflow-wrap:anywhere}@media print{button{display:none}}
</style>
<script>async function cp(btn){const el=btn.parentNode.querySelector('pre');try{await navigator.clipboard.writeText(el.textContent);btn.textContent='已复制'}catch{const r=document.createRange();r.selectNodeContents(el);let s=getSelection();s.removeAllRanges();s.addRange(r);btn.textContent=document.execCommand('copy')?'已复制':'请手动复制'}setTimeout(()=>btn.textContent='复制',1800)}</script>"""

def card(label,value):
    return '<article><button onclick="cp(this)">复制</button><b>'+escape(label)+'</b><pre>'+escape(str(value))+'</pre></article>'

def page(d,label,body):
    p=d["product"]
    line=" · ".join([p["asin"],p["sku"],p["store"],p.get("op","")])
    return HEAD+"<title>"+escape(p["asin"]+" "+label)+"</title><main><header><small>AMAZON "+escape(d["site"])+"　 /　 "+label+"　 /　 V"+VERSION+"</small><h1>"+escape(p["name"])+"</h1>"+escape(line)+"</header>"+body+"</main></html>"

def safe(s):
    if not isinstance(s,str) or not s.strip() or s!=s.strip() or s.endswith(".") or re.search(r'[<>:"/\\|?*\x00-\x1f]',s) or s in (".",".."):
        raise ValueError("目录字段无效 "+repr(s))
    return s

def identity(d):
    p=d["product"]
    if not ASIN.fullmatch(p["asin"]) or d["site"]!=p["site"] or not p["store"].strip():
        raise ValueError("商品身份或站点不一致")
    return "+".join(safe(p[k]) for k in ("asin","sku","name"))

def visuals(d):
    modules=d.get("modules",[])
    cap=int(d.get("aplus_limit",0))
    if (not modules and not d.get("aplus_skip_reason","").strip()) or len(modules)>cap:
        raise ValueError("A+ 模块数量超出账户范围")
    images={i["sha256"]:i["path"] for i in d["images"]}
    lines=[] if modules else ["A+ 暂缓　"+d["aplus_skip_reason"]]
    for kind,items in [("主附图",d["pictures"]),("A+",modules)]:
        if kind=="主附图" and not 1<=len(items)<=7:
            raise ValueError("需要主图和最多六张附图")
        for i,item in enumerate(items):
            keys=["layout","prompt","structure","ref","method"]+([] if kind=="主附图" else ["copy","size"])
            if not all(str(item.get(k,"")).strip() for k in keys) or item.get("reviewed") is not True:
                raise ValueError(kind+" 缺少结构复核、尺寸、文案或布局")
            ref=item["ref"]
            if ref not in images or digest(images[ref])!=ref:
                raise ValueError("参考图缺失或发生变化，需要重新核对")
            lines.append(f"## {kind} {i if kind=='主附图' else i+1}\n\n"+"\n\n".join(k+"  "+str(item[k]) for k in keys))
    return "\n\n".join(lines)

def adpage(d):
    ad,p=d["ads"],d["product"]
    if (not ad.get("operator") or (p.get("op") and ad["operator"]!=p["op"]) or ad["site"]!=d["site"]
        or ad["economics"]["asin"]!=p["asin"] or not ad.get("campaigns")):
        raise ValueError("SP 运营、站点、ASIN 或活动信息不完整")
    calc=decision(ad["economics"])
    body="<h2>投放判断 · "+escape(ad["currency"])+"</h2>"+card("利润与库存","\n".join(k+"　"+v for k,v in calc.items()))
    body+=card("计算依据","\n".join(k+"　"+str(v) for k,v in ad["economics"].items()))
    for k,label in [("strategy","阶段与预算"),("stop","止损与复盘")]:
        if not ad.get(k,"").strip():
            raise ValueError("广告缺少"+label)
        body+=card(label,ad[k])
    allowed=calc["建议"]=="可小额测试"
    for c in ad["campaigns"]:
        if c["type"]!="SP" or not c.get("adgroups") or not c["name"].startswith(ad["operator"]+"-"+p["sku"]+"-SP-"):
            raise ValueError("活动必须为对应子 SKU 的 SP 且有广告组")
        budget=number(c.get("budget",0))
        if bool(budget)!=allowed:
            raise ValueError("活动日预算与投放判断不一致，暂停时设为 0")
        body+="<h2>"+escape(c["name"])+"</h2>"+card("日预算 · "+ad["currency"],budget)
        for g in c["adgroups"]:
            bid=number(g.get("bid",0))
            if bool(bid)!=allowed or bid*(1+number(g.get("uplift",0)))>D(calc.get("有效 CPC 上限",0)):
                raise ValueError("竞价含加价后超过上限，暂停时设为 0")
            if c["targeting"]!="auto" and not any(str(x).strip() for x in g.get("keywords",[])+g.get("asins",[])):
                raise ValueError("手动组缺少定向")
            body+=card(g["name"],"\n".join(k+"　"+(" · ".join(map(str,v)) if isinstance(v,list) else str(v)) for k,v in g.items() if k!="name"))
    return page(d,"SP 广告建议",body+'<script type="application/json" id="ads-data">'+json.dumps(ad,ensure_ascii=False).replace("<",r"\u003c")+"</script>")

def render(d,scope,ads,date):
    identity(d)
    datetime.strptime(date,"%Y%m%d")
    if len(date)!=8 or d.get("version")!=VERSION:
        raise ValueError("需要 4.1 数据和八位日期")
    a,l=d["product"]["asin"],d["listing"]
    st=l["search_terms"]
    findings=audit(d)
    if any(level=="ERROR" for level,_,_ in findings):
        raise ValueError("购买决策审核未通过，请先执行 review")
    c=d["conversion"]
    notes=[c["category"]+" · "+c["intent"]["main"]+" · "+c["intent"]["buyer"],
           "选择理由　"+c["comparison"]["reason"]]
    if c.get("choice"):
        notes.append("变体选择　"+c["choice"])
    notes.extend("P"+str(x["priority"])+"　"+x["need"] for x in sorted(c["decisions"],key=lambda x:x["priority"]))
    notes.extend([label+"　"+c["review"][k] for k,label in
                  [("objection","购买疑虑"),("response","页面回应"),("verify","上线复核")]])
    notes.extend("需复核　"+msg for _,_,msg in findings)
    body='<article><b>内部选购审核 · 勿上传</b><pre>'+escape("\n".join(notes))+'</pre></article>'
    body+="<h2>刊登字段</h2>"+card("Title",l["title"])+card("Item Highlights",l["item_highlights"])
    body+="".join(card(f"Bullet Point {i}",b) for i,b in enumerate(l["bullets"],1))
    body+=card("Product Description",l["description_plain"])+card("HTML · 内部排版",l["description_html"])
    body+=card(f"Generic Keyword　{len(st.split())} 词 · {len(st.encode())}/{limit(d)} UTF-8 字节",st)
    body+="<h2>属性与变体</h2>"+"".join(card(k,v) for k,v in d["ai_readiness"]["attributes"].items())
    if d.get("translation"):
        body+=card("中文核对",d["translation"])
    pending=[f["key"] for f in d["facts"] if f["status"]=="pending"]
    if pending:
        body+=card("内部待核 · 勿上传","、".join(pending))
    files={f"{a}_刊登页_{date}.html":page(d,"刊登页",body)}
    if scope=="full":
        if not d.get("translation","").strip() or not d.get("report","").strip():
            raise ValueError("全套交付缺少中文译文或运营报告")
        visual=visuals(d)
        files[f"{a}_图文提示词_{date}.md"]=visual
        files[f"{a}_全部_{date}.html"]=page(d,"完整交付",body+card("运营报告",d["report"])+card("设计任务",visual))
    if ads:
        files[f"{a}_广告建议_{date}.html"]=adpage(d)
    return {k:v.encode("utf-8") for k,v in files.items()}
