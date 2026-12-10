# 命令速查

前缀：`apps/api/.venv/Scripts/python.exe scripts/trading_practice/paper.py`

| 命令 | 作用 |
|---|---|
| `init [--cash 1000000] [--commission 0.00005] [--min-fee 0.2] [--slippage 0.0005] [--bench 000300] [--reset]` | 开户；`--reset` 把旧账户归档到 `tmp/paper-trading/archive/<时间>/` |
| `etf [list]` / `etf add --code C --name N --index I --fee F [--div D] [--ref-price P] [--cat 类别]` / `etf remove --code C` / `etf cat --code C --cat 类别` | ETF 池；有持仓、委托或定投的 ETF 不能重新登记或移除，类别随时可改 |
| `limits [--max-weight 30] [--max-loss 1] [--cat-cap 宽基=80,行业=30] [--clear]` | 组合风险上限（百分数，单项写 `none` 清除）：单只 ETF 占比、单笔止损亏损占总资产、类别占比；只提示，不拒单。不带参数时显示当前上限和按最新收盘的超限情况 |
| `status` | 结算并显示账户、持仓、待成交委托、定投计划 |
| `quote` / `quote --code C [--n 10]` | ETF 池 1/5/20/60 日涨跌；单只最近 N 根 K 线 |
| `ind --code C` | 技术指标快照（口径同盘感练习） |
| `levels --code C [--entry P] [--lookback 60] [--zones 4]` | 支撑阻力合成区间与止损候选 |
| `size --code C --risk 1 --stop P [--entry E]` | 按单笔风险（总资产的 %，`1` 与 `1%` 同义）与止损距离反推买入份数，只计算不下单 |
| `order --code C [--side buy\|sell] (--amount A\|--shares N\|--target W\|--all) [--type open\|limit\|stop\|close] [--price P] [--valid N] [--if-close-above P\|--if-close-below P] [--stop P] [--tp P] [--view long\|short\|neutral] [--conf 1-5] [--note 理由]` | 下单；`--type` 默认 open。买单登记后打印交易计划（预计份数、止损风险、盈亏比）和触碰风险上限的提示 |
| `protect --code C [--stop P\|none] [--tp P\|none]` | 设置或清除持仓止损止盈 |
| `orders [--all] [--n 30]` | 待成交委托；`--all` 含已结束的 |
| `cancel <委托号>` | 撤单 |
| `dca add --code C --amount A --every week\|month [--day 1-20]` / `dca list` / `dca off --id D` | 定投计划 |
| `rebalance --weights 510300=0.5,510500=0.3 [--type open\|close] [--note]` | 按目标权重再平衡，未列出的持仓清仓 |
| `cash --deposit A` / `cash --withdraw A` | 入金 / 出金（收益按时间加权，不受资金进出影响） |
| `settle` | 只结算并显示状态 |
| `trades [--since 日期]` | 成交记录 |
| `note --text 内容` | 交易笔记，进入报告的决策日志 |
| `report --period week\|month [--key 2026-W50\|2026-12]` | 周报 / 月报，写入 `reports/`；含交易计划与加仓统计、成交的计划盈亏比 / 实际 R，设了上限时含「风险上限」一节 |

## 生效时刻（北京时间，按实际下单时刻判定）

| 委托 | 当天生效的截止时刻 | 超过后 |
|---|---|---|
| 开盘价、限价、触发单、`protect` | 09:30 前 | 作用于下一个交易日 |
| 尾盘收盘价单 | 15:00 前 | 作用于下一个交易日 |

周末和节假日下的单作用于之后的第一根 K 线。撤单按同类委托的时限生效：生效前撤单立即撤销；
已经生效的委托，撤单时刻之前的 K 线照常撮合。

## 成交规则

- 一根 K 线内的顺序：撤单与止损止盈生效 → 定投生成 → 开盘价单 → 限价单 → 持仓止损止盈 →
  触发单 → 尾盘单。同一阶段先卖后买。
- 开盘价单按开盘价，尾盘单按收盘价，都计滑点，四舍五入到 0.001 元。
- 限价：买入在最低价 ≤ 限价时按 min(开盘, 限价) 成交，卖出对称，不计滑点。默认只当日有效，
  `--valid N` 表示 N 个交易日。
- 触发单：突破买入在最高价 ≥ 触发价时按 max(开盘, 触发价) 成交；跌破卖出在最低价 ≤ 触发价时按
  min(开盘, 触发价) 成交；计滑点，撤销前一直有效。
- 持仓止损止盈按日内最高 / 最低价判断，卖出全部可卖份额；触发当天该 ETF 的尾盘单取消。
- **T+1**：当天买入的份额当天不能卖；随买单的止损止盈从下一交易日起生效。
- 买入按 100 份一手向下取整，现金不足时缩减到买得起的手数，一手都买不起则拒单。
- 佣金按成交额 × 费率计，单笔不足最低佣金时按最低收；没有印花税。
- 目标仓位单按当时价位计算差额，差额不足一手时不成交（记为"目标仓位已满足"）。
- 定投：每周第一根 K 线，或每月 `--day` 日起的第一根 K 线，生成一笔按金额的尾盘买单。
- 计划复核（只对用户买单）：建仓成交时记录初始止损止盈；加仓成交时检查亏损加仓、倒金字塔（按
  成交金额比上一层）、止损未跟进；卖出时持仓有初始止损则记实际 R = 每份净盈亏 ÷（建仓价 − 初始
  止损）。止损止盈取下一交易日起生效的值。
