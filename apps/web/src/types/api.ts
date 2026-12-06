export interface StrategySummary {
  strategy_id: string
  display_name: string
  version: string
  frequency: string
  description: string
  status: string
  /** 是否星标关注 */
  is_starred: boolean
  /** 策略绑定的指数代码列表，空数组表示全指数通用 */
  index_codes: string[]
  /** 是否为稳健性验证派生的变体草稿策略 */
  is_variant?: boolean
  /** 派生来源批次 ID（稳健性验证批次），手工策略为 null */
  source_batch_id?: string | null
  /** 研究线 ID（研究线根策略 ID）；试验次数 N、试验预算与验证期消费按研究线汇总 */
  lineage_id?: string | null
  /** 验证期（2026-01-01 起）数据首次被消费的时间 */
  validation_consumed_at?: string | null
  /** 验证期消费说明 */
  validation_consumed_note?: string | null
}

export interface StrategyDetail extends StrategySummary {
  config_json: Record<string, unknown>
  created_at: string | null
  updated_at: string | null
}

/** 研究数据瘦身的保护原因。 */
export type SlimProtectReason =
  | 'unfinished'
  | 'non_research'
  | 'lifecycle'
  | 'pending_decision'
  | 'latest_research'

/** 单条回测瘦身失败记录。 */
export interface BacktestDetailSlimFailure {
  backtest_id: string
  error: string
}

/** 研究数据瘦身结果（预演或执行）：只删除逐指数明细，台账、会话、批次与 N 不变。 */
export interface BacktestDetailSlimResult {
  scope: 'lineage' | 'campaign'
  scope_id: string
  lineage_id: string
  strategy_count: number
  dry_run: boolean
  total_backtests: number
  already_pruned: number
  protected: Partial<Record<SlimProtectReason, number>>
  eligible_backtests: number
  slimmed_backtests: number
  remaining_backtests: number
  index_rows_deleted: number
  failed: BacktestDetailSlimFailure[]
  note: string
}

export interface StrategyConfigCreate {
  strategy_id: string
  display_name: string
  version?: string
  description?: string
  frequency?: string
  config_json: Record<string, unknown>
  /** 归入的研究线：给已有策略 ID 时归入该策略所在研究线，缺省自成一条研究线 */
  lineage_id?: string | null
}

export interface StrategyConfigUpdate {
  display_name?: string
  version?: string
  description?: string
  frequency?: string
  config_json?: Record<string, unknown>
  status?: string
}

export interface StrategyValidationResult {
  valid: boolean
  errors: string[]
  warnings: string[]
}

export interface ResearchRunSummary {
  run_id: string
  run_type: string
  strategy_id?: string | null
  trade_date?: string | null
  status: string
  started_at?: string | null
  finished_at?: string | null
  error_message?: string | null
}

/** 运行记录详情，包含完整指标和耗时 */
export interface ResearchRunDetail {
  run_id: string
  run_type: string
  strategy_id?: string | null
  trade_date?: string | null
  status: string
  params?: Record<string, unknown> | null
  metrics?: Record<string, unknown> | null
  error_message?: string | null
  started_at?: string | null
  finished_at?: string | null
  duration_seconds?: number | null
}

/** 单条运行明细，对应一个指数标的的处理结果 */
export interface ResearchRunItem {
  id: number
  run_id: string
  index_code: string
  status: string
  message?: string | null
  metrics?: Record<string, unknown> | null
}

/** 单个数据表/数据源的快照信息（超大表的 record_count 为数据库统计估算值） */
export interface DataSourceSnapshot {
  source_name: string
  table_name: string
  /** 该表记录总数，超大表为统计估算值（误差 <1%） */
  record_count: number
  latest_trade_date: string | null
  latest_ingested_at: string | null
}

/** 系统运行状态完整响应 */
export interface SystemStatusResponse {
  active_index_count: number
  latest_trade_date: string | null
  data_sources: DataSourceSnapshot[]
  recent_runs: ResearchRunSummary[]
  db_connected: boolean
}

// =============================================================================
// 统一数据管理
// =============================================================================

/** 受管逻辑数据集的当前健康摘要。 */
export interface DataSetHealthSummary {
  dataset_key: string
  display_name: string
  frequency: string
  partition_label: string | null
  source_label: string
  source_name: string | null
  supported_operations: string[]
  quality_rules: string[]
  health_status: 'healthy' | 'warning' | 'error' | 'unknown' | 'unsupported'
  earliest_date: string | null
  latest_date: string | null
  expected_date: string | null
  record_count: number
  missing_count: number
  invalid_count: number
  issue_summary: Record<string, unknown> | null
  last_run_id: string | null
  last_run_status: string | null
  last_checked_at: string | null
  last_synced_at: string | null
  last_success_at: string | null
}

/** 单个可维护数据分区的当前健康状态。 */
export interface DataPartitionHealth extends DataSetHealthSummary {
  partition_key: string
  partition_name: string | null
}

/** 数据集详情及其分区分页响应。 */
export interface DataSetDetailResponse {
  dataset: DataSetHealthSummary
  quality_rules: string[]
  items: DataPartitionHealth[]
  total: number
  offset: number
  limit: number
}

/** 数据管理首页总览。 */
export interface DataManagementOverview {
  schedule_time: string
  datasets: DataSetHealthSummary[]
  healthy_count: number
  warning_count: number
  error_count: number
  unknown_count: number
  /** 上游明确不支持的数据集数量（与前四类计数共同覆盖全部数据集）。 */
  unsupported_count: number
  /** 当前健康快照行数；0 表示尚未生成任何快照（启动不再自动检查，需手动触发）。 */
  snapshot_count: number
}

/** 数据维护操作名称。 */
export type DataManagementOperation = 'sync_latest' | 'check' | 'repair_gaps' | 'rebuild'

/** 提交数据维护操作的请求体。 */
export interface DataManagementOperationRequest {
  operation: DataManagementOperation
  dataset_key?: string
  partition_key?: string
  force?: boolean
  confirmation_token?: string
}

/** 数据维护任务已入队响应。 */
export interface DataManagementOperationAccepted {
  status: string
  run_id: string
  run_type: string
  operation: DataManagementOperation
}

export interface DailyBar {
  trade_date: string
  code: string
  open_price: number | null
  high_price: number | null
  low_price: number | null
  close_price: number | null
  prev_close_price: number | null
  change_pct: number | null
  volume: number | null
  turnover: number | null
  source: string
}

/** 混合基准中的一个指数 */
export interface BenchmarkMixItem {
  index_code: string
  /** 权重（0-1） */
  weight: number
}

/** 收益归因：单个资产贡献 */
export interface AttributionAssetItem {
  index_code: string
  /** Σ 权重 × 资产收益（百分点） */
  contribution_pct: number
  held_days: number
  average_weight: number
  win_rate: number
  missing_days: number
}

/** 收益归因：区间分解（百分点，逐日算术和） */
export interface AttributionBucketItem {
  label: string
  days: number
  portfolio_pct: number
  benchmark_pct?: number | null
  timing_pct?: number | null
  selection_pct?: number | null
  explained_pct: number
  residual_pct: number
}

/** 回测收益归因 */
export interface BacktestAttribution {
  backtest_id: string
  execution_model: string
  approximate: boolean
  has_benchmark: boolean
  benchmark_label?: string | null
  total: AttributionBucketItem
  yearly: AttributionBucketItem[]
  assets: AttributionAssetItem[]
  note: string
}

/** 站内告警 */
export interface AlertItem {
  id: number
  kind: string
  severity: 'info' | 'warning' | 'critical' | string
  strategy_id?: string | null
  title: string
  detail?: Record<string, unknown> | null
  created_at?: string | null
  read_at?: string | null
}

export interface AlertListResponse {
  items: AlertItem[]
  unread_count: number
}

export interface BacktestCreateRequest {
  strategy_id: string
  start_date: string
  end_date: string
  universe_mode: 'all' | 'subset'
  index_codes: string[]
  params?: Record<string, unknown> | null
  /** 是否启用基准对比，默认 true */
  enable_benchmark?: boolean
  /** 基准指数代码，默认 000300（沪深300） */
  benchmark_index_code?: string
  /** 混合基准（恒定比例，权重和不足 1 的部分为现金）；给出时覆盖 benchmark_index_code */
  benchmark_mix?: BenchmarkMixItem[] | null
  execution_model?: 't_plus_1_open' | 't_plus_1_close'
  data_quality_mode?: 'warn' | 'strict'
  /** 回测用途：research=研究期研究（不得越过研究期末端），validation=验证期验收，monitor=上线后监控 */
  purpose?: 'research' | 'validation' | 'monitor'
  /** 用途说明与触发来源，用于验证期数据留痕 */
  purpose_reason?: string | null
  /** 净口径指标使用的往返交易成本（基点，按单边换手折算），留空取系统默认值 */
  cost_bps?: number | null
}

export interface BacktestMetrics {
  cumulative_return_pct: number
  max_drawdown_pct: number
  sharpe_ratio: number
  win_rate_pct: number
  signal_accuracy_pct: number
  total_trading_days: number
  active_days: number
  /** 年化收益率（%） */
  annualized_return_pct: number
  /** 索提诺比率（下行风险调整） */
  sortino_ratio: number
  /** 卡玛比率（年化收益/最大回撤） */
  calmar_ratio: number
  /** 最大回撤持续天数 */
  max_drawdown_days: number
  /** 盈亏比（平均盈利/平均亏损） */
  profit_loss_ratio: number | null
  /** vs 基准的年化 Alpha（%） */
  alpha: number | null
  /** vs 基准的 Beta 系数 */
  beta: number | null
  /** 信息比率 */
  information_ratio: number | null
  /** 基准累计收益率（%） */
  benchmark_return_pct: number | null
  /** 累计口径超额（%）= 策略累计收益 − 基准累计收益 */
  excess_return_pct: number | null
  /** 年化口径超额（%，毛口径）：与稳定性块的净口径年化超额区分 */
  annualized_excess_return_pct?: number | null
  /** 基准上涨日占比（%）：信号准确率的市场基准率参照 */
  benchmark_up_days_pct?: number | null
  /** 数据缺口天数：至少一个持仓资产受缺失行情影响的交易日数 */
  data_gap_days: number
  /** 扣成本后年化收益率（%），明细见 BacktestStability */
  net_annualized_return_pct?: number | null
  /** 扣成本后年化夏普比率 */
  net_sharpe_ratio?: number | null
  /** 扣成本后年化超额（百分点） */
  net_excess_return_pct?: number | null
  /** 年化单边换手率（倍） */
  annualized_turnover?: number | null
}

/** 单个成本档位下的净口径指标 */
export interface CostLadderEntry {
  /** 往返交易成本（基点，按单边换手折算），0 表示毛口径 */
  cost_bps: number
  /** 扣成本后累计收益率（%） */
  net_cumulative_return_pct: number
  /** 扣成本后年化收益率（%） */
  net_annualized_return_pct: number
  /** 扣成本后年化夏普 */
  net_sharpe_ratio: number
  /** 扣成本后年化超额（百分点），无基准时为 null */
  net_excess_return_pct: number | null
  /** 该档位的成本拖累（百分点/年） */
  cost_drag_pct_per_year: number
}

/** 有效候选池规模的游程段 */
export interface CandidatePoolSegment {
  start_date: string
  end_date: string
  trading_days: number
  size: number
}

/** 因数据缺失被剔除的指数—日期区间 */
export interface CandidatePoolExclusion {
  index_code: string
  first_date: string
  last_date: string
  trading_days: number
  reasons: string[]
}

/** 回测逐日有效候选池时间线 */
export interface BacktestCandidatePool {
  /** 回测标的池的理论规模 */
  base_size: number
  min_size: number
  max_size: number
  median_size: number
  trading_days: number
  /** 逐日有效规模之和 / (理论规模 × 交易日数) */
  pool_coverage_ratio: number
  segments: CandidatePoolSegment[]
  exclusions: CandidatePoolExclusion[]
  truncated_exclusions: boolean
}

