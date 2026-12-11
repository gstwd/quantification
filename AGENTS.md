# AI 开发协作指南

本文件是本仓库所有 AI 编程助手的唯一项目级指令来源。`CLAUDE.md` 只作入口并要求读取本文件；不要在多个助手文件复制架构事实。

## 先读什么

1. 修改代码前必须阅读 [docs/CODING_STANDARDS.md](docs/CODING_STANDARDS.md)。
2. 以当前代码、Pydantic schema、Alembic 迁移和测试为事实来源；README 和架构文档用于导航，不替代运行时校验。
3. 修改策略、因子、数据管理或回测前，先读对应模块及其测试；必要时再读 `docs/architecture/` 的专题规范。

## 项目边界

- 系统研究 **A 股指数**，仅支持日频；不研究 ETF，不做个股选股、交易执行、账户管理或实盘风控。宽基 ETF 份额只作为市场级资金指标（国家队动向代理，见决策记录），不做 ETF 标的、行情或产品研究。
- 策略资产只能是用户维护、且有实际 ETF 对应物的 `benchmark_index` 指数。申万行业和个股只可作为研究及指数级因子的内部输入，不能进入 `index_codes` 或作为回测标的。
- `quant_etf_api` 包名、环境变量和部分数据库历史名称是兼容遗留，不能据此恢复 ETF 功能。
- 本系统只输出研究与配置结果；不得把回测描述为投资建议、实盘信号或自动交易决策。

## 冻结与变更准入

平台已进入使用期，默认是**不改平台**。下面的分级决定一个改动能不能做、怎么做；提出任何平台改动前先查 [决策记录](docs/architecture/决策记录.md)。

### 分级

- **冻结**：只有用户在对话中明确决定才能改，并在决策记录的「冻结项变更」登记。改变数值口径时必须升口径版本号（如 `constant_mix_v0` → `drift_v1`），保留旧口径的可解释性，再重写金样本基准。
  - 分层与依赖方向（由 `tests/unit/test_layer_imports.py` 守卫）；引擎管线六阶段划分；路径状态只由回测主循环维护，引擎不另存一套。
  - 回测计算口径（由 `tests/unit/test_caliber_golden.py` 与 `tests/unit/test_backtest_reconcile.py` 守卫）：`drift_v1` 记账、执行模型语义与两个缺省值、基准按决策日归因、汇总为毛收益且成本只在读取路径折算。
  - 研究治理：研究期与验证期边界、研究台账与 N 统计、研究线归属、Deflated Sharpe、10 项验收清单及门槛。
  - 数据与因子：因子不落库、一个计算逻辑一个模板；`data_health_snapshot` 是唯一质量口径，`operations` 是唯一同步入口；`job_queue` 是唯一后台队列。
  - 安全边界：战役模式守卫与白名单；LIVE 策略不自动调参、不自动 promote、不自动上线。
- **只可扩展**：只能走现有扩展点，不另建平行机制，并且必须对应一个具体的研究需求。
  - 新增因子模板：用 `parameter_schema` 表达参数，在 `factors/guides/` 补齐因子说明书，完成后运行 `init-factors`。
  - 新外部数据源：客户端只做拉取与归一化，编排放进 `DataManagementService`。
  - `StrategyConfig` 新字段：取缺省值时口径逐位不变，金样本不变。
  - 新 CLI 命令：同步战役模式白名单与对应测试。
- **自由演进**：前端展示与交互、报告格式、文案、CLI 输出排版、补充测试。

### 准入门槛

