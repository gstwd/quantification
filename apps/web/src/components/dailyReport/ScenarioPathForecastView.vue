<template>
  <section class="path-shell" aria-labelledby="path-forecast-title">
    <div class="demo-strip">
      <span class="demo-mark">{{ demo ? '演示数据' : '研究记录' }}</span>
      <span>数据截止 {{ forecast.data_cutoff }} · 未来 20 个交易日情景路径 · 纯技术分析</span>
      <span class="forecast-id">{{ forecast.forecast_id }}</span>
    </div>

    <header class="path-hero">
      <div class="thesis">
        <p class="kicker">
          {{ indexName }} · {{ monthDay(forecast.as_of_trade_date) }} 收 {{ forecast.last_close.toFixed(2) }}
          → {{ monthDay(targetEndDate) }} 路径终点
        </p>
        <h2 id="path-forecast-title">{{ forecast.verdict_title }}</h2>
        <p class="verdict">{{ forecast.verdict }}</p>
        <p class="hero-meta">
          <span class="pattern-tag" :class="`pattern-${forecast.pattern_state.status}`">
            {{ forecast.pattern_state.name }} · {{ patternStatusLabel(forecast.pattern_state.status) }}
          </span>
          <span>方向汇总 {{ directionLabel(forecast.direction) }} {{ forecast.direction_probability_pct.toFixed(0) }}%</span>
          <span v-if="forecast.reference_base_rate_pct != null">
            同方向历史基率 {{ forecast.reference_base_rate_pct.toFixed(0) }}%
          </span>
          <span>判断链：{{ actionLabel(forecast.revision_action) }}</span>
        </p>
        <p v-if="forecast.base_rate_deviation_note" class="muted-line">{{ forecast.base_rate_deviation_note }}</p>
      </div>
      <ol class="scenario-odds" aria-label="情景概率">
        <li
          v-for="scenario in forecast.scenarios"
          :key="scenario.key"
          :class="{ base: scenario.key === forecast.base_scenario_key }"
        >
          <div class="odds-head">
            <span class="odds-label">
              {{ scenario.label }}
              <em v-if="scenario.key === forecast.base_scenario_key" class="base-chip">基准</em>
            </span>
            <strong :class="`direction-${scenario.direction}`">
              {{ scenario.probability_pct.toFixed(0) }}<small>%</small>
            </strong>
          </div>
          <div class="prob-bar">
            <i :style="{ width: `${scenario.probability_pct}%` }" :class="`bar-${scenario.direction}`"></i>
          </div>
          <span class="odds-end">终点 {{ endPoint(scenario.path_points) }}</span>
        </li>
      </ol>
    </header>

    <section class="panel chart-panel">
      <h3>模拟路径</h3>
      <div v-if="chartLoading" class="panel-state"><div class="loading-spinner"></div>加载日线与历史路径...</div>
      <div v-else-if="chartError" class="panel-state error">{{ chartError }}</div>
      <ScenarioPathChart v-else :forecast="forecast" :bars="bars" :history="history" />
    </section>

    <section class="scenario-grid" aria-label="情景">
      <article
        v-for="scenario in forecast.scenarios"
        :key="scenario.key"
        class="scenario-card"
        :class="[`card-${scenario.direction}`, { base: scenario.key === forecast.base_scenario_key }]"
      >
        <header>
          <strong>{{ scenario.label }}</strong>
          <em :class="`direction-${scenario.direction}`">{{ directionLabel(scenario.direction) }}</em>
          <span class="prob">{{ scenario.probability_pct.toFixed(0) }}%</span>
        </header>
        <p class="summary">{{ scenario.summary }}</p>
        <dl>
          <dt>路径</dt><dd class="anchors">{{ scenario.expected_path }}</dd>
          <dt>确认</dt><dd>{{ scenario.confirmation }}</dd>
          <dt>失效</dt><dd>{{ scenario.invalidation }}</dd>
        </dl>
      </article>
    </section>

    <div class="path-grid">
      <div class="main-column">
        <section class="panel">
          <h3>形态</h3>
          <p class="pattern-summary">{{ forecast.pattern_state.description }}</p>
          <div v-if="sortedPatterns.length" class="pattern-table">
            <div class="pattern-row pattern-row-head" aria-hidden="true">
              <span>形态</span><span>级别 · 类别</span><span>方向</span><span>状态</span>
              <span class="num">确认价</span><span class="num">目标</span>
            </div>
            <details
              v-for="pattern in sortedPatterns"
              :key="pattern.key"
              class="pattern-item"
              :class="{ primary: pattern.key === forecast.pattern_state.primary_pattern_key }"
            >
              <summary class="pattern-row">
                <span class="pattern-name">{{ pattern.name }}</span>
                <span>{{ timeframeLabel(pattern.timeframe) }} · {{ categoryLabel(pattern.category) }}</span>
                <span :class="`direction-${pattern.bias}`">{{ directionLabel(pattern.bias) }}</span>
                <span><i class="pattern-tag" :class="`pattern-${pattern.status}`">{{ patternStatusLabel(pattern.status) }}</i></span>
                <span class="num">{{ pattern.trigger_level }}</span>
                <span class="num">{{ pattern.target_price ?? '—' }}</span>
              </summary>
              <dl class="pattern-detail">
                <dt>结构</dt><dd>{{ pattern.structure }}</dd>
                <dt>前置趋势</dt><dd>{{ trendLabel(pattern.prior_trend) }}（{{ monthDay(pattern.start_date) }} 起）</dd>
                <dt>量能</dt><dd>{{ pattern.volume_check }}</dd>
                <dt>失败含义</dt><dd>{{ pattern.failure_implication }}</dd>
              </dl>
            </details>
          </div>
          <p v-if="sortedPatterns.length" class="muted-line">点击形态查看结构、量能与失败含义；金色边为主导形态。</p>
        </section>

        <section class="panel">
          <h3>技术指标</h3>
          <div class="indicator-grid">
            <div v-for="item in forecast.indicators" :key="item.key" class="indicator-cell">
              <span>{{ item.label }}</span>
              <strong :class="`stance-${item.stance}`">{{ item.display_value }}</strong>
              <p>{{ item.note }}</p>
            </div>
          </div>
        </section>

        <section class="panel">
          <h3>本版调整</h3>
          <p class="revision-title">{{ forecast.revision_title }}</p>
          <table v-if="forecast.probability_changes.length" class="change-table">
            <thead><tr><th>情景</th><th>概率</th><th>技术理由</th></tr></thead>
            <tbody>
              <tr v-for="change in forecast.probability_changes" :key="change.scenario_key">
                <td class="nowrap">{{ scenarioLabel(change.scenario_key) }}</td>
                <td class="nowrap num">
                  {{ change.from_pct == null ? '新增' : `${change.from_pct.toFixed(0)}%` }} → {{ change.to_pct.toFixed(0) }}%
                </td>
                <td>{{ change.reason }}</td>
              </tr>
            </tbody>
          </table>
          <p v-else class="muted-line">本版没有概率调整。</p>
        </section>
      </div>

      <aside class="rail">
        <section class="panel">
          <h3>关键价位</h3>
          <ul class="level-list">
            <li v-for="level in sortedLevels" :key="`${level.kind}-${level.price}`">
              <span :class="`level-${level.kind}`">{{ levelKindLabel(level.kind) }}</span>
              <strong>{{ level.price }}</strong>
              <small>{{ level.label }}</small>
            </li>
          </ul>
        </section>

        <section class="panel">
          <h3>推翻与结算</h3>
          <ul class="plain-list">
            <li v-for="item in forecast.invalidations" :key="item">{{ item }}</li>
          </ul>
          <p v-if="invalidation" class="invalidation-hit">
            {{ invalidation.invalidated_on }} 推翻条件已触发
          </p>
          <ul class="plain-list rules">
            <li v-for="(rule, index) in forecast.resolution_rules" :key="index">
              {{ metricLabel(rule.metric) }} {{ operatorLabel(rule.operator) }} {{ rule.threshold }}%
            </li>
          </ul>
          <div v-if="outcome" class="outcome">
            <p>
              结算：{{ resultLabel(outcome.result_status) }} · 期末
              {{ outcome.actual_return_pct == null ? '—' : `${outcome.actual_return_pct.toFixed(2)}%` }}
            </p>
            <p v-if="outcome.path_scores">
              最接近情景：{{ scenarioLabel(outcome.path_scores.closest_scenario) }}
              （赋予 {{ outcome.path_scores.closest_probability_pct.toFixed(0) }}%）
            </p>
            <p v-if="outcome.path_scores?.probability_weighted_mape != null">
              概率加权路径误差 {{ outcome.path_scores.probability_weighted_mape.toFixed(2) }}%
            </p>
          </div>
          <p v-else class="muted-line">到期日 {{ targetEndDate }} 后结算。</p>
        </section>

        <section class="panel">
          <h3>情景概率趋势</h3>
          <ScenarioProbabilityTrend :history="trendHistory" />
        </section>
      </aside>
    </div>

    <StyleAxesPanel
      v-if="styleViews.length"
      :views="styleViews"
      :as-of="forecast.as_of_trade_date"
      :end-date="targetEndDate"
      :scores="outcome?.style_scores ?? null"
      :demo="demo"
    />

    <details class="panel analysis-details">
      <summary>完整技术分析</summary>
      <p class="structure">{{ forecast.pattern_state.structure }}</p>
      <p class="body-text">{{ forecast.technical_analysis }}</p>
      <p v-if="forecast.revision_reason" class="body-text revision-reason">
        本版调整说明：{{ forecast.revision_reason }}
      </p>
    </details>

    <ForecastScorecard :demo="demo" />

    <p class="footnote">
      本预测只用价格、成交和技术指标推演，不构成投资建议；模拟路径用于对照判断演变，不代表点位承诺。
    </p>
  </section>