/** 回测稳健性指标：描述结果对历史细节的依赖程度（读取路径现算） */
export interface BacktestStability {
  /** 成本折算使用的往返交易成本（基点，按单边换手折算） */
  cost_bps: number
  /** 指标口径指纹：该回测使用的执行模型 */
  execution_model: string | null
  /** 指标口径指纹：数据缺口提示口径 */
  data_quality_mode: string | null
  /** 指标口径指纹：基准指数代码 */
  benchmark_index_code: string | null
  /** 指标口径指纹：调仓日历来源（upstream / database / not_required），null=早于 C1 */
  calendar_source?: string | null
  /** 指标口径指纹：换手口径（delta_w_v2 含清仓/建仓腿；legacy_v1 未含） */
  turnover_model?: string | null
  /** 指标口径指纹：记账口径（drift_v1 持仓漂移+两段复利+行情前向填充；constant_mix_v0 历史每日再平衡口径） */
  accounting_model?: string | null
  /** 多档成本并列的净口径指标 */
  cost_ladder?: CostLadderEntry[]
  /** 逐日有效候选池时间线，存量回测为 null */
  candidate_pool?: BacktestCandidatePool | null
  /** 回测前段因子预热交易日数（0=无预热期；指标仍包含该段） */
  warmup_trading_days?: number
  /** 年化单边换手率（倍） */
  annualized_turnover: number
  /** 成本拖累（百分点/年） */
  cost_drag_pct_per_year: number
  /** 扣成本后累计收益率（%） */
  net_cumulative_return_pct: number
  /** 扣成本后年化收益率（%） */
  net_annualized_return_pct: number
  /** 扣成本后年化夏普 */
  net_sharpe_ratio: number
  /** 扣成本后年化超额（百分点） */
  net_excess_return_pct: number | null
  /** 年度对数收益占比最大值（0-1） */
  year_return_share_max: number
  /** 年度对数收益占比的赫芬达尔指数 */
  year_return_share_hhi: number
  /** 对数收益最大的年份 */
  best_year: number | null
  /** 剔除最好年份后的年化收益率（%） */
  ex_best_year_annualized_return_pct: number
  /** 剔除最好年份后的年化夏普 */
  ex_best_year_sharpe_ratio: number
  /** 夏普为正的自然年占比 */
  annual_sharpe_positive_ratio: number
  /** 三段等分区中夏普为正的比例 */
  segment_sharpe_positive_ratio: number
  /** 最好段夏普 */
  best_segment_sharpe: number
  /** 最差段夏普 */
  worst_segment_sharpe: number
  /** 全期最大回撤（%） */
  max_drawdown_pct: number
  /** 期末回撤（%） */
  current_drawdown_pct: number
  /** 期末回撤在自身逐日回撤分布中的分位 */
  current_drawdown_percentile_pct: number
  /** 最长水下持续天数 */
  max_drawdown_days: number
  /** 平均仓位 */
  average_exposure: number | null
  /** 持仓权重平均赫芬达尔指数 */
  position_concentration: number | null
}

/** 单自然年的回测绩效汇总（分年度表） */
export interface AnnualMetrics {
  year: number
  /** 该年参与统计的交易日数 */
  trading_days: number
  /** 该年累计收益率（%） */
  total_return_pct: number
  /** 该年年化收益率（%） */
  annualized_return_pct: number
  /** 该年夏普比率 */
  sharpe_ratio: number
  /** 该年索提诺比率 */
  sortino_ratio: number
  /** 该年最大回撤（%，负值） */
  max_drawdown_pct: number
}

export interface BacktestSummary {
  backtest_id: string
  strategy_id: string
  start_date: string
  end_date: string
  status: string
  metrics: BacktestMetrics | null
  created_at: string
  started_at: string | null
  finished_at: string | null
  error_message: string | null
  /** 执行进度（0-100），running 状态时有效 */
  progress: number
  /** 回测用途：research / validation / monitor */
  purpose: string
  /** 执行模型（t_plus_1_open / t_plus_1_close）；不同模型的结果不可直接比较 */
  execution_model?: string
  /** 记账口径（drift_v1 / 历史 constant_mix_v0）；不同口径的结果不可直接比较 */
  accounting_model?: string
  /** 对应后台任务状态；null 表示该回测未经过队列（如 CLI 同步执行） */
  job_status?: string | null
  /** 仍在排队时的等待时长（秒） */
  queued_seconds?: number | null
  /** 执行中已耗时（秒） */
  elapsed_seconds?: number | null
  /** 回测 lane 内的排队位置（0 = 下一个执行） */
  queue_position?: number | null
  /** 队列优先级 */
  job_priority?: number | null
  /** 批次标识（如稳健性批次 ID） */
  batch_id?: string | null
}

/** 回测取消请求的处理结果 */
export interface BacktestCancelResponse {
  backtest_id: string
  status: string
  job_id?: string | null
  job_status?: string | null
  /** true 表示任务运行中，已打协作取消标记 */
  cancel_requested: boolean
  message: string
}

/** 一条悬挂引用：持有者引用的回测已不存在 */
export interface DanglingReferenceItem {
  /** 持有者类型：robustness_run.variants / strategy_optimization / strategy_optimization.fold_backtests */
  holder: string
  /** 持有者主键（批次 ID / 优化会话 ID） */
  holder_id: string
  /** 持有者内部字段路径 */
  field: string
  /** 已不存在的回测 ID 列表 */
  missing_backtest_ids: string[]
}

/** 悬挂引用审计报告 */
export interface DanglingReferenceReport {
  total: number
  items: DanglingReferenceItem[]
}

/** 回测删除结果 */
export interface BacktestDeleteResponse {
  backtest_id: string
  deleted: boolean
  holders: DanglingReferenceItem[]
  message: string
}

/** 队列中单个运行中任务的摘要 */
export interface QueueRunningJob {
  job_id: string
  job_type: string
  lane: string
  batch_id?: string | null
  attempts: number
  elapsed_seconds: number
  cancel_requested: boolean
}

/** 按任务类型统计的队列积压 */
export interface QueueBacklogItem {
  job_type: string
  pending: number
  running: number
  paused: number
  oldest_pending_at?: string | null
}

/** 队列并发预算与异常回收阈值 */
export interface QueueCapacity {
  general_workers: number
  backtest_workers: number
  heartbeat_interval_seconds: number
  stuck_timeout_seconds: number
  max_runtime_seconds: number
  zombie_scan_enabled: boolean
}

/** 后台任务队列统计（积压 / 吞吐 / 运行中任务 / 并发预算） */
export interface QueueStatsResponse {
  status_counts: Record<string, number>
  pending: number
  running: number
  paused: number
  throughput_window_hours: number
  throughput: Record<string, number>
  backlog_by_type: QueueBacklogItem[]
  running_jobs: QueueRunningJob[]
  capacity: QueueCapacity
}

/** 单个 regime 的时间占比与收益统计（按决策日 regime 归组；收益为 %，占比与仓位为 0-1） */
export interface TimingRegimeStats {
  regime: string
  days: number
  share: number
  average_exposure: number | null
  mean_daily_return_pct: number | null
  annualized_return_pct: number | null
  benchmark_mean_daily_return_pct: number | null
  benchmark_annualized_return_pct: number | null
}

/**
 * 单个仓位档位的时间占比与收益统计（按决策日有效档位归组；收益为 %，占比与仓位为 0-1）。
 * tier 为 null 的一项表示“未命中档位、按 regime 仓位”的决策日。
 */
export interface TimingTierStats {
  tier: number | null
  label: string
  exposure: number | null
  days: number
  share: number
  average_exposure: number | null
  mean_daily_return_pct: number | null
  annualized_return_pct: number | null
  benchmark_mean_daily_return_pct: number | null
  benchmark_annualized_return_pct: number | null
}

/** 换手按调仓腿拆分（单边口径，占比为 0-1） */
export interface TimingTurnoverBreakdown {
  total_turnover: number
  annualized_turnover: number
  risk_leg_turnover: number
  risk_leg_turnover_share: number | null
  risk_only_turnover_share: number | null
  exposure_turnover: number
  exposure_turnover_share: number | null
}

/** 择时综合分分布（降级日不计） */
export interface TimingScoreDistribution {
  count: number
  mean: number | null
  std: number | null
  min: number | null
  max: number | null
  quantiles: Array<{ quantile: number; value: number }>
}

/** 回测择时专项统计（执行时计算并随汇总指标落库，存量回测为 null） */
export interface BacktestTimingStats {
  trading_days: number
  timing_days: number
  degraded_days: number
  regime_flips: number
  regime_flips_per_year: number | null
  risk_leg_days: number
  risk_leg_regime_changes: number
  risk_leg_regime_changes_per_year: number | null
  target_exposure_switches: number
  target_exposure_switches_per_year: number | null
  regimes: TimingRegimeStats[]
  turnover: TimingTurnoverBreakdown
  score: TimingScoreDistribution
  offensive_threshold: number | null
  defensive_threshold: number | null
  /** 分仓位档位统计（未配置 timing.tiers 或存量回测为 null / 缺省） */
  tiers?: TimingTierStats[] | null
}

export interface BacktestDetail extends BacktestSummary {
  universe_filter: Record<string, unknown>
  params: Record<string, unknown> | null
  /** 回测执行过程中的结构化提示（预热期/因子缺失/数据缺口/部分结果等） */
  warnings?: BacktestWarning[]
  /** 分年度绩效表（仅成功回测返回） */
  annual_metrics?: AnnualMetrics[]
  /** 稳健性指标（仅成功回测返回，读取路径从逐日结果现算） */
  stability?: BacktestStability | null
  /** 回测用途说明与触发来源 */
  purpose_reason?: string | null
  /** 择时专项统计（未配置择时或存量回测为 null） */
  timing_stats?: BacktestTimingStats | null
  /** 逐指数明细被研究数据瘦身删除的时间（UTC），null 表示明细完整 */
  index_detail_pruned_at?: string | null
}

export interface BacktestDailyResult {
  trade_date: string
  portfolio_return: number
  cumulative_return: number
  drawdown: number
  timing_regime?: string | null
  total_exposure?: number | null
  cash_ratio?: number | null
  positions?: Record<string, number> | null
  /** 收益窗口实际执行持仓 */
  executed_positions?: Record<string, number> | null
  /** 基准指数当日收益率（%） */
  benchmark_return?: number | null
  /** 当日换手率（0-1） */
  turnover?: number | null
  /** 当日受数据缺口影响的持仓资产数（0=无缺口） */
  missing_bar_count?: number
  /** 截至当日的 252 交易日滚动夏普比率，样本不足时为 null */
  rolling_sharpe_252?: number | null
  /** 截至当日的 252 交易日滚动索提诺比率，样本不足时为 null */
  rolling_sortino_252?: number | null
}

/** 回测执行过程中的结构化提示级别 */
export type BacktestWarningLevel = 'info' | 'warning' | 'error'

/** 回测执行过程中的结构化提示（预热期/因子缺失/数据缺口/部分结果等） */
export interface BacktestWarning {
  level: BacktestWarningLevel
  code: string
  message: string
  trade_date?: string | null
  index_code?: string | null
}

export interface BacktestIndexResult {
  trade_date: string
  index_code: string
  signal_score: number
  /** 该资产当日是否真正参与评分；false 时 signal_score 是占位 0 而非真实得分 */
  scored?: boolean
  /** 该交易日是否实际执行选股调仓；组合分数 IC 仅使用这类日期 */
  selection_rebalanced?: boolean
  signal_level: string
  in_portfolio: boolean
  index_return: number | null
  /** 信号目标仓位权重（0-1），与实时信号 payload.target_weight 同义 */
  target_weight?: number | null
}

