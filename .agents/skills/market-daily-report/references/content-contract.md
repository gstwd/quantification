# 日报内容契约

CLI `snapshot` 输出：

```json
{
  "schema_version": "daily_report_snapshot_v1",
  "fact_snapshot_hash": "...",
  "facts": {},
  "draft": {}
}
```

## 历史补跑与新闻窗口

### 日期准入

先运行不带 `--date` 的 `daily-report snapshot`，把 `facts.report_date` 记为最新已完成
交易日 `L`。可补跑的日期是默认快照 `facts.timeline` 中最近 6 个交易日，即 `L` 及此前
5 个交易日。周末和节假日不计入交易日数量。

- 首次发布、修订和重发使用同一范围。
- 目标日早于该范围、位于未来、不是交易日或缺少完整行情时，不生成日报。
- 历史日报使用数据库中目标日的权威事实快照，按报告日时点重建内容；它不还原目标日当时
  数据库的历史中间状态。
- `generated_at` 使用实际生成时刻的 UTC 时间戳，不得回填为报告日。
- 标题、摘要和解读只描述报告日当时可见的事实，不得引用目标日后的行情、新闻或结算结果。

### 新闻时间窗

以下边界均按北京时间计算：

| 新闻发布时间 | 允许用途 |
| --- | --- |
| 上一交易日 15:00（含）至报告日 15:00（不含） | 可解释报告日走势，用于摘要、解读和核验 |
| 报告日 15:00（含）至 23:59:59 | 只能用于下一交易日观察，不能作为报告日走势原因 |
| 报告日之后 | 禁止使用 |

- 盘后新闻若必须留痕，可写入 `news_items`，但不得用于 `executive_summary`、
  `claim_checks` 或 `interpretation` 中的当日因果判断。
- 能取得精确时间时，`published_at` 使用带时区的 ISO 8601，例如
  `2026-11-27T10:30:00+08:00`。
- 只有来源日期、无法判断盘中或盘后的新闻不得用于证明报告日因果关系；可以保留日期，
  但不编造具体发布时间。
- 历史补跑时，当前可检索到但发布于报告日之后的信息不得进入日报。

发布文件必须符合 `DailyReportContent`：

- 顶层：`schema_version`、`report_date`、`next_trade_date`、`readiness_status`、
  `title`、`subtitle`、`generated_at`、`data_cutoff`、`executive_summary`、`market_regime`。
- 事实块：`market_snapshot`、`timeline`、`sentiment`、`market_signals`、
  `stock_anomalies`、`index_anomalies`、`anomaly_clusters`、`structure_basis`、
  `industry_leaders`、`industry_laggards`、`style_pairs`、`macro_items`、`warnings`、
  `watch_review`、`extreme_indicators`、`overseas_markets`、`etf_flows`。
- `schema_version` 为 `daily_report_v2`（snapshot 草稿已填好）；存量 `daily_report_v1` 日报只读。
- 异动口径：个股需单日 ≥5% 或五日 ≥15% 才入选，取前 6；指数从启用的基准指数池中筛选，
  单日 ≥2%、相对沪深300 ≥1.5pp 或五日 ≥5% 即入选，取前 5，可以为空。
- `market_snapshot.main_net_inflow_billion` 在缺少资金流向数据时为 null，并带 warning。
- 极端技术指标：上证指数的 RSI6/14、KDJ J 值、20/60/250 日均线乖离、20 日年化波动率、
  250 日回撤、单日与 20 日涨跌幅、20 日量比、连涨 / 连跌，与 2000 年以来、报告日之前的全部交易日
  比较；比当日更极端的历史占比 ≤5% 才列入（≤1% 为 `extreme`，否则 `notable`），可以为空。
  因子类指标用正式因子模板现算，与因子中心同一口径；上证缺少当日行情时为空并带 warning。
- 宏观背景 `macro_items`：国内 PMI、CPI、PPI、M1、M2、社融增量、新增人民币贷款、工业增加值、
  社零、出口、GDP（季度），美国 CPI、核心 CPI、非农、失业率；每项取报告日已公布（按发布滞后）的
  最近一期与上一期。`impact` = 指标上行对 A 股的方向 × 本期变化符号（美国 CPI 上行记利空，
  国内 CPI、M2、美国非农与失业率方向取决于语境，记 `mixed`）；`impact_strength` 按本期变化相对
  近 12 期变化标准差分档。
- 隔夜外盘 `overseas_markets`：标普 500、纳指、中国金龙、VIX，美债 2Y/10Y/实际 10Y，美元指数、
  美元/离岸人民币，中国 10 年国债、DR007，以及派生的中美 10 年利差（bp）。海外数值是报告日
  A 股开盘前最近一个美国收盘；`change_1d` / `change_5d` 为相对上一 / 前 5 个 A 股交易日的变化
  （股指与汇率为 %，利率与利差为 bp，VIX 为点）。`tone` 按“上行偏暖 / 偏冷”方向与阈值判定
  （股 0.3%、利率 3bp、汇率 0.15%、VIX 1 点、DR007 5bp，阈值内为 `neutral`）。报告日没有任何
  读数时为空并带 warning。
