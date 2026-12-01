<template>
  <div class="page">
    <div class="page-header">
      <RouterLink to="/backtests" class="back-link">← 回测中心</RouterLink>
      <div class="header-row">
        <div>
          <h1 class="page-title">{{ store.current?.strategy_id ?? '回测详情' }}</h1>
          <p class="subtitle">{{ store.current?.start_date }} ~ {{ store.current?.end_date }}</p>
        </div>
        <span v-if="store.current" class="status-badge" :class="'status-' + store.current.status">
          {{ statusLabel(store.current.status) }}
        </span>
      </div>
    </div>

    <div v-if="store.loading" class="loading">加载中...</div>

    <template v-else-if="store.current">
      <!-- 轮询提示（含执行进度） -->
      <div v-if="polling" class="polling-banner">
        <span>回测执行中，自动刷新结果...</span>
        <span v-if="(store.current?.progress ?? 0) > 0" class="polling-progress">
          <span class="polling-bar-bg">
            <span class="polling-bar-fill" :style="{ width: (store.current?.progress ?? 0) + '%' }"></span>
          </span>
          <span class="polling-pct">{{ store.current?.progress ?? 0 }}%</span>
        </span>
      </div>

      <div class="scope-notice">
        用途：{{ purposeText }}；执行模型：{{ executionModelLabel }}；数据质量：{{ dataQualityLabel }}。
        下方核心绩效为毛收益口径（未扣交易成本），净口径见「稳健性与成本口径」。
      </div>

      <!-- 结构化警告（预热期/因子缺失/数据缺口/部分结果等） -->
      <div v-if="warnings.length > 0" class="warnings-section">
        <div class="section-label">执行提示</div>
        <div v-for="(w, i) in warnings" :key="i" class="warning-item" :class="'warning-' + w.level">
          <span class="warning-badge">{{ warningLevelLabel(w.level) }}</span>
          <span class="warning-message">{{ w.message }}</span>
        </div>
      </div>

      <!-- 汇总指标卡片 -->
      <div v-if="store.current.metrics" class="metrics-section">
        <div class="section-label">核心绩效（毛口径）</div>
        <div class="metrics-grid">
          <div class="metric-card">
            <div class="metric-label">累计收益 <HelpTip :text="metricHelp('cumulative_return_pct')" /></div>
            <div class="metric-value" :class="store.current.metrics.cumulative_return_pct >= 0 ? 'success' : 'danger'">
              {{ formatPct(store.current.metrics.cumulative_return_pct) }}
            </div>
          </div>
          <div class="metric-card">
            <div class="metric-label">年化收益 <HelpTip :text="metricHelp('annualized_return_pct')" /></div>
            <div class="metric-value" :class="store.current.metrics.annualized_return_pct >= 0 ? 'success' : 'danger'">
              {{ formatPct(store.current.metrics.annualized_return_pct) }}
            </div>
          </div>
          <div class="metric-card">
            <div class="metric-label">最大回撤 <HelpTip :text="metricHelp('max_drawdown_pct')" /></div>
            <div class="metric-value danger">{{ formatPct(store.current.metrics.max_drawdown_pct) }}</div>
          </div>
          <div class="metric-card">
            <div class="metric-label">回撤持续 <HelpTip :text="metricHelp('max_drawdown_days')" /></div>
            <div class="metric-value">{{ store.current.metrics.max_drawdown_days }} 天</div>
          </div>
          <div class="metric-card">
            <div class="metric-label">夏普比率 <HelpTip :text="metricHelp('sharpe_ratio')" /></div>
            <div class="metric-value">{{ store.current.metrics.sharpe_ratio.toFixed(2) }}</div>
          </div>
          <div class="metric-card">
            <div class="metric-label">卡玛比率 <HelpTip :text="metricHelp('calmar_ratio')" /></div>
            <div class="metric-value">{{ store.current.metrics.calmar_ratio.toFixed(2) }}</div>
          </div>
        </div>

        <div class="section-label" style="margin-top: 16px;">风险与胜率</div>
        <div class="metrics-grid">
          <div class="metric-card">
            <div class="metric-label">索提诺比率 <HelpTip :text="metricHelp('sortino_ratio')" /></div>
            <div class="metric-value">{{ store.current.metrics.sortino_ratio.toFixed(2) }}</div>
          </div>
          <div class="metric-card">
            <div class="metric-label">胜率 <HelpTip :text="metricHelp('win_rate_pct')" /></div>
            <div class="metric-value">{{ store.current.metrics.win_rate_pct.toFixed(1) }}%</div>
          </div>
          <div class="metric-card">
            <div class="metric-label">持仓次日正收益率 <HelpTip :text="metricHelp('signal_accuracy_pct')" /></div>
            <div class="metric-value">{{ store.current.metrics.signal_accuracy_pct.toFixed(1) }}%</div>
            <div
              v-if="store.current.metrics.benchmark_up_days_pct !== null && store.current.metrics.benchmark_up_days_pct !== undefined"
              class="metric-sub"
            >
              基准上涨日 {{ store.current.metrics.benchmark_up_days_pct.toFixed(1) }}%
              <HelpTip :text="metricHelp('benchmark_up_days_pct')" />
            </div>
          </div>
          <div class="metric-card">
            <div class="metric-label">盈亏比 <HelpTip :text="metricHelp('profit_loss_ratio')" /></div>
            <div class="metric-value">{{ store.current.metrics.profit_loss_ratio !== null ? store.current.metrics.profit_loss_ratio.toFixed(2) : '-' }}</div>
          </div>
          <div class="metric-card">
            <div class="metric-label">交易日 <HelpTip :text="metricHelp('total_trading_days')" /></div>
            <div class="metric-value">{{ store.current.metrics.total_trading_days }}</div>
          </div>
          <div class="metric-card">
            <div class="metric-label">持仓日 <HelpTip :text="metricHelp('active_days')" /></div>
            <div class="metric-value">{{ store.current.metrics.active_days }}</div>
          </div>
          <div class="metric-card">
            <div class="metric-label">数据缺口天数 <HelpTip :text="metricHelp('data_gap_days')" /></div>
            <div class="metric-value" :class="store.current.metrics.data_gap_days > 0 ? 'danger' : ''">
              {{ store.current.metrics.data_gap_days }}
            </div>
          </div>
        </div>

        <!-- 基准对比（有基准数据时显示） -->
        <template v-if="store.current.metrics.benchmark_return_pct !== null && store.current.metrics.benchmark_return_pct !== undefined">
          <div class="section-label" style="margin-top: 16px;">基准对比</div>
          <div class="metrics-grid">
            <div class="metric-card">
              <div class="metric-label">基准收益 <HelpTip :text="metricHelp('benchmark_return_pct')" /></div>
              <div class="metric-value" :class="store.current.metrics.benchmark_return_pct >= 0 ? 'success' : 'danger'">
                {{ formatPct(store.current.metrics.benchmark_return_pct) }}
              </div>
            </div>
            <div class="metric-card">
              <div class="metric-label">超额收益（累计） <HelpTip :text="metricHelp('excess_return_pct')" /></div>
              <div class="metric-value" :class="(store.current.metrics.excess_return_pct ?? 0) >= 0 ? 'success' : 'danger'">
                {{ formatPct(store.current.metrics.excess_return_pct ?? 0) }}
              </div>
            </div>
            <div class="metric-card">
              <div class="metric-label">年化超额（毛口径） <HelpTip :text="metricHelp('annualized_excess_return_pct')" /></div>
              <div class="metric-value" :class="(store.current.metrics.annualized_excess_return_pct ?? 0) >= 0 ? 'success' : 'danger'">
                {{ store.current.metrics.annualized_excess_return_pct !== null && store.current.metrics.annualized_excess_return_pct !== undefined ? formatPct(store.current.metrics.annualized_excess_return_pct) : '-' }}
              </div>
            </div>
            <div class="metric-card">
              <div class="metric-label">Alpha <HelpTip :text="metricHelp('alpha')" /></div>
              <div class="metric-value" :class="(store.current.metrics.alpha ?? 0) >= 0 ? 'success' : 'danger'">
                {{ store.current.metrics.alpha !== null ? formatPct(store.current.metrics.alpha) : '-' }}
              </div>
            </div>
            <div class="metric-card">
              <div class="metric-label">Beta <HelpTip :text="metricHelp('beta')" /></div>
              <div class="metric-value">{{ store.current.metrics.beta !== null ? store.current.metrics.beta.toFixed(2) : '-' }}</div>
            </div>
            <div class="metric-card">
              <div class="metric-label">信息比率 <HelpTip :text="metricHelp('information_ratio')" /></div>
              <div class="metric-value">{{ store.current.metrics.information_ratio !== null ? store.current.metrics.information_ratio.toFixed(2) : '-' }}</div>
            </div>
          </div>
        </template>
      </div>

      <!-- 分年度绩效表 -->
      <div v-if="store.current?.annual_metrics?.length" class="metrics-section">
        <div class="section-label">
          分年度绩效（毛口径）
          <HelpTip :text="`交易日少于 ${SHORT_YEAR_DAYS} 天的年份（如区间首尾不完整年）只展示区间累计收益与回撤，年化、夏普、索提诺显示为 —。`" />
        </div>
        <div class="annual-table-wrap">
          <table class="annual-table">
            <thead>
              <tr>
                <th>年份</th>
                <th>交易日</th>
                <th>累计收益</th>
                <th>年化收益</th>
                <th>夏普</th>
                <th>索提诺</th>
                <th>最大回撤</th>
              </tr>
            </thead>
            <tbody>
              <tr v-for="row in store.current.annual_metrics" :key="row.year">
                <td>{{ row.year }}<span v-if="isShortYear(row.trading_days)" class="short-year" title="交易日不足，年化与夏普类指标没有统计意义">不足一年</span></td>
                <td>{{ row.trading_days }}</td>
                <td :class="pctClass(row.total_return_pct)">{{ formatPct(row.total_return_pct) }}</td>
                <td :class="isShortYear(row.trading_days) ? '' : pctClass(row.annualized_return_pct)">
                  {{ isShortYear(row.trading_days) ? '—' : formatPct(row.annualized_return_pct) }}
                </td>
                <td>{{ isShortYear(row.trading_days) ? '—' : row.sharpe_ratio.toFixed(2) }}</td>
                <td>{{ isShortYear(row.trading_days) ? '—' : row.sortino_ratio.toFixed(2) }}</td>
                <td class="danger">{{ formatPct(row.max_drawdown_pct) }}</td>
              </tr>
            </tbody>
          </table>
        </div>
      </div>

      <!-- 稳健性与成本口径 -->
      <div v-if="store.current?.stability" class="metrics-section">
        <div class="section-label">
          稳健性与成本口径
          <HelpTip :text="'描述该回测结果对历史细节的依赖程度：成本折算、收益集中度、分段一致性与回撤结构。指标按单边换手率在读取路径现算，同一回测在不同时点结果一致。'" />
        </div>
        <div class="metrics-grid">
          <div class="metric-card">
            <div class="metric-label">成本假设</div>
            <div class="metric-value">{{ store.current.stability.cost_bps }} bp</div>
          </div>
          <div class="metric-card">
            <div class="metric-label">年化单边换手</div>
            <div class="metric-value">{{ store.current.stability.annualized_turnover.toFixed(2) }}x</div>
          </div>
          <div class="metric-card">
            <div class="metric-label">成本拖累</div>
            <div class="metric-value">{{ store.current.stability.cost_drag_pct_per_year.toFixed(2) }}%/年</div>
          </div>
          <div class="metric-card">
            <div class="metric-label">净口径年化</div>
            <div class="metric-value" :class="pctClass(store.current.stability.net_annualized_return_pct)">
              {{ formatPct(store.current.stability.net_annualized_return_pct) }}
            </div>
          </div>
          <div class="metric-card">
            <div class="metric-label">净口径夏普</div>
            <div class="metric-value">{{ store.current.stability.net_sharpe_ratio.toFixed(2) }}</div>
          </div>
          <div class="metric-card">
            <div class="metric-label">净口径超额（年化）</div>
            <div class="metric-value" :class="pctClass(store.current.stability.net_excess_return_pct ?? 0)">
              {{ store.current.stability.net_excess_return_pct !== null ? formatPct(store.current.stability.net_excess_return_pct) : '-' }}
            </div>
          </div>
        </div>
        <div class="annual-table-wrap">
          <table class="annual-table">
            <thead>
              <tr>
                <th>收益集中度</th>
                <th>最大年度占比</th>
                <th>剔除最好年份年化</th>
                <th>分段一致（三段）</th>
                <th>夏普为正年份占比</th>
                <th>期末回撤分位</th>
                <th>最长水下天数</th>
              </tr>
            </thead>
            <tbody>
              <tr>
                <td>HHI {{ store.current.stability.year_return_share_hhi.toFixed(3) }}</td>
                <td>{{ (store.current.stability.year_return_share_max * 100).toFixed(1) }}%</td>
                <td :class="pctClass(store.current.stability.ex_best_year_annualized_return_pct)">
                  {{ formatPct(store.current.stability.ex_best_year_annualized_return_pct) }}
                </td>
                <td>{{ (store.current.stability.segment_sharpe_positive_ratio * 100).toFixed(0) }}%</td>
                <td>{{ (store.current.stability.annual_sharpe_positive_ratio * 100).toFixed(0) }}%</td>
                <td>{{ store.current.stability.current_drawdown_percentile_pct.toFixed(1) }}%</td>
                <td>{{ store.current.stability.max_drawdown_days }}</td>
              </tr>
            </tbody>
          </table>
        </div>
        <div v-if="costLadder.length" class="annual-table-wrap">
          <div class="section-label" style="margin-top: 12px;">
            净口径成本档位（并列）
            <HelpTip :text="'按单边换手率在各成本档位下现算净口径指标，无需重跑回测。0bp 即毛口径；切换主口径可让上方卡片与净口径指标联动。'" />
          </div>
          <table class="annual-table">
            <thead>
              <tr>
                <th>成本档位</th>
                <th>净累计收益</th>
                <th>净年化收益</th>
                <th>净夏普</th>
                <th>净超额</th>
                <th>成本拖累/年</th>
              </tr>
            </thead>
            <tbody>
              <tr
                v-for="row in costLadder"
                :key="row.cost_bps"
                :class="{ 'row-active': selectedCostBps === row.cost_bps }"
              >
                <td>
                  <button
                    type="button"
                    class="preset-btn"
                    @click="selectCostBps(row.cost_bps)"
                  >{{ row.cost_bps === 0 ? '毛口径' : row.cost_bps + 'bp' }}</button>
                </td>
                <td :class="pctClass(row.net_cumulative_return_pct)">
                  {{ formatPct(row.net_cumulative_return_pct) }}
                </td>
                <td :class="pctClass(row.net_annualized_return_pct)">
                  {{ formatPct(row.net_annualized_return_pct) }}
                </td>
                <td>{{ row.net_sharpe_ratio.toFixed(2) }}</td>
                <td :class="pctClass(row.net_excess_return_pct ?? 0)">
                  {{ row.net_excess_return_pct !== null ? formatPct(row.net_excess_return_pct) : '-' }}
                </td>
                <td>{{ formatPct(row.cost_drag_pct_per_year) }}</td>
              </tr>
            </tbody>
          </table>
        </div>
        <div class="stability-note">
          指标口径：{{ store.current.stability.execution_model ? labelExecutionModel(store.current.stability.execution_model) : '—' }} /
          {{ store.current.stability.data_quality_mode || '—' }} /
          基准 {{ store.current.stability.benchmark_index_code || '未启用' }} /
          日历 {{ calendarSourceLabel }} /
          换手 {{ turnoverModelLabel }} /
          记账 {{ accountingModelLabel }}
          <template v-if="store.current.purpose && store.current.purpose !== 'research'">
            ｜用途：{{ purposeText }}
          </template>
          <div v-if="isLegacyTurnover" class="legacy-warning">
            ⚠ 该回测使用历史换手口径（未计入清仓/建仓腿），净口径指标偏低，
            需重跑后才能与当前口径的回测比较。
          </div>
          <div v-if="isLegacyAccounting" class="legacy-warning">
            ⚠ 该回测使用历史记账口径（持仓不随行情漂移、等价于每日再平衡），收益与换手
            与当前口径存在偏差，需重跑后才能与当前口径的回测比较。
          </div>
        </div>
      </div>

      <!-- 择时专项统计 -->
      <div v-if="timingStats" class="metrics-section">
        <div class="section-label">
          择时统计
          <HelpTip :text="'回测执行时按逐日择时记录计算：regime 占比与翻转（逐日信号口径），风险腿到期日的 regime / 目标仓位切换（执行口径），分 regime 的组合与基准日收益（按决策日 regime 归组，收益窗口为次日），换手按调仓腿拆分，以及择时综合分分位。存量回测无该块；择时的净贡献请用 research batch --timing-attribution 对照。'" />
        </div>
        <div class="metrics-grid">
          <div class="metric-card">
            <div class="metric-label">regime 翻转 / 年</div>
            <div class="metric-value">{{ fmtOptional(timingStats.regime_flips_per_year, 1) }}</div>
          </div>
          <div class="metric-card">
            <div class="metric-label">风险腿 regime 切换 / 年</div>
            <div class="metric-value">{{ fmtOptional(timingStats.risk_leg_regime_changes_per_year, 1) }}</div>
          </div>
          <div class="metric-card">
            <div class="metric-label">目标仓位切换 / 年</div>
            <div class="metric-value">{{ fmtOptional(timingStats.target_exposure_switches_per_year, 1) }}</div>
          </div>
          <div class="metric-card">
            <div class="metric-label">风险腿成交日换手占比</div>
            <div class="metric-value">{{ fmtShare(timingStats.turnover.risk_leg_turnover_share) }}</div>
          </div>
          <div class="metric-card">
            <div class="metric-label">仓位变动换手占比</div>
            <div class="metric-value">{{ fmtShare(timingStats.turnover.exposure_turnover_share) }}</div>
          </div>
          <div class="metric-card">
            <div class="metric-label">择时降级天数</div>
            <div class="metric-value">{{ timingStats.degraded_days }}</div>
          </div>
        </div>
        <div class="annual-table-wrap">
          <table class="annual-table">
            <thead>
              <tr>
                <th>regime</th>
                <th>天数</th>
                <th>时间占比</th>
                <th>平均仓位</th>
                <th>组合日均</th>
                <th>组合年化</th>
                <th>基准日均</th>
                <th>基准年化</th>
              </tr>
            </thead>
            <tbody>
              <tr v-for="row in timingStats.regimes" :key="row.regime">
                <td>{{ regimeLabel(row.regime) }}</td>
                <td>{{ row.days }}</td>
                <td>{{ fmtShare(row.share) }}</td>
                <td>{{ fmtShare(row.average_exposure) }}</td>
                <td>{{ fmtOptionalPct(row.mean_daily_return_pct, 3) }}</td>
                <td :class="pctClass(row.annualized_return_pct ?? 0)">
                  {{ fmtOptionalPct(row.annualized_return_pct) }}
                </td>
                <td>{{ fmtOptionalPct(row.benchmark_mean_daily_return_pct, 3) }}</td>
                <td :class="pctClass(row.benchmark_annualized_return_pct ?? 0)">
                  {{ fmtOptionalPct(row.benchmark_annualized_return_pct) }}
                </td>
              </tr>
            </tbody>
          </table>
        </div>
        <div v-if="timingStats.tiers && timingStats.tiers.length > 0" class="annual-table-wrap">
          <table class="annual-table">
            <thead>
              <tr>
                <th>仓位档位</th>
                <th>档位仓位</th>
                <th>天数</th>
                <th>时间占比</th>
                <th>平均仓位</th>
                <th>组合年化</th>
                <th>基准年化</th>
              </tr>
            </thead>
            <tbody>
              <tr v-for="row in timingStats.tiers" :key="row.tier ?? 'none'">
                <td>{{ row.tier != null ? `${row.tier + 1}. ${row.label}` : row.label }}</td>
                <td>{{ fmtShare(row.exposure) }}</td>
                <td>{{ row.days }}</td>
                <td>{{ fmtShare(row.share) }}</td>
                <td>{{ fmtShare(row.average_exposure) }}</td>
                <td :class="pctClass(row.annualized_return_pct ?? 0)">
                  {{ fmtOptionalPct(row.annualized_return_pct) }}
                </td>
                <td :class="pctClass(row.benchmark_annualized_return_pct ?? 0)">
                  {{ fmtOptionalPct(row.benchmark_annualized_return_pct) }}
                </td>
              </tr>
            </tbody>
          </table>
        </div>
        <div class="stability-note">
          综合分分布（{{ timingStats.score.count }} 个有效日；进攻 ≥
          {{ fmtOptional(timingStats.offensive_threshold, 0) }}、防守 ≤
          {{ fmtOptional(timingStats.defensive_threshold, 0) }}）：{{ timingScoreText }}
          ｜换手合计 {{ timingStats.turnover.total_turnover.toFixed(2) }}x，仅风险腿到期日占
          {{ fmtShare(timingStats.turnover.risk_only_turnover_share) }}
        </div>
      </div>

      <!-- 收益归因（读取路径现算） -->
      <div v-if="store.current" class="metrics-section">
        <AttributionPanel
          :backtest-id="store.current.backtest_id"
          :status="store.current.status"
          :pruned-at="store.current.index_detail_pruned_at"
        />
      </div>

      <!-- 有效候选池时间线 -->
      <div v-if="candidatePool" class="metrics-section">
        <div class="section-label">
          有效候选池
          <HelpTip :text="'逐日实际可参与选股的指数个数（游程编码）。早期因指数无行情/因子缺失而缩水时，历史结论可能建立在更小的池子上。'" />
        </div>
        <div class="metrics-grid">
          <div class="metric-card">
            <div class="metric-label">理论池规模</div>
            <div class="metric-value">{{ candidatePool.base_size }}</div>
          </div>
          <div class="metric-card">
            <div class="metric-label">最小 / 最大</div>
            <div class="metric-value">{{ candidatePool.min_size }} / {{ candidatePool.max_size }}</div>
          </div>
          <div class="metric-card">
            <div class="metric-label">中位规模</div>
            <div class="metric-value">{{ candidatePool.median_size }}</div>
          </div>
          <div class="metric-card">
            <div class="metric-label">池覆盖率</div>
            <div class="metric-value">{{ (candidatePool.pool_coverage_ratio * 100).toFixed(1) }}%</div>
          </div>
        </div>
        <div class="annual-table-wrap">
          <table class="annual-table">
            <thead>
              <tr>
                <th>区间</th>
                <th>交易日数</th>
                <th>有效池规模</th>
              </tr>
            </thead>
            <tbody>
              <tr v-for="seg in candidatePool.segments" :key="seg.start_date + seg.end_date">
                <td>{{ seg.start_date }} ~ {{ seg.end_date }}</td>
                <td>{{ seg.trading_days }}</td>
                <td>{{ seg.size }}</td>
              </tr>
            </tbody>
          </table>
        </div>
        <div v-if="candidatePool.exclusions.length" class="annual-table-wrap">
          <div class="section-label" style="margin-top: 12px;">
            因数据缺失被剔除的指数区间
            <span v-if="candidatePool.truncated_exclusions">（已截断）</span>
          </div>
          <table class="annual-table">
            <thead>
              <tr>
                <th>指数</th>
                <th>区间</th>
                <th>交易日数</th>
                <th>原因</th>
              </tr>
            </thead>
            <tbody>
              <tr v-for="exc in candidatePool.exclusions" :key="exc.index_code">
                <td>{{ exc.index_code }}</td>
                <td>{{ exc.first_date }} ~ {{ exc.last_date }}</td>
                <td>{{ exc.trading_days }}</td>
                <td>{{ exc.reasons.join(', ') }}</td>
              </tr>
            </tbody>
          </table>
        </div>
      </div>

      <!-- 权益曲线：区间工具栏控制下方全部图表的联动缩放 -->
      <div class="chart-card">
        <div class="chart-head">
          <div class="chart-title">
            权益曲线（累计收益率 %）
            <HelpTip text="下方回撤、滚动指标、持仓与择时图表与本图共享十字线和缩放区间。Ctrl + 滚轮缩放，按住拖拽平移，或拖动底部滑块。区间统计按逐日毛收益复利计算。" />
          </div>
          <div v-if="store.dailyResults.length > 0" class="zoom-toolbar">
            <button
              v-for="p in zoomPresets"
              :key="p.key"
              type="button"
              :class="['preset-btn', { 'preset-active': activePreset === p.key }]"
              @click="applyPreset(p.key)"
            >{{ p.label }}</button>
            <select class="year-select" :value="activeYear" @change="onYearChange">
              <option value="">按年份</option>
              <option v-for="y in availableYears" :key="y" :value="y">{{ y }}</option>
            </select>
            <label class="mark-toggle">
              <input v-model="showMarks" type="checkbox" />
              关键点标注
            </label>
          </div>
        </div>
        <div v-if="rangeStats" class="range-stats">
          <span class="range-dates">
            {{ store.dailyResults[rangeStats.startIndex].trade_date }} ~
            {{ store.dailyResults[rangeStats.endIndex].trade_date }}
            <span class="range-muted">· {{ rangeStats.tradingDays }} 个交易日</span>
          </span>
          <span>
            策略 <b :class="pctClass(rangeStats.returnPct)">{{ formatPct(rangeStats.returnPct) }}</b>
            <span v-if="rangeStats.annualizedPct !== null" class="range-muted">
              （年化 {{ formatPct(rangeStats.annualizedPct) }}）
            </span>
          </span>
          <span v-if="rangeStats.benchmarkReturnPct !== null">
            基准 <b :class="pctClass(rangeStats.benchmarkReturnPct)">{{ formatPct(rangeStats.benchmarkReturnPct) }}</b>
          </span>
          <span v-if="rangeStats.benchmarkReturnPct !== null">
            相对基准
            <b :class="pctClass(rangeStats.returnPct - rangeStats.benchmarkReturnPct)">
              {{ formatPp(rangeStats.returnPct - rangeStats.benchmarkReturnPct) }}
            </b>
          </span>
          <span>区间最大回撤 <b class="danger">{{ formatPct(rangeStats.maxDrawdownPct) }}</b></span>
        </div>
        <div ref="equityChartEl" class="chart-container chart-tall"></div>
      </div>

      <!-- 仓位变化：紧跟权益曲线，便于对照收益与持仓 -->
      <div class="chart-card">
        <div class="chart-title">实际持仓变化（收益窗口起点）</div>
        <div ref="positionsChartEl" class="chart-container"></div>
      </div>

      <!-- 回撤曲线 -->
      <div class="chart-card">
        <div class="chart-title">回撤曲线（%）</div>
        <div ref="drawdownChartEl" class="chart-container"></div>
      </div>

      <!-- 滚动风险调整指标 -->
      <div v-if="hasRollingMetrics" class="chart-card">
        <div class="chart-title">滚动风险调整指标（252 个交易日窗口）</div>
        <div ref="rollingChartEl" class="chart-container"></div>
      </div>

      <!-- 择时状态 + 代理指数趋势（合并图表） -->
      <div v-if="regimeTimeline.length > 0" class="chart-card">
        <div class="chart-title">择时状态 &amp; 代理指数趋势</div>
        <div v-if="hasBenchmark" ref="timingChartEl" class="chart-container"></div>
        <!-- 无基准数据时降级为原始 regime 时间线 -->
        <div v-else class="regime-timeline">
          <!-- 连续相同状态合并为一段，宽度按天数，避免长回测渲染上千个日期块 -->
          <span
            v-for="(seg, i) in regimeSegments"
            :key="i"
            :class="['regime-block', `regime-${seg.regime}`]"
            :style="{ flexGrow: seg.days }"
            :title="`${seg.start} ~ ${seg.end}：${regimeLabel(seg.regime)}（${seg.days} 个交易日）`"
          >
            <template v-if="seg.days >= regimeLabelMinDays">{{ regimeLabel(seg.regime) }}</template>
          </span>
        </div>
      </div>

    </template>
  </div>