// =============================================================================
// 策略对比回测模块
// =============================================================================

/** 策略对比回测创建请求 */
export interface ComparisonCreateRequest {
  strategy_a_id: string
  strategy_b_id: string
  start_date: string
  end_date: string
  /** 策略 A 的指数代码列表（空数组=全部指数）。若策略 A 已配置标的范围则忽略 */
  a_index_codes: string[]
  /** 策略 B 的指数代码列表（空数组=全部指数）。若策略 B 已配置标的范围则忽略 */
  b_index_codes: string[]
  enable_benchmark?: boolean
  benchmark_index_code?: string
  execution_model?: 't_plus_1_open' | 't_plus_1_close'
  data_quality_mode?: 'warn' | 'strict'
  name?: string | null
}

/** 双策略对比指标 */
export interface ComparisonMetrics {
  // ── 策略 A/B 各自指标 ──
  a_cumulative_return_pct: number
  b_cumulative_return_pct: number
  a_annualized_return_pct: number
  b_annualized_return_pct: number
  a_max_drawdown_pct: number
  b_max_drawdown_pct: number
  a_sharpe_ratio: number
  b_sharpe_ratio: number
  a_sortino_ratio: number
  b_sortino_ratio: number
  a_calmar_ratio: number
  b_calmar_ratio: number
  a_win_rate_pct: number
  b_win_rate_pct: number
  a_signal_accuracy_pct: number
  b_signal_accuracy_pct: number
  a_total_trading_days: number
  b_total_trading_days: number
  a_active_days: number
  b_active_days: number

  // ── 差值（A - B） ──
  cumulative_return_diff_pct: number
  annualized_return_diff_pct: number
  max_drawdown_diff_pct: number
  sharpe_diff: number
  sortino_diff: number
  calmar_diff: number
  win_rate_diff_pct: number
  signal_accuracy_diff_pct: number

  // ── 基准对比（若启用） ──
  a_benchmark_return_pct: number | null
  b_benchmark_return_pct: number | null
  a_excess_return_pct: number | null
  b_excess_return_pct: number | null
  a_alpha: number | null
  b_alpha: number | null
  a_beta: number | null
  b_beta: number | null
  a_information_ratio: number | null
  b_information_ratio: number | null
}

/** 对比回测列表摘要 */
export interface ComparisonSummary {
  comparison_id: string
  name: string | null
  strategy_a_id: string
  strategy_b_id: string
  backtest_a_id: string
  backtest_b_id: string
  start_date: string
  end_date: string
  status: string
  comparison_metrics: ComparisonMetrics | null
  created_at: string
  started_at: string | null
  finished_at: string | null
  error_message: string | null
  progress: number
}

/** 对比回测详情 */
export interface ComparisonDetail extends ComparisonSummary {
  backtest_a: BacktestDetail | null
  backtest_b: BacktestDetail | null
  params: Record<string, unknown> | null
}

/** 对比回测单日绩效摘要（仅图表渲染所需字段，减少网络传输） */
export interface ComparisonDailyPoint {
  trade_date: string
  portfolio_return: number
  cumulative_return: number
  drawdown: number
}

/** 对比回测每日收益响应（两个策略的叠加数据） */
export interface ComparisonDailyResponse {
  a_daily: ComparisonDailyPoint[]
  b_daily: ComparisonDailyPoint[]
}

export interface IndexValuation {
  trade_date: string
  index_code: string
  pe: number | null
  pe_percentile: number | null
  pb: number | null
  pb_percentile: number | null
  dividend_yield: number | null
  source: string
}

export interface MacroIndicator {
  indicator_code: string
  indicator_name: string
  period: string
  value: number
  unit: string | null
  source: string
}

/** 宏观看板序列的一个观测 */
export interface MacroDashboardPoint {
  /** 参考期（宏观：月度为当月首日、季度为季末月首日、LPR 为报价日；市场指标：A 股交易日），YYYY-MM-DD */
  ref_date: string
  /** 按发布滞后计算的可见日（市场指标与 ref_date 相同），YYYY-MM-DD */
  available_date: string
  value: number
}

/** 宏观看板的一条序列 */
export interface MacroDashboardSeries {
  code: string
  /** macro：按参考期入库的宏观指标；market：日频市场指标 */
  kind: 'macro' | 'market'
  name: string
  unit: string
  source: string | null
  points: MacroDashboardPoint[]
}

/** 日频市场指标观测（国债与资金利率、两融、股指期货基差、期权 PCR、美债、汇率、美股等） */
export interface MarketIndicatorPoint {
  indicator_code: string
  indicator_name: string
  unit: string
  /** 交易日（YYYY-MM-DD） */
  trade_date: string
  value: number
}

export interface BenchmarkIndex {
  index_code: string
  index_name: string
}

/** 指数列表汇总数据，包含最新行情和估值快照 */
export interface IndexSummary {
  index_code: string
  index_name: string
  close_price: number | null
  change_pct: number | null
  bar_date: string | null
  pe: number | null
  pe_percentile: number | null
  pb: number | null
  pb_percentile: number | null
  dividend_yield: number | null
  valuation_date: string | null
  /** 最近 20 个交易日日线（升序），供列表 K 线小图使用 */
  recent_bars: IndexSparkBar[]
  /** 日线健康摘要（data_health_snapshot 的 index_daily_bar 分区）；尚未检查时为 null */
  bar_health: DatasetHealthSummary | null
}

/** 数据集分区健康摘要（data_health_snapshot，指数、个股共用） */
export interface DatasetHealthSummary {
  health_status: string
  earliest_date: string | null
  latest_date: string | null
  record_count: number
  missing_count: number
  invalid_count: number
  last_checked_at: string | null
}

/** 指数列表 K 线小图使用的精简日线 */
export interface IndexSparkBar {
  trade_date: string
  open: number | null
  high: number | null
  low: number | null
  close: number | null
}

export interface IndexCreatePayload {
  index_code: string
  name_cn?: string
}

export interface DateRange {
  min_date: string | null
  max_date: string | null
}

/** 个股详情页单个数据集的健康摘要 */
export interface StockDatasetHealth {
  dataset_key: string
  health: DatasetHealthSummary | null
}

/** 个股详情头部：元数据、最新行情与每日指标（市值单位万元，比率单位 %）、各数据集健康摘要 */
export interface StockDetail {
  stock_code: string
  name_cn: string
  ts_code: string | null
  market: string | null
  exchange: string | null
  industry_code: string | null
  industry_name: string | null
  ipo_date: string | null
  delist_date: string | null
  is_active: boolean
  bar_date: string | null
  close_price: number | null
  change_pct: number | null
  basic_date: string | null
  pe_ttm: number | null
  pb: number | null
  ps_ttm: number | null
  dv_ttm: number | null
  total_mv: number | null
  circ_mv: number | null
  turnover_rate: number | null
  datasets: StockDatasetHealth[]
}

/** 个股日线复权方式：qfq 前复权，none 不复权 */
export type StockAdjustMode = 'qfq' | 'none'

/** 个股每日估值与交易指标（市值单位万元，比率单位 %） */
export interface StockValuationPoint {
  trade_date: string
  pe_ttm: number | null
  pb: number | null
  ps_ttm: number | null
  dv_ttm: number | null
  total_mv: number | null
  circ_mv: number | null
  turnover_rate: number | null
}

/** 个股每日资金净流入（买入额 − 卖出额，单位万元） */
export interface StockMoneyflowPoint {
  trade_date: string
  net_sm_amount: number | null
  net_md_amount: number | null
  net_lg_amount: number | null
  net_elg_amount: number | null
  net_mf_amount: number | null
}

/** K 线叠加中的一条趋势线（价格为对应日期的线值） */
export interface OverlayLine {
  direction: 'up' | 'down'
  start_date: string
  start_value: number
  end_date: string
  end_value: number
  anchor_dates: string[]
  touch_dates: string[]
  break_date: string | null
  valid: boolean
  broken: boolean
  slope_pct_per_day: number
  distance_pct: number
  touch_count: number
  bars_since_touch: number
}

/** K 线叠加中的一个水平支撑 / 阻挡区域 */
export interface OverlayZone {
  center: number
  low: number
  high: number
  touches: number
  origin: 'support' | 'resistance'
  first_date: string
  last_touch_date: string
  cross_date: string | null
  cross_dir: number
  nearest: 'support' | 'resistance' | null
}

/** 已确认摆动点 */
export interface OverlayPivot {
  trade_date: string
  price: number
  kind: 'high' | 'low'
}

/** 截止日仍处于保持窗口内的形态事件 */
export interface OverlayEvent {
  kind: string
  label: string
  formed_date: string
  confirm_date: string
  level: number
  pivot_dates: string[]
}

/** 指数 K 线技术结构叠加（截至 as_of 收盘） */
export interface TechnicalOverlay {
  index_code: string
  as_of: string
  close: number
  window_start: string | null
  params: Record<string, number>
  up_line: OverlayLine | null
  down_line: OverlayLine | null
  zones: OverlayZone[]
  pivots: OverlayPivot[]
  events: OverlayEvent[]
  level_outputs: Record<string, number | null>
  pattern_states: Record<string, number>
  notes: string[]
}

/** 技术结构叠加查询参数（缺省取后端默认值，与对应因子模板默认参数一致） */
export interface TechnicalOverlayQuery {
  endDate?: string
  trendWindow?: number
  levelWindow?: number
  swingSpan?: number
  trendTolerancePct?: number
  levelTolerancePct?: number
  breakPct?: number
  minTouches?: number
  eventWindow?: number
}

/** K 线上的一个严格跳空缺口（区间为两根 K 线之间的真空带） */
export interface OverlayGap {
  trade_date: string
  /** 1 向上缺口，-1 向下缺口 */
  direction: number
  lower: number
  upper: number
  size_pct: number
  /** 回补日；截止日前未回补为 null */
  fill_date: string | null
}

/** 指数在显示区间内形成的跳空缺口 */
export interface IndexGapOverlay {
  index_code: string
  start_date: string
  end_date: string
  min_gap_pct: number
  gaps: OverlayGap[]
}

/** 因子模板参数类型：integer / number 为数值，choice 为枚举取值（如估值字段 pe / pb） */
export type FactorParameterType = 'integer' | 'number' | 'choice' | 'text'

/** 因子模板参数取值：数值类参数为 number，choice 参数为 string */
export type FactorParameterValue = number | string

/** 因子模板单个可覆盖参数的声明 */
export interface FactorParameterSpec {
  type: FactorParameterType
  /** 允许的最小值（含），null 表示不设下界；choice 类型为 null */
  minimum: number | null
  /** 允许的最大值（含），null 表示不设上界；choice 类型为 null */
  maximum: number | null
  default: FactorParameterValue
  description: string
  /** choice 类型的可选取值；数值类型缺省 */
  choices?: string[] | null
}

/** 因子说明书中的单个参数说明 */
export interface FactorParameterGuide {
  /** 参数含义 */
  meaning: string
  /** 调整依据：调大 / 调小的效果、常用取值 */
  tuning: string
}

/** 因子说明书（后端代码侧维护，不落库） */
export interface FactorGuide {
  /** 一句话定义 */
  summary: string
  /** 计算口径 */
  formula: string
  /** 用法要点 */
  usage: string[]
  /** 参数名 → 参数说明，与 parameter_schema 键一致 */
  parameters: Record<string, FactorParameterGuide>
  /** 时间序列图形解读要点 */
  chart_reading: string[]
  /** 适用场景 */
  scenarios: string[]
  /** 弊端与使用陷阱 */
  drawbacks: string[]
}

