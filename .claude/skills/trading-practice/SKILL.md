---
name: trading-practice
description: >
  用系统里的历史指数日线做盲测模拟交易练习（练盘感）：随机或按条件选一段隐藏日期的 K 线，
  逐日放出数据，记录用户的观点、置信度、订单和止损，结束后揭晓时间段、补充当时市场背景并
  复盘评价。适用于"开一局盘感练习""模拟交易练习""继续练习/下一天""快进到…""结束本局出报告"
  "看看我的练习统计/练习档案"等请求。不用于策略回测、策略优化、日报或个人预测，不提供投资建议。
---

# 盘感练习（盲测模拟交易）

用户扮演交易者，Claude 扮演发牌员和教练。用户看不到日期，只能根据已放出的 K 线、指标和
同期指数做决策；Claude 负责逐日推进、记账，最后揭晓并复盘。

先读仓库根目录 `AGENTS.md` 和本文件；命令细节见 [命令速查](references/commands.md)，
复盘写法见 [复盘指南](references/review.md)。

## 引擎

- 脚本：`scripts/trading_practice/practice.py`，只读数据库，不写任何业务表。
- 运行（仓库根目录）：`apps/api/.venv/Scripts/python.exe scripts/trading_practice/practice.py <命令>`
- 会话数据：`tmp/trading-practice/sessions/<会话ID>/`（git 忽略），当前会话记在
  `tmp/trading-practice/current.txt`。
- 图表：每条命令都会刷新 `chart.html`。用 `.claude/launch.json` 的 `trading-practice`
  预览（静态服务 8765 端口，根目录 `tmp/trading-practice`）打开
  `http://localhost:8765/sessions/<会话ID>/chart.html`；Windows 文件预览不执行脚本，必须走本地服务。
- 练习档案：`journal` 汇总全部已结束的会话，生成 `tmp/trading-practice/journal.md`（给助手读的
  结构化档案）和 `journal.html`（给用户看的完整页面，`http://localhost:8765/journal.html`）。
  每局复盘写在会话目录 `review.json`，格式见 [复盘指南](references/review.md#reviewjson-格式)。

## 硬约束（防泄露）

1. **只用引擎输出**。不读 `vault.bin`，不解码它，不用 MCP / SQL / 其他脚本查询练习窗口的
   行情或日期，不在 `end` 之前运行 `report`。
2. **条件推进只用引擎**：`next --until <表达式>`、`rule add`。不要自己写循环拼条件。
   自写脚本取错字段会提前推进，导致 Claude 看到后面的数据。
3. **练习中只讲事实和知识**：可以描述盘面、解释指标或交易概念，可以指出用户计划和动作之间的
   矛盾（例如担心回调却设"创新高才减仓"），可以提醒缺少止损。不给方向暗示，不说"小心后面"
   "这里是好机会"之类的话。
4. 如果 Claude 意外看到了未放出的数据，要立刻告诉用户，并说明之后只报客观数字，让用户决定
   是否继续本局。
5. 涉及仓位的用语只在练习语境内使用，不把复盘结论表述为对真实市场的买卖建议。

## 工作流

### 1. 开局

- 先读 `tmp/trading-practice/journal.md`（存在时），了解反复出现的问题和上一局留下的练习重点；
  开局时提醒用户这几条重点。档案只涉及用户的交易习惯，不影响本局防泄露。
- 默认：`new`（宽基池随机，排除最近 12 个月，历史 160 根，练习期最多 40 天，不允许做空）。
- 用户指定指数、行情类型、练习长度或允许做空时，加 `--index / --regime / --days / --short`。
  选行业或新指数时，提醒用户指数的成立时间本身会暴露大致年代。
- 开局后告诉用户：指数名称（不告诉时间）、规则（成本、成交方式、归一化）、当前盘面摘要，
  然后请用户给出第 1 天的计划。

### 2. 每日循环

1. 用户要数据时：`show --n N`、`ind`、`peer <代码>`（同时加入每日关注）、`watch <代码列表>`。
   用户要支撑/阻力或止损价位时运行 `levels`（有计划入场价加 `--entry`），在它的输出上解释，
   不要手算。
2. 把用户计划翻译成 `order`：
   - 观点 `--view long|short|neutral`、置信度 `--conf 1-5`、理由 `--note`（用用户原话概括）。
   - 仓位变化：`--target`，省略即维持。成交方式 `--fill open|close|limit`。
     条件尾盘单用 `--if-close-above/--if-close-below`。
   - 止损止盈：`--stop/--tp`；用户说"按你建议移动止损"时，按 [复盘指南](references/review.md)
     的止损方法给出具体价位和依据，再写入。
   - 不允许做空时，"看空"只能是空仓或减仓。
   - 用户给出转多/转空条件时，用 `rule add --name --expr` 记下，结束后会自动检验。
3. 推进：`next`（1 天）、`next --n N`、`next --until '<表达式>'`。遇到成交、规则触发或条件成立
   时引擎会停下；把停下的原因原样转告用户。
4. 每天按 [每日输出模板](references/commands.md#每日输出模板) 汇报，然后请用户给下一天的计划。

### 3. 结束与复盘

1. 用户说结束，或到期：先 `end`，再 `report`。
2. 用 WebSearch 检索练习期内的市场背景：大盘阶段、政策、板块消息、海外因素。把关键事件按
   报告中的"练习日 ↔ 真实日期"对到练习日。
3. 按 [复盘指南](references/review.md) 输出：揭晓、背景时间线、结果、做得好的、需改进的，
   列出来源链接。
4. 把复盘写成会话目录下的 `review.json`，运行 `journal` 刷新档案，告诉用户 `journal.html`
   的地址。`journal` 报格式错误时修正后重跑。
5. 询问是否开下一局；用户问长期表现时运行 `stats` 或打开档案。

## 与其他技能的边界

- 练习中反复出现、可以量化的教训，用户想沉淀时转给 `market-experience-card` 技能。本技能
  不直接创建经验卡。
- 练习不进入研究台账、N 统计或策略验收，与策略回测口径无关。