</template>

<script setup lang="ts">
import { computed, onMounted, onUnmounted, ref, watch } from 'vue'
import { RouterLink } from 'vue-router'
import type { ECharts } from 'echarts'
import { useChart } from '../composables/useChart'
import { loadEcharts } from '../utils/echarts'
import {
  argMax,
  computeRangeStats,
  deepestEpisode,
  longestEpisode,
  scanDrawdownEpisodes,
} from '../utils/equityAnnotations'
import {
  backtestStatusLabel,
  executionModelLabel as labelsExecutionModel,
  purposeLabel,
} from '../utils/labels'

import type { BenchmarkIndex } from '../types/api'
import { fetchBenchmarkIndexes } from '../api/market_data'
import HelpTip from '../components/HelpTip.vue'
import AttributionPanel from '../components/backtest/AttributionPanel.vue'
import { getIndicator } from '../utils/indicatorDescriptions'
import { useBacktestStore } from '../stores/backtests'
import { usePolling } from '../composables/usePolling'
import { toast } from '../stores/toast'
import type { BacktestWarning } from '../types/api'

/** 获取指标描述的快捷方法 */
function metricHelp(key: string): string {
  return getIndicator('metrics', key)?.description ?? ''
}

const props = defineProps<{ backtestId: string }>()
const store = useBacktestStore()

