# 命令速查

前缀：`apps/api/.venv/Scripts/python.exe scripts/trading_practice/practice.py`

| 命令 | 作用 |
|---|---|
| `new [--index C] [--pool broad\|all] [--regime up\|down\|range\|v\|mixed] [--days 40] [--hist 160] [--recent-months 12] [--watch 000001,000300,000852] [--short] [--seed N]` | 开一局 |
| `show [--n 10]` | 最近 N 根 K 线、同期关注、账户 |
| `ind` | 指标快照：均线、MACD、RSI、KDJ、布林、ATR、量能、DMI（ADX、+DI、−DI）、OBV、区间位置、PE 分位 |
| `levels [--entry P] [--lookback 60] [--zones 4]` | 关键价位：均线与布林、波段高低点、斐波那契回撤/延伸、历史回调深度、合成支撑/阻力区间（距离用 % 和 ATR 表示）、ATR / 吊灯 / 结构止损候选 |
| `peer 000300,000852` | 同期指数（归一化），同时加入每日关注和图表 |
| `watch 000001,000300` | 重设每日关注 |
| `order --view V --conf N [--target W] [--fill open\|close\|limit] [--limit P] [--valid D] [--if-close-above P\|--if-close-below P] [--stop P\|none] [--tp P\|none] [--note 理由]` | 记录决策与订单 |
| `rule add --name 转多 --expr 'macd>0 and vol_ratio>1.5'` / `rule list` / `rule off --name 转多` | 监控规则 |
| `next [--n N] [--until 表达式]` | 推进 |
| `end` | 以当前收盘平仓结束 |
| `report` | 结束后的报告（写入会话目录 `report.md`） |
| `stats` | 跨局统计 |
| `journal` | 汇总全部已结束的会话：`journal.md`（助手读）与 `journal.html`（用户看），读取各会话 `review.json` |
| `exprvars` | 表达式可用变量 |

## 规则

- 价格：首根展示 K 线收盘 = 1000；成交量：前 20 日均量 = 100；日期隐藏，练习日从第 1 天开始，
  历史为第 0 天及之前。
- 成本：佣金万 2.5 + 滑点万 5，单边计。
- 成交：开盘单按次日开盘价；尾盘单按次日收盘价，可带收盘价条件；限价买入在最低价 ≤ 限价时
  按 min(开盘, 限价) 成交，限价卖出对称处理，`--valid` 天后失效。
- 止损止盈：按日内最高/最低价判断，触发价为 min/max(开盘, 止损价)；触发当天的尾盘单自动取消。
  新开仓或反手时，`--stop/--tp` 随订单成交后生效；清仓或反手时旧止损止盈清除。
- `--target` 省略表示维持仓位，此时 `--stop/--tp` 立即生效。
- 表达式只支持指标变量（`exprvars`）、数字、比较、四则运算和 and/or/not；`prev_` 前缀取前一日，
  例：`close<ma20`、`macd>0 and prev_macd<=0`、`vol_ratio>1.5 and close>ma10`。

## 每日输出模板

```markdown
计划已记录：<观点/置信度/动作/止损>。<成交或触发事件>

## 第 N 天

| 开 | 高 | 低 | 收 | 涨跌 | 量（相对） |
|---|---|---|---|---|---|
| … | … | … | … | **±x.xx%** | xx.x（量比 x.xx） |

- **走势**：开盘位置、盘中路径、收盘位置、影线；与均线和关键位的关系。
- **量能**：当日 / 前 20 日均量，和前几天比。
- **同期指数**：各关注指数当日涨跌；主指数相对强弱。
- **指标**：MACD 柱变化、RSI、KDJ、布林 %b 与带宽，只写变化最值得注意的。
- **账户**：净值、仓位、均价、止损距离（与 ATR 对比）、同期指数从第 0 天起的涨跌。

请给出你第 N+1 天的交易计划。
```

只写事实。可以补一条与用户计划相关的知识或一致性提醒，不写方向判断。
