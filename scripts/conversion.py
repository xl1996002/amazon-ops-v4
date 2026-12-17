"""Purchase decision checks for listing drafts. No network or file writes."""
import re
from decimal import Decimal, InvalidOperation
from rules import norm

# Stable decision keys. Values and evidence come only from the current SKU.
PROFILES = {
    "purifier": {"capacity": "颗粒物 CADR 或经核实的净化能力与条件",
                 "coverage": "适用面积与测试条件", "filter": "滤芯规格及更换方式"},
    "playmat": {"open_size": "展开尺寸", "thickness": "单层厚度", "material": "实际面层与芯材"},
    "custom": {}
}
AROMA = ["diffuser", "aroma", "aromatherapy", "duftspender", "duftfunktion", "aromadiffusor"]
EMPTY = {"", "待核", "待填", "待补", "待确认", "未知", "无", "todo", "none", "n a", "unknown", "tbd"}


def present(x):
    return isinstance(x, str) and norm(x) not in EMPTY


def contains(text, term):
    return bool(norm(term)) and " "+norm(term)+" " in " "+norm(text)+" "


def detect(d):
    p = d.get("product", {})
    text = norm(" ".join([p.get("name", ""), d.get("listing", {}).get("title", ""),
                          p.get("previous", {}).get("title", "").split("|")[0]]))
    bundled = re.search(r"(?:air purifier|luftreiniger) (?:\w+ ){0,4}(?:with|mit|includes)\b|净化器含", text)
    if not bundled and re.search(r"replacement filter|ersatzfilter|替换滤芯|净化器滤芯|滤网配件|"
                                 r"filters? for (?:\w+ ){0,3}air purifiers?|air purifier filters?\b|luftreinigerfilter", text):
        return "custom"
    if (re.search(r"play ?mat (?:carry |storage )?(?:bag|cover)|(?:bag|cover) for (?:baby )?play ?mat|爬行垫收纳袋", text)
            and not re.search(r"play ?mat with|爬行垫含", text)):
        return "custom"
    if re.search(r"air purifier|luftreiniger|空气净化器", text):
        return "purifier"
    if re.search(r"baby play ?mat|play ?mat for bab|krabbelmatte|爬行垫|婴儿游戏垫", text):
        return "playmat"
    return "custom"


def template(d):
    kind = detect(d)
    return {"profile": kind, "category": "", "intent": {"main": "", "buyer": "", "source": "",
            "secondary": [], "exclude": []},
            "decisions": [{"key": k, "priority": 0, "need": v, "fact": "", "question": ""}
                          for k, v in PROFILES[kind].items()],
            "comparison": {"reference": "", "source": "", "difference": "", "reason": "", "fact": ""},
            "choice": "", "review": {"objection": "", "response": "", "verify": ""}}


def same_price(p):
    def money(value):
        try:
            n = Decimal(str(value).strip())
            return n if n.is_finite() and n > 0 else None
        except InvalidOperation:
            return None
    price = money(p.get("previous", {}).get("价格"))
    return [s["asin"] for s in p.get("siblings", []) if price and money(s.get("price")) == price]


def audit(d):
    """Report bad inputs per ASIN without losing the rest of a batch."""
    try:
        return _audit(d)
    except (AttributeError, TypeError, KeyError, ValueError) as exc:
        return [("ERROR", "REVIEW_FORMAT", "检查选购清单、问题、事实及属性字段类型："+str(exc))]