const equityChartEl = ref<HTMLElement | null>(null)
const drawdownChartEl = ref<HTMLElement | null>(null)
const rollingChartEl = ref<HTMLElement | null>(null)
const positionsChartEl = ref<HTMLElement | null>(null)
const timingChartEl = ref<HTMLElement | null>(null)
/** 当前选中的净口径主成本档位（null 表示使用回测固化成本，C3） */
const selectedCostBps = ref<number | null>(null)
/** 轮询回测执行状态，组件卸载时自动停止 */
/** 已弹过的警告 key，轮询期间同一警告只弹一次 */
const seenWarningKeys = new Set<string>()
const { polling, start: startPolling } = usePolling({
  fetcher: () => store.refreshOne(props.backtestId, selectedCostBps.value),
  isDone: (detail) => detail.status !== 'pending' && detail.status !== 'running',
  onData: (detail) => notifyWarnings(detail.warnings ?? []),
  onMaxErrors: () => toast.error('回测状态刷新失败，请检查后端服务是否可用', {
    key: `backtest-poll:${props.backtestId}`,
  }),
})
/** 指数代码 → 指数名称 映射表 */
const indexNameMap = ref<Record<string, string>>({})

/** 图表实例由 useChart 管理：容器重建时重新初始化，尺寸变化自动 resize，卸载时释放 */
const equityChart = useChart(equityChartEl)
const drawdownChart = useChart(drawdownChartEl)
const rollingChart = useChart(rollingChartEl)
const positionsChart = useChart(positionsChartEl)
const timingChart = useChart(timingChartEl)