- 每个平台改动必须指向一个**具体阻塞**：某次研究、回测或数据同步因此做不下去或结果错误，或者有可复现的缺陷。"更优雅""更通用""更健壮""以防万一""顺便统一"都不构成理由。
- 不做未被要求的重构、抽象层、平行入口、兜底分支或配置开关。改动范围只限阻塞本身；顺带发现的问题写进汇报，不要顺手修改。
- 被要求"审查 / 优化系统"时，把输出分成两类：**阻塞问题**（缺陷、口径错误、违反本文件不变量）可以提出修复；**改进建议**只列出、默认不实现，已在决策记录中否决的不再提出。
- 已知现状不等于缺陷。大文件、历史兼容层、按审查轮次命名的 `test_*_fixes.py`、分层守卫里的 `_KNOWN_EXCEPTIONS` 历史例外，只要不构成阻塞就保持原样。
- 守卫测试失败时修实现，不改测试去迁就。确属有意的口径变更，先按冻结项流程登记，再用 `QUANT_UPDATE_GOLDEN=1 pytest tests/unit/test_caliber_golden.py` 重写基准，基准文件的差异随改动一起提交。

## 常用命令

### 后端

```bash
cd apps/api
pip install -e ".[dev]"
alembic upgrade head
python -m quant_etf_api.cli init-factors
uvicorn quant_etf_api.main:app --reload --port 8000
pytest
ruff check .
ruff format .
```

Windows 虚拟环境可执行文件在 `apps/api/.venv/Scripts/`。

### 前端

```bash
cd apps/web
npm install
npm run dev
npm run build          # 先跑 vue-tsc --noEmit 类型检查，再 vite build
npx vue-tsc --noEmit
```

### 数据库与 CLI

```bash
cd apps/api
alembic revision --autogenerate -m "description"
alembic upgrade head
python -m quant_etf_api.cli strategy list
python -m quant_etf_api.cli backtest run --strategy <id>
python -m quant_etf_api.cli backtest verify <backtest_id>
python -m quant_etf_api.cli robustness scan --strategy <id> --preset quick
python -m quant_etf_api.cli daily-report snapshot --date <交易日> --output <文件>
python -m quant_etf_api.cli daily-report validate --file <文件>
python -m quant_etf_api.cli daily-report publish --file <文件>
python -m quant_etf_api.cli personal-forecast context --date <交易日> --output <文件>
python -m quant_etf_api.cli personal-forecast validate --file <预测文件> [--context <context文件>]
python -m quant_etf_api.cli personal-forecast publish --file <预测文件>
python -m quant_etf_api.cli personal-forecast resolve --date <交易日>
python -m quant_etf_api.cli personal-forecast scorecard
```

使用 CLI 或 API 的完整参数和默认值前先运行 `--help` 或读取当前 schema；不要凭文档记忆猜参数。

生产部署时 API 进程设 `QUANT_ETF_JOB_QUEUE_EMBEDDED=false`（只入队不消费），另起 `python -m quant_etf_api.worker` 消费后台任务。

## 架构与职责

```text
HTTP → api/routers → services → engine
                           ├→ factors       # 模板解析与原始数据现算
                           ├→ domain        # 纯业务规则
                           ├→ infra/db      # ORM、repository、迁移
                           └→ infra/job_queue
```

- `api/routers/`：只做 HTTP 参数、依赖注入和响应转换；服务异常映射为语义化 HTTP 状态码。
- `services/`：编排 repository、客户端、领域规则、事务和后台任务；不复制领域计算。
- `domain/`：纯规则，只依赖本层与第三方计算库，不得导入 SQLAlchemy、FastAPI 或 `quant_etf_api` 下的其他层。
- `engine/`：配置驱动策略管线 `Timing → Score → Filter → Rank → Portfolio → Risk`。
- `factors/`：`FactorTemplateRegistry` 解析模板和别名，`FactorComputeService` 由原始数据现算因子值。
- `infra/db/repositories/`：承载数据库查询；服务层避免散落直接查询。
- `infra/job_queue/`：全部后台任务的持久化队列；调度器只负责入队。
- 层间依赖方向由 `tests/unit/test_layer_imports.py` 守卫：`engine/`、`factors/` 不依赖服务层、HTTP 层与 CLI；`services/` 不依赖 HTTP 层与 CLI；`infra/`（任务队列处理器与调度器除外，它们向服务层分派任务）不依赖服务层、引擎与因子层。存量例外列在该测试的 `_KNOWN_EXCEPTIONS`，只减不增。

