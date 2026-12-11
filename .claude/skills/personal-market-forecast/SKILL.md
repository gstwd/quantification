---
name: personal-market-forecast
description: >
  以纯技术角度生成、每日更新并复盘上证指数未来一个月（20 个交易日）的情景路径预测：
  3–5 个互斥情景各带逐日模拟路径与概率，依据 K 线形态、量价和技术指标调整。适用于
  “更新情景”“生成最新已完成交易日的个人预测”“复盘个人预测”“调整模拟路径/概率”等请求；
  不补生成历史预测，不生成正式日报，不筛选个股，不提供实盘交易指令。
---

# 个人市场预测：一个月情景路径（纯技术）

把上证指数最近的 K 线形态、量价和技术指标整理成可结算、可逐日对照的情景路径判断。
生成由用户每日明确发起（通常说“更新情景”）。所有数值只能来自项目 CLI 输出的 context、
日报和历史预测。

先读仓库根目录 `AGENTS.md`、本文件、[预测内容契约](references/forecast-contract.md)和
[形态分类与级别手册](references/pattern-playbook.md)。

## 硬约束

1. 不调用 `quant-postgres` MCP，不直接读写数据库，不启动 API、worker 或数据同步。
2. 只针对默认快照的最新已完成交易日 `L` 预测。先运行不带 `--date` 的
   `daily-report snapshot`，以 `facts.report_date` 确定 `L`；用户指定的日期必须等于 `L`。
3. 历史日报不赋予补预测资格。目标日早于 `L` 时停止；历史预测只允许 `resolve/show` 复盘。
4. 必须存在与 `L` 一致的已发布日报（作为数据就绪的准入门槛）；没有日报时停止，并提示先用
   `market-daily-report`。
5. **纯技术**：概率与路径只依据价格、成交、均线、技术指标和形态结构。日报里的新闻、政策、
   资金叙事和估值不进入概率，也不写进技术理由。
6. 每次生成前先运行 `personal-forecast resolve` 结算到期预测，再读取新的 context。
7. `generated_at` 使用实际生成时刻；内容只使用截至 `L` 收盘可见的信息。
8. 情景 3–5 个、互斥、概率合计 100%；情景键跨日保持稳定（例如 `breakout / range / breakdown`），
   新增或移除情景要在 `probability_changes` 中写明。
9. 判断必须可证伪：每个情景写确认与失效条件，整体写推翻条件和确定性结算规则。不允许
   “可能涨也可能跌”式回避；基准情景必须明确。推翻条件除文字 `invalidations` 外，至少一条写成
   结构化 `invalidation_rules`（通常是 `index.close` 越过关键位），否则校验拒绝发布。
10. 只研究 A 股指数。不得输出个股名单、买卖动作、目标仓位比例或收益承诺。

## 每日工作流

1. 确定最新已完成交易日：

   ```bash
   python -m quant_etf_api.cli daily-report snapshot --output <临时目录>/daily-report-latest.json
   ```

   读取 `facts.report_date` 作为 `L`。
2. 确认 `L` 有已发布日报：`python -m quant_etf_api.cli daily-report show --date <L>`。
3. 结算到期预测：`python -m quant_etf_api.cli personal-forecast resolve --date <L>`。
   `waiting` 表示行情尚未覆盖完整，向用户说明缺哪几天，不要自行同步数据。
4. 生成只读上下文（计算较慢，通常需要数分钟，放后台运行）：

   ```bash
   python -m quant_etf_api.cli personal-forecast context --date <L> --output <临时目录>/forecast-context.json
   ```

5. 阅读 context：`recent_bars`（120 根日线与 MA5/10/20/60）、`recent_weekly_bars`（60 根周线与
   周 MA10/20/40，最后一根的 `trading_days` 可能不足一周）、`technical_structure`（算法给出的
   趋势线、支撑阻力区、摆动高低点、形态事件、跳空缺口与 TD 序列，`errors` 非空时说明哪部分缺失）、
   `features["000001"]`（RSI、MACD、KDJ、
   量比、波动率、60 日趋势环境 `trend_regime` 的趋势强度与横盘强度、全市场涨跌家数与成交额等，
   只含价格与成交类特征）、`base_rates` 中 000001 的 `next_month`、`path_dates`、`prior_path_forecast`、
   warnings，以及 `style_pairs`（规模轴 上证50/中证1000、风险轴 红利低波/创业板50 的比值
   `recent_ratio_bars`、比值技术结构 `ratio_structure`、阶段变化、250 日高低点距离、`base_rates`、上一版该轴判断
   `prior_view`，以及四条腿各自的 `legs[]`：与上证同口径的 120 根日线、60 根周线和 `technical_structure`）。
6. 技术分析，顺序固定：
   - 按[形态手册](references/pattern-playbook.md)的顺序识别形态：先定前置趋势，再定中期结构，
     再定短期结构，最后写清两级关系。每个形态标明反转 / 持续 / 待突破、短期 / 中期 / 大级别、
     确认价位、测算目标、量能是否配合和失败含义，写入 `patterns`；`pattern_state` 写主导形态摘要
     并用 `primary_pattern_key` 指向它；测算目标按手册「测算目标的约束」校验；
   - 指数相互验证：关键信号出现时检查其他宽基与上涨面是否同向，非确认要下调突破情景概率；
   - 量价：放量/缩量与涨跌是否配合；
   - 均线与指标：排列、乖离、背离、超买超卖，按手册「指标使用纪律」解读，指标不单独决定方向；
   - 对照 `prior_path_forecast`：当日 K 线落在哪条路径附近、哪些确认或失效条件已经出现。
