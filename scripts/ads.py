"""SP unit economics and search-term review. Never changes a live campaign."""
from decimal import Decimal as D, ROUND_DOWN
from collections import defaultdict
import csv, argparse
from rules import read, save

def number(x):
    v=D(str(x))
    if not v.is_finite() or v<0:
        raise ValueError("金额、数量和比率应为非负有限数")
    return v

def floor(x):
    return str(x.quantize(D(".01"),rounding=ROUND_DOWN))

def decision(e):
    required="sales_per_order contribution cvr target_acos available daily_units lead_days reserve_days".split()
    missing=[k for k in required if e.get(k) in ("",None)]
    if missing:
        return {"建议":"暂缓，补齐数据后重算","缺失":" / ".join(missing)}
    margin=D(str(e["contribution"]))
    if not margin.is_finite() or margin<=0:
        return {"建议":"暂缓，广告前贡献利润非正或无效"}
    price,margin,cvr,target,stock,daily,lead,reserve=[number(e[k]) for k in required]
    if not price or not (0<cvr<=1 and 0<target<=1) or margin>price:
        raise ValueError("核对售价、贡献利润及小数比率")
    safe=min(margin,price*target)
    cap=floor(safe*cvr)
    days=floor(stock/daily) if daily else "销量不足，无法估算"
    hold=not daily or stock<=daily*(lead+reserve) or D(cap)==0 or e.get("stop_purchase")
    return {"建议":"暂缓，核对库存、补货周期和利润" if hold else "可小额测试",
            "盈亏平衡 ACOS (%)":floor(margin/price*100),"目标 ACOS 上限 (%)":floor(safe/price*100),
            "单订单广告费上限":floor(safe),"有效 CPC 上限":cap,"库存天数":days}

def review(path,e):
    calc=decision(e)
    groups=defaultdict(lambda:[D(0)]*4)
    with open(path,encoding="utf-8-sig",newline="") as f:
        for row in csv.DictReader(f):
            key=tuple(row[k].strip() for k in ("asin","campaign","term"))
            if not all(key):
                raise ValueError("搜索词报表缺少 ASIN、活动或搜索词")
            for i,k in enumerate(("clicks","spend","orders","sales")):
                groups[key][i]+=number(row[k])
    if not groups:
        raise ValueError("报表为空")
    output=[]
    for (asin,camp,term),(clicks,spend,orders,sales) in groups.items():
        if asin!=e["asin"]:
            raise ValueError("不同 ASIN 须分开核算")
        action=calc["建议"]
        if action=="可小额测试":
            if not orders:
                action="核对相关性及归因，考虑暂停" if spend>=D(calc["单订单广告费上限"]) else "继续观察"
            elif not sales or not clicks:
                action="检查归因数据"
            elif spend/sales*100>D(calc["目标 ACOS 上限 (%)"]) or spend/orders>D(calc["单订单广告费上限"]):
                action="下调竞价"
            else:
                action="保留，评估精准匹配"
        output.append(dict(asin=asin,campaign=camp,term=term,clicks=clicks,spend=spend,orders=orders,sales=sales,
                           cpc=floor(spend/clicks) if clicks else None,cvr_pct=floor(orders/clicks*100) if clicks else None,
                           acos_pct=floor(spend/sales*100) if sales else None,action=action))
    return {"decision":calc,"review":output}

if __name__=="__main__":
    p=argparse.ArgumentParser()
    p.add_argument("economics")
    p.add_argument("csv")
    p.add_argument("out")
    a=p.parse_args()
    save(a.out,review(a.csv,read(a.economics)))