详细口径见 [策略架构](docs/architecture/指数量化系统策略层架构设计.md)、[数据管理规范](docs/architecture/数据管理与外部数据接入规范.md) 和 [稳健性/生命周期说明](docs/architecture/策略稳健性评估与生命周期监控实施说明.md)。

## 关键不变量

### 时间、日历与数据质量

- 时间戳使用 UTC；新增时间戳列使用 `DateTime(timezone=True)` 与 `utcnow_aware()`。交易日和业务日期使用 `Asia/Shanghai` 与 `today_cn()`；前端必须用 `src/utils/date.ts`。
- 交易日历必须是真实上游日历或本地 `trading_calendar` 快照。不可用时抛 `TradingCalendarUnavailableError`，HTTP 返回 503；禁止按周末近似。
- 数据质量唯一口径为 `data_health_snapshot`。外部数据同步、检查、补缺口和重拉统一从 `POST /api/data-management/operations` 发起；不新增平行质量规则或同步入口，GET 查询未命中只返回空，不得入队补数。
- 外部客户端只负责拉取、归一化和幂等写入；编排放在 `DataManagementService`。上游失败不得覆盖已有有效数据。
- 日频市场指标（国债与资金利率、两融、股指期货主力与基差、股指期权 PCR、宽基 ETF 净申购与份额市值、美债、汇率、美股与 VIX）入 `market_indicator`（数据集键同名，交易日新鲜度），因子计算时与宏观指标并入同一时点映射（交易日当日可见）；月度宏观新指标须登记 `factors/macro_period._MONTHLY_RELEASE_DAY` 发布滞后与 `domain/market_data/indicators.MACRO_INDICATORS`，否则实时路径不加载或产生前视。海外日频分组（美债、汇率、美股）入库前按 `domain/market_data/overseas` 对齐到 A 股交易日（交易日 D 取原始日期严格早于 D 的最新一条），不得按美国日期直接入库。

### 策略、因子与回测

