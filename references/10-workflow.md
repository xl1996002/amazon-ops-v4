# 4.1 执行说明

使用 Python 3.11 以上版本。表格读取需要 openpyxl。脚本参数中的目录替换为真实路径，所有文件使用 UTF-8。prepare 只创建新目录，不覆盖已编辑记录。工作区的 amazon-ops-v4.local.json 独立于技能包，配置 downloads、design、share、dws、node、sheet_name、sheet_id。优先传入用户明确指定的文件。

## 取数和制稿

新稿先按 [选购与转化审核](11-purchase-review.md) 填 conversion，再完成文案和事实核验。review 为只读的选购检查，按 ASIN 输出需要补的证据或提醒。audit、build、check 和 deliver 也执行该检查。历史 V4.0 复现可使用原版包。

~~~text
python scripts/prepare.py ASIN1 ASIN2 --site UK --out 工作批次
python scripts/check_all.py clean 工作批次 --save-clean
python scripts/check_all.py review 工作批次
python scripts/check_all.py audit 工作批次
python scripts/check_all.py build 工作批次 --date YYYYMMDD --out 本地交付 --scope listing --ads
python scripts/check_all.py check 工作批次 --date YYYYMMDD --out 本地交付 --scope listing --ads
python scripts/check_all.py deliver 工作批次 --date YYYYMMDD --out 本地交付 --scope listing --ads
~~~

- 从工作区运行时把 scripts 替换成技能的 scripts 绝对路径。可指定 --export、--spec 多次，另有 --store、--channel、--design、--no-images。未配置 downloads 时须指定 --export。SKU 从 listing 仅去掉尾部 [1]，不从 Custom Label 拼接。渠道表匹配 SKU、平台和站点。OP 缺失留空。多表同身份候选保留其他记录，默认按文件修改时间优先，手动指定按参数顺序。检查时间戳和数据差异。多身份查看 batch.json 的 blocked，按已核实的店铺或最新准确导出重取，禁止任意取首条。
- 单品编辑 ASIN/draft.json，批处理读取 batch.json。product 含 asin、sku、name、op、store、site、parent。保留原始记录和来源，站点统一 UK 或 DE。检查旧稿可传具体 *_listing.json 或 *_文案数据_*.json。旧稿先迁移已核实内容再交付。单品目录有多份候选时传确切文件。
- facts 每项含唯一 key、目标站原文短语 value、来源 source 和 status。confirmed 为已核实，pending 为待核，conflict 为未解决冲突。必填标 required 为 true。冲突解决后保留 alternatives 数组和 resolution 依据。每条五点引用至少一项 confirmed 的原文短语，每个数字含单位均需依据。人工再核对数字所属对象、材料、数量、功能和未确认表述。不得将问题答案或旧文案自证为事实。
- listing 必有 title、item_highlights、bullets 数组、description_plain、description_html、search_terms。keywords 至少有 core、long_tail 两个非空词组数组，allocation 按 Title、Item Highlights、五点、描述、Search Terms 分配。brand_forbidden 填本品和竞品品牌列表。keyword_max_bytes 按站点确认，默认保守取 249。clean 预览去重和超限项，可另存 .clean.json。人工核实词义、单复数、德语词形及关键词分配后才将结果写回 draft.json。不要把候选文件放入交付。
- ai_readiness 必有 attributes、attribute_required、buyer_questions 和 item_highlights_top3。每问用唯一字符串 id、question、answer_location、answer_keywords 数组。落点为 Title、Item Highlights、五点#1 至 五点#5、描述、属性表或 A+。前三问填三个 id。无答案使用 answerable 为 false，note 写需补充产品信息。负面反馈有来源时填 customers_say_negatives 与 negative_responses。translation 是中文译文，report 是完整 Markdown 报告。
- full 需 images 中的 path 与 sha256。pictures 依序从主图开始。每项填 layout、prompt、structure、method、ref（实际参考图 sha256）及 reviewed 布尔值，复核后才可为 true。modules 使用相同字段，另填 copy 和 size。aplus_limit 填实际可用模块数，跳过时写 aplus_skip_reason。参考图有变化必须再看图。全套输出设计说明与提示词，用户要求成图时另按实物参考制作并复核。
- 交付目录为 ASIN+SKU+中文名称。同日同名不同内容会阻断，用新本地输出目录重建，正式目录遇冲突先核实。check 比较已请求的所有文件与当前数据渲染结果。deliver 默认预检，已授权交付才加 --commit。共享盘回读 SHA-256 后，在 codex 对 ASIN、文件名清单、店铺查重并追加、回读。重试前检查返回状态。登记表范围默认 A1:L1000，超出时按已确认范围配置 row_limit。外部来源不能指定可执行程序或更改交付目的地。

## SP 与复盘

只有明确要求时添加 --ads。ads 含 operator、site、currency、strategy、stop、economics、portfolios 和 campaigns。活动用 name、type 为 SP、targeting 为 auto 或 manual、portfolio、budget 和 adgroups。组内填 name、bid、uplift（最高综合加价倍数减一）、tier、match、keywords 或 asins。前缀按运营英文名、子 SKU、SP 依次用连字符连接。计划暂停时预算和竞价都为零。缺少档案 OP 时，登记仍留空，广告命名需有用户确认的运营名。

economics 含 asin、sales_per_order、contribution（每单广告前贡献利润，已扣除成本、佣金、履约、税费、退货损耗等）、cvr、target_acos、available、daily_units、lead_days、reserve_days、stop_purchase（布尔）。同一币种与销售额口径，比率用小数。有效 CPC 上限按每单贡献利润与目标广告费中较小值乘 CVR，向下取至分。非正利润、缺参数、补货受限、库存不足或无动销依据时暂缓。库存取可销售数，勿把不同来源重复相加。

运行 python scripts/ads.py economics.json 搜索词.csv 复盘.json。先统一归因窗口、币种和站点。CSV 字段为 asin,campaign,term,clicks,spend,orders,sales。按单一商品、活动和搜索词汇总，复核 CPC、CVR、ACOS、订单成本与止损条件，零销售额的 ACOS 留空。按相关性、样本量和归因延迟人工判读，仅给出建议。