/** 因子模板元数据（factor_id 即模板 ID） */
export interface FactorSpec {
  factor_id: string
  name: string
  category: string | null
  version: string
  description: string
  required_data: string[]
  is_active: boolean
  /** 是否星标；指数详情 K 线图默认展示星标因子（演示数据可省略，视为未星标） */
  is_starred?: boolean
  /** 因子值形态：asset/market */
  value_shape?: 'asset' | 'market'
  /** 适用位置：timing/score/filter/rank */
  usage?: string[]
  /** 可覆盖参数声明，空对象表示零参数模板 */
  parameter_schema?: Record<string, FactorParameterSpec>
  /** 模板固有参数口径 */
  default_params?: Record<string, unknown> | null
  /** 原值是否天然处于 0-100 评分空间；为 false 的因子用于择时时必须配置变换函数 */
  native_0_100?: boolean
  /** 模板在代码注册表中的登记序号（因子中心据此按创建顺序展示）；模板已从代码移除时为 null */
  registry_order?: number | null
  /** 因子说明书；模板已从代码移除时为 null */
  guide?: FactorGuide | null
}

export interface FactorRow {
  trade_date: string
  index_code: string
  factor_id: string
  /** 本次计算的规范化参数 */
  params: Record<string, unknown>
  factor_value_numeric: number | null
  factor_value_text: string | null
  factor_payload: Record<string, unknown>
}

/** 横截面数据行，包含指数中文名 */
export interface CrossSectionRow {
  index_code: string
  name_cn: string
  factor_value_numeric: number | null
  factor_value_text: string | null
}

/** 横截面查询响应 */
export interface CrossSectionResponse {
  factor_id: string
  /** 本次计算的规范化参数 */
  params: Record<string, unknown>
  trade_date: string
  rows: CrossSectionRow[]
}

/** 因子编辑请求体 */
export interface FactorUpdatePayload {
  name?: string
  description?: string
  category?: string
  is_active?: boolean
  is_starred?: boolean
}

/** IC 时间序列单点 */
export interface ICPoint {
  trade_date: string
  ic: number
  /** 该日参与计算的横截面指数数量 */
  cross_section_n: number
}

/** IC 汇总统计 */
export interface ICSummary {
  ic_mean: number | null
  ic_std: number | null
  /** IC 均值 / IC 标准差（未年化） */
  ic_ir: number | null
  /** t 统计量（ic_ir × sqrt(effective_n)），|t| > 2 才算显著 */
  t_stat: number | null
  ic_positive_ratio: number | null
  count: number
  /** 折算重叠窗口后的有效样本数（count // forward_days） */
  effective_n: number
  /** 前瞻窗口是否重叠（forward_days > 1 时 ic_std 会低估） */
  overlap: boolean
  cross_section_n_avg: number | null
  cross_section_n_min: number | null
  cross_section_n_max: number | null
  /** 有效 IC 所需的最小横截面指数数量 */
  cross_section_n_required: number
  /** 因横截面不足被排除的交易日数量 */
  excluded_low_n_days: number
  /** 因缺少前瞻行情被丢弃的交易日数量 */
  dropped_no_forward_days: number
  /** 未产出有效 IC 时的原因说明 */
  insufficient_reason: string | null
}

/** 因子 IC 分析响应 */
export interface ICResponse {
  factor_id: string
  /** 本次计算的规范化参数 */
  params: Record<string, unknown>
  summary: ICSummary
  series: ICPoint[]
}

/** 因子相关性矩阵响应 */
export interface CorrelationResponse {
  factor_ids: string[]
  /** 样本不足或相关未定义的格子为 null（不伪造为 0），对角线恒为 1.0 */
  matrix: (number | null)[][]
  /** 与 matrix 同形的成对样本数矩阵 */
  pair_counts: number[][]
  /** 当日有任一因子值的指数数量（原始横截面规模） */
  index_count: number
  /** 未能定值的因子对数量 */
  undetermined_pair_count: number
  trade_date: string
}

/** 单个因子在评分中的贡献分解 */
export interface FactorScoreBreakdown {
  factor_id: string
  raw_value: number | null
  transformed_value: number | null
  weight: number
  contribution: number
  status: string // "ok" | "missing_excluded" | "missing_zero" | "missing_ignored"
}

/** 单个资产的评分明细 */
export interface AssetScoreDetail {
  index_code: string
  name_cn: string
  raw_score: number | null
  final_score: number | null
  factors: FactorScoreBreakdown[]
  excluded: boolean
  exclude_reason: string
}

/** 单条过滤规则对单个资产的判定结果 */
export interface FilterRuleResult {
  rule_index: number
  factor: string
  op: string
  threshold: unknown // number | [number, number] | string (compare_to 因子ID)
  factor_value: number | null
  compare_value: number | null
  passed: boolean
}

/** 单个资产的过滤明细 */
export interface AssetFilterDetail {
  index_code: string
  name_cn: string
  passed: boolean
  rule_results: FilterRuleResult[]
  fail_reason: string
}

/** 择时因子全部缺失（降级）时的回退策略：neutral=按中性，defensive=按防守，hold_previous=沿用上一决策日 */
export type TimingOnDegraded = 'neutral' | 'defensive' | 'hold_previous'

/**
 * 择时代理选择模式：consistent=单一代理全覆盖，configured=按因子指定代理且各组全覆盖，
 * per_factor=存在未全覆盖的代理组、逐因子回退
 */
export type TimingProxyMode = 'consistent' | 'configured' | 'per_factor'

/** 择时综合方式：weighted=因子加权综合分过阈值（默认），rules=按进攻/防守规则组判定 */
export type TimingCombineMode = 'weighted' | 'rules'

/** 择时规则组中的单条规则（与过滤规则同结构，比较市场级因子原值） */
export interface TimingRuleJson {
  factor: string
  op: string
  value?: number | number[] | null
  compare_to?: string | null
  missing_strategy?: string
}

/** 择时规则组：logic=AND 全部满足 / OR 任一满足；groups 为嵌套子组（与 rules 同级组合） */
export interface TimingRuleGroupJson {
  logic?: 'AND' | 'OR'
  rules?: TimingRuleJson[]
  groups?: TimingRuleGroupJson[]
}

/**
 * 择时仓位档位（timing.tiers 的一项）：按顺序首个命中的档位决定目标总仓位。
 * 加权模式用 min_score（综合分 ≥ 下限命中）；规则模式用 regime + logic + rules。
 */
export interface TimingTierJson {
  label?: string
  /** 命中该档时的目标总仓位（0-1）；与 hold / exposure_delta 三选一 */
  exposure?: number | null
  /** 命中时维持上一仓位（灰区不动） */
  hold?: boolean
  /** 命中时在上一仓位上增减（-1~1），夹在 [min_exposure, max_exposure] */
  exposure_delta?: number | null
  min_exposure?: number
  max_exposure?: number
  min_score?: number | null
  regime?: 'offensive' | 'neutral' | 'defensive' | null
  logic?: 'AND' | 'OR'
  rules?: TimingRuleJson[]
  groups?: TimingRuleGroupJson[]
}

/** 条件仓位上限（timing.exposure_caps 的一项）：规则组满足时封顶总仓位 */
export interface TimingExposureCapJson {
  label?: string
  max_exposure: number
  logic?: 'AND' | 'OR'
  rules?: TimingRuleJson[]
  groups?: TimingRuleGroupJson[]
}

/** 择时状态层：滞回、无信号维持、确认天数、最短持有（缺省为恒等） */
export interface TimingStateJson {
  hysteresis?: number
  hold_on_neutral?: boolean
  confirm_days?: number
  min_hold_days?: number
  /** 档位仓位每个决策日最多变动的幅度（0-1） */
  max_exposure_step?: number | null
}

/** 策略 config_json 中的择时模块（timing） */
export interface TimingConfigJson {
  /** 缺省为 weighted */
  combine?: TimingCombineMode
  factors?: Record<string, number>
  transforms?: Record<string, string>
  thresholds?: { offensive?: number; defensive?: number }
  /** 规则模式的进攻 / 防守规则组（防守优先） */
  rules?: { offensive?: TimingRuleGroupJson | null; defensive?: TimingRuleGroupJson | null } | null
  proxy_index_codes?: string[]
  /** 按因子指定代理：因子引用 → 代理指数代码列表 */
  factor_proxies?: Record<string, string[]>
  /** 缺省为 neutral（兼容历史口径） */
  on_degraded?: TimingOnDegraded
  state?: TimingStateJson
  /** 多档仓位（缺省不启用，按 regime 查 portfolio.timing_exposure） */
  tiers?: TimingTierJson[]
  /** 动态档位（hold / exposure_delta）在没有上一仓位时的起点（0-1） */
  tier_base_exposure?: number | null
  /** 条件仓位上限，命中多条取最小值 */
  exposure_caps?: TimingExposureCapJson[]
}

/** 择时因子明细（pipeline_detail.timing_detail 中以因子引用为键的值） */
export interface TimingFactorDetail {
  raw?: number | string | null
  transformed?: number | string | null
  weight?: number | null
  status?: string
  /** 该因子实际取值的代理指数代码 */
  proxy?: string | null
}

/**
 * pipeline_detail.timing_detail 的值：因子明细对象，或汇总字段
 * （composite_score / missing_factors / degraded / on_degraded / fallback_regime /
 * proxy_index_code / proxy_mode / combine / raw_regime / state / rule_groups /
 * matched_tier / tier / tier_rules 等）。
 * 对象型汇总字段（state、rule_groups、tier、tier_rules）以 unknown 记录承载，由页面按需收窄。
 */
export type TimingDetailValue =
  | TimingFactorDetail
  | Record<string, unknown>
  | number
  | string
  | boolean
  | string[]
  | null

/** 管线调试完整详情 */
export interface PipelineDetail {
  scoring: AssetScoreDetail[]
  filter_results: AssetFilterDetail[] | null
  timing_detail: Record<string, TimingDetailValue> | null
  cross_section_stats: Record<string, unknown> | null
}

/** 资产配置决策管线响应 */
export interface AllocationTiming {
  regime: string
  confidence: number
  label: string
  factors: Record<string, unknown>
  /** 有效仓位档位序号（timing.tiers 下标）；未启用档位或未命中时为 null */
  tier?: number | null
  /** 有效仓位档位展示名 */
  tier_label?: string | null
  /** 档位决定的目标总仓位（0-1，风控上限之前）；null 表示按 regime 仓位表 */
  exposure?: number | null
  /** 命中的条件仓位上限（0-1）；null 表示无上限 */
  exposure_cap?: number | null
  /** 生效上限的展示名 */
  exposure_cap_label?: string | null
}

export interface AllocationRanking {
  index_code: string
  name_cn: string
  category: string
  score: number
  momentum_rank: number
  valuation_rank: number
  details: Record<string, unknown>
}

/** 路径依赖配置（排名缓冲 / 偏离调仓 / 风控叠加层）回放后的今日决策状态 */
export interface AllocationPathState {
  /** 回放起点（YYYY-MM-DD）：LIVE 取上线日，其余约一年前 */
  replay_start: string
  /** 今日是否需要成交 */
  rebalance_due: boolean
  /** 额外原因：band_drift / band_skip / risk_stop */
  reason?: string | null
  /** 回放得到的调仓前实际持仓 */
  current_holdings: Record<string, number>
  /** 回撤止损剩余冷却决策日（未启用为 null） */
  drawdown_stop_days_left?: number | null
  /** 移动止损冷却中的资产 → 剩余决策日 */
  trailing_stop_cooldowns?: Record<string, number>
}

/** 组合策略实时分配中的成员明细 */
export interface AllocationMember {
  strategy_id: string
  weight: number
  positions: Record<string, number>
}

export interface AllocationPlan {
  positions: Record<string, number>
  total_exposure: number
  cash_ratio: number
  method: string
  /** 路径依赖配置的回放状态 */
  path_state?: AllocationPathState | null
  /** 组合策略的成员明细 */
  members?: AllocationMember[]
  /** 组合策略的现金权重 */
  cash_weight?: number
}

/** 组合策略成员 */
export interface CompositeMember {
  strategy_id: string
  /** 目标权重（0-1） */
  weight: number
}