- 宽基 ETF 资金 `etf_flows`（国家队动向代理，亿元）：沪深300、上证50、中证500、中证1000、
  科创50、创业板、中证A500 的代表 ETF 份额变动 × 当日收盘价，`items` 首项为宽基合计，各项给出
  1 日 / 5 日 / 20 日净申购（不足样本时为 null）；`total_1d_percentile` 为合计单日净申购在历史中的
  百分位。`est_inst` 为机构持有市值估算：只用报告日已过披露期限（年报 3 月 31 日、中报 8 月 31 日）
  的半年度持有人结构锚点，锚点之后按净申购与净值涨跌推算；没有锚点时为 null。Tushare 份额在次一
  交易日才发布，`trade_date` 是净申购的实际截至日：报告日盘后生成时通常是上一交易日，隔日重新生成
  才会等于报告日。最新份额早于上一交易日时整块为 null 并带 warning（不影响 `readiness_status`）。
- 编辑块：`news_items`、`claim_checks`、`interpretation`、`risks`、
  `watch_items`、`calendar_items`。

## 当日结论（`executive_summary`）

页面「当日结论」直接渲染 `executive_summary`，下方紧跟“较上一交易日”卡片（上涨占比、成交额、
中证1000），其余数字各有事实块展示。结论只负责给出判断，不复述事实块。

- 固定 3 句，依次为：**状态**（一句话定性 + 1–2 个关键数字）、**驱动**（最主要的 1 个原因或
  “原因未能证实”，附证据强度）、**边界**（最重要的 1 条不确定性或反证，必须是具体的市场证据，
  不能写“不构成投资建议 / 方向判断”一类免责套话）。
- 全文不超过 180 个汉字（含标点与数字），数字最多 5 个；不加“市场状态：”“驱动：”等小标题。
- 不罗列行业 / 宽基逐个涨跌、异动聚集明细、情绪分位、资金与期货、外盘与利率读数、观察项回顾；
  这些写在 `interpretation`、`risks` 或交给事实块。
- `subtitle` 不超过 50 字，补充标题未覆盖的一个要点，不与结论逐句重复。

新闻项字段：

```json
{
  "id": "news-20261127-state-council",
  "category": "资本市场",
  "title": "...",
  "publisher": "中国政府网 / 新华社",
  "source_tier": "official",
  "published_at": "2026-11-27T10:30:00+08:00",
  "url": "https://...",
  "verification": "verified",
  "verification_note": "...",
  "excerpt": "...",
  "impact": "bullish",
  "impact_strength": 3,
  "impact_horizon": "immediate",
  "affected_sectors": ["A股整体", "券商"]
}
```

观察项字段：

```json
{
  "key": "breadth-follow-through",
  "label": "放量扩散能否延续",
  "current_state": "上涨占比 96.28%，成交额 2.00 万亿元",
  "confirm_condition": "成交额高于 1.6 万亿元且上涨占比保持 55% 以上",
  "invalidate_condition": "成交额跌破 1.3 万亿元且上涨占比低于 45%",
  "affected_sectors": ["A股整体", "小盘成长"],
  "confirm_rule": {
    "index_code": "000300",
    "logic": "all",
    "conditions": [
      {"feature": {"source": "market", "key": "turnover_billion"}, "operator": "gt", "threshold": 16000},
      {"feature": {"source": "market", "key": "advance_ratio_pct"}, "operator": "gt", "threshold": 55}
    ]
  },
  "invalidate_rule": {
    "index_code": "000300",
    "logic": "all",
    "conditions": [
      {"feature": {"source": "market", "key": "turnover_billion"}, "operator": "lt", "threshold": 13000},
      {"feature": {"source": "market", "key": "advance_ratio_pct"}, "operator": "lt", "threshold": 45}
    ]
  }
}
```

`confirm_rule` / `invalidate_rule` 可省略（只写文字条件时次日回顾记 `manual`）。可用特征：
`source=market` 的 `sentiment_score`、`advance_ratio_pct`、`median_change_pct`、`turnover_billion`
（亿元）、`turnover_vs_20d_pct`、`limit_up`、`limit_down`、`main_net_inflow_billion`、`option_pcr`、
`if_basis`；`source=index` 的 `close`、`return_1d|5d|20d|60d`、`volume_ratio_20d`、
`valuation_percentile`、`rolling_low_distance_252d`（按 `index_code` 计算）；`source=factor` 的正式
因子模板。无法解析的特征在 `validate` 时被拒绝。下一交易日的快照用当日数据判定，结果写入事实块
`watch_review`；上一份日报再发修订后，下一日快照的事实哈希会随之变化。

事件日期使用北京时间业务日期。时间戳使用带时区的 ISO 8601。
