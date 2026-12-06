# A 股指数日频量化研究平台

面向 A 股指数的日频研究、策略配置和历史回测系统。后端为 FastAPI + PostgreSQL，前端为 Vue 3；策略由 JSON 配置驱动，不提供交易执行、账户管理或 ETF 数据能力。

> 系统只以 `benchmark_index` 中由用户维护、且有实际 ETF 对应物的 A 股指数作为策略资产。申万行业与个股数据只可作为研究和指数级因子的内部输入，不能成为策略资产或回测标的。

## 当前能力

- 配置化策略引擎：择时（加权 / 规则、状态层、多档仓位、仓位上限）、评分、过滤、排名、仓位分配、风险约束与两腿调仓；派生因子支持时序函数。
- 参数化因子：50 个内置模板；策略可用 `factor_aliases` 将同一模板以不同参数重复引用。因子值按请求或任务从原始数据现算，不持久化。
- 可审计回测：策略配置快照、交易日历来源、执行模型、记账口径、候选池、换手和基准等口径均随结果保存；`backtest verify` 用原始行情独立复算落库结果。
- 研究治理：研究期固定为 2016-01-01 至 2025-12-31，2026-01-01 起为验证期；稳健性扫描、优化会话与验证期消费留痕均受该边界约束。研究台账记录假设、试验次数 N 与结论，N 与试验预算按研究线汇总，优化验收共 10 项。
- 自动研究循环：`research campaign` 交替执行研究员与评审员步骤，可由 headless Claude Code 驱动器运行，也可由 Claude Code 桌面会话编排（`begin-step` / `finalize-step`）；平台负责限额、停止条件与命令拦截。接受需评审推荐且通过全部验收项，promote 由人工执行。
- 生命周期监控：LIVE/SUSPENDED/RETIRED 仅人工变更；每日同步后自动刷新 LIVE 策略健康快照，等级恶化写站内告警；不自动调参或自动升级策略。
- 组合与风控扩展：风险平价 / 波动率倒数分配、波动率目标与止损叠加层、排名缓冲带、偏离阈值调仓、多策略持仓级组合；回测收益归因与混合基准。
- 数据管理：受管外部数据通过统一数据管理入口、持久化任务队列和 `data_health_snapshot` 维护。
- 每日量化研究简报：Codex skill 从数据库生成事实快照、交叉核验公开新闻并通过 CLI 发布不可变版本；页面支持历史日期切换。
- 个人预测与经验卡：日报发布后由独立技能生成上证指数未来一个月的情景路径预测（纯技术，逐日模拟路径与概率，每日手动更新），并对规模轴（上证50/中证1000）与风险轴（红利低波/创业板50）两组风格对给出 20 日相对强弱判断；经验卡支持规则化历史分析、版本、案例、成熟度评估和人工晋升。预测不进入策略研究 N，不生成个股或交易指令。
- 批量回测：优化会话与稳健性批次的回测不保存逐指数明细，按窗口分组共享行情与因子缓存执行；手动回测完整落库。
- 研究数据瘦身：只删除回测逐指数明细（策略详情页、`backtest slim`、战役结束自动执行），台账、会话、批次与 N 不受影响；每日同步后清理过期的已结束任务与已读告警。

## 架构

```text
HTTP → api/routers → services → engine
                           ├→ factors        （模板解析与原始数据现算）
                           ├→ domain         （纯业务规则）
                           ├→ infra/db       （ORM 与 repositories）
                           └→ infra/job_queue（持久化后台任务）
```

策略管线为：

```text
[可选] Timing → Score → [可选] Filter → Rank → [可选] Portfolio → [可选] Risk
```

回测中由 Rebalance 控制选股和风险调整的执行日；系统级默认执行模型为 `t_plus_1_open`（T 日信号、T+1 开盘成交），也可显式选择 `t_plus_1_close`；研究与优化 CLI（`backtest run`、`research batch|buckets`、`robustness`、`optimization start`）缺省为 `t_plus_1_close`。不同执行模型的结果不可直接比较。
T+1 收盘模式先成交昨日指令，再以今日成交后的持仓合成下一笔双腿目标；仅调整仓位时保持成交后的成分，清仓后不会恢复旧持仓。

## 数据与因子

原始数据包括交易日历、指数日线/估值/成分、月度宏观、日频市场指标（10 年国债、两融、股指期货与期权）、申万行业，以及个股日线、日指标与资金流（个股数据只取自 Tushare）。数据管理的质量结论只有一个来源：`data_health_snapshot`；首次部署应在“数据管理”页主动执行检查或同步。