- 策略配置存于 `strategy_config.config_json`，以 `StrategyConfig` 校验。新增配置能力时，同步更新 schema、服务校验、`StrategyConfigForm.vue`、详情展示、API 类型和测试。
- `StrategyConfigForm.vue` 从表单状态重建 `config_json`：表单不渲染的字段（嵌套子规则组、`regime_rules` 等顶层字段、仅被这些字段引用的因子别名）由 `preserveUnmanaged` 与不透明的 `groups` 原样保留。新增配置字段时要么在表单中渲染，要么确认它会被保留，不得让一次表单保存静默丢掉配置。
- 因子值**不落库**。一个计算逻辑只建一个模板，周期/阈值等用 `parameter_schema` 表达；同模板同参数在一次执行中复用。不建因子值表、因子值补算队列或缓存失效链路（见决策记录「已否决提议」）。
- 派生因子用 `expr` 模板在 `factor_aliases` 中声明（安全表达式白名单见 `factors/expression.py`，含时序函数 delay/delta/ts_*；含时序函数时 `compute_matrix` 向前扩展求值轴、实例回望 = 依赖回望 + 窗口，超过回测预加载在校验期拒绝；不提供截面函数），依赖在注册表解析时绑定、由 `FactorComputeService.compute_matrix` 先算依赖再求值；`FactorProvider.resolve_instances` 一并返回依赖（`with_dependencies`），面板、估值预加载、全市场行情与口径指纹都按依赖计算。派生因子进入 `research batch` 变体或 `optimization start` 候选前必须有诊断记录（`research factor-ic|buckets` 写入台账 `kind=diagnostic`，按与别名无关的指纹匹配）；不得绕过该门槛。
- `factor_aliases` 是“别名 → 模板 + 参数”；未声明引用名时按模板 ID 和默认参数解析。新增模板后运行 `init-factors` 同步目录。
- 实时 `ContextBuilder` 只读；因子数据不足或计算失败必须结构化呈现，不能在 GET 链路写库或入队。
- 路径依赖功能只依赖回测主循环维护的状态：`rank.buffer_n` 与 `trade_rules` 的进出场阶段由引擎读取主循环注入的 `EngineContext.current_holdings`；`rebalance.band`、`risk.vol_target|drawdown_stop|trailing_stop`、`trade_rules.atr_stop` 与进出场事件成交在主循环合成当日目标后由 `domain/strategies/risk_overlay.py` 施加。全部缺省 None 时口径逐位不变。实时决策按 `StrategyConfig.needs_path_state` 用 `persist=False` 主循环回放重建状态，不得在引擎里另写一套路径状态。
- 组合策略（`config_json.kind=composite`）引擎配置解析为 None，回测快照必须内嵌成员快照与哈希（`build_composite_snapshot`）；稳健性、优化、研究批量、信号诊断与战役模式拒绝组合策略（`require_single` / 战役守卫）。
- `portfolio` 缺省为 `equal_weight`；无择时时总仓位取 `portfolio.default_exposure`（缺省 0.5）。创建回测时快照配置和哈希，执行时优先使用快照；不改写已有回测所依据的配置。
- 研究期固定为 `2016-01-01` 至 `2025-12-31`；`2026-01-01` 起是验证期。研究用途不得跨界；validation/monitor 可以使用但必须留痕，且不能反向用来调参。
- 研究与优化统一按 `t_plus_1_close` 口径：CLI 的 `backtest run`、`research batch`、`research buckets`（`--basis`）、`robustness scan|ablate|pool` 与 `optimization start` 缺省都是 `t_plus_1_close`（`RESEARCH_DEFAULT_EXECUTION_MODEL`）。系统级缺省（API 请求体、存量回测 / 会话行缺失执行模型时的解释）为 `t_plus_1_open`（`DEFAULT_EXECUTION_MODEL`），存量记录的口径含义依赖它，不得改动。不同执行模型、日历来源或候选池口径的结果不可直接比较。
- T+1 收盘下先成交昨日指令，再以成交后持仓合成今日双腿目标；仅风险腿不得恢复旧成分，明确清仓与无指令必须区分。
- 回测记账口径为 `drift_v1`（`params._accounting_model`，见 `domain/portfolio/execution.py`）：持仓在调仓间随行情漂移、换手按漂移后的实际持仓计；T+1 开盘调仓日隔夜段与日内段复利衔接；收益结算用前向填充行情（缺口后补回涨跌，候选池/因子/缺口统计仍用原始行情）；最后一个交易日无收益窗口、不落逐日行。存量回测按 `constant_mix_v0` 标注，两种口径不可直接比较。
- 持仓日：执行后持仓里至少有一个正权重（`domain/portfolio/accounting.has_positive_weight`）。`active_days` 与胜率只统计持仓日；数据缺口资产计数也只计正权重资产。
- 回测独立对账：`domain/portfolio/reconcile.py` 按 `drift_v1` 规格从原始行情独立复算逐日收益、换手、累计收益、回撤、基准与汇总指标，**不得导入 `quant_etf_api` 下任何模块**（由测试守卫），否则会和执行器一起错、一起"对上"；`backtest verify <id>` 对落库回测做只读对账，有差异时退出码为 1。修改记账口径时必须同步修改对账规格。
- 回测 `params` 是普通 JSON 列，不追踪原地修改：写口径元数据必须拷贝成新 dict 后整体赋值。
- 研究台账：假设记在 `research_hypothesis`（先登记判定标准再检验，关闭后不再接收试验），检验动作记在 `research_trial`。Deflated Sharpe 的试验次数 N = 稳健性批次变体 + 已评估优化会话 + `research batch` 变体（每次运行自动记录）+ 人工 / 补录试验；不得绕过台账统计 N。N 统计失败时必须失败即不通过（异常上抛、验收项判不通过），不得退回兜底值放行。
- 研究线：`strategy_config.lineage_id` 把基线与其优化候选、稳健性变体、手工归入的派生策略归为一组；N、试验预算（`research_trial_budget`）与验证期消费留痕按研究线汇总。派生新策略时必须归入原研究线，不得用另建策略的方式重置 N；仍有成员的研究线根、以及自身已有试验的成员不能改归其他研究线（试验按策略归属，移出等于拿走 N）。
- 优化验收清单共 10 项（含 Deflated Sharpe、分年度一致性、差异事件数）；第 8 项 Deflated Sharpe 检验的是「候选 − 基线」逐日超额净收益，不是候选绝对夏普；门槛在 `config/settings.py` 的 `acceptance_*`，第 8 项门槛的假阳性率与功效用只读的 `research dsr-calibrate` 校准，调整门槛由人决定；`--no-strict` 接受必须给理由并写入研究台账。
- 回测汇总是毛收益；成本阶梯在读取路径按换手率折算，不重跑、不篡改历史结果。`cost_bps` 是按单边换手折算的往返交易成本。
- 每日数据同步完成后入队 `lifecycle_refresh_all`（`lifecycle_auto_refresh_enabled` 控制）：只刷新 LIVE 策略健康快照（`trigger=scheduled`），等级恶化 / 刷新失败 / 同步失败写站内告警 `system_alert`（按 `dedupe_key` 去重），每条策略只保留最近 `lifecycle_scheduled_keep` 条定时监控回测（手动刷新的不清理）；告警不触发任何调参、状态变更或交易动作。
- LIVE 策略禁止直接更新 `config_json`；生命周期状态仅人工变更，系统不得自动调参、自动 promote 或自动上线。
- 优化会话与稳健性批次的回测创建时即不保存逐指数明细（`create_backtest(skip_index_detail=True)`，`index_detail_pruned_at` 记为创建时间，归因与逐指数结果返回 410 并提示手动重跑）；汇总与逐日结果照常落库，N、验收清单、DSR 校准与 `backtest verify` 不受影响。手动回测（前端、`backtest run`）与生命周期回测完整落库。这些批量回测按窗口分组执行：串行时同一进程共享 `BacktestRunCaches`，并行时 `cli_pool.run_backtests_grouped` 把同窗口回测派给同一个 `backtest execute <id...>` 子进程。
- 研究数据清理只做瘦身：日常与自动清理只删除回测逐指数明细 `backtest_index_result` 并记 `backtest_run.index_detail_pruned_at`（被瘦身回测的归因与逐指数结果返回 410）；稳健性批次、优化会话、研究假设与试验、战役记录、草稿策略、回测汇总与逐日结果永不删除，N、验收清单与 DSR 校准不受影响。保护集（未结束、验证 / 监控用途、生命周期引用、待人工决策的会话回测、每个非变体策略最新一条成功研究回测）在 `domain/research/retention.py`，编排在 `services/retention_service.py`；入口是策略详情页「研究数据瘦身」、`backtest slim` 与战役结束自动清理。`backtest delete` 与 `strategy prune-variants` 只供人工执行。每日同步后按 `job_history_retention_days` / `alert_retention_days` 删除过期的已结束任务与已读告警。
- 删除策略时拒绝：LIVE / SUSPENDED、仍有成员的研究线根、自身已有试验的策略（HTTP 409），删除会把试验从研究线 N 中拿走。