/** 联动图表分组：同组图表共享十字线、tooltip 与缩放区间 */
const CHART_GROUP = `backtest-detail-${props.backtestId}`
/** 各图表使用相同的 dataZoom id，connect 转发的缩放动作才能在每张图上命中 */
const DZ_INSIDE_ID = 'dz-inside'
const DZ_SLIDER_ID = 'dz-slider'
/** 联动图表统一的左右留白，保证纵向排列时横轴逐日对齐 */
const GRID_LEFT = 64
const GRID_RIGHT = 24

/** 当前缩放区间（逐日结果下标，含两端）；null 表示全区间 */
const zoomRange = ref<{ start: number; end: number } | null>(null)
/** 是否在图上显示关键点标注 */
const showMarks = ref(true)

/** 缩放预设 */
interface ZoomPreset {
  key: string
  label: string
  start: number
  end: number
}

/** 策略累计收益率序列（%） */
const cumReturnSeries = computed(() => store.dailyResults.map((r) => r.cumulative_return))

/** 全部回撤段（前高 → 修复） */
const drawdownEpisodes = computed(() => scanDrawdownEpisodes(cumReturnSeries.value))

/** 最深回撤段 */
const maxDrawdownEpisode = computed(() => deepestEpisode(drawdownEpisodes.value))

/** 持续最久的回撤段 */
const longestDrawdownEpisode = computed(() => longestEpisode(drawdownEpisodes.value))

/** 当前生效的缩放区间（全区间时取首尾） */
const effectiveRange = computed(() => {
  const last = store.dailyResults.length - 1
  const r = zoomRange.value
  if (!r) return { start: 0, end: Math.max(0, last) }
  return { start: Math.min(r.start, last), end: Math.min(r.end, last) }
})

/** 区间预设：全部 / 近 1 年 / 近 3 年 / 最大回撤期（前后各留 10% 上下文） */
const zoomPresets = computed<ZoomPreset[]>(() => {
  const n = store.dailyResults.length
  if (n === 0) return []
  const last = n - 1
  const list: ZoomPreset[] = [{ key: 'all', label: '全部', start: 0, end: last }]
  if (n > 252) list.push({ key: '1y', label: '近1年', start: n - 252, end: last })
  if (n > 756) list.push({ key: '3y', label: '近3年', start: n - 756, end: last })
  const mdd = maxDrawdownEpisode.value
  if (mdd) {
    const endIdx = mdd.recoveryIndex ?? last
    const pad = Math.max(5, Math.ceil((endIdx - mdd.peakIndex) * 0.1))
    list.push({
      key: 'mdd',
      label: '最大回撤期',
      start: Math.max(0, mdd.peakIndex - pad),
      end: Math.min(last, endIdx + pad),
    })
  }
  return list
})

/** 与当前区间一致的预设 key（用于高亮） */
const activePreset = computed(() => {
  const r = effectiveRange.value
  return zoomPresets.value.find((p) => p.start === r.start && p.end === r.end)?.key ?? null
})

/** 回测覆盖的年份 → 下标区间 */
const yearRanges = computed(() => {
  const map = new Map<string, { start: number; end: number }>()
  store.dailyResults.forEach((r, i) => {
    const year = r.trade_date.slice(0, 4)
    const item = map.get(year)
    if (item) item.end = i
    else map.set(year, { start: i, end: i })
  })
  return map
})

/** 可选年份 */
const availableYears = computed(() => Array.from(yearRanges.value.keys()))

/** 与当前区间一致的年份（用于下拉回显） */
const activeYear = computed(() => {
  const r = effectiveRange.value
  for (const [year, range] of yearRanges.value) {
    if (range.start === r.start && range.end === r.end) return year
  }
  return ''
})

/** 当前缩放区间的收益与回撤统计 */
const rangeStats = computed(() => {
  if (store.dailyResults.length === 0) return null
  const r = effectiveRange.value
  return computeRangeStats(
    cumReturnSeries.value,
    hasBenchmark.value ? benchmarkCumReturns.value : null,
    r.start,
    r.end,
  )
})

/**
 * 规整缩放区间：越界截断，覆盖全区间时记为 null。
 *
 * @param start - 起点下标
 * @param end - 终点下标
 * @param n - 逐日结果条数
 * @returns 规整后的区间
 */
function normalizeRange(start: number, end: number, n: number): { start: number; end: number } | null {
  const last = n - 1
  const s = Math.max(0, Math.min(Math.round(start), last))
  const e = Math.max(s, Math.min(Math.round(end), last))
  return s === 0 && e === last ? null : { start: s, end: e }
}

/**
 * 设置缩放区间并通知图表；connect 会把动作转发给同组其他图表。
 *
 * @param start - 起点下标
 * @param end - 终点下标
 */
function setZoom(start: number, end: number): void {
  const n = store.dailyResults.length
  if (n === 0) return
  zoomRange.value = normalizeRange(start, end, n)
  const chart = equityChart.instance() ?? drawdownChart.instance()
  chart?.dispatchAction({ type: 'dataZoom', dataZoomId: DZ_INSIDE_ID, startValue: start, endValue: end })
}

/**
 * 应用区间预设。
 *
 * @param key - 预设 key
 */
function applyPreset(key: string): void {
  const preset = zoomPresets.value.find((p) => p.key === key)
  if (preset) setZoom(preset.start, preset.end)
}

/** 年份下拉切换：空值回到全区间 */
function onYearChange(event: Event): void {
  const year = (event.target as HTMLSelectElement).value
  const range = yearRanges.value.get(year)
  if (range) setZoom(range.start, range.end)
  else setZoom(0, store.dailyResults.length - 1)
}

/**
 * 从图表读取当前缩放区间（鼠标缩放、拖拽滑块或联动转发后触发）。
 *
 * @param chart - 触发 datazoom 事件的图表
 */
function syncZoomFrom(chart: ECharts): void {
  const n = store.dailyResults.length
  if (n === 0) return
  const option = chart.getOption() as unknown as {
    dataZoom?: { start?: number; end?: number; startValue?: number; endValue?: number }[]
  }
  const dz = option.dataZoom?.[0]
  if (!dz) return
  const last = n - 1
  const start = typeof dz.startValue === 'number' ? dz.startValue : ((dz.start ?? 0) / 100) * last
  const end = typeof dz.endValue === 'number' ? dz.endValue : ((dz.end ?? 100) / 100) * last
  zoomRange.value = normalizeRange(start, end, n)
}

/**
 * 联动图表共用的 dataZoom 配置：保留当前缩放区间，重绘后不回到全区间。
 *
 * 只有权益曲线显示滑块；其他图表的滑块隐藏但保留，确保转发的缩放动作 id 可命中。
 * 滚轮缩放需按住 Ctrl，避免长页面滚动时误触缩放。
 *
 * @param withSlider - 是否显示底部滑块
 * @returns dataZoom 配置
 */
function zoomComponents(withSlider: boolean): Record<string, unknown>[] {
  const r = zoomRange.value
  const range = r ? { startValue: r.start, endValue: r.end } : { start: 0, end: 100 }
  return [
    {
      type: 'inside',
      id: DZ_INSIDE_ID,
      xAxisIndex: 0,
      zoomOnMouseWheel: 'ctrl',
      moveOnMouseWheel: false,
      minValueSpan: 5,
      ...range,
    },
    {
      type: 'slider',
      id: DZ_SLIDER_ID,
      xAxisIndex: 0,
      show: withSlider,
      height: 18,
      bottom: 6,
      minValueSpan: 5,
      ...range,
    },
  ]
}