/** 组合策略 config_json（kind=composite） */
export interface CompositeConfigJson {
  kind: 'composite'
  members: CompositeMember[]
  cash_weight?: number
  rebalance?: { frequency: string; day_of_week?: number; week_parity?: string; day_of_month?: number }
  schema_version?: string
}

export interface AllocationResponse {
  timing: AllocationTiming
  rankings: AllocationRanking[]
  plan: AllocationPlan
  /** 本次决策所用因子数据的交易日（YYYY-MM-DD），用于展示数据新鲜度 */
  data_date?: string | null
  /** 管线调试详情，含评分分解、过滤明细、择时因子等中间数据 */
  pipeline_detail?: PipelineDetail | null
  /** 执行过程中的结构化提示（如因子缺失） */
  warnings?: BacktestWarning[]
}

/** 星标策略执行摘要中的单个策略项 */
export interface StarredStrategyItem {
  strategy_id: string
  display_name: string
  frequency: string
  /** 是否为调仓日（两腿任一到期） */
  is_rebalance_day: boolean
  /** 选股腿当日是否到期（重建成分） */
  is_selection_rebalance_day: boolean
  /** 风险腿当日是否到期（按择时等比缩放总仓位） */
  is_risk_rebalance_day: boolean
  /** 选股腿调仓频率（daily/weekly/biweekly/monthly） */
  rebalance_frequency: string | null
  /** 选股腿周度调仓的星期几（0=周一） */
  rebalance_day_of_week: number | null
  /** 选股腿月度调仓的日期（1-31） */
  rebalance_day_of_month: number | null
  /** 选股腿日程（frequency/day_of_week/week_parity/day_of_month） */
  selection_rebalance_schedule: Record<string, unknown> | null
  /** 风险腿日程（两腿日程一致时等价于单腿口径） */
  risk_rebalance_schedule: Record<string, unknown> | null
  /**
   * 当日计划类型：full=两腿同日重建，selection_only=只换成分维持现有总仓位，
   * risk_only=维持现有成分只把总仓位调到择时目标，hold=非调仓日
   */
  plan_mode: 'full' | 'selection_only' | 'risk_only' | 'hold'
  /** 择时决定的目标总仓位（已过风控上限，与当日选股结果无关） */
  timing_target_exposure: number
  timing: AllocationTiming | null
  rankings: AllocationRanking[]
  plan: AllocationPlan
  data_date: string | null
}

/** 星标策略执行摘要响应 */
export interface StarredSummaryResponse {
  trade_date: string
  items: StarredStrategyItem[]
}

/** 统一分页响应格式 */
export interface PaginatedResponse<T> {
  items: T[]
  total: number
  offset: number
  limit: number
}

/** 策略健康体检快照（上线后监控） */
export interface HealthSnapshot {
  id: number
  as_of_date: string
  live_start: string
  live_end: string
  health_level: string
  diagnosis: string
  recommended_action: string
  reasons: string[]
  trigger: string
  computed_at: string | null
  metrics: Record<string, unknown> | null
}

/** 策略生命周期列表项 */
export interface LifecycleSummary {
  strategy_id: string
  display_name: string | null
  lifecycle_status: string
  live_at: string
  retired_at: string | null
  live_days: number
  health_level: string | null
  diagnosis: string | null
  recommended_action: string | null
  last_refreshed_at: string | null
}

/** 策略生命周期详情（含冻结快照与最近的体检记录） */
export interface LifecycleDetail extends LifecycleSummary {
  frozen_config_hash: string
  frozen_config_snapshot: Record<string, unknown> | null
  research_backtest_id: string | null
  validation_backtest_id: string | null
  baseline_distribution: Record<string, unknown> | null
  note: string | null
  created_at: string | null
  updated_at: string | null
  snapshots: HealthSnapshot[]
}

/** 验证期数据使用记录（留痕） */
export interface ValidationUsageItem {
  backtest_id: string
  strategy_id: string
  strategy_version: string | null
  config_hash: string | null
  purpose: string
  purpose_reason: string | null
  start_date: string
  end_date: string
  created_at: string
  /** 该策略验证期数据首次被消费的时间（D-5，策略级留痕） */
  strategy_validation_consumed_at?: string | null
  /** 验证期消费说明 */
  strategy_validation_consumed_note?: string | null
}

/** 验证期数据使用留痕列表响应 */
export interface ValidationUsageResponse {
  items: ValidationUsageItem[]
  total: number
}

/** 稳健性验证批次变体 */
export interface RobustnessVariant {
  label: string
  kind: string
  knob: string | null
  value: unknown
  strategy_id: string | null
  backtest_ids: Record<string, string>
  deleted_windows: string[]
}

/** 稳健性验证批次摘要 */
export interface RobustnessSummary {
  robustness_id: string
  strategy_id: string
  strategy_version: string
  kind: string
  status: string
  start_date: string
  end_date: string
  trial_count: number
  created_at: string | null
  finished_at: string | null
  error_message: string | null
  /** 疑似停滞（running 且长时间无更新，可用 robustness abandon 收口，F-4） */
  is_stale?: boolean
  /** 本批次回测的执行模型（口径指纹，不同模型的批次指标不可直接比较） */
  execution_model?: string
}

/** 稳健性汇总中的单个变体明细（Δ 相对基线） */
export interface RobustnessVariantDetail {
  label: string
  kind: string | null
  knob: string | null
  value: unknown
  sharpe_mean: number | null
  annualized_return_mean: number | null
  /** 参与比较的窗口数（共同窗口口径，F-1） */
  windows: number
  /** 该变体自己跑成功的窗口数（可能大于 windows） */
  windows_available?: number
  delta_sharpe: number | null
  delta_annualized_return: number | null
}

/** 参数邻域稳定度（scan） */
export interface RobustnessNeighborhood {
  n_variants: number
  delta_min: number | null
  delta_max: number | null
  worse_ratio: number | null
  /** 无有效变体时为 null（"没算出东西"不等于"通过"，F-3） */
  reversal: boolean | null
  is_plateau: boolean | null
}

/** 资产池扰动分布（pool） */
export interface RobustnessPool {
  n_variants: number
  delta_median: number | null
  delta_min: number | null
  delta_max: number | null
}

/** 部分汇总覆盖率 */
export interface RobustnessCoverage {
  expected_windows: number
  completed_windows: number
  pending_windows: number
  missing_windows: string[]
  failed_windows: string[]
  is_partial: boolean
  /** 所有变体都有数据的窗口（汇总实际使用的窗口，F-1） */
  common_windows?: string[]
  /** 窗口覆盖是否一致：false 时 delta 不可比较 */
  comparable?: boolean
}

/** 稳健性汇总结构 */
export interface RobustnessSummaryBody {
  baseline_sharpe_mean: number | null
  baseline_annualized_return_mean: number | null
  variants: RobustnessVariantDetail[]
  neighborhood?: RobustnessNeighborhood
  marginal?: Array<{
    label: string
    delta_sharpe: number | null
    delta_annualized_return: number | null
  }>
  pool?: RobustnessPool
  coverage?: RobustnessCoverage
}

/** 统计显著性（CSCV-PBO / Deflated Sharpe / 块自助法） */
export interface RobustnessStatistics {
  n_trials: number
  n_windows: number
  cost_bps: number
  pbo: {
    /** 分块不足时为 null，此时看 reason */
    value: number | null
    n_candidates: number
    n_splits: number
    n_blocks: number
    reason: string | null
  } | null
  deflated_sharpe: {
    sharpe_annualized: number
    expected_max_sharpe_annualized: number
    deflated_sharpe: number
    n_observations: number
    n_trials: number
  } | null
  bootstrap: {
    sharpe_annualized: number
    lower: number
    upper: number
    confidence: number
    block: number
    n_bootstrap: number
  } | null
}

/** 稳健性验证批次详情 */
export interface RobustnessDetail extends RobustnessSummary {
  baseline_config_hash: string
  windows: Array<{ label: string; start: string; end: string }>
  variants: RobustnessVariant[]
  summary: RobustnessSummaryBody | null
  statistics: RobustnessStatistics | null
  missing_backtest_ids: string[]
  /** 本次扫描口径：预设、关键旋钮清单、窗口数 */
  scan_params?: Record<string, unknown>
}

/** 稳健性验证批次列表响应 */
export interface RobustnessListResponse {
  items: RobustnessSummary[]
  total: number
}

// ── 研究看板（只读）：研究线、假设台账、研究战役与待确认候选 ──────────────

/** 研究线试验预算 */
export interface ResearchTrialBudget {
  budget: number
  used: number
  remaining: number
}

/** 研究线摘要：基线与其派生候选 / 变体共享试验次数 N 与预算 */
export interface ResearchLineage {
  lineage_id: string
  root_display_name: string
  /** 成员策略（不含稳健性变体草稿） */
  members: string[]
  /** 稳健性变体草稿数量 */
  variant_count: number
  n_trials: number
  n_trials_breakdown: Record<string, number>
  budget: ResearchTrialBudget
  hypothesis_counts: Record<string, number>
  validation_consumed: boolean
  running_campaigns: number
  /** N 统计失败时的错误信息（此时 N 与预算不可用） */
  error: string | null
}

/** 研究假设 */
export interface ResearchHypothesis {
  hypothesis_id: string
  strategy_id: string | null
  index_codes: string[]
  tags: string[]
  category: string
  statement: string
  rationale: string | null
  pre_registration: { criteria?: string; execution_models?: string[] } | null
  status: string
  conclusion: string | null
  parent_id: string | null
  campaign_id: string | null
  created_by: string | null
  created_at: string | null
  closed_at: string | null
  trial_rows: number
}

/** 研究试验 */
export interface ResearchTrial {
  trial_id: string
  hypothesis_id: string | null
  strategy_id: string
  kind: string
  ref_id: string | null
  execution_model: string | null
  start_date: string | null
  end_date: string | null
  trial_count: number
  counted_in_n: boolean
  is_estimated: boolean
  note: string | null
  summary: Record<string, unknown> | null
  created_at: string | null
}

/** 假设详情 */
export interface ResearchHypothesisDetail extends ResearchHypothesis {
  trials: ResearchTrial[]
  children: Array<{ hypothesis_id: string; status: string }>
}

/** 台账查询结果 */
export interface ResearchLedgerResponse {
  lineage: ResearchLineage | null
  hypotheses: ResearchHypothesis[]
}

/** 研究战役摘要 */
export interface ResearchCampaign {
  campaign_id: string
  objective: string
  strategy_id: string
  lineage_id: string
  index_codes: string[]
  status: string
  max_trials: number
  max_hours: number
  max_rounds: number
  max_consecutive_rejects: number
  /** 战役内诊断命令（factor-ic / buckets）次数上限 */
  max_diagnostics: number
  /** 战役内已执行的诊断命令次数 */
  diagnostics_used: number
  max_step_usd: number | null
  model: string | null
  trials_at_start: number
  stop_reason: string | null
  created_by: string | null
  created_at: string | null
  finished_at: string | null
}

/** 研究战役步骤 */
export interface ResearchCampaignStep {
  step_id: string
  round: number
  role: string
  status: string
  outcome: string | null
  hypothesis_id: string | null
  optimization_id: string | null
  summary: string | null
  error: string | null
  cost_usd: number | null
  agent_session_id: string | null
  started_at: string | null
  finished_at: string | null
}

/** 研究战役进度（只读计算） */
export interface ResearchCampaignProgress {
  trials_used?: number
  max_trials?: number
  rounds_done?: number
  max_rounds?: number
  consecutive_rejects?: number
  max_consecutive_rejects?: number
  diagnostics_used?: number
  max_diagnostics?: number
  elapsed_hours?: number
  max_hours?: number
  stop_reason?: string | null
  lineage_budget?: ResearchTrialBudget & { lineage_id?: string }
  next?: { role: string; round: number; optimization_id?: string | null } | null
}