### 研究战役（自动研究循环）

- `research campaign run` 逐步启动全新的 headless Claude Code 会话（研究员 / 评审员交替），状态记在 `research_campaign` / `research_campaign_step`，战役内假设带 `campaign_id`。规则在 `domain/research/campaign.py`，驱动器在 `services/campaign_driver.py`，角色手册在 `.claude/skills/research-campaign/`（只支持 Claude Code）。
- 驱动器给 agent 进程设置 `QUANT_CAMPAIGN_ID`，CLI 据此进入战役模式（`_guard_campaign_mode`）：只放行研究所需命令；拒绝 `--promote`、`--no-strict`、`--over-budget`、生命周期、验证期消费、非 research 用途回测、研究线外策略 / 批次 / 回测、其他战役的假设、改为 active、改归研究线、修改基线或启用策略、验收门槛校准（`research dsr-calibrate`）、数据清理（`backtest slim|delete`、`strategy prune-variants`）；`strategy create` 必须 `--draft --lineage <战役研究线成员>`；会写文件的命令（`optimization report`、`research campaign report`）只能写到 `candidates/<战役>/`；诊断命令（`research factor-ic|buckets`）按战役 `max_diagnostics` 限次（放行即计数）。新增 CLI 命令时必须同步战役模式白名单与测试。
- 驱动器以 `--setting-sources user --strict-mcp-config` 启动 agent，不合并仓库 `.claude/settings*.json`；权限只放行平台 CLI、白名单路径读取（AGENTS/README/docs/技能/源码/本战役目录，不含 `candidates/` 下其他目录）与本战役目录写入。超时或中断时结束 agent 进程树并把步骤收口为失败。
- 桌面编排模式（不需要 CLI 登录）：Claude Code 桌面会话作为编排者，`research campaign begin-step` 登记步骤并记下自身 `CLAUDE_CODE_SESSION_ID`（`research_campaign_step.orchestrator_session_id`），每步新开桌面会话执行，结束后 `finalize-step` 收口；流程见技能「桌面编排模式」。步骤运行期间除编排会话外的所有 CLI 调用都按数据库进入战役模式（`ResearchCampaignService.resolve_mode`，判定失败即拒绝执行）；子会话不能 `begin-step|finalize-step|stop`，不在 Claude Code 会话里的终端可以 `stop` 收口。CLI 之外的边界只能靠提示约束，长时间无人值守用 headless 驱动器。
- `Settings` 总是先读 `apps/api/.env`（再读工作目录 `.env`），从仓库根目录运行 CLI 也连同一个数据库。
- 战役内接受优化会话的唯一路径：评审员 `research campaign review --verdict recommend_accept` 后，以严格模式 `optimization finish --verdict accept`（不 promote）。promote、另建策略与上线由人工执行。
- 停止条件（试验增量、研究线预算、时长、轮数、连续否决、连续失败）由平台判定；同一时间只允许一个战役有运行中步骤。
- 战役从运行中停止时（`campaign_auto_cleanup_enabled`）自动删除本战役回测的已结束任务记录、`candidates/<战役>/steps/` 会话日志，并瘦身战役期间回测的逐指数明细；headless 驱动器收尾时再补一次。清理失败只记日志，不影响停止。