/**
 * 把图表加入联动分组，并监听缩放以同步区间统计。
 *
 * @param chart - 图表实例（容器未挂载时为 null）
 */
function bindLinkedChart(chart: ECharts | null): void {
  if (!chart) return
  chart.group = CHART_GROUP
  chart.off('datazoom')
  chart.on('datazoom', () => syncZoomFrom(chart))
}

/**
 * 关键点 markPoint 数据项。
 *
 * @param dates - 横轴日期
 * @param values - 纵轴数值
 * @param idx - 下标
 * @param text - 标注文字
 * @param color - 标注颜色
 * @param position - 文字相对点的位置
 * @returns markPoint data 项
 */
function keyPoint(
  dates: string[],
  values: number[],
  idx: number,
  text: string,
  color: string,
  position: 'top' | 'bottom',
): Record<string, unknown> {
  // 靠近首尾的点让文字向图内展开，避免标签被绘图区边缘裁掉
  const edge = Math.max(5, Math.ceil(dates.length * 0.08))
  const align = idx >= dates.length - edge ? 'right' : idx < edge ? 'left' : 'center'
  return {
    name: text,
    coord: [dates[idx], values[idx]],
    symbol: 'circle',
    symbolSize: 8,
    itemStyle: { color, borderColor: '#0f172a', borderWidth: 1.5 },
    label: {
      show: true,
      position,
      align,
      distance: 6,
      formatter: text,
      color,
      fontSize: 11,
      backgroundColor: 'rgba(15,23,42,0.85)',
      padding: [2, 5],
      borderRadius: 3,
    },
  }
}

/**
 * 带符号的百分点差。
 *
 * @param v - 两个百分数之差
 * @returns 文本，如 "+3.20pp"
 */
function formatPp(v: number): string {
  return (v >= 0 ? '+' : '') + v.toFixed(2) + 'pp'
}

function statusLabel(status: string): string {
  return backtestStatusLabel(status)
}

/** 回测用途中文 */
const purposeText = computed(() => purposeLabel(store.current?.purpose ?? 'research'))

/** 分年度表中视为「不足一年」的交易日阈值：低于该值不展示年化类指标 */
const SHORT_YEAR_DAYS = 60

/** 该年份交易日是否不足以计算有意义的年化指标 */
function isShortYear(tradingDays: number): boolean {
  return tradingDays < SHORT_YEAR_DAYS
}

/** 择时状态合并段（无基准时的降级时间线） */
const regimeSegments = computed(() => {
  const segments: Array<{ regime: string; start: string; end: string; days: number }> = []
  for (const item of regimeTimeline.value) {
    const last = segments[segments.length - 1]
    if (last && last.regime === item.regime) {
      last.end = item.date
      last.days += 1
    } else {
      segments.push({ regime: item.regime, start: item.date, end: item.date, days: 1 })
    }
  }
  return segments
})

/** 段内天数达到总天数 3% 才显示文字，避免窄段文字溢出 */
const regimeLabelMinDays = computed(() => Math.max(1, Math.ceil(regimeTimeline.value.length * 0.03)))

/** 结构化警告列表（内联展示） */
const warnings = computed(() => store.current?.warnings ?? [])

/** 多档成本并列 */
const costLadder = computed(() => store.current?.stability?.cost_ladder ?? [])

/** 切换净口径主成本档位：仅影响本次展示，不重跑回测 */
async function selectCostBps(costBps: number) {
  selectedCostBps.value = costBps
  await store.refreshOne(props.backtestId, costBps)
}

/** 调仓日历来源中文标签 */
const calendarSourceLabel = computed(() => {
  const source = store.current?.stability?.calendar_source
  const map: Record<string, string> = {
    upstream: '上游数据源',
    database: '本地日历快照',
    not_required: '每日调仓（不需要）',
  }
  return source ? map[source] ?? source : '未知（早于口径指纹）'
})

/** 换手口径中文标签 */
const turnoverModelLabel = computed(() => {
  const model = store.current?.stability?.turnover_model
  if (model === 'delta_w_v2') return '含清仓/建仓腿（当前口径）'
  if (model === 'legacy_v1') return '历史口径（未含清仓/建仓腿）'
  return model ?? '未知'
})

/** 是否为历史换手口径（净口径指标偏低，需重跑后可比） */
const isLegacyTurnover = computed(
  () => (store.current?.stability?.turnover_model ?? 'legacy_v1') === 'legacy_v1',
)

/** 记账口径中文标签 */
const accountingModelLabel = computed(() => {
  const model = store.current?.stability?.accounting_model
  if (model === 'drift_v1') return '持仓漂移（当前口径）'
  if (model === 'constant_mix_v0') return '历史口径（每日再平衡）'
  return model ?? '未知'
})

/** 是否为历史记账口径（收益与换手需重跑后可比） */
const isLegacyAccounting = computed(
  () => (store.current?.stability?.accounting_model ?? 'constant_mix_v0') === 'constant_mix_v0',
)

/** 有效候选池时间线 */
const candidatePool = computed(() => store.current?.stability?.candidate_pool ?? null)

/** 择时专项统计（未配置择时或存量回测为 null） */
const timingStats = computed(() => store.current?.timing_stats ?? null)

/** 择时综合分分位文本：p05 … p95 与均值 */
const timingScoreText = computed(() => {
  const score = timingStats.value?.score
  if (!score || score.count === 0) return '—'
  const parts = score.quantiles.map((q) => `p${Math.round(q.quantile * 100)} ${q.value.toFixed(1)}`)
  return `${parts.join(' · ')} · 均值 ${fmtOptional(score.mean, 1)}`
})

/**
 * 可空数值的定点格式化。
 *
 * @param v - 数值，空值显示 “—”
 * @param digits - 小数位
 * @returns 文本
 */
function fmtOptional(v: number | null | undefined, digits = 2): string {
  return v === null || v === undefined ? '—' : v.toFixed(digits)
}

/**
 * 0-1 占比格式化为百分比。
 *
 * @param v - 0-1 小数，空值显示 “—”
 * @returns 百分比文本
 */
function fmtShare(v: number | null | undefined): string {
  return v === null || v === undefined ? '—' : `${(v * 100).toFixed(1)}%`
}

/**
 * 可空百分数（已是 % 单位）格式化。
 *
 * @param v - 百分数，空值显示 “—”
 * @param digits - 小数位
 * @returns 带符号的百分比文本
 */
function fmtOptionalPct(v: number | null | undefined, digits = 2): string {
  return v === null || v === undefined ? '—' : (v >= 0 ? '+' : '') + v.toFixed(digits) + '%'
}

/** regime 中文名 */
const REGIME_LABELS: Record<string, string> = { offensive: '进攻', neutral: '中性', defensive: '防守' }

/**
 * regime 中文名。
 *
 * @param regime - offensive / neutral / defensive
 * @returns 中文标签，未知时原样返回
 */
function regimeLabel(regime: string): string {
  return REGIME_LABELS[regime] ?? regime
}

const executionModelLabel = computed(() => {
  const value = store.current?.params?.['_execution_model']
  return value === 't_plus_1_close' ? 'T+1 收盘执行' : 'T+1 开盘执行'
})

/** 执行模型键 → 中文（用于口径说明行） */
function labelExecutionModel(value: string): string {
  return labelsExecutionModel(value)
}

const dataQualityLabel = computed(() => {
  const value = store.current?.params?.['_data_quality_mode']
  return value === 'strict' ? '缺口逐指数提示' : '缺口汇总提示'
})

function warningLevelLabel(level: BacktestWarning['level']): string {
  const map: Record<BacktestWarning['level'], string> = { info: '信息', warning: '警告', error: '错误' }
  return map[level]
}

/** 轮询到新警告时按级别弹一次提示（按 key 去重） */
function notifyWarnings(list: BacktestWarning[]): void {
  for (const w of list) {
    const key = `${w.level}:${w.code}:${w.trade_date ?? ''}:${w.index_code ?? ''}`
    if (seenWarningKeys.has(key)) continue
    seenWarningKeys.add(key)
    if (w.level === 'error') toast.error(w.message, { key })
    else if (w.level === 'warning') toast.warning(w.message, { key })
    else toast.info(w.message, { key })
  }
}

function formatPct(v: number): string {
  return (v >= 0 ? '+' : '') + v.toFixed(2) + '%'
}

/** 收益类数值的颜色类（正收益/负收益） */
function pctClass(v: number): string {
  return v >= 0 ? 'success' : 'danger'
}

/** 是否有基准收益数据 */
const hasBenchmark = computed(() => {
  return store.dailyResults.some((r) => r.benchmark_return !== null && r.benchmark_return !== undefined)
})

/** 是否存在至少一个非空的滚动指标点 */
const hasRollingMetrics = computed(() => {
  return store.dailyResults.some(
    (r) => r.rolling_sharpe_252 != null || r.rolling_sortino_252 != null,
  )
})

/** 基准累计收益率序列（从日收益率累加，用于权益曲线对比） */
const benchmarkCumReturns = computed(() => {
  const result: number[] = []
  let cum = 0
  for (const r of store.dailyResults) {
    if (r.benchmark_return !== null && r.benchmark_return !== undefined) {
      cum = (1 + cum / 100) * (1 + r.benchmark_return / 100) - 1
      cum = cum * 100
    }
    result.push(Number(cum.toFixed(4)))
  }
  return result
})