`factor_definition` 是模板元数据目录，而非因子值表。每个模板声明版本、所需原始数据、默认参数、参数模式和回望窗口。运行时由 `FactorTemplateRegistry` 解析策略引用，`FactorComputeService` 按规范化参数批量计算；相同模板与参数在同一执行中只计算一次。

## 主要接口与页面

所有 API 使用 `/api` 前缀，完整契约以运行中的 Swagger 为准：`http://localhost:8000/docs`。

| 范围 | 页面与 API |
| --- | --- |
| 总览 | `/`；站内告警 API `/api/alerts`（侧边栏铃铛） |
| 每日简报 | 页面 `/daily-report`；只读 API `/api/daily-reports`；生成入口为 Codex skill `market-daily-report` |
| 个人预测 | 日报页“个人预测”Tab；只读 API `/api/market-forecasts`；生成入口为 Codex skill `personal-market-forecast` |
| 经验卡 | 因子中心“经验卡”Tab；只读 API `/api/experience-cards`；生成入口为 Codex skill `market-experience-card` |
| 数据维护 | `/data-management`、`/indexes`、`/industries`、`/stocks`、`/macro` |
| 策略与因子 | `/strategies`、`/factors`、`/lifecycle` |
| 回测与研究 | 页面 `/backtests`、`/research`（研究看板：台账、战役、候选）；API `/api/robustness`、`/api/research/*`、`/api/queue`；CLI 提供批量研究和优化命令 |
| 运营辅助 | `/runs` |

## 快速启动

### 后端

```bash
cd apps/api
python -m venv .venv
pip install -e ".[dev]"
cp .env.example .env
# 编辑 .env，填写 PostgreSQL 连接串
alembic upgrade head
python -m quant_etf_api.cli init-factors
uvicorn quant_etf_api.main:app --reload --port 8000
```

### 前端

```bash
cd apps/web
npm install
npm run dev
```

### 检查

```bash
cd apps/api
pytest
ruff check .
```

```bash
cd apps/web
npx vue-tsc --noEmit
```

## 常用 CLI

```bash
python -m quant_etf_api.cli strategy list
python -m quant_etf_api.cli backtest run --strategy <id>
python -m quant_etf_api.cli backtest show <id> --cost-ladder 0,10,20,30,50
python -m quant_etf_api.cli backtest verify <id>   # 独立对账：用原始行情复算逐日收益、换手与汇总指标
python -m quant_etf_api.cli backtest slim --strategy <id> [--apply]   # 研究数据瘦身：只删逐指数明细，台账与 N 不变
python -m quant_etf_api.cli robustness scan --strategy <id> --preset quick
python -m quant_etf_api.cli optimization start --strategy <id> --candidate-file candidates.json --hypothesis "..."
python -m quant_etf_api.cli research ledger --strategy <id>
python -m quant_etf_api.cli research campaign start --strategy <id> --objective "..." --max-trials 30
python -m quant_etf_api.cli research campaign run <campaign_id>
python -m quant_etf_api.cli daily-report snapshot --date <交易日> --output daily-report-snapshot.json
python -m quant_etf_api.cli daily-report validate --file daily-report.json
python -m quant_etf_api.cli daily-report publish --file daily-report.json
python -m quant_etf_api.cli experience-card analyze --file experience-card.json
python -m quant_etf_api.cli experience-card publish --file experience-card.json
python -m quant_etf_api.cli personal-forecast context --date <交易日> --output forecast-context.json
python -m quant_etf_api.cli personal-forecast validate --file personal-forecast.json
python -m quant_etf_api.cli personal-forecast publish --file personal-forecast.json
python -m quant_etf_api.cli personal-forecast resolve --date <交易日>
```

默认回测和优化使用研究期边界；如需使用 2026 年起的数据，须明确以 validation 或 monitor 用途运行，系统会留痕。

## 文档导航

- [策略架构与运行口径](docs/architecture/指数量化系统策略层架构设计.md)
- [因子研发与集成指引（含参数化模板）](docs/architecture/因子研发与集成指引.md)
- [数据管理与外部数据接入规范](docs/architecture/数据管理与外部数据接入规范.md)
- [稳健性评估与生命周期监控](docs/architecture/策略稳健性评估与生命周期监控实施说明.md)
- [个人市场预测与经验卡体系](docs/architecture/个人市场预测与经验卡体系.md)
- [用户手册](docs/用户手册.md)
- [开发约定](AGENTS.md)
- [决策记录（冻结基线与已否决提议）](docs/architecture/决策记录.md)

方法论文件解释研究原则，不替代接口或运行口径：

- [个人量化策略：过拟合与因子研究方法论](docs/architecture/个人量化策略_过拟合与因子研究方法论.md)
- [量化策略生命周期管理方法](docs/architecture/策略生命周期管理方法.md)
