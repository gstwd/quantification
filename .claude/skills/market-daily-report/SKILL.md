---
name: market-daily-report
description: >
  生成并发布 A 股每日量化研究简报。适用于“生成今天的日报”“补跑最近 5 个交易日的日报”
  “运行每日市场简报”等请求。使用项目 CLI 从 PostgreSQL 生成确定性事实快照，
  再由 Claude 检索并核验截止时点内的公开新闻、补写研究解读，最终直接发布到系统数据库。
  不用于策略优化、回测参数调整、投资建议或自动交易。
---

# 每日 A 股量化研究简报

先读仓库根目录 `AGENTS.md`、本发明内容和
[内容契约](references/content-contract.md)。数据与新闻只作为研究事实，不得写成
投资建议、买卖信号或自动交易依据。

## 硬约束

1. **限制历史补跑范围。** 先运行不带 `--date` 的 `snapshot`，以 `facts.report_date`
   为最新已完成交易日 `L`。目标日报日 `D` 只能是 `facts.timeline` 中最近 6 个交易日，
   即 `L` 及此前 5 个交易日；该上限适用于首次发布、修订和重发。更早日期、未来日期、
   非交易日或行情不完整时立即停止，不检索新闻、不生成内容、不调用 `publish`。
2. **守住信息截止时点。** 历史补跑只使用报告日及其以前可见的信息，不得把补跑当天状态、
   后续行情、后续新闻或已结算结果写成报告日内容。`generated_at` 使用实际生成时刻，
   不得伪造成报告日时间；标题、摘要和解读均以 `report_date` 为时点。
3. **不调用 quant-postgres MCP。** 事实数据只通过
   `python -m quant_etf_api.cli daily-report snapshot` 读取。
4. **不启动 API、worker 或数据同步。** `snapshot` 是只读命令；数据缺失时向用户说明并停止，
   不自行执行 `POST /api/data-management/operations`。
5. **不修改事实块。** `market_snapshot`、`timeline`、`sentiment`、`market_signals`、
   异动（含 `anomaly_clusters` 聚集）、行业、风格、宏观、`watch_review`（上一交易日观察项回顾）、
   `extreme_indicators`（极端技术指标）、`overseas_markets`（隔夜外盘与利率汇率）与
   `etf_flows`（宽基 ETF 资金）
   由 CLI 生成。只填写标题、新闻、核验、解读、风险和观察事项。
6. **新闻必须可审计并按窗口使用。** 每条新闻必须有 http/https URL、发布方、发布时间、
   核验状态、影响方向、强度、影响时间窗和受影响市场/行业/主题。上一交易日 15:00 至
   报告日 15:00 的新闻可用于解释报告日；报告日 15:00 至 23:59:59 的新闻只能用于下一
   交易日观察；报告日之后的信息禁止使用。具体边界见内容契约。
7. **因果表述必须有证据。** 官方文件只能证明政策事实，不能单凭同日出现就证明它导致市场涨跌。
   数据与新闻无法支持时标记 `unsupported` 或 `partial`。
8. **直接冲突禁止发布。** 同一事实被可靠来源直接否定时停止，不得通过删掉冲突记录绕过校验。
9. **不生成预测。** `watch_items` 只写下一交易日的确认条件和反证条件，不写方向概率或目标点位。
   如用户在同一会话中要求个人预测，日报发布完成后改用 `personal-market-forecast` 技能，
   不要向日报内容添加预测字段。

## 工作流

1. 确定最新已完成交易日和允许范围：

   ```bash
   python -m quant_etf_api.cli daily-report snapshot \
     --output <临时目录>/daily-report-latest.json
   ```

   读取 `facts.report_date` 作为 `L`，读取 `facts.timeline[].trade_date` 作为允许日期。
   用户指定日期时，要求该日期在允许范围内；未指定时使用 `L`。超出范围立即停止并说明
   “日报最多补最近 5 个已完成交易日”。
2. 生成目标事实快照。目标为 `L` 时可复用上一步文件；否则：

   ```bash
   python -m quant_etf_api.cli daily-report snapshot \
     --date YYYY-MM-DD --output <临时目录>/daily-report-snapshot.json
   ```