/** 代理指数归一化收盘价序列（从日收益率重建，基准=100） */
const benchmarkPrices = computed(() => {
  const result: number[] = []
  let price = 100
  for (const r of store.dailyResults) {
    if (r.benchmark_return !== null && r.benchmark_return !== undefined) {
      price = price * (1 + r.benchmark_return / 100)
    }
    result.push(Number(price.toFixed(2)))
  }
  return result
})

/** 择时状态时间线数据 */
const regimeTimeline = computed(() => {
  return store.dailyResults
    .filter((r) => r.timing_regime)
    .map((r) => ({
      date: String(r.trade_date),
      regime: r.timing_regime ?? 'neutral',
      exposure: r.total_exposure ?? 0,
    }))
})

/** 根据指数代码获取展示名称（名称优先，降级为代码） */
function getDisplayName(code: string): string {
  const name = indexNameMap.value[code]
  if (name) return name
  return code
}

async function initCharts() {
  if (store.dailyResults.length === 0) return

  const dates = store.dailyResults.map((r) => r.trade_date)
  const cumReturns = store.dailyResults.map((r) => r.cumulative_return)
  const drawdowns = store.dailyResults.map((r) => r.drawdown)
  const benchmarkCum = benchmarkCumReturns.value
  const benchmarkPricesData = benchmarkPrices.value
  const showBench = hasBenchmark.value
  const marks = showMarks.value
  const lastIdx = dates.length - 1
  const mdd = maxDrawdownEpisode.value
  const longest = longestDrawdownEpisode.value
  /** 联动图表共用横轴：类目一致，十字线与缩放才能逐日对齐 */
  const xAxis = {
    type: 'category',
    data: dates,
    axisLabel: { color: '#94a3b8', fontSize: 11 },
    axisLine: { lineStyle: { color: '#334155' } },
  }
  /** 联动十字线：竖线贯穿各图，横向标签只在当前图显示 */
  const axisPointer = { type: 'line', label: { show: false } }
  const linked: (ECharts | null)[] = []

  // 权益曲线（含基准对比叠加与关键点标注）
  if (equityChartEl.value) {
    const markPoints: Record<string, unknown>[] = []
    let markAreaData: Record<string, unknown>[][] = []
    if (marks) {
      if (mdd) {
        const endIdx = mdd.recoveryIndex ?? lastIdx
        markAreaData = [[
          {
            name: mdd.recoveryIndex === null
              ? `最大回撤 · 水下 ${mdd.durationDays} 日（未修复）`
              : `最大回撤 · 水下 ${mdd.durationDays} 日`,
            xAxis: dates[mdd.peakIndex],
            itemStyle: { color: 'rgba(239,68,68,0.08)' },
          },
          { xAxis: dates[endIdx] },
        ]]
        markPoints.push(keyPoint(dates, cumReturns, mdd.peakIndex, `前高 ${formatPct(cumReturns[mdd.peakIndex])}`, '#f59e0b', 'top'))
        markPoints.push(keyPoint(dates, cumReturns, mdd.troughIndex, `谷底 ${formatPct(mdd.depthPct)}`, '#ef4444', 'bottom'))
        if (mdd.recoveryIndex !== null) {
          markPoints.push(keyPoint(dates, cumReturns, mdd.recoveryIndex, '修复', '#22c55e', 'top'))
        }
      }
      const highIdx = argMax(cumReturns)
      const showHigh = highIdx >= 0 && highIdx !== mdd?.peakIndex && highIdx !== lastIdx
      if (showHigh) {
        markPoints.push(keyPoint(dates, cumReturns, highIdx, `最高 ${formatPct(cumReturns[highIdx])}`, '#60a5fa', 'top'))
      }
      // 最高点贴近期末时期末标签改放下方，避免两条标签重叠
      const highNearEnd = showHigh && lastIdx - highIdx < Math.max(5, Math.ceil(dates.length * 0.08))
      markPoints.push(keyPoint(
        dates, cumReturns, lastIdx, `期末 ${formatPct(cumReturns[lastIdx])}`, '#3b82f6', highNearEnd ? 'bottom' : 'top',
      ))
    }

    const series: Record<string, unknown>[] = [{
      name: '策略',
      type: 'line',
      data: cumReturns,
      smooth: true,
      symbol: 'none',
      lineStyle: { color: '#3b82f6', width: 2 },
      areaStyle: { color: { type: 'linear', x: 0, y: 0, x2: 0, y2: 1, colorStops: [{ offset: 0, color: 'rgba(59,130,246,0.2)' }, { offset: 1, color: 'rgba(59,130,246,0.02)' }] } },
      markPoint: { animation: false, data: markPoints },
      markArea: {
        silent: true,
        data: markAreaData,
        label: { show: true, position: 'insideTop', color: '#f87171', fontSize: 10, distance: 4 },
      },
      markLine: {
        silent: true,
        symbol: 'none',
        animation: false,
        data: [{ yAxis: 0 }],
        lineStyle: { color: '#475569', type: 'dashed', width: 1 },
        label: { show: false },
      },
    }]
    if (showBench) {
      series.push({
        name: '基准',
        type: 'line',
        data: benchmarkCum,
        smooth: true,
        symbol: 'none',
        lineStyle: { color: '#f59e0b', width: 1.5, type: 'dashed' },
      })
    }
    linked.push(await equityChart.render({
      backgroundColor: 'transparent',
      tooltip: {
        trigger: 'axis',
        axisPointer,
        formatter: (params: { dataIndex: number }[]) => {
          const i = params[0]?.dataIndex ?? 0
          const row = store.dailyResults[i]
          if (!row) return ''
          let tip = `<b>${row.trade_date}</b><br/>策略: ${formatPct(row.cumulative_return)}`
          if (showBench) {
            tip += `<br/>基准: ${formatPct(benchmarkCum[i])}`
            tip += `<br/>相对基准: ${formatPp(row.cumulative_return - benchmarkCum[i])}`
          }
          tip += `<br/>当日收益: ${formatPct(row.portfolio_return)}`
          tip += `<br/>回撤: ${row.drawdown.toFixed(2)}%`
          return tip
        },
      },
      legend: showBench ? { data: ['策略', '基准'], textStyle: { color: '#94a3b8', fontSize: 11 }, top: 0 } : undefined,
      grid: { left: GRID_LEFT, right: GRID_RIGHT, top: showBench ? 34 : 24, bottom: 62 },
      xAxis,
      yAxis: { type: 'value', axisLabel: { color: '#94a3b8', fontSize: 11, formatter: (v: number) => v.toFixed(1) + '%' }, splitLine: { lineStyle: { color: '#1e293b' } } },
      dataZoom: zoomComponents(true),
      series,
    }))
  }

  // 回撤曲线（标注最大回撤谷底与最长回撤期）
  if (drawdownChartEl.value) {
    const markPoints: Record<string, unknown>[] = []
    let markAreaData: Record<string, unknown>[][] = []
    if (marks) {
      if (mdd) {
        markPoints.push(keyPoint(
          dates, drawdowns, mdd.troughIndex,
          `最大回撤 ${drawdowns[mdd.troughIndex].toFixed(2)}%（${dates[mdd.troughIndex]}）`,
          '#ef4444', 'bottom',
        ))
      }
      if (longest) {
        markAreaData = [[
          {
            name: longest.recoveryIndex === null
              ? `最长水下 ${longest.durationDays} 日（未修复）`
              : `最长水下 ${longest.durationDays} 日`,
            xAxis: dates[longest.peakIndex],
            itemStyle: { color: 'rgba(148,163,184,0.1)' },
          },
          { xAxis: dates[longest.recoveryIndex ?? lastIdx] },
        ]]
      }
    }
    linked.push(await drawdownChart.render({
      backgroundColor: 'transparent',
      tooltip: {
        trigger: 'axis',
        axisPointer,
        formatter: (p: { name: string; value: number }[]) => `${p[0].name}<br/>回撤: ${p[0].value.toFixed(2)}%`,
      },
      grid: { left: GRID_LEFT, right: GRID_RIGHT, top: 20, bottom: 40 },
      xAxis,
      yAxis: { type: 'value', axisLabel: { color: '#94a3b8', fontSize: 11, formatter: (v: number) => v.toFixed(1) + '%' }, splitLine: { lineStyle: { color: '#1e293b' } } },
      dataZoom: zoomComponents(false),
      series: [{
        type: 'line',
        data: drawdowns,
        smooth: false,
        symbol: 'none',
        lineStyle: { color: '#ef4444', width: 1.5 },
        areaStyle: { color: 'rgba(239,68,68,0.15)' },
        markPoint: { animation: false, data: markPoints },
        markArea: {
          silent: true,
          data: markAreaData,
          label: { show: true, position: 'insideBottom', color: '#94a3b8', fontSize: 10, distance: 4 },
        },
      }],
    }))
  }

  // 滚动夏普/索提诺（252 个交易日窗口，样本不足处留空）
  if (rollingChartEl.value && hasRollingMetrics.value) {
    linked.push(await rollingChart.render({
      backgroundColor: 'transparent',
      tooltip: {
        trigger: 'axis',
        axisPointer,
        formatter: (params: { name: string; seriesName: string; value: number | null }[]) => {
          let tip = params[0]?.name ? `${params[0].name}<br/>` : ''
          for (const p of params) {
            if (p.value === null || p.value === undefined) continue
            tip += `${p.seriesName}: ${p.value.toFixed(2)}<br/>`
          }
          return tip
        },
      },
      legend: { data: ['滚动夏普', '滚动索提诺'], textStyle: { color: '#94a3b8', fontSize: 11 }, top: 0 },
      grid: { left: GRID_LEFT, right: GRID_RIGHT, top: 30, bottom: 40 },
      xAxis,
      yAxis: { type: 'value', scale: true, axisLabel: { color: '#94a3b8', fontSize: 11, formatter: (v: number) => v.toFixed(1) }, splitLine: { lineStyle: { color: '#1e293b' } } },
      dataZoom: zoomComponents(false),
      series: [
        {
          name: '滚动夏普',
          type: 'line',
          data: store.dailyResults.map((r) => r.rolling_sharpe_252 ?? null),
          smooth: true,
          symbol: 'none',
          lineStyle: { color: '#3b82f6', width: 1.8 },
          markLine: {
            silent: true,
            symbol: 'none',
            animation: false,
            data: [{ yAxis: 0 }],
            lineStyle: { color: '#475569', type: 'dashed', width: 1 },
            label: { show: false },
          },
          markPoint: {
            animation: false,
            symbol: 'circle',
            symbolSize: 7,
            data: marks
              ? [
                  { type: 'max', name: '最高', label: { position: 'top' } },
                  { type: 'min', name: '最低', label: { position: 'bottom' } },
                ]
              : [],
            itemStyle: { color: '#3b82f6', borderColor: '#0f172a', borderWidth: 1.5 },
            label: {
              show: true,
              color: '#60a5fa',
              fontSize: 11,
              distance: 6,
              backgroundColor: 'rgba(15,23,42,0.85)',
              padding: [2, 5],
              borderRadius: 3,
              formatter: (p: { name: string; value: number }) => `夏普${p.name} ${p.value.toFixed(2)}`,
            },
          },
        },
        {
          name: '滚动索提诺',
          type: 'line',
          data: store.dailyResults.map((r) => r.rolling_sortino_252 ?? null),
          smooth: true,
          symbol: 'none',
          lineStyle: { color: '#a855f7', width: 1.8 },
        },
      ],
    }))
  }

  // 仓位变化堆叠面积图（使用指数名称展示）
  if (positionsChartEl.value) {

    // 收集所有持仓的指数代码
    const allCodes = new Set<string>()
    for (const r of store.dailyResults) {
      const actualPositions = r.executed_positions ?? r.positions
      if (actualPositions) {
        for (const code of Object.keys(actualPositions)) allCodes.add(code)
      }
    }
    const codeList = Array.from(allCodes).sort()

    // 构建 code → displayName 映射用于图例和 tooltip
    const codeDisplayNames = codeList.map((code) => getDisplayName(code))
    const legendData = [...codeDisplayNames, '现金']

    // 构建每个指数的权重时间序列
    const colorPalette = ['#3b82f6', '#22c55e', '#f59e0b', '#ef4444', '#a855f7', '#06b6d4', '#f97316', '#ec4899']
    const series = codeList.map((code, idx) => ({
      name: codeDisplayNames[idx],
      type: 'line',
      stack: 'positions',
      areaStyle: {},
      symbol: 'none',
      lineStyle: { width: 0 },
      itemStyle: { color: colorPalette[idx % colorPalette.length] },
      data: store.dailyResults.map((r) => {
        const actualPositions = r.executed_positions ?? r.positions
        return actualPositions ? ((actualPositions[code] ?? 0) * 100) : 0
      }),
    }))

    // 现金比例
    series.push({
      name: '现金',
      type: 'line',
      stack: 'positions',
      areaStyle: {},
      symbol: 'none',
      lineStyle: { width: 0 },
      itemStyle: { color: '#475569' },
      data: store.dailyResults.map((r) => r.cash_ratio ? (r.cash_ratio * 100) : (100 - (r.total_exposure ?? 0) * 100)),
    })

    linked.push(await positionsChart.render({
      backgroundColor: 'transparent',
      tooltip: {
        trigger: 'axis',
        axisPointer,
        formatter: (params: { name: string; seriesName: string; value: number }[]) => {
          let tip = params[0].name + '<br/>'
          for (const p of params) {
            if (p.value > 0.01) tip += `${p.seriesName}: ${p.value.toFixed(1)}%<br/>`
          }
          return tip
        },
      },
      legend: { data: legendData, textStyle: { color: '#94a3b8', fontSize: 11 }, top: 0, type: 'scroll' },
      grid: { left: GRID_LEFT, right: GRID_RIGHT, top: 40, bottom: 40 },
      xAxis,
      yAxis: { type: 'value', max: 100, axisLabel: { color: '#94a3b8', fontSize: 11, formatter: (v: number) => v + '%' }, splitLine: { lineStyle: { color: '#1e293b' } } },
      dataZoom: zoomComponents(false),
      series,
    }))
  }

  // 择时状态 + 代理指数趋势（合并图表）
  linked.push(await initTimingChart(dates, benchmarkPricesData, showBench))

  // 全部图表加入同一联动分组：十字线、tooltip 与缩放区间互相同步
  for (const chart of linked) bindLinkedChart(chart)
  const echarts = await loadEcharts()
  echarts.connect(CHART_GROUP)
}