### 每日量化研究简报

- 日报由 Codex skill `.agents/skills/market-daily-report/` 手动生成。skill 先运行只读 `daily-report snapshot` 获取数据库事实，再检索公开新闻、填写影响标签和交叉核验，最后运行 `daily-report validate|publish`。
- `market_daily_report` 保存不可变修订；同交易日直接发布新修订时，旧 published 版本转为 superseded。`content_json` 使用 Pydantic 严格校验，事实块必须与发布时的数据库快照一致。
- 页面 `/daily-report` 和 API `/api/daily-reports` 只读已发布版本，不触发新闻抓取、数据同步、生成任务或重算历史事实。
- `quant-postgres` MCP 只供开发审计和临时研究，不是日报运行依赖；不恢复已下线的新闻库、舆情分析、独立调度器或后台任务。
- 日报是研究信息，不生成交易建议、预测概率或自动交易信号；收盘后新闻只能进入下一交易日观察。
- 日报内容版本为 `daily_report_v2`：观察项可带结构化 `confirm_rule` / `invalidate_rule`，下一交易日快照用当日数据判定成事实块 `watch_review`；异动按门槛筛选（指数取自启用基准指数池），`anomaly_clusters` 汇总行业 / 主题聚集；`extreme_indicators` 列出上证指数处在 2000 年以来历史 5% 尾部的技术指标（正式因子与日线现算、不落库，只写状态与罕见程度，不写条件概率）。存量 v1 日报只读，与 v2 异动口径不可直接比较。