</template>

<script setup lang="ts">
/**
 * 情景路径预测视图（market_forecast_v2）：先给结论与各情景概率，再放大模拟路径图，
 * 下面是情景卡、形态表（点开看结构、量能与失败含义）、技术指标、概率调整、关键价位与结算、
 * 规模轴与风险轴风格对照；完整技术分析默认折叠，避免长文挤占首屏。
 */
import { computed, ref, watch } from 'vue'

import ForecastScorecard from './ForecastScorecard.vue'
import ScenarioPathChart from './ScenarioPathChart.vue'
import ScenarioProbabilityTrend from './ScenarioProbabilityTrend.vue'
import StyleAxesPanel from './StyleAxesPanel.vue'
import { getErrorMessage } from '../../api/client'
import { fetchIndexDailyBars } from '../../api/market_data'
import { fetchForecastPathHistory } from '../../api/marketForecasts'
import { demoPathBars, demoPathHistory } from '../../demo/personalResearchDemo'
import type {
  ChartPattern,
  ChartPatternCategory,
  ChartPatternTimeframe,
  DailyBar,
  ForecastInvalidation,
  ForecastPathHistoryItem,
  ForecastRevisionAction,
  PersonalForecastDirection,
  PersonalForecastOutcome,
  ScenarioKeyLevel,
  ScenarioPathForecast,
  ScenarioPathPoint,
} from '../../types/api'

