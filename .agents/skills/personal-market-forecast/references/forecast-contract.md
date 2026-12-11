# 预测内容契约（`market_forecast_v2` 情景路径）

CLI `context` 提供生成预测所需的全部事实。预测 JSON 遵循 `ScenarioPathForecastContent`
（`apps/api/src/quant_etf_api/schemas/market_research.py`），未知字段一律拒绝。

## 日期准入与时间语义

- `as_of_trade_date` 必须等于最新已完成交易日 `L`，且该日有已发布日报。
- 历史日报不允许补生成历史预测；已有预测只能 `resolve/show` 复盘。
- `generated_at` 是实际生成时刻的 UTC 时间戳。
- 内容只使用截至 `L` 收盘的行情和指标，不引用后续行情或结算结果。

## 顶层字段

| 字段 | 要求 |
| --- | --- |
| `schema_version` | 固定 `market_forecast_v2` |
| `forecast_id` | `mf_` 前缀加十六进制 |
| `as_of_trade_date / generated_at / data_cutoff / readiness_status` | 如上；`data_cutoff`、`readiness_status`、`warnings` 原样来自 context |
| `daily_report_id / fact_snapshot_hash / feature_snapshot_hash` | 原样来自 context |
| `verdict_title / verdict` | 总体技术结论，篇幅见「篇幅预算」 |
| `primary_index_code` | 等于 context `primary_index_code`（000001） |
| `last_close` | 等于 context `recent_bars` 最后一根的 `close` |
| `path_dates` | 原样照抄 context `path_dates`（20 个交易日） |
| `pattern_state` | `{name, status: forming/confirmed/failed/none, structure, description, primary_pattern_key}`；`primary_pattern_key` 键必须写出：识别到形态时指向 `patterns` 中的主导形态（`patterns` 不得为空），`status=none` 时为 null |
| `patterns` | 按级别识别的形态，最多 6 个，见下；`pattern_state.status` 不是 none 时至少一个 |
| `key_levels` | `[{price, label, kind: resistance/support/neckline/target}]`，至少一项，最多 8 项，见「篇幅预算」 |
| `scenarios` | 3–5 个情景，见下 |
| `base_scenario_key` | 基准情景的键 |
| `direction / direction_probability_pct` | 情景按方向汇总后概率最高的方向及其概率之和 |
| `reference_base_rate_pct` | context `base_rates` 中 000001、`next_month`、同方向的无条件频率，原样照抄；没有时为 null |
| `base_rate_deviation_note` | 方向概率偏离基率超过 15pp 时必填 |
| `technical_analysis` | 纯技术分析正文（形态、量价、均线、指标），页面默认折叠 |
| `indicators` | `[{key, label, display_value, stance: positive/negative/mixed, note, source}]`，至少一项 |
| `invalidations` | 推翻条件文字，至少一条 |
| `invalidation_rules` | 结构化推翻条件，发布时至少一条，把基准情景的关键失效位写成可逐日判定的规则，例如 `{"index_code": "000001", "logic": "all", "conditions": [{"feature": {"source": "index", "key": "close", "params": {}}, "operator": "lt", "threshold": 3455}]}`；特征必须能被解析（`index` 的 `close / return_*`、context `feature_catalog` 或正式因子模板），且只能是价格与成交类（引用估值 `index.valuation_percentile`、资金流、期权 PCR、期货基差或情绪温度会被拒绝）；`index_code` 必须写 000001（缺省是 000300，漏写会被校验拒绝）；不要取基准日已越过的价位，否则次日即记推翻 |
| `resolution_rules` | 至少一条：`{metric, operator, threshold, benchmark_index_code}`，metric 取 `end_return_pct / max_return_pct / min_return_pct / max_drawdown_pct / relative_return_pct`；`relative_return_pct` 必须写 `benchmark_index_code` |
| `probability_changes` | 相对上一版的概率变化，见下 |
| `revision_action / revision_title / revision_reason / chain_id / previous_horizon_id` | 判断链，见下 |
| `warnings` | 原样来自 context |
| `style_views` | 两组固定风格对的判断，两轴必填，见下 |

## 篇幅预算

页面先展示结论、情景概率和放大的路径图，再展示情景卡、形态表、指标和关键价位，完整技术分析默认折叠。
各字段只写判断需要的信息，细节数字放进结构化字段（形态表、指标、关键价位），不在文字里重复。
字数按汉字计，数字和价位各算一个字；超出预算时先删复述，再删次要依据。