### 个人市场预测

- 个人预测由 Codex skill `.agents/skills/personal-market-forecast/` 在日报发布后显式生成；不自动触发，不写回日报事实块。
- 当前预测内容为 `market_forecast_v2`（情景路径，纯技术）：以上证指数（000001）为主指数，覆盖未来 20 个交易日，3–5 个互斥情景各带逐日模拟路径 `path_points` 与文本锚点，概率合计 100%，并写明形态、关键价位、技术指标、推翻条件、结算规则和相对上一版的 `probability_changes`。形态以结构化 `patterns` 记录类别（反转 / 持续 / 待突破）、级别（短期 ≤20 根、中期 21–120 根、大级别 >120 根 K 线，发布时按形成期根数校验）、前置趋势、确认价位与测算目标；形态状态不是 none 时必须写出 `patterns` 并指定主导形态。context 提供上证最近 120 根日线与由日线聚合的 60 根周线，周线用于判断形态前置趋势与大级别背景；`technical_structure` 提供与 K 线叠加同一口径的趋势线、支撑阻力区、摆动点、形态事件、跳空缺口与 TD 序列，某部分失败时记入其 `errors`，不中断 context。只用价格、成交和技术指标判断；context 的 `features` 只输出价格与成交类特征，估值、资金流、期权 PCR、期货基差与情绪温度不进入 context，也不能写进推翻条件；日报只作发布准入，新闻与政策不进入概率。`validate --context` 按 context 文件快速校验（先核对文件内行情事实与特征哈希一致），`publish` 总是重新生成 context。每次发布还必须写 `style_views`：对规模轴（上证50/中证1000）与风险轴（红利低波/创业板50）两组固定风格对（`STYLE_PAIRS`，分子都在大盘 / 防御一侧）各给 20 日比值三分类概率（分子占优 / 中性 / 分母占优），比值、基率与上一版概率由 context `style_pairs` 校验；每轴还须写两条腿的形态判断 `legs`（与上证同口径的结构化 `patterns`，context 提供四条腿各自的日线、周线与 `technical_structure`）与可选的比值形态 `ratio_patterns`（context `ratio_structure` 以比值序列计算）；两轴与每轴两条腿由 schema 强制齐全。个人预测只有这一种内容版本、一个周期（`next_month`）。
- `market_forecast_run` 保存不可变预测修订；每次发布在 `market_forecast_horizon` 写一行 `next_month` 周期（数据库约束限定）。判断链 `initiated / continued / adjusted / invalidated` 只追加、不改写旧判断。到期结果由 `personal-forecast resolve` 从原始指数日线确定性结算：周期内行情不全时等待，到期超过 10 个交易日仍缺失记 `unscorable`；方向用 ±2% 中性带并执行结算规则；结构化 `invalidation_rules` 逐日判定（发布时至少一条，`index_code` 必须是主指数），推翻的周期到期照常计分；另记各情景路径 MAPE 与最接近情景，口径为 `scenario_path_v1`；风格对按各轴中性带（规模轴 ±2.5%、风险轴 ±3.5%）结算命中与 Brier，口径为 `style_pair_v1`，写入同一结算行的 `metrics_json["style_scores"]`，四条腿行情不全时整条预测等待。成绩单按口径汇总，风格对另按两轴一致 / 背离分组统计命中率；每日预测窗口重叠，成绩单另给出窗口互不重叠的独立子样本（`independent_*`，`domain/research/market_forecast.independent_subsample`），显著性以独立样本为准。
- 个人预测不进入策略研究 N、Deflated Sharpe 或验收清单。只有将来正式转化为因子或策略配置时，才按现有因子研发和策略研究流程重新检验。
- `/daily-report` 的“个人预测”页签只读；写入只允许 CLI。`quant-postgres` MCP 不是运行依赖。
- 个人研究姿态只描述宽基与风险偏好，不生成个股名单、买卖指令、实盘仓位或收益承诺。