const props = withDefaults(
  defineProps<{
    forecast: ScenarioPathForecast
    outcomes?: PersonalForecastOutcome[]
    invalidations?: ForecastInvalidation[]
    demo?: boolean
  }>(),
  { outcomes: () => [], invalidations: () => [], demo: false },
)

const INDEX_NAMES: Record<string, string> = {
  '000001': '上证指数',
  '000300': '沪深300',
  '000905': '中证500',
  '000852': '中证1000',
  '000688': '科创50',
}

const bars = ref<DailyBar[]>([])
const history = ref<ForecastPathHistoryItem[]>([])
const chartLoading = ref(false)
const chartError = ref<string | null>(null)

const indexName = computed(() => INDEX_NAMES[props.forecast.primary_index_code] ?? props.forecast.primary_index_code)
const targetEndDate = computed(() => props.forecast.path_dates[props.forecast.path_dates.length - 1])
const sortedLevels = computed<ScenarioKeyLevel[]>(() =>
  [...props.forecast.key_levels].sort((a, b) => b.price - a.price),
)
/** 形态按级别从大到小排列：先看中期结构，再看其中的短期结构 */
const sortedPatterns = computed<ChartPattern[]>(() => {
  const order: Record<ChartPatternTimeframe, number> = { major: 0, intermediate: 1, short: 2 }
  return [...props.forecast.patterns].sort((a, b) => order[a.timeframe] - order[b.timeframe])
})
const outcome = computed(() => props.outcomes[0] ?? null)
/** 风格对判断（规模轴与风险轴） */
const styleViews = computed(() => props.forecast.style_views)
const invalidation = computed(() => props.invalidations[0] ?? null)
/** 概率趋势：历史版本加当前版本（当前版本可能尚未出现在历史接口结果里） */
const trendHistory = computed<ForecastPathHistoryItem[]>(() => {
  const current: ForecastPathHistoryItem = {
    forecast_id: props.forecast.forecast_id,
    as_of_trade_date: props.forecast.as_of_trade_date,
    last_close: props.forecast.last_close,
    base_scenario_key: props.forecast.base_scenario_key,
    scenarios: props.forecast.scenarios,
  }
  const previous = history.value.filter(item => item.as_of_trade_date < props.forecast.as_of_trade_date)
  return [...previous, current]
})

