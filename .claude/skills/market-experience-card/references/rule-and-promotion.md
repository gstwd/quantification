# 经验规则与晋升契约

## 草稿 JSON

`experience-card validate|publish|analyze` 接收完整 `ExperienceCardDraft`：

```json
{
  "experience_id": null,
  "title": "多日情绪冰点后可能反弹",
  "maturity": "observing",
  "applicability": "watch",
  "horizons": ["next_week"],
  "scope": ["A股整体", "沪深300"],
  "horizon": "未来一周",
  "raw_insight": "市场多日情绪冰点后大概率反弹。",
  "current_rule": "最近5个交易日至少3日情绪温度低于20，未来5个交易日出现规定强度反弹。",
  "rule": {
    "schema_version": "experience_rule_v1",
    "index_code": "000300",
    "trigger": {
      "logic": "all",
      "lookback_days": 5,
      "minimum_days": 3,
      "conditions": [
        {
          "feature": {"source": "market", "key": "sentiment_score", "params": {}},
          "operator": "lt",
          "threshold": 20
        }
      ]
    },
    "outcomes": [
      {
        "horizon_key": "next_week",
        "horizon_days": 5,
        "metric": "max_return_pct",
        "operator": "gte",
        "threshold": 2,
        "benchmark_index_code": null
      }
    ],
    "cooldown_days": 5
  },
  "trigger_conditions": ["最近5日出现3日情绪冰点"],
  "outcome_definition": "未来5个交易日内最大涨幅至少2%",
  "historical_logic": "集中卖压释放后，若成交和广度出现止跌，短期均值回归概率提高。",
  "counterexamples": ["流动性冲击尚未结束时，冰点可以持续"],
  "future_factor_candidates": ["sentiment_score", "market_breadth", "turnover_ratio"],
  "tags": ["情绪", "均值回归"],
  "change_summary": "首次把个人观察整理为可测规则",
  "created_by": "claude"
}
```

## 特征引用

### 市场特征

- `market.sentiment_score`
- `market.advance_ratio_pct`
- `market.median_change_pct`
- `market.turnover_billion`
- `market.turnover_vs_20d_pct`
- `market.limit_up`
- `market.limit_down`
- `market.main_net_inflow_billion`
- `market.option_pcr`
- `market.if_basis`

### 指数特征

- `index.close`
- `index.return_1d`
- `index.return_5d`
- `index.return_20d`
- `index.return_60d`
- `index.volume_ratio_20d`
- `index.valuation_percentile`
- `index.rolling_low_distance_252d`

### 正式因子

```json
{
  "source": "factor",
  "key": "rsi",
  "params": {"period": 14}
}
```

`key` 使用因子模板 ID；参数必须符合因子中心参数 schema。MACD 输出为
`dif|dea|hist`，KDJ 输出为 `k|d|j`。

技术结构模板用 `output` 选择数值分量（均只用目标日及之前数据，摆动点在右侧
`swing_span` 根 K 线后才确认）：

- `trendline`：`direction` 为 `up|down`；`output` 为 `slope_pct_per_day`（日均斜率%）、
  `distance_pct`（收盘距线%）、`touch_count`、`bars_since_touch`、`valid`（0/1）、`broken`（0/1）。
- `price_level`：`output` 为 `support_distance_pct`、`resistance_distance_pct`、
  `support_touches`、`resistance_touches`、`breakout_distance_pct`、`role_state`（+1 阻挡转支撑，
  −1 支撑转阻挡，0 无）。
- `pattern_event`：`output` 为 `pullback_hold`、`breakout_retest_hold`、`support_break_reclaim`、
  `double_top_confirmed`、`double_bottom_confirmed`，取值 0/1，条件写 `gt 0.5`。
- `trend_regime`：`output` 为 `trend_strength`（−1~1）或 `range_strength`（0~1）。
- `round_number_distance`：参数 `step`，输出收盘距最近整数关口的有符号百分比。
- `td_sequential`：参数 `window`（回放窗口，默认 120）；`output` 为 `setup_count`（−9~+9，负为买入结构）、
  `countdown`（−13~+13）、`buy_setup`、`sell_setup`、`buy_countdown_13`、`sell_countdown_13`（0/1，仅触发当日为 1，
  条件写 `gt 0.5`）、`setup_perfected`（±1）、`tdst_support_distance_pct`、`tdst_resistance_distance_pct`。

窗口内未形成对应结构时取值为空，条件按不满足处理。

## 比较与结果

- 运算符：`gt / gte / lt / lte / eq / neq`
- 结果周期：`next_day=1`、`next_week=5`、`next_month=20`、`next_year=252`
- 结果指标：
  - `end_return_pct`
  - `max_return_pct`
  - `min_return_pct`
  - `max_drawdown_pct`
  - `relative_end_return_pct`
- 相对收益必须指定 `benchmark_index_code`。
- `cooldown_days` 至少等于结果周期，避免重叠样本被重复计数；只有研究原因明确时才使用更长冷却期。

## 历史分段

- 发现期：`2016-01-01` 至 `2023-12-31`
- 内部留出：`2024-01-01` 至 `2025-12-31`
- 前瞻验证：`2026-01-01` 起

报告必须同时给出三个区间的样本数。前瞻期不得用于调触发阈值。

## 晋升门槛

### observing → candidate

- 至少20个独立事件。
- 至少8个内部留出事件。
- 命中率高于同区间无条件基准。

### candidate → validated

- 至少50个独立事件。
- 至少10个内部留出事件。
- 当前语义版本后至少20个前瞻事件。
- 命中率相对基准的90% Wilson 下限为正。

系统只输出评估结论。用户明确确认后，skill 才执行：

```bash
python -m quant_etf_api.cli experience-card promote \
  --id <ID> --to candidate --reason "<用户确认的理由>" --approved-by human
```

## 版本规则

- 修改触发条件、窗口、结果指标、阈值、指数范围或冷却期 → 新版本。
- 只改错别字、不改变语义 → 可不升版本，但正式记录仍以数据库内容哈希为准。
- 新版本自动回到 `observing`，前瞻样本重置。
- 旧案例不能迁移成新版本证据。
