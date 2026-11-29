---
name: personal-market-forecast
description: >
  基于已发布的 A 股研究日报、正式因子和个人经验卡，生成并复盘日、周、月、年多周期
  个人市场预测。适用于“生成今天的个人预测”“复盘个人预测”“更新价格判断链”等请求；
  不生成正式日报、不筛选个股、不提供实盘交易指令。
---

# 个人市场预测

把日报事实、正式技术指标和个人经验卡组合成可结算、可连续复盘的个人研究判断。
生成必须由用户明确发起。所有数值来源只允许项目 CLI 输出的 context、日报和历史预测。

先读仓库根目录 `AGENTS.md`、本文件和
[预测内容契约](references/forecast-contract.md)。

## 硬约束

1. 不调用 `quant-postgres` MCP，不直接读写数据库，不启动 API、worker 或数据同步。
2. 必须存在与预测基准日一致的已发布日报；没有日报时停止，并提示先使用
   `market-daily-report`。
3. 每次生成前先运行 `personal-forecast resolve` 结算到期判断，再读取新的 context。
4. 所有行情、因子、估值、市场特征和经验状态必须来自 context；不得自行补数或编造值。
5. 必须覆盖 `next_day / next_week / next_month / next_year` 四个周期。短中期是主判断，
   长期结论只作为背景，不可用长期估值替代短线确认。
6. `observing` 经验强制0调整。`candidate` 单卡最多 ±5pp，`validated` 单卡最多 ±10pp，
   每周期经验净调整最多 ±20pp。
7. 每周期情景概率必须合计100%，并给出确认条件、推翻条件和确定性结算规则。
8. 判断必须可证伪，不允许使用“可能涨也可能跌”式回避。允许中等强度方向概率，但必须明确
   基准情景和失效条件。
9. 只研究 A 股指数和宽基。不得输出个股名单、买卖动作、目标仓位比例或收益承诺。

## 工作流

1. 确定基准交易日。用户未指定时使用最近已发布日报交易日。
2. 结算到期预测：

   ```bash
   python -m quant_etf_api.cli personal-forecast resolve --date <基准交易日>
   ```

3. 生成只读上下文：

   ```bash
   python -m quant_etf_api.cli personal-forecast context \
     --date <基准交易日> --output <临时目录>/forecast-context.json
   ```

4. 阅读 context 中的日报哈希、特征快照、全部经验评估、上一周期判断和 warnings。
5. 按
   [预测内容契约](references/forecast-contract.md)
   生成完整 JSON；写清技术基础、经验调整和最终方向概率的差异。
6. 校验：

   ```bash
   python -m quant_etf_api.cli personal-forecast validate --file <预测JSON>
   ```

7. 校验通过后直接发布：

   ```bash
   python -m quant_etf_api.cli personal-forecast publish --file <预测JSON>
   ```

8. 返回发布结果和 `/daily-report?date=<交易日>&view=forecast` 查看入口。

## 判断质量

- 先写市场当前状态，再写基准情景、替代情景和推翻条件。
- 技术基础概率与经验调整分开列出；不要用经验卡重复支持同一技术信号。
- 冲突经验不静默抵消；降低总信心并说明哪组环境条件尚未统一。
- 复盘时区分方向错误、目标区间错误、时点错误、路径错误和事件覆盖错误。
- 上一判断被明确推翻时开启新链；普通方向修正使用 `adjusted`，结构未变使用 `continued`。
- “底部区间”“估值不贵”必须与价格确认、成交和广度条件同时出现。