/**
 * 加载主指数日线（含预测期已实现部分）与最近若干版路径。
 */
async function loadChartData(): Promise<void> {
  if (props.demo) {
    bars.value = demoPathBars
    history.value = demoPathHistory
    return
  }
  chartLoading.value = true
  chartError.value = null
  try {
    const start = new Date(`${props.forecast.as_of_trade_date}T00:00:00`)
    start.setDate(start.getDate() - 70)
    const [loadedBars, loadedHistory] = await Promise.all([
      fetchIndexDailyBars(props.forecast.primary_index_code, {
        startDate: start.toISOString().slice(0, 10),
        endDate: targetEndDate.value,
      }),
      fetchForecastPathHistory(props.forecast.as_of_trade_date, 10),
    ])
    bars.value = loadedBars
    history.value = loadedHistory.items
  } catch (error) {
    bars.value = []
    history.value = []
    chartError.value = getErrorMessage(error, '路径图数据加载失败')
  } finally {
    chartLoading.value = false
  }
}

watch(() => props.forecast.forecast_id, () => void loadChartData(), { immediate: true })

/** M/D 日期 */
function monthDay(value: string): string {
  const [, month, day] = value.split('-')
  return `${Number(month)}/${Number(day)}`
}

/** 方向中文 */
function directionLabel(direction: PersonalForecastDirection): string {
  return { bullish: '偏多', neutral: '中性', bearish: '偏空' }[direction]
}

/** 判断链动作中文 */
function actionLabel(action: ForecastRevisionAction): string {
  return { initiated: '开启新链', continued: '延续', adjusted: '调整', invalidated: '推翻' }[action]
}

/** 形态状态中文 */
function patternStatusLabel(status: ScenarioPathForecast['pattern_state']['status']): string {
  return { forming: '形成中', confirmed: '已确认', failed: '已失败', none: '无明确形态' }[status]
}

/** 形态级别中文 */
function timeframeLabel(timeframe: ChartPatternTimeframe): string {
  return { short: '短期', intermediate: '中期', major: '大级别' }[timeframe]
}

/** 形态类别中文 */
function categoryLabel(category: ChartPatternCategory): string {
  return { reversal: '反转', continuation: '持续', bilateral: '待突破' }[category]
}

/** 前置趋势中文 */
function trendLabel(trend: ChartPattern['prior_trend']): string {
  return { up: '上升', down: '下降', sideways: '横盘' }[trend]
}

/** 关键价位类型中文 */
function levelKindLabel(kind: ScenarioKeyLevel['kind']): string {
  return { resistance: '压力', support: '支撑', neckline: '颈线', target: '目标' }[kind]
}

/** 结算状态中文 */
function resultLabel(status: PersonalForecastOutcome['result_status']): string {
  return {
    pending: '待结算',
    hit: '命中',
    partial: '部分命中',
    miss: '未命中',
    invalidated: '已推翻',
    unscorable: '无法结算',
  }[status]
}