/** 研究战役详情 */
export interface ResearchCampaignDetail extends ResearchCampaign {
  progress: ResearchCampaignProgress
  steps: ResearchCampaignStep[]
  hypotheses: Array<{ hypothesis_id: string; status: string; statement: string; conclusion: string | null }>
  total_cost_usd: number
}

/** 验收清单单项 */
export interface AcceptanceChecklistItem {
  key: string
  description: string
  pass: boolean
  evidence: Record<string, unknown> | null
}

/** 待人工确认的优化候选 */
export interface ResearchCandidate {
  optimization_id: string
  strategy_id: string
  candidate_strategy_id: string
  lineage_id: string
  hypothesis: string
  status: string
  promoted: boolean
  /** 已采用候选配置的其他策略（另建策略落地） */
  landed_strategy_ids: string[]
  review_verdict: string | null
  campaign_id: string | null
  execution_model: string | null
  created_at: string | null
  finished_at: string | null
}

/** 候选详情 */
export interface ResearchCandidateDetail extends ResearchCandidate {
  metrics_full: Record<string, Record<string, number | null>> | null
  fold_summary: Record<string, unknown> | null
  acceptance_checklist: AcceptanceChecklistItem[]
  missing_backtest_ids: string[]
  review_reason: string | null
}

// =============================================================================
// 每日量化研究简报
// =============================================================================

/** 新闻与数据的交叉核验状态。 */
export type DailyReportVerificationStatus = 'verified' | 'partial' | 'unverified' | 'contradicted'

/** 日报结论的证据支持程度。 */
export type DailyReportClaimStatus = 'supported' | 'partial' | 'unsupported' | 'conflicted'

/** 消息或数据对市场的影响方向。 */
export type DailyReportImpact = 'bullish' | 'bearish' | 'mixed' | 'neutral'

/** 消息影响的时间范围。 */
export type DailyReportImpactHorizon = 'immediate' | 'short' | 'medium'

/** 日报中的单个指数快照。 */
export interface DailyReportIndexSnapshot {
  code: string
  name: string
  close: number
  change_pct: number
  /** 最近五个交易日走势，仅用于简报内微型趋势线。 */
  trend: number[]
}

/** 市场广度摘要。 */
export interface DailyReportMarketBreadth {
  total: number
  advances: number
  unchanged: number
  declines: number
  advance_ratio_pct: number
  median_change_pct: number
  limit_up: number
  limit_down: number
}

/** 当日市场快照。 */
export interface DailyReportMarketSnapshot {
  trade_date: string
  indices: DailyReportIndexSnapshot[]
  turnover_billion: number
  turnover_vs_20d_pct: number
  /** 报告日缺少资金流向数据时为空。 */
  main_net_inflow_billion: number | null
  breadth: DailyReportMarketBreadth
}

/** 连续交易日中的一行市场状态。 */
export interface DailyReportTimelinePoint {
  trade_date: string
  label: string
  advance_ratio_pct: number
  turnover_billion: number
  csi300_pct: number
  csi1000_pct: number
  /** 当日情绪温度，0-100，基于过去 252 个交易日分位。 */
  sentiment_score: number
}

/** 当日资金与情绪指标。 */
export interface DailyReportMarketSignal {
  key: string
  label: string
  value: string
  delta: string
  note: string
  tone: 'positive' | 'negative' | 'neutral'
  impact: DailyReportImpact
  impact_strength: 1 | 2 | 3
  affected_sectors: string[]
}

/** 单个情绪分项及其历史分位。 */
export interface DailyReportSentimentComponent {
  key: string
  label: string
  display_value: string
  percentile: number
  weight_pct: number
  note: string
}

/** 当日市场情绪温度。 */
export interface DailyReportSentiment {
  score: number
  state: 'freezing' | 'cold' | 'neutral' | 'hot' | 'boiling'
  state_label: string
  summary: string
  components: DailyReportSentimentComponent[]
}

/** 单日或多日价格异动。 */
export interface DailyReportAnomaly {
  code: string
  name: string
  asset_type: 'stock' | 'index'
  industry: string | null
  themes: string[]
  /** 用于计算相对强弱的行业、主题或宽基基准。 */
  reference_name: string
  reference_change_pct: number
  /** 个股相对基准的单日超额收益，单位百分点。 */
  relative_pct: number
  change_1d_pct: number
  change_5d_pct: number
  volume_ratio: number | null
  turnover_rate_pct: number | null
  anomaly_label: string
  analysis: string
}

/** 过门槛个股异动按行业或主题的聚集。 */
export interface DailyReportAnomalyCluster {
  dimension: 'industry' | 'theme'
  name: string
  count: number
  up_count: number
  down_count: number
  avg_change_1d_pct: number
  avg_change_5d_pct: number
  sample_names: string[]
}

/** 处在历史尾部的指数技术指标；分位与排名相对 sample_start 起、报告日之前的交易日。 */
export interface DailyReportExtremeIndicator {
  index_code: string
  index_name: string
  key: string
  label: string
  value: number
  display_value: string
  side: 'high' | 'low'
  /** extreme：更极端的历史占比 ≤1%；notable：≤5%。 */
  level: 'extreme' | 'notable'
  percentile: number
  tail_pct: number
  rank: number
  sample_days: number
  sample_start: string
  streak_days: number
  previous_date: string | null
}

/** 行业或主题的涨跌快照。 */
export interface DailyReportIndustryMove {
  code: string
  name: string
  change_pct: number
  /** 前五个交易日累计涨跌幅；跨口径不可直接比较时为空。 */
  five_day_change_pct: number
  basis: 'industry' | 'theme_index'
}

/** 市场风格相对强弱。 */
export interface DailyReportStylePair {
  key: string
  left_label: string
  right_label: string
  left_return_pct: number
  right_return_pct: number
  spread_pct: number
  leader: 'left' | 'right'
}

/** 宏观数据的当前值及发布节奏。 */
export interface DailyReportMacroItem {
  key: string
  label: string
  value: string
  previous_value: string
  delta: string
  period: string
  tone: 'positive' | 'negative' | 'neutral'
  impact: DailyReportImpact
  impact_strength: 1 | 2 | 3
  affected_sectors: string[]
}

/** 隔夜外盘与中美利率汇率读数（报告日 A 股开盘前可见的最近海外收盘）。 */
export interface DailyReportOverseasItem {
  key: string
  label: string
  group: 'overseas_equity' | 'us_rates' | 'fx' | 'cn_rates' | 'spread'
  value: number
  unit: string
  change_1d?: number | null
  change_5d?: number | null
  change_unit: '%' | 'bp' | '点'
  tone: 'risk_on' | 'risk_off' | 'neutral'
}

/** 下一交易日的验证条件，不构成方向预测。 */
export interface DailyReportWatchItem {
  key: string
  label: string
  current_state: string
  confirm_condition: string
  invalidate_condition: string
  affected_sectors: string[]
  /** 可自动判定的确认条件；下一交易日快照据此生成回顾。 */
  confirm_rule?: StructuredRule | null
  /** 可自动判定的反证条件。 */
  invalidate_rule?: StructuredRule | null
}

/** 可确定性判定的条件组，复用经验卡的特征条件。 */
export interface StructuredRule {
  index_code: string
  logic: 'all' | 'any'
  conditions: ExperienceRuleCondition[]
}

/** 上一份日报观察项在本报告日的兑现情况。 */
export interface DailyReportWatchReview {
  key: string
  label: string
  source_report_date: string
  status: 'confirmed' | 'invalidated' | 'both' | 'pending' | 'unscorable' | 'manual'
  confirm_matched: boolean | null
  invalidate_matched: boolean | null
  values: Record<string, number | null>
}

/** 已知日期或明确发布窗口的市场日程。 */
export interface DailyReportCalendarItem {
  date: string
  timing: string
  category: string
  title: string
  implication: string
  source_url: string | null
}

/** 日报引用的新闻事件。 */
export interface DailyReportNewsItem {
  id: string
  category: string
  title: string
  publisher: string
  source_tier: string
  published_at: string
  url: string
  verification: DailyReportVerificationStatus
  verification_note: string
  excerpt: string
  impact: DailyReportImpact
  impact_strength: 1 | 2 | 3
  impact_horizon: DailyReportImpactHorizon
  affected_sectors: string[]
}

/** 一条市场结论与数据、新闻证据的交叉核验记录。 */
export interface DailyReportClaimCheck {
  claim: string
  status: DailyReportClaimStatus
  data_evidence: string
  news_evidence: string
  assessment: string
}

/** 研究解读中的论点。 */
export interface DailyReportInsightPoint {
  title: string
  detail: string
  evidence_ids: string[]
}

/** 可供 CLI、数据库、API 和页面复用的日报内容契约。 */
export interface DailyReportContent {
  schema_version: 'daily_report_v1' | 'daily_report_v2'
  report_date: string
  next_trade_date: string
  readiness_status: 'ready' | 'partial'
  title: string
  subtitle: string
  generated_at: string
  data_cutoff: string
  executive_summary: string
  market_regime: string
  market_snapshot: DailyReportMarketSnapshot
  timeline: DailyReportTimelinePoint[]
  sentiment: DailyReportSentiment
  market_signals: DailyReportMarketSignal[]
  stock_anomalies: DailyReportAnomaly[]
  index_anomalies: DailyReportAnomaly[]
  watch_items: DailyReportWatchItem[]
  calendar_items: DailyReportCalendarItem[]
  structure_basis: string
  industry_leaders: DailyReportIndustryMove[]
  industry_laggards: DailyReportIndustryMove[]
  style_pairs: DailyReportStylePair[]
  macro_items: DailyReportMacroItem[]
  news_items: DailyReportNewsItem[]
  claim_checks: DailyReportClaimCheck[]
  interpretation: DailyReportInsightPoint[]
  risks: string[]
  /** 仅记录会改变当日解读边界的真实数据问题。 */
  warnings: string[]
  /** 上一份日报观察项回顾；存量 v1 日报没有该字段。 */
  watch_review?: DailyReportWatchReview[]
  /** 异动行业 / 主题聚集；存量 v1 日报没有该字段。 */
  anomaly_clusters?: DailyReportAnomalyCluster[]
  /** 极端技术指标；存量日报没有该字段或为空。 */
  extreme_indicators?: DailyReportExtremeIndicator[]
  /** 隔夜外盘与利率汇率；存量日报没有该字段或为空。 */
  overseas_markets?: DailyReportOverseasItem[]
}

/** 已发布日报摘要。 */
export interface DailyReportSummary {
  report_id: string
  report_date: string
  revision_no: number
  status: 'published' | 'superseded'
  title: string
  market_regime: string
  readiness_status: 'ready' | 'partial'
  published_at: string
}

/** 已发布日报详情。 */
/** 个股异动在最近交易日已发布日报中的上榜统计；读取时派生，不属于日报内容。 */
export interface DailyReportAnomalyHistory {
  code: string
  /** 回看交易日数（含报告日）。 */
  window_trade_days: number
  /** 回看窗口内有已发布日报的交易日数。 */
  covered_reports: number
  /** 回看窗口内上榜次数（含报告日）。 */
  appearances: number
  /** 截至报告日的连续上榜交易日数；缺少日报的交易日会中断连续。 */
  consecutive_days: number
  first_seen_date: string | null
}

export interface DailyReportDetail extends DailyReportSummary {
  content: DailyReportContent
  anomaly_history: DailyReportAnomalyHistory[]
}

/** 跨日视图中的单日市场指标。 */
export interface DailyReportTrendPoint {
  trade_date: string
  sentiment_score: number | null
  advance_ratio_pct: number | null
  turnover_billion: number | null
  limit_up: number | null
  limit_down: number | null
  stock_anomalies: number
}

/** 窗口内反复上榜的个股或指数。 */
export interface DailyReportRecurringAnomaly {
  code: string
  name: string
  asset_type: 'stock' | 'index'
  appearances: number
  longest_streak: number
  last_seen: string
  last_label: string
  last_change_5d_pct: number | null
}