7. 重画路径：以 `last_close` 为起点重新锚定，每个情景给出 20 个逐日点位
   （日期与 `path_dates` 一一对应），并写文本锚点 `expected_path`。
8. 调整概率：每个变化都写入 `probability_changes`，`from_pct` 等于上一版，理由只写技术事实
   （例如“放量跌破 3530，右肩失败”）。没有上一版时 `revision_action=initiated`。
8a. 风格对判断：对 `style_pairs` 的两轴逐一判断未来 20 个交易日比值方向，写入 `style_views`（两轴必填）。
   先按[形态手册](references/pattern-playbook.md)分析比值本身（`recent_ratio_bars` + `ratio_structure`），
   有成形结构写入 `ratio_patterns`（价位按比值写）；再对四条腿逐一做与上证相同顺序的形态分析，写入 `legs`
   （每轴两条腿必填：趋势、`patterns`、摘要；没有成形结构时 `patterns` 为空）。比值先于腿转向，
   腿部形态用于确认切换并说明由哪一侧驱动（例如「防御补跌」还是「成长强攻」）。三分类概率 `numerator / neutral / denominator`
   合计 100%，`call` 取概率最高一类；`last_ratio`、`reference_base_rate_pct`（该轴 `base_rates.rates_pct[call]`）
   原样照抄；偏离基率超过 15pp 写 `base_rate_deviation_note`；相对 `prior_view` 概率有变化写 `change_reason`。
   两轴同侧为一致、异侧为背离，背离时在 `technical_analysis` 说明主线可能落在哪个「角落」（大盘成长 / 小盘价值）。
9. 按[预测内容契约](references/forecast-contract.md)写完整 JSON，文字字段遵守契约的「篇幅预算」（结论 ≤ 120 字、技术分析 ≤ 400 字、关键价位 ≤ 8 项等），然后校验并发布：

   ```bash
   python -m quant_etf_api.cli personal-forecast validate --file <预测JSON> --context <临时目录>/forecast-context.json
   python -m quant_etf_api.cli personal-forecast publish --file <预测JSON>
   ```

   `validate --context` 按第 4 步的 context 文件校验，几秒完成，校验失败时改完 JSON 反复运行即可；
   `publish` 总是按当前数据库重新生成 context 再校验（数分钟），期间日报或行情有变会在这里报快照过期。

10. 在对话里用图展示本版路径（实际收盘 + 各情景虚线 + 关键价位），简述相对上一版的调整和两轴风格判断
    （各轴判断与概率、两轴是否一致、比值与四条腿的关键形态），并给出页面入口 `/daily-report?date=<L>&view=forecast`。

## 判断链

- 结构未变、只微调路径：`continued`；概率或基准情景有实质变化：`adjusted`。
  两者都要绑定 `previous_horizon_id = prior_path_forecast.horizon_id`，沿用 `chain_id`。
- 上一判断的核心结构被明确推翻（例如头肩底情景的颈线逻辑失效、基准情景整体失败）时开新链：
  `initiated`，使用新的 `chain_id`，`previous_horizon_id` 为空，并在 `revision_reason` 说明。

## 判断质量

- 先写形态与当前位置，再写基准情景、替代情景和推翻条件。结构化推翻条件取基准情景真正失效的价位
  （例如震荡基准取箱体上下沿外侧、头肩底取头部低点），不要取盘中噪声会碰到的价位，也不要取基准日已越过的价位。
- 路径要符合形态逻辑：回踩、突破、反抽、加速都要体现在点位节奏上，不要画直线。
  短期形态决定前几个拐点，中期形态决定颈线附近的分叉与终点区域；情景用 `pattern_keys`
  标明依据的形态。
- 反转形态没有前置趋势不成立，持续形态逆向突破往往变成反转；形态失败本身就是替代情景。
- 历史基率只作锚：方向概率偏离 `reference_base_rate_pct` 超过 15pp 时写 `base_rate_deviation_note`。
- 风格判断是相对强弱，不是两条腿各自的涨跌：大盘下跌时防御一侧往往因为跌得少而占优。
  复盘时看成绩单 `style_rows` 中两轴一致与背离的命中率差异。
- 复盘成绩以独立样本（`independent_*`）为准：每日预测窗口大量重叠，全部样本的命中率会夸大可信度；
  独立样本不足 10 个时只作参考，不据此调整判断方法。
- 风格切换最早的信号在比值本身：2016 年以来一条腿跌破自身 MA60、另一条腿仍在 MA60 上方时，比值
  全部已先穿越自身 MA60（中位提前 5–32 个交易日）。比值跌破 MA60 而 MA60 仍在上行时常是趋势中的回踩，
  之后 20 日回到原主导侧的比例（32–47%）高于完成切换的比例（18–28%），不要把单一均线信号当作切换确认。
- 复盘时区分方向错误、关键价位错误、时点错误和路径形态错误；形态错误再区分类别判断错误
  （把中继当反转）和级别判断错误（把短期波动当中期结构）。