| 字段 | 预算 | 写法 |
| --- | --- | --- |
| `verdict_title` | ≤ 36 字 | 一句话：形态位置 + 基准情景与概率 |
| `verdict` | ≤ 120 字，2–3 句 | 当前位置、基准路径、两侧分叉价位；不复述当日开高低收、成交额、涨跌家数（指标栏已有） |
| `pattern_state.description` | ≤ 80 字 | 主导形态处在哪一步、下一步看哪个价位 |
| `patterns[].structure` | ≤ 60 字 | 价位串，例如「左肩 3575 / 头 3455 / 颈线 3700」 |
| `patterns[].volume_check / failure_implication` | 各 ≤ 40 字 | 一个判断，不展开过程 |
| `scenarios[].summary` | ≤ 60 字 | 路径节奏：先回踩还是先突破、在哪里分叉 |
| `scenarios[].expected_path` | 3–5 个锚点 | `日期≈点位` 用 → 连接 |
| `scenarios[].confirmation / invalidation` | 各 ≤ 40 字 | 各写一个可观察条件，不并列三四个 |
| `technical_analysis` | ≤ 400 字，3–5 段 | 每段一个主题（形态、量价、均线与指标、风格两轴），段首直接给结论 |
| `indicators` | 4–8 项 | `display_value` ≤ 24 字只放读数；`note` ≤ 30 字 |
| `key_levels` | ≤ 8 项 | 只列形态、情景和推翻条件用到的价位；相距 0.3% 以内的合并为一项；`label` ≤ 16 字 |
| `invalidations` | 每条 ≤ 50 字 | — |
| `probability_changes[].reason` | ≤ 50 字 | 只写触发调整的技术事实 |
| `revision_reason` | ≤ 100 字 | — |
| `style_views[].technical_analysis` | ≤ 150 字 | 比值位置与驱动的一侧 |
| `style_views[].legs[].summary` | ≤ 50 字 | — |
| `style_views[].confirmation / invalidation / change_reason` | 各 ≤ 50 字 | — |

路径图只画推翻线（结构化推翻条件中 `index.close` 的阈值）、颈线、紧邻 `last_close` 的一档支撑与压力和落在走势区间附近的测算目标，
其余价位只出现在关键价位列表里，所以 `key_levels` 的 `kind` 要写准：颈线写 `neckline`，不要写成 `resistance`。

## 形态 `patterns[]`

分类、级别与写法见[形态分类与级别手册](pattern-playbook.md)。

```json
{
  "key": "hs_bottom",
  "name": "头肩底",
  "category": "reversal",
  "timeframe": "intermediate",
  "prior_trend": "down",
  "bias": "bullish",
  "status": "forming",
  "start_date": "2026-10-09",
  "structure": "左肩 3575 / 头 3455 / 右肩待形成 / 颈线 3700",
  "trigger_level": 3700,
  "target_price": 3945,
  "volume_check": "头部缩量、反包放量；突破颈线需放量",
  "failure_implication": "跌破 3455 视为下降趋势延续"
}
```

- `key` 用小写字母、数字和下划线，跨日跟踪同一形态时保持不变，不能重复。
- `category`：`reversal` 反转 / `continuation` 持续 / `bilateral` 方向待突破。
- `timeframe` 由 `start_date` 到基准日的 K 线根数决定（含两端）：≤20 根 `short`，21–120 根
  `intermediate`，>120 根 `major`。起点在 `recent_bars` 窗口（120 根）内时必须与实际根数一致；
  起点早于窗口时只能写 `major`。`start_date` 不能晚于基准日。
- `prior_trend`：`up / down / sideways`。反转与持续形态不能是 `sideways`；反转形态的 `bias` 与前置
  趋势相反且不能为 `neutral`，持续形态的 `bias` 与前置趋势一致（up→bullish，down→bearish）。
- `bilateral` 确认前 `bias` 可为 `neutral`，确认后必须写突破方向。
- `status`：`forming / confirmed / failed`。
- `target_price` 可空；`bias=neutral` 时必须为空，看涨时高于 `trigger_level`，看跌时低于它。

## 情景 `scenarios[]`

```json
{
  "key": "breakout",
  "label": "头肩底突破",
  "probability_pct": 30,
  "direction": "bullish",
  "summary": "回踩 3560–3590 形成右肩后放量突破 3700",
  "expected_path": "12/10≈3570 → 12/22 破 3700 → 1/4≈3800",
  "path_points": [{"trade_date": "2026-12-07", "close": 3605}, "... 共 20 个"],
  "confirmation": "回踩缩量守住 3530，突破日成交 ≥1 万亿元",
  "invalidation": "收盘跌破 3530",
  "pattern_keys": ["hs_bottom"]
}
```

- `key` 用小写字母、数字和下划线，跨日保持稳定。
- `path_points` 的日期必须与 `path_dates` 逐一相同；首日点位相对 `last_close` 偏离不超过 6%。
- 概率合计 100%；方向只能是 `bullish / neutral / bearish`。
- `pattern_keys` 可空，引用的形态必须存在于 `patterns`。

## 风格对 `style_views[]`