/** 窗口内异动聚集出现的天数。 */
export interface DailyReportClusterFrequency {
  dimension: 'industry' | 'theme'
  name: string
  days: number
  avg_count: number
}

/** 只读跨日视图。 */
export interface DailyReportTrendsResponse {
  end_date: string
  window_trade_days: number
  covered_reports: number
  daily: DailyReportTrendPoint[]
  recurring_anomalies: DailyReportRecurringAnomaly[]
  watch_review_counts: Partial<Record<DailyReportWatchReview['status'], number>>
  cluster_frequency: DailyReportClusterFrequency[]
}

/** 日报列表响应。 */
export interface DailyReportListResponse {
  items: DailyReportSummary[]
}

// =============================================================================
// 个人预测与经验卡
// =============================================================================

/** 个人预测的方向倾向。 */
export type PersonalForecastDirection = 'bullish' | 'neutral' | 'bearish'

/** 个人预测覆盖的时间窗口。 */
export type ForecastHorizonKey = 'next_day' | 'next_week' | 'next_month' | 'next_year'

/** 判断链动作。 */
export type ForecastRevisionAction = 'initiated' | 'continued' | 'adjusted' | 'invalidated'

/** 个人研究中使用的持仓姿态；不等于实盘仓位建议。 */
export type ResearchPositionStance = 'empty' | 'light' | 'balanced' | 'constructive'

/** 宽基指数的研究偏好。 */
export type BroadIndexPreference = 'favored' | 'neutral' | 'watch'

/** 技术指标对当前判断的支持方向。 */
export type ForecastIndicatorStance = 'positive' | 'negative' | 'mixed'

/** 经验卡成熟度。 */
export type ExperienceMaturity = 'observing' | 'candidate' | 'validated'

/** 经验卡在当前预测中的适用状态。 */
export type ExperienceApplicability = 'active' | 'watch' | 'inactive'

/** 一个互斥的市场情景。 */
export interface ForecastScenario {
  key: string
  label: string
  probability_pct: number
  direction: PersonalForecastDirection
  summary: string
  expected_path: string
}

/** 单一时窗内的核心判断。 */
export interface ForecastHorizonView {
  key: ForecastHorizonKey
  label: string
  target_start_date: string
  target_end_date: string
  primary_index_code: string
  benchmark_index_code: string | null
  expected_return_low_pct: number | null
  expected_return_high_pct: number | null
  lookback_label: string
  direction: PersonalForecastDirection
  base_probability_pct: number
  experience_adjustment_pct: number
  direction_probability_pct: number
  /** 主指数同方向的历史无条件频率；存量预测为空。 */
  reference_base_rate_pct: number | null
  /** 技术基础概率偏离历史基率超过阈值时的理由。 */
  base_rate_deviation_note: string | null
  conflict_flag: boolean
  headline: string
  detail: string
  confirmation: string
  scenarios: ForecastScenario[]
  indicators: ForecastIndicator[]
  experience_snapshots: ForecastExperienceSnapshot[]
  invalidations: string[]
  /** 可自动判定的推翻条件；存量预测没有该字段。 */
  invalidation_rules?: StructuredRule[]
  resolution_rules: ForecastResolutionRule[]
  revision_action: ForecastRevisionAction
  chain_id: string
  previous_horizon_id: string | null
}

/** 与后端周期内容契约保持一致的类型别名。 */
export type ForecastHorizonContent = ForecastHorizonView

/** 单个周期内的预测延续、调整或推翻记录。 */
export interface ForecastRevision {
  revision_id: string
  forecast_id: string
  horizon: ForecastHorizonKey
  trade_date: string
  target_date: string
  action: ForecastRevisionAction
  title: string
  reason: string
  previous_revision_id: string | null
  is_branch_start: boolean
}

/** 个人预测使用的一项固定技术指标。 */
export interface ForecastIndicator {
  key: string
  label: string
  display_value: string
  stance: ForecastIndicatorStance
  note: string
  source: string
}

/** 预测周期的确定性结算规则。 */
export interface ForecastResolutionRule {
  metric:
    | 'end_return_pct'
    | 'max_return_pct'
    | 'min_return_pct'
    | 'max_drawdown_pct'
    | 'relative_return_pct'
  operator: 'gt' | 'gte' | 'lt' | 'lte' | 'eq' | 'neq'
  threshold: number
  benchmark_index_code: string | null
}

/** 宽基指数之间的研究强弱排序。 */
export interface BroadIndexAssessment {
  code: string
  name: string
  rank: number
  preference: BroadIndexPreference
  valuation_note: string
  trend_note: string
  attention_condition: string
}

/** 个人研究中的配置姿态，不构成实盘仓位建议。 */
export interface ResearchAllocationView {
  stance: ResearchPositionStance
  stance_label: string
  explanation: string
  preferred_asset: 'broad_index' | 'stock' | 'balanced'
  asset_note: string
  risk_note: string
}

/** 预测周期内单张经验卡的快照。 */
export interface ForecastExperienceSnapshot {
  experience_id: string
  title: string
  version: number
  maturity: ExperienceMaturity
  horizons: ForecastHorizonKey[]
  applicable: boolean
  triggered: boolean
  used_in_prediction: boolean
  adjustment_pct: number
  note: string
  trigger_values: Record<string, number | null>
  latest_promotion: ExperienceMaturityEvent | null
  promotion_this_run: boolean
}

/** 指数在预测窗口内的关键区间。 */
export interface ForecastIndexRange {
  code: string
  name: string
  support: number
  resistance: number
  expectation: string
}

/** 对上一交易日预测的复盘摘要。 */
export interface ForecastReview {
  forecast_id: string
  as_of_trade_date: string
  target_trade_date: string
  result: 'hit' | 'partial' | 'miss' | 'pending'
  summary: string
}

/** 个人市场预测的完整展示契约。 */
export interface PersonalMarketForecast {
  schema_version: 'market_forecast_v1'
  forecast_id: string
  as_of_trade_date: string
  generated_at: string
  data_cutoff: string
  readiness_status: 'ready' | 'partial'
  daily_report_id: string
  fact_snapshot_hash: string
  feature_snapshot_hash: string
  experience_library_hash: string
  verdict_title: string
  verdict: string
  horizons: ForecastHorizonView[]
  revisions: ForecastRevision[]
  expected_ranges: ForecastIndexRange[]
  allocation_view: ResearchAllocationView
  index_assessments: BroadIndexAssessment[]
  stock_research_boundary: string
  warnings: string[]
}

/** 个人预测列表摘要。 */
export interface PersonalMarketForecastSummary {
  forecast_id: string
  as_of_trade_date: string
  revision_no: number
  status: 'published' | 'superseded'
  readiness_status: 'ready' | 'partial'
  verdict_title: string
  generated_at: string
  published_at: string
}

/** 预测周期结算结果。 */
export interface PersonalForecastOutcome {
  horizon_id: string
  horizon_key: ForecastHorizonKey
  result_status: 'pending' | 'hit' | 'partial' | 'miss' | 'invalidated' | 'unscorable'
  actual_return_pct: number | null
  max_return_pct: number | null
  min_return_pct: number | null
  max_drawdown_pct: number | null
  relative_return_pct: number | null
  direction_hit: boolean | null
  range_hit: boolean | null
  brier_score: number | null
  resolved_at: string
  /** 结算口径；存量结算为 forecast_resolution_v1，v2 字段为空。 */
  caliber: string
  realized_direction: PersonalForecastDirection | null
  rules_hit: 'all' | 'partial' | 'none' | null
  rule_results: ForecastRuleResult[]
  /** 经验调整前技术基础概率的 Brier 分数。 */
  base_brier_score: number | null
  /** 情景三分类分布的 Brier 分数（0 最好，2 最差）。 */
  multiclass_brier_score: number | null
  /** 以历史基率为预测时的 Brier 分数，作对照基线。 */
  climatology_brier_score: number | null
  /** 情景路径误差（scenario_path_v1）；四周期存量为空。 */
  path_scores: ForecastPathScores | null
  /** 风格对结算（style_pair_v1）；没有风格判断时为空。 */
  style_scores?: StyleScore[] | null
}

/** 风格对三分类：分子（大盘 / 防御）占优 / 中性 / 分母（小盘 / 成长）占优。 */
export type StyleOutcome = 'numerator' | 'neutral' | 'denominator'

/** 风格对键：规模轴 / 风险轴。 */
export type StylePairKey = 'size' | 'risk'

/** 单个风格对判断的到期结算。 */
export interface StyleScore {
  pair_key: StylePairKey
  resolution_caliber: string
  call: StyleOutcome
  call_probability_pct: number
  /** 20 日比值变化（%）；行情缺失时为空 */
  change_pct: number | null
  realized: StyleOutcome | null
  call_hit: boolean | null
  brier_score: number | null
  multiclass_brier_score: number | null
  climatology_brier_score: number | null
  /** 两轴一致 / 背离；任一轴中性时为空 */
  alignment: 'aligned' | 'diverged' | null
}

/** 情景路径预测到期后的路径误差。 */
export interface ForecastPathScores {
  /** 情景键 → 平均绝对百分比误差（%） */
  scenario_mape: Record<string, number>
  closest_scenario: string
  closest_probability_pct: number
  probability_weighted_mape: number | null
}

/** 单条结算规则的判定结果；passed 为 null 表示数据缺失。 */
export interface ForecastRuleResult {
  metric: string
  operator: string
  threshold: number
  benchmark_index_code: string | null
  value: number | null
  passed: boolean | null
}

/** 校准分档：该档预测概率均值与实际方向命中率。 */
export interface ForecastCalibrationBucket {
  low_pct: number
  high_pct: number
  count: number
  mean_probability_pct: number
  hit_rate_pct: number
}

/** 单个周期 × 结算口径的成绩汇总。 */
export interface ForecastScorecardRow {
  horizon_key: ForecastHorizonKey
  caliber: string
  resolved: number
  scored: number
  unscorable: number
  invalidated: number
  direction_hit_rate_pct: number | null
  rules_all_hit_rate_pct: number | null
  mean_brier: number | null
  mean_base_brier: number | null
  mean_multiclass_brier: number | null
  mean_climatology_brier: number | null
  /** 基础 Brier − 最终 Brier；正值表示经验调整让概率更准。 */
  experience_gain: number | null
  calibration: ForecastCalibrationBucket[]
}

/** 单个风格对的判断成绩，另按两轴一致 / 背离分组统计命中率。 */
export interface StyleScorecardRow {
  pair_key: StylePairKey
  label: string
  resolved: number
  scored: number
  hit_rate_pct: number | null
  mean_brier: number | null
  mean_multiclass_brier: number | null
  mean_climatology_brier: number | null
  aligned_scored: number
  aligned_hit_rate_pct: number | null
  diverged_scored: number
  diverged_hit_rate_pct: number | null
}

/** 个人预测成绩单。 */
export interface ForecastScorecardResponse {
  rows: ForecastScorecardRow[]
  neutral_band_pct: Record<ForecastHorizonKey, number>
  current_caliber: string
  /** 风格对判断成绩（style_pair_v1） */
  style_rows?: StyleScorecardRow[]
  /** 各风格对 20 日比值变化的中性带（%） */
  style_neutral_band_pct?: Record<string, number>
}

/** 情景路径上的一个交易日点位。 */
export interface ScenarioPathPoint {
  trade_date: string
  close: number
}

/** 形态分析关键价位。 */
export interface ScenarioKeyLevel {
  price: number
  label: string
  kind: 'resistance' | 'support' | 'neckline' | 'target'
}

/** 当前 K 线形态识别状态（主导形态摘要）。 */
export interface PatternState {
  name: string
  status: 'forming' | 'confirmed' | 'failed' | 'none'
  structure: string
  description: string
  /** 主导形态在 patterns 中的键；存量预测为空 */
  primary_pattern_key?: string | null
}