### 盘感练习与模拟盘

- 盲测模拟交易练习由技能 `trading-practice`（`.claude/skills/`、`.agents/skills/` 同名）驱动，引擎是独立脚本 `scripts/trading_practice/practice.py`：只读 `index_daily_bar` / `index_valuation`，会话数据写在 git 忽略的 `tmp/trading-practice/`，不新增表、API、CLI 命令或前端页面。交易终端 `scripts/trading_practice/terminal.py` 是同一引擎的本地网页入口（只监听 127.0.0.1，页面操作在进程内转成引擎命令执行），不属于平台 API 或 `apps/web` 页面。
- 练习期间助手只使用引擎输出，不读会话 `vault.bin`、不查询练习窗口行情；条件推进只用引擎的 `next --until` / `rule`。
- 练习结果不进入研究台账、N 统计或策略验收，复盘不构成投资建议。
- 场内 ETF 前向模拟盘由技能 `paper-trading`（两处同名）驱动，引擎是同目录的独立脚本 `scripts/trading_practice/paper.py`（复用 `practice.py` 的指标与关键价位算法）：按真实日期结算，ETF 价格由跟踪指数日线代理（价格指数，不含分红、折溢价与跟踪误差），只读 `index_daily_bar` / `benchmark_index`，不读 ETF 行情、不新增数据源；账户数据写在 git 忽略的 `tmp/paper-trading/`，不新增表、API、CLI 命令或前端页面，不连接券商。委托生效日由引擎按实际下单时刻判定，不倒填、不手改账户文件。模拟盘结果同样不进入研究台账、N 统计或策略验收，不构成投资建议。

## 编码与测试要求

- 所有注释、docstring 和前端 JSDoc 使用中文；修改逻辑时同步改写说明，不留描述过时行为的文字。
- 注释、docstring、CLI 帮助与文档只写现状和原因，不写迭代经过（"改造前""此前""旧实现""现在统一""X 起"），也不引用审查轮次编号；仍存在于数据中的存量口径用"存量回测 / 存量配置"按现在时描述。变更经过写进提交信息或决策记录。
- Python 使用 Python 3.10+ 类型写法，公开函数和私有辅助函数都标注类型；有 `dict[str, Any]` 时显式导入 `Any`。
- TypeScript 禁止 `any`，不确定值使用 `unknown` 后收窄；接口类型放在 `src/types/api.ts`，纯类型使用 `import type`。
- 新增或修改后端行为时，在相应 `tests/unit/` 或 `tests/integration/` 添加回归测试。外部 HTTP 可 mock；不要为方便而跳过关键日历、时期或回测口径测试。
- 长任务状态轮询统一用 `apps/web/src/composables/usePolling.ts`；页面和 store 不得手写 `setInterval` 轮询。
- 修改 API 时同步 router、schema、前端 API wrapper、类型和页面错误态。GET 读路径应保持只读。

## 变更卫生

- 开始前先看 `git status`；工作树可能包含用户未提交变更，绝不重置、覆盖或格式化无关文件。
- 不执行 `git reset --hard`、无授权的删除或大范围格式化。迁移和数据库破坏性操作必须先说明影响。
- 文档只保留当前规则和可执行入口；完成的排障过程不要作为现状规范。架构或运行口径变更时同步 README、相关专题文档、本文件和[决策记录](docs/architecture/决策记录.md)。
- 策略构建、优化和研究工作遵循 `.agents/skills/`（Codex）或 `.claude/skills/`（Claude）中的对应技能；共同约束以本文件和当前 schema/CLI 为准，修改任一同名技能时应同步其关键边界与触发条件。