/**
 * 构建择时状态 + 代理指数趋势合并图表（每日归一化收盘价 + regime 背景着色）。
 *
 * @returns 图表实例；无择时或无基准（降级为时间线块）时为 null
 */
async function initTimingChart(
  dates: string[],
  prices: number[],
  showBench: boolean,
): Promise<ECharts | null> {
  if (!timingChartEl.value || regimeTimeline.value.length === 0) return null
  if (!showBench) return null // 无基准数据时使用降级方案（regime 时间线块）


  // 构建 regime → 颜色映射
  const REGIME_COLORS: Record<string, string> = {
    offensive: 'rgba(34,197,94,0.12)',
    neutral: 'rgba(245,158,11,0.12)',
    defensive: 'rgba(239,68,68,0.12)',
  }

  // 将连续的同一 regime 日期合并为区间，用于 markArea 背景着色
  // ECharts markArea data 格式：[[{name, itemStyle, xAxis, yAxis}, {xAxis, yAxis}], ...]
  // eslint-disable-next-line @typescript-eslint/no-explicit-any
  const markAreas: any[] = []
  const timeline = regimeTimeline.value
  if (timeline.length > 0) {
    let blockStart = 0
    let currentRegime = timeline[0].regime
    for (let i = 1; i < timeline.length; i++) {
      if (timeline[i].regime !== currentRegime) {
        markAreas.push([
          { name: currentRegime, itemStyle: { color: REGIME_COLORS[currentRegime] ?? 'rgba(100,116,139,0.1)' }, xAxis: timeline[blockStart].date, yAxis: 'min' },
          { xAxis: timeline[i - 1].date, yAxis: 'max' },
        ])
        currentRegime = timeline[i].regime
        blockStart = i
      }
    }
    // 最后一个区间
    markAreas.push([
      { name: currentRegime, itemStyle: { color: REGIME_COLORS[currentRegime] ?? 'rgba(100,116,139,0.1)' }, xAxis: timeline[blockStart].date, yAxis: 'min' },
      { xAxis: timeline[timeline.length - 1].date, yAxis: 'max' },
    ])
  }

  return timingChart.render({
    backgroundColor: 'transparent',
    tooltip: {
      trigger: 'axis',
      axisPointer: { type: 'line', label: { show: false } },
      formatter: (params: { name: string; seriesName: string; value: number; axisValue: string }[]) => {
        const date = params[0]?.axisValue ?? ''
        let tip = `<b>${date}</b><br/>`
        // 代理指数收盘价
        const benchP = params.find((p) => p.seriesName === '代理指数')
        if (benchP) tip += `代理指数: ${benchP.value.toFixed(2)}<br/>`
        // 择时状态
        const regimeItem = regimeTimeline.value.find((r) => r.date === date)
        if (regimeItem) {
          tip += `择时状态: ${regimeLabel(regimeItem.regime)}<br/>`
          tip += `持仓（窗口初）: ${(regimeItem.exposure * 100).toFixed(1)}%`
        }
        return tip
      },
    },
    grid: { left: GRID_LEFT, right: GRID_RIGHT, top: 28, bottom: 40 },
    xAxis: {
      type: 'category',
      data: dates,
      axisLabel: { color: '#94a3b8', fontSize: 11 },
      axisLine: { lineStyle: { color: '#334155' } },
    },
    dataZoom: zoomComponents(false),
    yAxis: {
      type: 'value',
      name: '归一化价格',
      nameLocation: 'end',
      nameRotate: 0,
      nameGap: 24,
      nameTextStyle: { color: '#94a3b8', fontSize: 10, align: 'center' },
      axisLabel: { color: '#94a3b8', fontSize: 11, formatter: (v: number) => v.toFixed(1) },
      splitLine: { lineStyle: { color: '#1e293b' } },
      scale: true,
    },
    series: [
      {
        name: '代理指数',
        type: 'line',
        data: prices,
        smooth: true,
        symbol: 'none',
        lineStyle: { color: '#f59e0b', width: 2 },
        markArea: {
          silent: true,
          data: markAreas,
          label: { show: false },
        },
      },
    ],
  })
}

/** 关键点标注开关变化时重绘（缩放区间保留） */
watch(showMarks, () => { void initCharts() })

onUnmounted(() => {
  void loadEcharts().then((echarts) => echarts.disconnect(CHART_GROUP))
})

/** 加载基准指数列表，构建 index_code → index_name 映射 */
async function loadIndexNames() {
  try {
    const indexes: BenchmarkIndex[] = await fetchBenchmarkIndexes()
    const map: Record<string, string> = {}
    for (const idx of indexes) {
      map[idx.index_code] = idx.index_name
    }
    indexNameMap.value = map
  } catch {
    // 获取指数名称失败时降级显示代码
  }
}