/** 结算指标中文 */
function metricLabel(metric: string): string {
  return (
    {
      end_return_pct: '期末收益',
      max_return_pct: '期间最高收益',
      min_return_pct: '期间最低收益',
      max_drawdown_pct: '最大回撤',
      relative_return_pct: '相对收益',
    }[metric] ?? metric
  )
}

/** 比较符号 */
function operatorLabel(operator: string): string {
  return { gt: '>', gte: '≥', lt: '<', lte: '≤', eq: '=' }[operator] ?? operator
}

/** 情景键转名称（已移除的情景直接显示键） */
function scenarioLabel(key: string): string {
  return props.forecast.scenarios.find(item => item.key === key)?.label ?? key
}

/** 路径终点描述 */
function endPoint(points: ScenarioPathPoint[]): string {
  const last = points[points.length - 1]
  if (!last) return '—'
  const change = (last.close / props.forecast.last_close - 1) * 100
  return `${monthDay(last.trade_date)} ≈ ${last.close.toFixed(0)}（${change >= 0 ? '+' : ''}${change.toFixed(1)}%）`
}
</script>

<style scoped>
.path-shell {
  --path-panel: #101a2b;
  --path-ice: #7eb5ff;
  margin-top: 18px;
  border-top: 1px solid var(--report-line);
}

.demo-strip {
  display: flex;
  align-items: center;
  gap: 12px;
  min-height: 38px;
  padding: 8px 12px;
  border: 1px solid rgba(126, 181, 255, 0.28);
  border-top: 0;
  background: var(--path-panel);
  color: var(--report-muted);
  font-size: 12px;
}

.demo-mark {
  padding: 2px 7px;
  border: 1px solid var(--path-ice);
  color: var(--path-ice);
  font-weight: 700;
}

.forecast-id {
  margin-left: auto;
  font-family: var(--font-mono);
}

.path-hero {
  display: grid;
  grid-template-columns: minmax(0, 1fr) 360px;
  gap: 32px;
  padding: 28px 0 24px;
  border-bottom: 1px solid var(--report-line);
}

.kicker {
  margin-bottom: 10px;
  color: var(--path-ice);
  font-size: 13px;
  font-weight: 700;
  letter-spacing: 0.04em;
}

.thesis h2 {
  font-family: var(--report-display);
  font-size: clamp(24px, 2.2vw, 32px);
  line-height: 1.35;
}

.verdict {
  margin-top: 14px;
  color: var(--report-text);
  font-size: 15px;
  line-height: 1.85;
}

.hero-meta {
  display: flex;
  flex-wrap: wrap;
  align-items: center;
  gap: 8px 18px;
  margin-top: 14px;
  color: var(--report-muted);
  font-size: 13px;
}

.scenario-odds {
  display: grid;
  align-content: start;
  gap: 14px;
  margin: 0;
  padding: 18px 20px;
  border: 1px solid var(--report-line);
  background: var(--path-panel);
  list-style: none;
}

.odds-head {
  display: flex;
  align-items: baseline;
  justify-content: space-between;
  gap: 10px;
}

.odds-label {
  font-size: 15px;
  font-weight: 700;
}

.base-chip {
  margin-left: 6px;
  padding: 0 5px;
  border: 1px solid var(--report-gold);
  color: var(--report-gold);
  font-size: 12px;
  font-style: normal;
  font-weight: 400;
}

.odds-head strong {
  font-family: var(--report-display);
  font-size: 30px;
  line-height: 1;
}

.scenario-odds li:not(.base) .odds-head strong {
  font-size: 24px;
}

.odds-head strong small {
  font-size: 15px;
}

.odds-end {
  color: var(--report-muted);
  font-size: 13px;
  font-variant-numeric: tabular-nums;
}