def _audit(d):
    issues = []

    def error(code, msg):
        issues.append(("ERROR", code, msg))

    def warn(code, msg):
        issues.append(("WARN", code, msg))

    c = d.get("conversion") or {}
    p, l, ai = d.get("product", {}), d.get("listing", {}), d.get("ai_readiness", {})
    kind = detect(d)
    profile = c.get("profile", kind)
    if not isinstance(profile, str):
        return [("ERROR","CATEGORY","profile 须为品类标识")]
    if profile == "custom" and kind != "custom" and present(c.get("identity_evidence")):
        warn("PROFILE_OVERRIDE", "人工复核品类修正依据："+c["identity_evidence"])
    elif profile not in PROFILES or (kind != "custom" and profile != kind):
        error("CATEGORY", "核对品类，当前识别为 "+kind)
        profile = kind
    if not present(c.get("category")) or not c.get("profile"):
        error("CATEGORY_PLAN", "按目标站类目制定购买决策清单，旧稿需补 conversion")
    title = l.get("title", "")
    bullets = l.get("bullets", [])
    lead = [title, l.get("item_highlights", ""), *bullets[:2]]
    fields = {"Title": title, "Item Highlights": lead[1], "描述": l.get("description_plain", ""),
              "属性表": " ".join(map(str, ai.get("attributes", {}).values())),
              **{f"五点#{i}": v for i, v in enumerate(bullets, 1)}}
    intent = c.get("intent", {})
    main = intent.get("main", "")
    if not all(present(intent.get(k)) for k in ("main", "buyer", "source")) or not contains(title, main):
        error("INTENT_MAIN", "补充主购买词、目标买家需求及来源，标题须包含主购买词")
    for key in ("secondary", "exclude"):
        terms = intent.get(key)
        if not isinstance(terms, list) or not all(present(t) for t in terms):
            error("INTENT_LIST", "辅助词和错意图词须分别列为词组数组")
            continue
        for term in terms:
            if key == "secondary" and contains(title, term):
                error("SECONDARY_TITLE", "将已判定的辅助词移至后段或重新核实主意图："+term)
            if key == "exclude" and any(contains(x, term) for x in
                    [*fields.values(), l.get("search_terms", ""), *(v.get("copy","") for v in d.get("modules",[]))]):
                error("INTENT_DRIFT", "删除错意图词或重新核实用途："+term)
    if profile == "purifier" and any(contains(title or p.get("previous", {}).get("title","").split("|")[0], t) for t in AROMA):
        warn("AROMA_TITLE", "标题突出香薰，复核纯香薰机搜索占比和主需求，优先展示净化能力")
    if profile == "playmat":
        if any(re.search(r"zinc alloy|zinklegierung|锌合金", norm(x)) for x in fields.values()):
            error("MATERIAL_REVIEW", "爬行垫出现锌合金，逐层核对物料与属性归属")
        if re.search(r"zinc alloy|zinklegierung|锌合金", norm(str(p.get("previous", {})))):
            warn("OLD_MATERIAL", "旧记录存在锌合金，发布后回查实际材质字段")
    proofs = {f["key"]: f["value"] for f in d.get("facts", [])
              if f.get("status") == "confirmed" and present(f.get("source")) and present(f.get("value")) and f.get("key")}
    qs = {q.get("id"): q for q in ai.get("buyer_questions", []) if isinstance(q, dict) and q.get("id")}
    decisions = c.get("decisions", [])
    seen, primary, early = set(), set(), False
    evidence = set()
    for row in decisions:
        key, priority = row.get("key"), row.get("priority")
        if not present(key) or key in seen or type(priority) != int or priority not in (0, 1, 2) or not present(row.get("need")):
            error("DECISION_FORMAT", "决策项需唯一标识、买家需求和 0/1/2 优先级")
            continue
        seen.add(key)
        if priority == 0:
            primary.add(key)
        fact = proofs.get(row.get("fact"))
        q = qs.get(row.get("question"), {})
        where = q.get("answer_location", "")
        if (not fact or not q or q.get("answerable", True) is not True
                or not contains(fields.get(where, ""), fact)
                or not any(contains(fact, kw) or contains(kw, fact) for kw in q.get("answer_keywords", []))):
            label = PROFILES[profile].get(key,row["need"])
            (error if priority == 0 else warn)("DECISION_PROOF", label+"（"+key+"）需把已证实的原文短语放进对应问题的答案与关键词")
            continue
        if priority == 0:
            pair = norm(fact) if key in PROFILES[profile] else (norm(fact),row.get("question"))
            if pair in evidence:
                error("REUSED_ANSWER", "不同核心选购问题共用事实，请分别核实 "+key)
            evidence.add(pair)
            early |= any(contains(x, fact) for x in lead)
            if profile == "purifier":
                if key == "capacity" and not (re.search(r"\d",fact) and re.search(r"cadr|m[³3]|cfm|clean air|luftdurchsatz", fact, re.I)):
                    error("CAPACITY", "净化能力需可核实的数值和指标，不能只写滤芯等级")
                if key == "coverage" and not re.search(r"\d\s*(?:m[²2]|sq\.?\s*(?:ft|m)|square (?:feet|met|foot)|qm|平方米)", fact, re.I):
                    error("COVERAGE", "适用面积需有数值和面积单位，人工核对适用条件")
                if key == "filter" and not re.search(r"filter|filtr|滤芯|滤网", fact, re.I):
                    error("FILTER", "明确滤芯规格及更换办法")
            if key == "open_size" and profile == "playmat" and len(re.findall(r"\d+(?:[.,]\d+)?",fact)) < 2:
                error("OPEN_SIZE", "展开尺寸应有长宽两项数值")
            if key == "thickness" and profile == "playmat":
                if (not re.search(r"\d\s*(mm|cm|inches|inch|in|毫米|厘米)\b", fact, re.I)
                        or not re.search(r"thick|dick|stärke|厚度|单层", fact+" "+where, re.I)
                        or re.search(r"\bfolded\b|gefaltet|折后|折叠后|\d\s*(?:cm|mm)?\s*[x×*]\s*\d", fact, re.I)):
                    error("LAYER", "单层厚度须含数值与单位，折后高度不能代替")
            if key == "material" and profile == "playmat" and not contains(fields["属性表"], fact):
                error("MATERIAL_FIELD", "在属性表同步已核实的爬行垫材质")
    if not primary:
        error("PRIORITY", "至少明确一个影响选购的 P0 问题")
    elif not early:
        error("LEAD", "标题、亮点或前两条五点须呈现至少一个 P0 答案")
    for key, label in PROFILES[profile].items():
        if key not in primary:
            error("P0_MISSING", "补核 "+label+"（"+key+"），缺依据不编写参数")
    comp = c.get("comparison", {})
    if not all(present(comp.get(k)) for k in ("reason", "difference", "reference", "source")):
        if present(comp.get("gap")) and present(comp.get("reason")):
            warn("COMPARE_GAP", "竞品证据待补，不能声称相对优势："+comp["gap"])
        else:
            error("COMPARE", "记录同用途对照、来源、差异和选择理由，缺竞品时写明具体缺口")
    reason = proofs.get(comp.get("fact"))
    if not reason or not any(contains(x, reason) for x in [*lead, *bullets[2:], fields["描述"]]):
        error("REASON", "购买理由需关联页面可见的本品事实")
    related = p.get("siblings") or (p.get("parent") and p["parent"] != p.get("asin"))
    if related and not present(c.get("choice")):
        error("VARIANT", "说明该子体适合谁、和其他款的差异及同价时的选择理由")
    tied = same_price(p)
    if tied:
        warn("SAME_PRICE", "同店同父同价 "+", ".join(tied)+"，复核尺寸、数量、花色与实际成交子体")
    if related and not p.get("siblings"):
        warn("FAMILY_GAP", "未取得同店兄弟款，复核实际变体和报价")
    if not all(present(c.get("review", {}).get(k)) for k in ("objection", "response", "verify")):
        error("REVIEW", "写明最大购买疑虑、页面回应和上线后核验方法")
    return issues
