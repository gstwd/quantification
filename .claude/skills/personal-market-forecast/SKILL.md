---
name: personal-market-forecast
description: >
  基于已发布的 A 股研究日报、正式因子和个人经验卡，生成并复盘日、周、月、年多周期
  个人市场预测。适用于“生成最新已完成交易日的个人预测”“复盘个人预测”
  “更新价格判断链”等请求；不补生成历史预测，不生成正式日报、不筛选个股、
  不提供实盘交易指令。
---

# 个人市场预测

把日报事实、正式技术指标和个人经验卡组合成可结算、可连续复盘的个人研究判断。
生成必须由用户明确发起。所有数值来源只允许项目 CLI 输出的 context、日报和历史预测。

先读仓库根目录 `AGENTS.md`、本文件和
[预测内容契约](references/forecast-contract.md)。

## 硬约束

1. 不调用 `quant-postgres` MCP，不直接读写数据库，不启动 API、worker 或数据同步。
2. 预测只能针对默认快照的最新已完成交易日 `L`。先运行不带 `--date` 的
   `daily-report snapshot`，以 `facts.report_date` 确定 `L`；用户指定的
   `as_of_trade_date` 必须等于 `L`。
3. 历史日报不赋予补预测资格。目标日早于 `L` 时停止；已有历史预测只允许通过
   `resolve/show` 复盘和结算，不得创建新的历史预测版本。
4. 必须存在与 `L` 一致的已发布日报；没有日报时停止，并提示先使用
   `market-daily-report`。
5. `generated_at` 使用实际生成时刻，不得伪造成基准日或历史时间；预测内容只使用
   context 中截至 `L` 收盘可见的信息。
6. 每次生成前先运行 `personal-forecast resolve` 结算到期判断，再读取新的 context。
7. 所有行情、因子、估值、市场特征和经验状态必须来自 context；不得自行补数或编造值。
8. 必须覆盖 `next_day / next_week / next_month / next_year` 四个周期。短中期是主判断，
   长期结论只作为背景，不可用长期估值替代短线确认。
9. `observing` 经验强制0调整。`candidate` 单卡最多 ±5pp，`validated` 单卡最多 ±10pp，
   每周期经验净调整最多 ±20pp。
10. 每周期情景概率必须合计100%，并给出确认条件、推翻条件和确定性结算规则。
11. 判断必须可证伪，不允许使用“可能涨也可能跌”式回避。允许中等强度方向概率，但必须明确
   基准情景和失效条件。
12. 只研究 A 股指数和宽基。不得输出个股名单、买卖动作、目标仓位比例或收益承诺。
13. 技术基础概率从 context `base_rates` 出发：取主指数、本周期、所选方向的无条件频率，
    原样写入 `reference_base_rate_pct`；`base_probability_pct` 偏离它超过 15pp 时必须写
    `base_rate_deviation_note`。条件频率（趋势、RSI、波动分桶）只作参考，窗口重叠，样本量看
    `effective_samples`。主指数没有基率时 `reference_base_rate_pct` 留空。
14. 推翻条件除文字外，尽量写成 `invalidation_rules`（特征取 context `feature_catalog`
    或正式因子）。`resolve` 逐日判定，首次成立即把周期标为推翻，到期后照常计分，
    推翻不能用来回避计分。

## 工作流

1. 确定最新已完成交易日：

   ```bash
   python -m quant_etf_api.cli daily-report snapshot \
     --output <临时目录>/daily-report-latest.json
   ```

   读取 `facts.report_date` 作为 `L`。用户未指定日期时使用 `L`；指定日期不等于 `L`
   时停止，并说明“个人预测只允许最新已完成交易日”。
2. 确认真实基准日 `L` 存在已发布日报：

   ```bash
   python -m quant_etf_api.cli daily-report show --date <L>
   ```

   没有日报时停止，不要先结算或生成 context。
3. 结算到期预测：

   ```bash
   python -m quant_etf_api.cli personal-forecast resolve --date <L>
   ```

   输出的 `resolved` 是本次结算结果，`waiting` 是行情尚未覆盖完整的到期周期：向用户说明缺哪几天，
   不要自行同步数据；到期超过 10 个交易日仍缺数据的周期会记为 unscorable。
   复盘整体表现时运行 `personal-forecast scorecard`（只读）。

4. 生成只读上下文：

   ```bash
   python -m quant_etf_api.cli personal-forecast context \
     --date <L> --output <临时目录>/forecast-context.json
   ```

5. 阅读 context 中的日报哈希、特征快照、全部经验评估、上一周期判断和 warnings。
6. 按
   [预测内容契约](references/forecast-contract.md)
   生成完整 JSON；写清技术基础、经验调整和最终方向概率的差异。
7. 校验：

   ```bash
   python -m quant_etf_api.cli personal-forecast validate --file <预测JSON>
   ```

8. 校验通过后直接发布：

   ```bash
   python -m quant_etf_api.cli personal-forecast publish --file <预测JSON>
   ```

9. 返回发布结果和 `/daily-report?date=<L>&view=forecast` 查看入口。

## 判断质量

- 先写市场当前状态，再写基准情景、替代情景和推翻条件。
- 技术基础概率与经验调整分开列出；不要用经验卡重复支持同一技术信号。
- 冲突经验不静默抵消；降低总信心并说明哪组环境条件尚未统一。
- 复盘时区分方向错误、目标区间错误、时点错误、路径错误和事件覆盖错误。
- 上一判断被明确推翻时开启新链；普通方向修正使用 `adjusted`，结构未变使用 `continued`。
- “底部区间”“估值不贵”必须与价格确认、成交和广度条件同时出现。