.direction-bullish { color: #22c55e; }
.direction-neutral { color: var(--report-gold); }
.direction-bearish { color: #ef4444; }

.muted-line {
  margin-top: 8px;
  color: var(--report-muted);
  font-size: 12px;
  line-height: 1.6;
}

.panel {
  padding: 18px 20px;
  border: 1px solid var(--report-line);
  background: var(--path-panel);
}

.panel h3 {
  margin-bottom: 12px;
  font-size: 16px;
  letter-spacing: 0.04em;
}

.chart-panel {
  margin-top: 18px;
}

.pattern-tag {
  display: inline-block;
  padding: 2px 8px;
  border: 1px solid var(--report-line);
  font-size: 12px;
  font-style: normal;
}

.pattern-forming { color: var(--report-gold); border-color: rgba(213, 166, 74, 0.5); }
.pattern-confirmed { color: #22c55e; border-color: rgba(34, 197, 94, 0.5); }
.pattern-failed { color: #ef4444; border-color: rgba(239, 68, 68, 0.5); }
.pattern-none { color: var(--report-muted); }

.panel-state {
  display: flex;
  align-items: center;
  justify-content: center;
  gap: 10px;
  height: 280px;
  color: var(--report-muted);
  font-size: 13px;
}

.panel-state.error {
  color: #e07a6d;
}

.scenario-grid {
  display: grid;
  grid-template-columns: repeat(auto-fit, minmax(300px, 1fr));
  gap: 18px;
  margin-top: 18px;
}

.scenario-card {
  padding: 16px 18px;
  border: 1px solid var(--report-line);
  border-top-width: 3px;
  background: var(--path-panel);
}

.card-bullish { border-top-color: #22c55e; }
.card-neutral { border-top-color: var(--report-gold); }
.card-bearish { border-top-color: #ef4444; }

.scenario-card header {
  display: flex;
  align-items: baseline;
  gap: 10px;
}

.scenario-card header strong {
  font-size: 16px;
}

.scenario-card.base header strong::after {
  content: '基准';
  margin-left: 6px;
  padding: 0 5px;
  border: 1px solid var(--report-gold);
  color: var(--report-gold);
  font-size: 12px;
  font-weight: 400;
}

.scenario-card em {
  font-style: normal;
  font-size: 13px;
  font-weight: 700;
}

.scenario-card .prob {
  margin-left: auto;
  font-family: var(--report-display);
  font-size: 24px;
  font-weight: 700;
}

.summary {
  margin: 10px 0;
  font-size: 14px;
  line-height: 1.75;
}

.scenario-card dl {
  display: grid;
  grid-template-columns: 40px minmax(0, 1fr);
  gap: 6px 10px;
  margin: 0;
  font-size: 13px;
  line-height: 1.6;
}

.scenario-card dt {
  color: var(--report-muted);
}

.scenario-card dd {
  margin: 0;
}

.anchors {
  color: var(--path-ice);
  font-family: var(--font-mono);
}

.prob-bar {
  height: 6px;
  margin: 8px 0 6px;
  background: var(--report-line-soft);
}

.prob-bar i {
  display: block;
  height: 100%;
}

.bar-bullish { background: #22c55e; }
.bar-neutral { background: var(--report-gold); }
.bar-bearish { background: #ef4444; }

.path-grid {
  display: grid;
  grid-template-columns: minmax(0, 1fr) 360px;
  gap: 18px;
  margin: 18px 0;
}

.main-column,
.rail {
  display: grid;
  align-content: start;
  gap: 18px;
}

.pattern-summary {
  margin-bottom: 12px;
  font-size: 14px;
  line-height: 1.75;
}

.pattern-table {
  display: grid;
  border-top: 1px solid var(--report-line-soft);
}

.pattern-row {
  display: grid;
  grid-template-columns: minmax(0, 1.6fr) 104px 52px 76px 72px 72px;
  align-items: center;
  gap: 10px;
  padding: 10px 8px;
  font-size: 14px;
}

.pattern-row-head {
  color: var(--report-muted);
  font-size: 12px;
}

.pattern-item {
  border-top: 1px solid var(--report-line-soft);
  border-left: 3px solid transparent;
}

.pattern-item.primary {
  border-left-color: var(--report-gold);
}

.pattern-item summary {
  cursor: pointer;
  list-style: none;
}

.pattern-item summary::-webkit-details-marker {
  display: none;
}

.pattern-item summary:hover {
  background: rgba(126, 181, 255, 0.06);
}

.pattern-name {
  font-weight: 700;
}

.pattern-name::before {
  content: '▸ ';
  color: var(--report-muted);
}

.pattern-item[open] .pattern-name::before {
  content: '▾ ';
}

.num {
  text-align: right;
  font-variant-numeric: tabular-nums;
}

.pattern-detail {
  display: grid;
  grid-template-columns: 72px minmax(0, 1fr);
  gap: 6px 12px;
  margin: 0;
  padding: 4px 12px 14px 24px;
  font-size: 13px;
  line-height: 1.7;
}

.pattern-detail dt {
  color: var(--report-muted);
}

.pattern-detail dd {
  margin: 0;
}

.structure {
  margin-bottom: 10px;
  color: var(--report-gold);
  font-family: var(--font-mono);
  font-size: 13px;
  line-height: 1.7;
}

.body-text {
  color: var(--report-text);
  font-size: 14px;
  line-height: 1.9;
  white-space: pre-line;
}

.indicator-grid {
  display: grid;
  grid-template-columns: repeat(auto-fill, minmax(190px, 1fr));
  gap: 12px;
}

.indicator-cell {
  padding: 12px;
  border: 1px solid var(--report-line-soft);
}

.indicator-cell span {
  color: var(--report-muted);
  font-size: 12px;
}

.indicator-cell strong {
  display: block;
  margin: 4px 0;
  font-size: 15px;
  line-height: 1.5;
  font-variant-numeric: tabular-nums;
}

.indicator-cell p {
  color: var(--report-muted);
  font-size: 12px;
  line-height: 1.6;
}

.stance-positive { color: #22c55e; }
.stance-negative { color: #ef4444; }
.stance-mixed { color: var(--report-gold); }

.revision-title {
  margin-bottom: 8px;
  font-size: 15px;
  font-weight: 700;
}

.change-table {
  width: 100%;
  margin-top: 8px;
  border-collapse: collapse;
  font-size: 13px;
  line-height: 1.6;
}

.change-table th,
.change-table td {
  padding: 8px;
  border-bottom: 1px solid var(--report-line-soft);
  text-align: left;
  vertical-align: top;
}

.change-table th {
  color: var(--report-muted);
  font-weight: 400;
}

.change-table td.num {
  text-align: left;
}

.nowrap {
  white-space: nowrap;
}

.level-list {
  display: grid;
  gap: 8px;
  list-style: none;
}

.level-list li {
  display: grid;
  grid-template-columns: 40px 64px minmax(0, 1fr);
  align-items: baseline;
  gap: 8px;
  font-size: 14px;
}

.level-list strong {
  font-variant-numeric: tabular-nums;
}

.level-list small {
  color: var(--report-muted);
  font-size: 12px;
}

.level-resistance { color: #ef8f80; }
.level-support { color: #6fcf97; }
.level-neckline { color: var(--report-gold); }
.level-target { color: var(--path-ice); }

.plain-list {
  display: grid;
  gap: 6px;
  padding-left: 18px;
  font-size: 13px;
  line-height: 1.7;
}

.plain-list.rules {
  margin-top: 10px;
  color: var(--report-muted);
}

.invalidation-hit {
  margin-top: 8px;
  color: #e07a6d;
  font-size: 13px;
}

.outcome {
  margin-top: 10px;
  font-size: 13px;
  line-height: 1.7;
}

.analysis-details {
  margin-top: 18px;
}

.analysis-details summary {
  cursor: pointer;
  font-size: 16px;
  font-weight: 700;
}

.analysis-details[open] summary {
  margin-bottom: 12px;
}

.revision-reason {
  margin-top: 10px;
  color: var(--report-muted);
}

.footnote {
  margin: 18px 0 8px;
  color: var(--report-muted);
  font-size: 12px;
}

@media (max-width: 1120px) {
  .path-grid,
  .path-hero {
    grid-template-columns: minmax(0, 1fr);
  }
}

@media (max-width: 720px) {
  .pattern-row {
    grid-template-columns: minmax(0, 1fr) 64px 72px;
  }

  .pattern-row > :nth-child(2),
  .pattern-row > :nth-child(3),
  .pattern-row > :nth-child(6) {
    display: none;
  }
}
</style>