watch(() => store.dailyResults, () => { if (store.dailyResults.length > 0) initCharts() })

onMounted(async () => {
  await Promise.all([
    store.loadOne(props.backtestId),
    loadIndexNames(),
  ])
  // 已完成回测打开页面时也展示一次警告（无轮询）
  notifyWarnings(store.current?.warnings ?? [])
  if (store.current?.status === 'pending' || store.current?.status === 'running') {
    await startPolling()
  }
  if (store.current?.status === 'success') {
    // 逐指数明细已瘦身时接口返回 410，不能让它拖垮整个 Promise.all（图表依赖逐日结果）
    const indexDetailPruned = Boolean(store.current.index_detail_pruned_at)
    await Promise.all([
      store.loadDailyResults(props.backtestId),
      indexDetailPruned ? Promise.resolve() : store.loadIndexResults(props.backtestId),
    ])
    await initCharts()
  }
})

</script>

<style scoped>
.page { display: flex; flex-direction: column; gap: 20px; }
.page-header { display: flex; flex-direction: column; gap: 8px; }
.back-link { font-size: 13px; color: var(--text-muted); text-decoration: none; }
.back-link:hover { color: var(--accent); }
.header-row { display: flex; align-items: flex-start; justify-content: space-between; }
.page-title { font-size: 22px; font-weight: 700; }
.subtitle { font-size: 13px; color: var(--text-muted); margin-top: 2px; }

.loading { padding: 60px; text-align: center; color: var(--text-muted); }

.stability-note { margin-top: 8px; font-size: 12px; color: var(--text-muted); }

/* 历史换手口径提示：净口径指标偏低，需重跑后可比 */
.legacy-warning {
  margin-top: 6px;
  padding: 6px 10px;
  border-radius: var(--radius-sm);
  background: rgba(245, 158, 11, 0.12);
  color: var(--warning, #d97706);
  font-size: 12px;
}

/* 成本档位主口径行高亮 */
.annual-table tr.row-active td {
  background: rgba(59, 130, 246, 0.1);
  font-weight: 600;
}

.preset-btn {
  padding: 2px 8px;
  border: 1px solid var(--border);
  border-radius: var(--radius-sm);
  background: transparent;
  color: inherit;
  font-size: 12px;
  cursor: pointer;
}
.preset-btn:hover { border-color: var(--accent); color: var(--accent); }

.annual-table-wrap {
  overflow-x: auto;
  border: 1px solid var(--border);
  border-radius: var(--radius-sm);
}
.annual-table {
  width: 100%;
  border-collapse: collapse;
  font-size: 13px;
}
.annual-table th,
.annual-table td {
  padding: 8px 14px;
  text-align: right;
  white-space: nowrap;
  border-bottom: 1px solid var(--border);
}
.annual-table th {
  color: var(--text-muted);
  font-weight: 600;
  background: rgba(148, 163, 184, 0.06);
}
.annual-table tr:last-child td {
  border-bottom: none;
}
.annual-table td:first-child {
  text-align: left;
  font-weight: 600;
}

.polling-banner {
  display: flex;
  align-items: center;
  gap: 12px;
  padding: 10px 16px;
  background: rgba(59,130,246,0.1);
  border: 1px solid rgba(59,130,246,0.3);
  border-radius: var(--radius-sm);
  color: #60a5fa;
  font-size: 13px;
}
.polling-progress { display: inline-flex; align-items: center; gap: 6px; }
.polling-bar-bg { display: inline-block; width: 100px; height: 5px; background: rgba(59,130,246,0.15); border-radius: 3px; overflow: hidden; }
.polling-bar-fill { display: block; height: 100%; background: #60a5fa; border-radius: 3px; transition: width 0.4s; }
.polling-pct { font-size: 12px; }

.warnings-section {
  display: flex;
  flex-direction: column;
  gap: 6px;
  margin: 14px 0;
}
.warning-item {
  display: flex;
  align-items: flex-start;
  gap: 8px;
  padding: 8px 12px;
  border-radius: var(--radius-sm);
  border: 1px solid var(--border);
  font-size: 12.5px;
}
.warning-item.warning-info { border-left: 3px solid var(--accent); }
.warning-item.warning-warning { border-left: 3px solid var(--warning); }
.warning-item.warning-error { border-left: 3px solid var(--danger); }
.warning-badge {
  flex-shrink: 0;
  font-size: 11px;
  font-weight: 700;
  padding: 1px 6px;
  border-radius: 4px;
}
.warning-info .warning-badge { color: var(--accent); background: rgba(59,130,246,0.12); }
.warning-warning .warning-badge { color: var(--warning); background: rgba(245,158,11,0.12); }
.warning-error .warning-badge { color: var(--danger); background: rgba(239,68,68,0.12); }
.warning-message { color: var(--text-muted); line-height: 1.5; }

.section-label {
  font-size: 12px;
  font-weight: 600;
  color: var(--text-muted);
  text-transform: uppercase;
  letter-spacing: 0.06em;
  margin-bottom: 8px;
}
.metrics-section {
  display: flex;
  flex-direction: column;
}
.metrics-grid {
  display: grid;
  grid-template-columns: repeat(6, minmax(0, 1fr));
  gap: 12px;
}
@media (max-width: 1200px) {
  .metrics-grid { grid-template-columns: repeat(3, minmax(0, 1fr)); }
}
.metric-card {
  background: var(--surface);
  border: 1px solid var(--border);
  border-radius: var(--radius);
  padding: 16px;
  display: flex;
  flex-direction: column;
  gap: 6px;
}
.metric-label { font-size: 11px; color: var(--text-muted); text-transform: uppercase; letter-spacing: 0.05em; }
.metric-value { font-size: 20px; font-weight: 700; }
.metric-sub { font-size: 11px; color: var(--text-muted); }
.success { color: var(--success); }
.danger { color: var(--danger); }

.chart-card, .table-card {
  background: var(--surface);
  border: 1px solid var(--border);
  border-radius: var(--radius);
  padding: 20px;
}
.chart-title, .table-title { font-size: 13px; font-weight: 600; color: var(--text-muted); margin-bottom: 12px; }
.chart-container { width: 100%; height: 260px; }
.chart-tall { height: 340px; }

/* 权益曲线标题行：标题 + 区间工具栏 */
.chart-head {
  display: flex;
  align-items: center;
  justify-content: space-between;
  flex-wrap: wrap;
  gap: 8px 16px;
  margin-bottom: 10px;
}
.chart-head .chart-title { margin-bottom: 0; display: inline-flex; align-items: center; gap: 4px; }
.zoom-toolbar { display: flex; align-items: center; flex-wrap: wrap; gap: 6px; font-size: 12px; }
.preset-btn.preset-active { border-color: var(--accent); color: var(--accent); background: rgba(59, 130, 246, 0.12); }
.year-select {
  padding: 2px 6px;
  border: 1px solid var(--border);
  border-radius: var(--radius-sm);
  background: var(--surface);
  color: var(--text);
  font-size: 12px;
}
.mark-toggle { display: inline-flex; align-items: center; gap: 4px; margin-left: 4px; color: var(--text-muted); cursor: pointer; }

/* 缩放区间统计条 */
.range-stats {
  display: flex;
  flex-wrap: wrap;
  gap: 6px 18px;
  padding: 6px 10px;
  margin-bottom: 6px;
  border-radius: var(--radius-sm);
  background: rgba(148, 163, 184, 0.06);
  font-size: 12px;
  color: var(--text-muted);
}
.range-stats b { font-weight: 600; font-family: var(--font-mono); }
.range-dates { color: var(--text); font-family: var(--font-mono); }
.range-muted { color: var(--text-muted); font-family: inherit; }
.chart-short { height: 180px; }

.data-table { width: 100%; border-collapse: collapse; }
.data-table th {
  text-align: left;
  padding: 8px 14px;
  font-size: 11px;
  font-weight: 600;
  text-transform: uppercase;
  letter-spacing: 0.05em;
  color: var(--text-muted);
  border-bottom: 1px solid var(--border);
}
.data-table td { padding: 10px 14px; border-bottom: 1px solid rgba(51,65,85,0.5); font-size: 13px; }
.data-table tr:last-child td { border-bottom: none; }
.mono { font-family: var(--font-mono); font-size: 12px; }

.status-badge {
  display: inline-block;
  padding: 4px 12px;
  border-radius: 20px;
  font-size: 12px;
  font-weight: 600;
}
.status-pending { background: rgba(148,163,184,0.15); color: var(--text-muted); }
.status-running { background: rgba(59,130,246,0.15); color: #60a5fa; }
.status-success { background: rgba(34,197,94,0.15); color: var(--success); }
.status-failed { background: rgba(239,68,68,0.15); color: var(--danger); }
.status-cancelled { background: rgba(148,163,184,0.15); color: var(--text-muted); }

/* 择时状态时间线 */
.regime-timeline {
  display: flex;
  gap: 1px;
  padding: 8px 0;
  height: 40px;
}
.regime-block {
  flex-basis: 0;
  min-width: 1px;
  overflow: hidden;
  white-space: nowrap;
  display: flex;
  align-items: center;
  justify-content: center;
  border-radius: 2px;
  font-size: 11px;
  font-weight: 500;
  cursor: default;
}
.short-year { margin-left: 6px; font-size: 10px; color: var(--text-muted); border: 1px solid var(--border); border-radius: 3px; padding: 0 3px; }
.regime-block.regime-offensive { background: rgba(34,197,94,0.25); color: #4ade80; }
.regime-block.regime-neutral { background: rgba(245,158,11,0.25); color: #f59e0b; }
.regime-block.regime-defensive { background: rgba(239,68,68,0.25); color: #f87171; }
</style>