3. 阅读 `facts` 和 `draft`。若 `facts.readiness_status` 不可用或命令抛错，停止并说明缺口。
4. 检索新闻：
   - 优先官方政策、交易所、统计部门、公司公告和一手数据；
   - 严格使用内容契约规定的盘中与盘后窗口，不能用当前检索时刻扩大历史日报窗口；
   - 报告日 15:00 后消息只能进入下一交易日观察，不能解释报告日盘中走势；
   - 只有日期、无法判断盘中或盘后的新闻不得用于证明报告日因果；
   - 同一事件合并转载，保留一个最高等级来源和必要补充来源。
5. 从 `draft` 生成完整内容：
   - 填写 `title`、`subtitle`、`market_regime`、`executive_summary`；`executive_summary`
     是页面「当日结论」，严格按内容契约的长度与结构写（3 句、不超过 180 字），
     细节数字留给事实块和解读；
   - 写 1–8 条 `news_items`；
   - 写至少 1 条、建议 3–5 条 `claim_checks`；
   - 写 2–3 条 `interpretation`、2–4 条 `risks`；
   - 写 1–3 条 `watch_items` 和 0–5 条 `calendar_items`；能量化的确认 / 反证条件同时写成
     `confirm_rule` / `invalidate_rule`（见内容契约），下一交易日快照会自动判定；
   - 解读中引用 `watch_review` 说明上一日观察项的兑现情况，`manual` 项需按文字条件人工说明；
   - `extreme_indicators` 非空时在摘要或解读中提示（如“上证 J 值处在 2000 年以来前 1.1%”），
     只描述状态和历史罕见程度，不写“极端之后通常上涨 / 下跌”一类条件概率；
   - 可用 `overseas_markets` 解释开盘与风格（如金龙指数、美债收益率、美元与离岸人民币），
     但它是报告日 A 股开盘前最近一个美国收盘，须如实写成“前一晚美股 / 美债”；报告日当晚的
     美股与美国数据发生在截止时点之后，不得引用；`macro_items` 的 `mixed` 项需结合语境说明方向；
   - `etf_flows` 是宽基 ETF 申赎的代理指标，ETF 申购里也有保险、券商自营、套利盘与散户；可写
     “宽基 ETF 单日净申购 N 亿元、处在历史前 x%”或“与国家队托底时的特征一致”，不得写成确认的
     国家队买入 / 卖出；`est_inst` 是推算值，引用时注明“估算”；份额次一交易日才发布，
     `trade_date` 早于报告日时写成“上一交易日（M/D）宽基 ETF 净申购”，不得当作报告日当天的申赎；
   - 保留事实块的数值、排序、基准、时间窗和 warnings。
6. 校验：

   ```bash
   python -m quant_etf_api.cli daily-report validate --file <内容文件>
   ```

7. 校验通过后直接发布：

   ```bash
   python -m quant_etf_api.cli daily-report publish --file <内容文件>
   ```

8. 返回发布结果，并提示用户在 `/daily-report?date=YYYY-MM-DD` 查看。

## 页面字段含义

- `impact=bullish|bearish|mixed|neutral`：消息相对市场方向的判断。
- `impact_strength=1|2|3`：轻度、中等、强。
- `impact_horizon=immediate|short|medium`：即时、1–3 个交易日、中期。
- `verification=verified|partial|unverified|contradicted`：事实核验程度。
- `claim.status=supported|partial|unsupported|conflicted`：结论被数据与新闻支持的程度。
- `relative_pct`：个股单日收益减所属行业、主题或指定宽基的单日收益，单位百分点。

## 内容质量

- 标题回答“今天市场发生了什么”，不使用夸张词。
- 当日结论只写 3 句：市场状态、主要驱动、边界，不超过 180 字、最多 5 个数字；
  不罗列行业涨跌、异动聚集、情绪分位、外盘读数等页面已有事实块。
- 异动分析同时说明单日、五日和相对基准，不只看涨停。
- 情绪温度用来分析拥挤度和风险偏好的变化，不把冰点直接写成买点、沸点直接写成卖点。
- 不写防御性免责声明：禁止“不构成投资建议”“仅供参考”“不构成方向判断”“只描述状态”
  “不代表未来”之类句子。研究边界由上面的硬约束保证，正文不用复述。观点要明确，
  直接给出判断和依据；不确定的地方要说出具体是哪条证据缺失或可能反向，而不是套话。
- 行业主题只能引用系统已维护指数；未映射时写“主题未覆盖”。
- 输出前自检：每个数字有来源，每条因果有边界，每条新闻有链接，每条观察有反证条件。