```json
{
  "pair_key": "size",
  "numerator_code": "000016",
  "denominator_code": "000852",
  "last_ratio": 0.4512,
  "probabilities": {"numerator": 45, "neutral": 33, "denominator": 22},
  "call": "numerator",
  "call_probability_pct": 45,
  "reference_base_rate_pct": 35.9,
  "base_rate_deviation_note": null,
  "technical_analysis": "比值站上 MA20 且 MA20 拐头向上",
  "confirmation": "比值回踩 MA20 不破",
  "invalidation": "比值收盘跌破 MA60",
  "key_levels": [{"ratio": 0.44, "label": "MA60", "kind": "support"}],
  "change_reason": null,
  "ratio_patterns": [],
  "legs": [
    {"index_code": "000016", "role": "numerator", "trend": "up", "patterns": [],
     "summary": "沿 MA20 上行，回踩缩量"},
    {"index_code": "000852", "role": "denominator", "trend": "down", "patterns": [],
     "summary": "跌破 MA60 后反抽无量"}
  ]
}
```

- 两轴固定：`size` 规模轴 000016 上证50 / 000852 中证1000，`risk` 风险轴 H30269 红利低波 / 399673 创业板50；
  代码必须与 context `style_pairs` 一致，每轴只写一次，发布时两轴都要有。
- 比值 = 分子收盘 / 分母收盘；`numerator` 表示分子（大盘 / 防御）占优，`denominator` 表示分母（小盘 / 成长）占优。
- `probabilities` 合计 100%；`call` 必须是概率最高的一类，`call_probability_pct` 等于该类概率。
- `last_ratio` 等于 context 该轴 `last_ratio`；`reference_base_rate_pct` 等于该轴 `base_rates.rates_pct[call]`，
  该轴没有基率时为 null；判断概率偏离基率超过 15pp 时 `base_rate_deviation_note` 必填。
- context 该轴 `prior_view` 有概率且本版任一类概率变化时，`change_reason` 必填，只写技术事实。
- `key_levels` 可空，`kind` 取 `resistance / support`，`ratio` 是比值数值。
- `ratio_patterns` 可空，元素结构与上证 `patterns[]` 相同，确认价与目标按比值写；级别按 context 该轴
  `recent_ratio_bars` 的根数校验。
- `legs` 每轴必须恰好两条：分子腿 `role=numerator`、分母腿 `role=denominator`，代码与 `STYLE_PAIRS` 一致；
  `trend` 取 `up / down / sideways`；`patterns` 结构与上证 `patterns[]` 相同（含全部逻辑校验），级别按 context
  该腿 `legs[].recent_bars` 的根数校验，可空；`summary` 写量价、均线与关键结构。
- 所有形态的 `start_date` 不得晚于基准日。

## 概率调整 `probability_changes[]`

`{scenario_key, from_pct, to_pct, reason}`：

- 有上一版（context `prior_path_forecast` 非空）时，每个概率有变化或新增的情景都必须有一条；
  `from_pct` 等于上一版概率（新增情景为 null），`to_pct` 等于本版概率。
- 被移除的情景写一条 `to_pct = 0`。
- `reason` 只写技术事实。

## 判断链

- 没有上一版：`initiated`，`previous_horizon_id` 为 null。
- 延续或调整：`continued` / `adjusted`，`previous_horizon_id` 等于 `prior_path_forecast.horizon_id`，
  `chain_id` 等于 `prior_path_forecast.chain_id`。
- 推翻后开新链：`initiated`，使用新的 `chain_id`（`mfc_` 前缀），`previous_horizon_id` 为 null。

## 结算口径

- 行情覆盖 20 个交易日才结算；缺失时等待，到期超过 10 个交易日仍缺失记 unscorable。
- 实际方向按 ±2% 中性带判定；方向命中且 `resolution_rules` 全部成立记 hit，只中其一记 partial，都不中记 miss。
- `invalidation_rules` 在到期前成立记 invalidated，但方向、规则与分数照常计算。
- 分数：方向概率 Brier、情景三分类 Brier、历史基率 Brier；另记口径 `scenario_path_v1` 的路径误差：
  各情景 MAPE、最接近情景及其概率、概率加权 MAPE。
- 风格对口径 `style_pair_v1`：20 日比值变化 `(比值末 / 比值初 − 1) × 100` 落在中性带（规模轴 ±2.5%、风险轴 ±3.5%）
  内为 neutral，否则按符号记 numerator / denominator；记判断命中、判断概率 Brier、三分类 Brier 与基率 Brier，并标注
  两轴一致 / 背离（任一轴中性时不归类）。四条腿任一缺行情时整条预测等待，宽限期过后缺失的轴不计分。
- 成绩单按结算口径汇总（当前只有 `scenario_path_v1`）。每日一版预测的 20 日窗口相邻重叠约 95%，全部样本高度自相关；
  成绩单另给出窗口互不重叠的独立子样本（`independent_*`，按基准日从最早一期起贪心选取：基准日不早于上一条截止日才入选），
  条数即有效样本数，判断是否跑赢基率以独立样本为准；风格对成绩同样附独立样本。
