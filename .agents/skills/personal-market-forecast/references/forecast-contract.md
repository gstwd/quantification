# 预测内容契约

CLI `context` 提供生成预测所需的全部事实。预测 JSON 遵循 `MarketForecastContent`。

## 日期准入与时间语义

先运行不带 `--date` 的 `daily-report snapshot`，把 `facts.report_date` 记为最新已完成
交易日 `L`。

- `as_of_trade_date` 必须等于 `L`，并且该日存在已发布日报。
- 历史日报即使已经发布，也不允许据此补生成历史预测。
- 已有历史预测可以通过 `personal-forecast resolve` 结算、通过查询接口复盘，但不能发布
  新的历史预测版本。
- `generated_at` 是实际生成预测的 UTC 时间戳，不伪造为基准日或历史时间。
- 预测内容只使用截至 `L` 收盘可见的行情、因子、经验状态和日报事实，不引用后续行情、
  后续新闻或已经发生的结算结果。
- `context` 必须成功返回与 `L` 一致的 `daily_report_id`、日报快照哈希和目标结束日期；
  context 失败时停止，不自行补数。

## 顶层字段

- `forecast_id`：本次预测运行 ID，使用 `mf_` 前缀加十六进制。
- `as_of_trade_date`：最新已完成交易日 `L`，必须与同日已发布日报一致。
- `generated_at`：实际生成时刻的 UTC 时间戳。
- `daily_report_id / fact_snapshot_hash`：原样来自 context。
- `feature_snapshot_hash / experience_library_hash`：原样来自 context。
- `readiness_status / data_cutoff / warnings`：原样来自日报和 context。
- `verdict_title / verdict`：总体研究结论。
- `horizons`：必须恰好四项。
- `revisions`：本次新增判断链事件。
- `allocation_view / index_assessments`：个人研究姿态和宽基排序，不是交易建议。
- `stock_research_boundary`：说明个股不在平台研究范围。

## 周期字段

每个周期必须包含：

- 起止日期、主指数和可选基准指数
- 方向、技术基础概率、经验净调整、最终方向概率
- `reference_base_rate_pct`：context `base_rates` 中主指数同周期同方向的无条件频率，原样照抄；
  主指数没有基率时为 null
- `base_rate_deviation_note`：技术基础概率偏离基率超过 15pp 时必填
- 3–5 个互斥情景，概率合计100%
- 当前技术指标及其来源
- 全部未退休经验卡的快照
- 至少一个推翻条件（文字），可选 `invalidation_rules`：结构化条件组
  `{index_code, logic: all|any, conditions: [{feature: {source, key, params}, operator, threshold}]}`，
  特征必须能被解析（`feature_catalog` 中的标准特征或正式因子模板），否则校验失败
- 至少一个确定性结算规则
- `revision_action / chain_id / previous_horizon_id`

## 经验快照

每次预测必须为每张未退休经验卡写入该周期快照：

- `maturity`
- `horizons`
- `applicable`
- `triggered`
- `used_in_prediction`
- `adjustment_pct`
- `trigger_values`
- `note`
- `latest_promotion`
- `promotion_this_run`

只有同时满足以下条件才能参与调整：

```text
maturity ∈ {candidate, validated}
applicable = true
triggered = true
当前周期 ∈ horizons
```

未触发、退休或观察中的经验仍写入快照，但调整必须为0。

## 周期定义

- `next_day`：下一交易日，1个交易日
- `next_week`：5个交易日
- `next_month`：20个交易日
- `next_year`：252个交易日

各周期目标结束日必须来自 context 的 `target_end_dates`，不能自行推自然日。

## 写作要求

- 每个周期只有一个主结论，避免把多个互不相容的方向写在同一基准情景。
- 方向概率不是收益承诺，不使用“必然”“确定”“稳赚”“风险很低”。
- “长期估值不贵”只能作为长期条件，不能直接推导次日反弹。
- 使用经验卡时说明它改变的是哪个周期、哪个情景及多少百分点。
- 判断链的推翻节点保留原判断，不删除、不重写历史。

## 结算口径 `forecast_resolution_v2`

- 行情必须覆盖周期内每个交易日才结算；缺失时保持待结算，到期超过 10 个交易日仍缺失记 unscorable。
- 实际方向按周期中性带判定：次日 ±0.4%、一周 ±1%、一月 ±2%、一年 ±8%（沪深300 2016 年以来约 35% / 34% / 34% / 23% 的样本落在中性带内）。
- 方向命中且 `resolution_rules` 全部成立记 hit，只中其一记 partial，都不中记 miss。
- `invalidation_rules` 在到期前成立的周期记 invalidated，但方向、规则与分数照常计算。
- 分数：最终概率 Brier、基础概率 Brier（两者之差即经验增益）、情景三分类 Brier、
  以历史基率为预测的 Brier（基线）。
- 存量结算没有 `resolution_caliber`，按 `forecast_resolution_v1`（中性带一律 ±1%，只看方向）解释，
  成绩单按口径分开统计。