/** 形态类别：反转 / 持续 / 方向待突破。 */
export type ChartPatternCategory = 'reversal' | 'continuation' | 'bilateral'

/** 形态级别：短期 ≤20 根 K 线，中期 21–120 根，大级别 >120 根。 */
export type ChartPatternTimeframe = 'short' | 'intermediate' | 'major'

/** 结构化识别的价格形态。 */
export interface ChartPattern {
  key: string
  name: string
  category: ChartPatternCategory
  timeframe: ChartPatternTimeframe
  prior_trend: 'up' | 'down' | 'sideways'
  /** 形态完成后指向的方向 */
  bias: PersonalForecastDirection
  status: 'forming' | 'confirmed' | 'failed'
  start_date: string
  structure: string
  /** 确认价位：颈线、箱体边界或旗形上/下沿 */
  trigger_level: number
  /** 等幅测算目标 */
  target_price: number | null
  volume_check: string
  failure_implication: string
}

/** 带逐日模拟路径的互斥情景。 */
export interface PathScenario {
  key: string
  label: string
  probability_pct: number
  direction: PersonalForecastDirection
  summary: string
  /** 文本锚点 */
  expected_path: string
  path_points: ScenarioPathPoint[]
  confirmation: string
  invalidation: string
  /** 驱动该情景的形态键 */
  pattern_keys: string[]
}

/** 相对上一版的概率调整。 */
export interface ProbabilityChange {
  scenario_key: string
  from_pct: number | null
  to_pct: number
  reason: string
}

/** 经验卡触发快照：只积累数据，不参与概率调整。 */
export interface PathExperienceSnapshot {
  experience_id: string
  title: string
  version: number
  maturity: ExperienceMaturity
  applicable: boolean
  triggered: boolean
  trigger_values: Record<string, number | null>
  note: string
}

/** 风格对比值（分子收盘 / 分母收盘）上的关键位。 */
export interface StyleKeyLevel {
  ratio: number
  label: string
  kind: 'resistance' | 'support'
}

/** 风格对比值序列上的一个交易日点位（前端由两条腿日线计算）。 */
export interface StyleRatioPoint {
  trade_date: string
  ratio: number
}

/** 一组固定风格对未来 20 个交易日相对强弱的纯技术判断。 */
export interface StyleView {
  pair_key: StylePairKey
  numerator_code: string
  denominator_code: string
  /** 基准日比值（分子收盘 / 分母收盘） */
  last_ratio: number
  probabilities: Record<StyleOutcome, number>
  call: StyleOutcome
  call_probability_pct: number
  reference_base_rate_pct: number | null
  base_rate_deviation_note: string | null
  technical_analysis: string
  confirmation: string
  invalidation: string
  key_levels: StyleKeyLevel[]
  change_reason: string | null
  /** 比值本身的结构化形态（价位按比值写）；存量预测可能缺失 */
  ratio_patterns?: ChartPattern[]
  /** 两条腿各自的形态判断；存量预测可能缺失 */
  legs?: StyleLegView[]
}

/** 风格对中一条腿（指数本身）的纯技术形态判断。 */
export interface StyleLegView {
  index_code: string
  role: 'numerator' | 'denominator'
  /** 该腿日线所处趋势 */
  trend: 'up' | 'down' | 'sideways'
  patterns: ChartPattern[]
  /** 量价、均线与关键结构摘要 */
  summary: string
}

/** 未来一个月情景路径预测（纯技术，market_forecast_v2）。 */
export interface ScenarioPathForecast {
  schema_version: 'market_forecast_v2'
  forecast_id: string
  as_of_trade_date: string
  generated_at: string
  data_cutoff: string
  readiness_status: 'ready' | 'partial'
  daily_report_id: string
  fact_snapshot_hash: string
  feature_snapshot_hash: string
  experience_library_hash: string
  verdict_title: string
  verdict: string
  primary_index_code: string
  last_close: number
  path_dates: string[]
  pattern_state: PatternState
  /** 按级别识别的形态；存量预测为空列表 */
  patterns: ChartPattern[]
  key_levels: ScenarioKeyLevel[]
  scenarios: PathScenario[]
  base_scenario_key: string
  direction: PersonalForecastDirection
  direction_probability_pct: number
  reference_base_rate_pct: number | null
  base_rate_deviation_note: string | null
  technical_analysis: string
  indicators: ForecastIndicator[]
  invalidations: string[]
  invalidation_rules: StructuredRule[]
  resolution_rules: ForecastResolutionRule[]
  probability_changes: ProbabilityChange[]
  experience_snapshots: PathExperienceSnapshot[]
  revision_action: ForecastRevisionAction
  revision_title: string
  revision_reason: string
  chain_id: string
  previous_horizon_id: string | null
  warnings: string[]
  /** 规模轴与风险轴判断；存量预测没有该字段或为空列表 */
  style_views?: StyleView[]
}

/** 历史情景路径预测中的单个情景。 */
export interface ForecastPathHistoryScenario {
  key: string
  label: string
  probability_pct: number
  direction: PersonalForecastDirection
  path_points: ScenarioPathPoint[]
}

/** 一版情景路径预测的路径与概率。 */
export interface ForecastPathHistoryItem {
  forecast_id: string
  as_of_trade_date: string
  last_close: number
  base_scenario_key: string
  scenarios: ForecastPathHistoryScenario[]
}

/** 最近若干版情景路径预测（基准日升序）。 */
export interface ForecastPathHistoryResponse {
  primary_index_code: string | null
  items: ForecastPathHistoryItem[]
}

/** 个人预测详情；content 按 schema_version 区分四周期存量与情景路径。 */
export interface PersonalMarketForecastDetail extends PersonalMarketForecastSummary {
  content: PersonalMarketForecast | ScenarioPathForecast
  revisions: ForecastRevision[]
  outcomes: PersonalForecastOutcome[]
  invalidations: ForecastInvalidation[]
}

/** 结构化推翻条件的触发记录。 */
export interface ForecastInvalidation {
  horizon_key: ForecastHorizonKey
  invalidated_on: string
  rule_index: number
  values: Record<string, number | null>
}

/** 个人预测列表响应。 */
export interface PersonalMarketForecastListResponse {
  items: PersonalMarketForecastSummary[]
}

/** 经验卡的历史证据摘要。 */
export interface ExperienceEvidence {
  independent_cases: number
  discovery_cases?: number
  holdout_cases?: number
  prospective_cases?: number
  hits: number
  partial_hits: number
  misses: number
  unscorable?: number
  hit_rate_pct: number
  baseline_rate_pct: number
  lift_pp: number
  wilson_low_pct?: number
  wilson_high_pct?: number
  evaluation_period: string
  note: string
}

/** 经验卡的一个版本摘要。 */
export interface ExperienceVersion {
  version: number
  date: string
  summary: string
  content_hash?: string
}

/** 经验卡成熟度发生变化的事件。 */
export interface ExperienceMaturityEvent {
  date: string
  from_maturity?: ExperienceMaturity
  to_maturity?: ExperienceMaturity
  from?: ExperienceMaturity
  to?: ExperienceMaturity
  reason: string
  approved_by?: string
}

/** 经验规则引用的系统特征或因子。 */
export interface ExperienceFeatureRef {
  source: 'market' | 'index' | 'factor'
  key: string
  params: Record<string, unknown>
}

/** 经验规则条件。 */
export interface ExperienceRuleCondition {
  feature: ExperienceFeatureRef
  operator: 'gt' | 'gte' | 'lt' | 'lte' | 'eq' | 'neq'
  threshold: number
}

/** 经验规则完整定义。 */
export interface ExperienceRule {
  schema_version: 'experience_rule_v1'
  index_code: string
  trigger: {
    logic: 'all' | 'any'
    lookback_days: number
    minimum_days: number
    conditions: ExperienceRuleCondition[]
  }
  outcomes: Array<{
    horizon_key: ForecastHorizonKey
    horizon_days: 1 | 5 | 20 | 252
    metric:
      | 'end_return_pct'
      | 'max_return_pct'
      | 'min_return_pct'
      | 'max_drawdown_pct'
      | 'relative_end_return_pct'
    operator: 'gt' | 'gte' | 'lt' | 'lte' | 'eq' | 'neq'
    threshold: number
    benchmark_index_code: string | null
  }>
  cooldown_days: number
}

/** 单次经验案例。 */
export interface ExperienceCase {
  case_id: string
  version_no: number
  horizon_key: ForecastHorizonKey
  occurrence_date: string
  case_kind: 'history' | 'prospective'
  trigger_state: 'triggered' | 'not_triggered' | 'partial' | 'unexpressed'
  used_in_prediction: boolean
  adjustment_pct: number
  outcome_status:
    | 'pending'
    | 'hit'
    | 'partial'
    | 'miss'
    | 'unscorable'
    | 'not_triggered'
  trigger_values: Record<string, number | null>
  outcome_values: Record<string, unknown>
}

/** 个人经验卡，展示规则从模糊直觉到可测研究的演化。 */
export interface MarketExperienceCard {
  experience_id: string
  title: string
  version: number
  maturity: ExperienceMaturity
  applicability: ExperienceApplicability
  horizons: ForecastHorizonKey[]
  scope: string[]
  horizon: string
  raw_insight: string
  current_rule: string
  rule?: ExperienceRule | null
  trigger_conditions: string[]
  outcome_definition: string
  historical_logic: string
  evidence: ExperienceEvidence
  counterexamples: string[]
  future_factor_candidates: string[]
  tags: string[]
  updated_at: string
  versions?: ExperienceVersion[]
  maturity_events?: ExperienceMaturityEvent[]
  recent_cases?: ExperienceCase[]
}

/** 经验卡列表响应。 */
export interface MarketExperienceCardListResponse {
  items: MarketExperienceCard[]
}

/** 成分权重口径：指数权重 / 流通市值 / 等权 */
export type ConstituentWeightBasis = 'index_weight' | 'circ_mv' | 'equal'

/** 成分对比一侧的描述 */
export interface ConstituentSide {
  kind: 'index' | 'industry'
  code: string
  name: string
  available: boolean
  message: string | null
  member_count: number
  weight_basis: ConstituentWeightBasis
  /** 指数为成分事件起始日，申万行业为所用流通市值的最新交易日 */
  effective_date: string | null
  /** 缺流通市值、未参与加权的股票数 */
  unweighted_count: number
}

/** 两侧成分的集合与权重相似度指标（权重各自归一化到 1） */
export interface ConstituentOverlapStats {
  intersection_count: number
  left_only_count: number
  right_only_count: number
  union_count: number
  jaccard: number
  left_coverage: number
  right_coverage: number
  left_weight_in_common: number
  right_weight_in_common: number
  weighted_overlap: number
}

/** 成分对比分组 */
export type ConstituentCompareGroup = 'both' | 'left_only' | 'right_only'

/** 单只成分股在两侧的归属与权重 */
export interface ConstituentCompareRow {
  stock_code: string
  stock_name: string | null
  industry_code: string | null
  industry_name: string | null
  group: ConstituentCompareGroup
  left_weight: number | null
  right_weight: number | null
}

/** 指数与申万行业或另一指数的成分对比结果 */
export interface ConstituentCompareResponse {
  as_of: string
  left: ConstituentSide
  right: ConstituentSide
  stats: ConstituentOverlapStats | null
  rows: ConstituentCompareRow[]
}

/** 指数在单个申万一级行业上的权重暴露 */
export interface IndustryExposureItem {
  /** 未归类时为 null */
  industry_code: string | null
  industry_name: string
  weight: number
  member_count: number
  industry_member_count: number | null
  industry_coverage: number | null
}

/** 指数成分按申万一级行业汇总的构成 */
export interface IndustryExposureResponse {
  as_of: string
  index: ConstituentSide
  items: IndustryExposureItem[]
}
