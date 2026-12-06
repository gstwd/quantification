<template>
  <section class="path-shell" aria-labelledby="path-forecast-title">
    <div class="demo-strip">
      <span class="demo-mark">{{ demo ? '演示数据' : '研究记录' }}</span>
      <span>数据截止 {{ forecast.data_cutoff }} · 未来 20 个交易日情景路径 · 纯技术分析</span>
      <span class="forecast-id">{{ forecast.forecast_id }}</span>
    </div>

    <header class="path-hero">
      <div class="date-block">
        <span>{{ monthDay(forecast.as_of_trade_date) }}</span>
        <small>基准收盘 {{ forecast.last_close.toFixed(2) }}</small>
        <i></i>
        <span>{{ monthDay(targetEndDate) }}</span>
        <small>路径终点</small>
      </div>
      <div class="thesis">
        <p class="kicker">{{ indexName }} · 未来一个月情景路径</p>
        <h2 id="path-forecast-title">{{ forecast.verdict_title }}</h2>
        <p>{{ forecast.verdict }}</p>
      </div>
      <div class="conviction">
        <span>基准情景</span>
        <strong>{{ baseScenario?.probability_pct.toFixed(0) ?? '—' }}<small>%</small></strong>
        <em :class="`direction-${baseScenario?.direction ?? 'neutral'}`">{{ baseScenario?.label ?? '—' }}</em>
        <p>
          方向汇总：{{ directionLabel(forecast.direction) }}
          {{ forecast.direction_probability_pct.toFixed(0) }}%
        </p>
        <p v-if="forecast.reference_base_rate_pct != null" class="muted-line">
          上证一个月同方向历史基率 {{ forecast.reference_base_rate_pct.toFixed(0) }}%
          <span v-if="forecast.base_rate_deviation_note">· {{ forecast.base_rate_deviation_note }}</span>
        </p>
        <p class="muted-line">判断链：{{ actionLabel(forecast.revision_action) }}</p>
      </div>
    </header>

    <section class="panel chart-panel">
      <div class="panel-head">
        <h3>模拟路径</h3>
        <span class="pattern-tag" :class="`pattern-${forecast.pattern_state.status}`">
          {{ forecast.pattern_state.name }} · {{ patternStatusLabel(forecast.pattern_state.status) }}
        </span>
      </div>
      <div v-if="chartLoading" class="panel-state"><div class="loading-spinner"></div>加载日线与历史路径...</div>
      <div v-else-if="chartError" class="panel-state error">{{ chartError }}</div>
      <ScenarioPathChart v-else :forecast="forecast" :bars="bars" :history="history" />
    </section>

    <div class="path-grid">
      <div class="main-column">
        <section class="panel">
          <h3>A. 形态与技术面</h3>
          <p class="structure">{{ forecast.pattern_state.structure }}</p>
          <p class="body-text">{{ forecast.pattern_state.description }}</p>
          <div v-if="sortedPatterns.length" class="pattern-list">
            <article
              v-for="pattern in sortedPatterns"
              :key="pattern.key"
              class="pattern-card"
              :class="{ primary: pattern.key === forecast.pattern_state.primary_pattern_key }"
            >
              <header>
                <strong>{{ pattern.name }}</strong>
                <span class="pattern-chip">{{ timeframeLabel(pattern.timeframe) }}</span>
                <span class="pattern-chip">{{ categoryLabel(pattern.category) }}</span>
                <em :class="`direction-${pattern.bias}`">{{ directionLabel(pattern.bias) }}</em>
                <span class="pattern-tag" :class="`pattern-${pattern.status}`">{{ patternStatusLabel(pattern.status) }}</span>
              </header>
              <p class="structure">{{ pattern.structure }}</p>
              <dl>
                <dt>前置趋势</dt><dd>{{ trendLabel(pattern.prior_trend) }}（{{ monthDay(pattern.start_date) }} 起）</dd>
                <dt>确认价位</dt>
                <dd>
                  {{ pattern.trigger_level }}
                  <template v-if="pattern.target_price != null">· 测算目标 {{ pattern.target_price }}</template>
                </dd>
                <dt>量能</dt><dd>{{ pattern.volume_check }}</dd>
                <dt>失败含义</dt><dd>{{ pattern.failure_implication }}</dd>
              </dl>
            </article>
          </div>
          <p class="body-text analysis">{{ forecast.technical_analysis }}</p>
        </section>

        <section class="panel">
          <h3>B. 情景与路径锚点</h3>
          <article
            v-for="scenario in forecast.scenarios"
            :key="scenario.key"
            class="scenario-card"
            :class="{ base: scenario.key === forecast.base_scenario_key }"
          >
            <header>
              <strong>{{ scenario.label }}</strong>
              <em :class="`direction-${scenario.direction}`">{{ directionLabel(scenario.direction) }}</em>
              <span class="prob">{{ scenario.probability_pct.toFixed(0) }}%</span>
            </header>
            <div class="prob-bar"><i :style="{ width: `${scenario.probability_pct}%` }" :class="`bar-${scenario.direction}`"></i></div>
            <p class="body-text">{{ scenario.summary }}</p>
            <p class="anchors">{{ scenario.expected_path }}</p>
            <p v-if="scenario.pattern_keys.length" class="muted-line">
              依据形态：{{ scenario.pattern_keys.map(patternLabel).join('、') }}
            </p>
            <dl>
              <dt>确认</dt><dd>{{ scenario.confirmation }}</dd>
              <dt>失效</dt><dd>{{ scenario.invalidation }}</dd>
              <dt>终点</dt><dd>{{ endPoint(scenario.path_points) }}</dd>
            </dl>
          </article>
        </section>

        <section class="panel">
          <h3>C. 技术指标</h3>
          <div class="indicator-grid">
            <div v-for="item in forecast.indicators" :key="item.key" class="indicator-cell">
              <span>{{ item.label }}</span>
              <strong :class="`stance-${item.stance}`">{{ item.display_value }}</strong>
              <p>{{ item.note }}</p>
            </div>
          </div>
        </section>

        <section class="panel">
          <h3>D. 本版调整</h3>
          <p class="revision-title">{{ forecast.revision_title }}</p>
          <p class="body-text">{{ forecast.revision_reason }}</p>
          <table v-if="forecast.probability_changes.length" class="change-table">
            <thead><tr><th>情景</th><th>上一版</th><th>本版</th><th>技术理由</th></tr></thead>
            <tbody>
              <tr v-for="change in forecast.probability_changes" :key="change.scenario_key">
                <td>{{ scenarioLabel(change.scenario_key) }}</td>
                <td>{{ change.from_pct == null ? '新增' : `${change.from_pct.toFixed(0)}%` }}</td>
                <td>{{ change.to_pct.toFixed(0) }}%</td>
                <td>{{ change.reason }}</td>
              </tr>
            </tbody>
          </table>
          <p v-else class="muted-line">本版没有概率调整。</p>
        </section>

        <StyleAxesPanel
          v-if="styleViews.length"
          :views="styleViews"
          :as-of="forecast.as_of_trade_date"
          :end-date="targetEndDate"
          :scores="outcome?.style_scores ?? null"
          :demo="demo"
        />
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

        <section class="panel">
          <details>
            <summary>经验卡数据快照（{{ triggeredCount }}/{{ forecast.experience_snapshots.length }} 触发，不参与调整）</summary>
            <ul class="experience-list">
              <li v-for="item in forecast.experience_snapshots" :key="item.experience_id">
                <strong>{{ item.title }}</strong>
                <span>{{ maturityLabel(item.maturity) }} · {{ item.triggered ? '已触发' : '未触发' }}</span>
                <p>{{ item.note }}</p>
              </li>
            </ul>
            <p v-if="!forecast.experience_snapshots.length" class="muted-line">暂无未退休经验卡。</p>
          </details>
        </section>
      </aside>
    </div>

    <ForecastScorecard :demo="demo" />

    <p class="footnote">
      本预测只用价格、成交和技术指标推演，不构成投资建议；模拟路径用于对照判断演变，不代表点位承诺。
    </p>
  </section>
</template>

<script setup lang="ts">
/**
 * 情景路径预测视图（market_forecast_v2）：围绕未来 20 个交易日的模拟路径图，
 * 展示形态（按级别列出反转 / 持续 / 待突破结构）、情景锚点、技术指标、概率调整、规模轴与风险轴
 * 风格对照、关键价位与结算；经验卡只作数据快照。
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
  ExperienceMaturity,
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
const baseScenario = computed(() =>
  props.forecast.scenarios.find(item => item.key === props.forecast.base_scenario_key),
)
const sortedLevels = computed<ScenarioKeyLevel[]>(() =>
  [...props.forecast.key_levels].sort((a, b) => b.price - a.price),
)
/** 形态按级别从大到小排列：先看中期结构，再看其中的短期结构 */
const sortedPatterns = computed<ChartPattern[]>(() => {
  const order: Record<ChartPatternTimeframe, number> = { major: 0, intermediate: 1, short: 2 }
  return [...props.forecast.patterns].sort((a, b) => order[a.timeframe] - order[b.timeframe])
})
const outcome = computed(() => props.outcomes[0] ?? null)
/** 风格对判断；存量预测没有该字段 */
const styleViews = computed(() => props.forecast.style_views ?? [])
const invalidation = computed(() => props.invalidations[0] ?? null)
const triggeredCount = computed(() => props.forecast.experience_snapshots.filter(item => item.triggered).length)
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

/** 形态键转名称 */
function patternLabel(key: string): string {
  return props.forecast.patterns.find(item => item.key === key)?.name ?? key
}

/** 关键价位类型中文 */
function levelKindLabel(kind: ScenarioKeyLevel['kind']): string {
  return { resistance: '压力', support: '支撑', neckline: '颈线', target: '目标' }[kind]
}

/** 经验成熟度中文 */
function maturityLabel(maturity: ExperienceMaturity): string {
  return { observing: '观察中', candidate: '候选', validated: '已验证' }[maturity]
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
  font-size: 10px;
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
  grid-template-columns: 132px minmax(0, 1fr) 220px;
  gap: 30px;
  padding: 30px 0 26px;
  border-bottom: 1px solid var(--report-line);
}

.date-block {
  display: grid;
  align-content: start;
  padding-right: 20px;
  border-right: 1px solid var(--report-line);
}

.date-block span {
  font-family: var(--report-display);
  font-size: 26px;
  font-weight: 700;
}

.date-block small {
  margin-top: 2px;
  color: var(--report-muted);
  font-size: 9px;
}

.date-block i {
  width: 1px;
  height: 22px;
  margin: 10px 0 10px 11px;
  background: var(--report-gold);
}

.kicker {
  margin-bottom: 8px;
  color: var(--path-ice);
  font-size: 10px;
  font-weight: 700;
  letter-spacing: 0.1em;
}

.thesis h2 {
  font-family: var(--report-display);
  font-size: clamp(24px, 2.6vw, 38px);
  line-height: 1.32;
}

.thesis > p:last-child {
  margin-top: 12px;
  color: var(--report-muted);
  font-size: 13px;
  line-height: 1.8;
}

.conviction {
  display: grid;
  align-content: start;
  gap: 4px;
  padding: 16px;
  border: 1px solid var(--report-line);
  background: var(--path-panel);
}

.conviction > span {
  color: var(--report-muted);
  font-size: 10px;
}

.conviction strong {
  font-family: var(--report-display);
  font-size: 44px;
  line-height: 1;
}

.conviction strong small {
  font-size: 18px;
}

.conviction em,
.scenario-card em {
  font-style: normal;
  font-size: 12px;
  font-weight: 700;
}

.conviction p {
  font-size: 11px;
}

.direction-bullish { color: #22c55e; }
.direction-neutral { color: var(--report-gold); }
.direction-bearish { color: #ef4444; }

.muted-line {
  color: var(--report-muted);
  font-size: 10px;
  line-height: 1.6;
}

.panel {
  padding: 16px 18px;
  border: 1px solid var(--report-line);
  background: var(--path-panel);
}

.panel h3 {
  margin-bottom: 10px;
  font-size: 13px;
  letter-spacing: 0.04em;
}

.chart-panel {
  margin-top: 18px;
}

.panel-head {
  display: flex;
  align-items: center;
  justify-content: space-between;
  gap: 12px;
  margin-bottom: 6px;
}

.panel-head h3 {
  margin-bottom: 0;
}

.pattern-tag {
  padding: 2px 8px;
  border: 1px solid var(--report-line);
  font-size: 11px;
}

.pattern-forming { color: var(--report-gold); border-color: rgba(213, 166, 74, 0.5); }
.pattern-confirmed { color: #22c55e; border-color: rgba(34, 197, 94, 0.5); }
.pattern-failed { color: #ef4444; border-color: rgba(239, 68, 68, 0.5); }
.pattern-none { color: var(--report-muted); }

.pattern-list {
  display: grid;
  gap: 10px;
  margin: 12px 0;
}

.pattern-card {
  padding: 10px 12px;
  border: 1px solid var(--report-line);
  border-left-width: 3px;
}

.pattern-card.primary {
  border-left-color: var(--report-gold);
}

.pattern-card header {
  display: flex;
  flex-wrap: wrap;
  align-items: center;
  gap: 8px;
  margin-bottom: 6px;
}

.pattern-card em {
  font-style: normal;
  font-size: 11px;
}

.pattern-chip {
  padding: 1px 6px;
  border: 1px solid rgba(126, 181, 255, 0.4);
  color: var(--path-ice);
  font-size: 11px;
}

.pattern-card dl {
  display: grid;
  grid-template-columns: 64px minmax(0, 1fr);
  gap: 4px 10px;
  margin: 0;
  font-size: 12px;
}

.pattern-card dt {
  color: var(--report-muted);
}

.pattern-card dd {
  margin: 0;
}

.panel-state {
  display: flex;
  align-items: center;
  justify-content: center;
  gap: 10px;
  height: 240px;
  color: var(--report-muted);
  font-size: 12px;
}

.panel-state.error {
  color: #e07a6d;
}

.path-grid {
  display: grid;
  grid-template-columns: minmax(0, 1fr) 340px;
  gap: 18px;
  margin: 18px 0;
}

.main-column,
.rail {
  display: grid;
  align-content: start;
  gap: 18px;
}

.structure {
  margin-bottom: 8px;
  color: var(--report-gold);
  font-family: var(--font-mono);
  font-size: 12px;
}

.body-text {
  color: var(--report-text);
  font-size: 12px;
  line-height: 1.8;
  white-space: pre-line;
}

.analysis {
  margin-top: 10px;
  color: var(--report-muted);
}

.scenario-card {
  padding: 12px 0;
  border-top: 1px solid var(--report-line-soft);
}

.scenario-card:first-of-type {
  border-top: 0;
  padding-top: 0;
}

.scenario-card.base header strong::after {
  content: '基准';
  margin-left: 6px;
  padding: 0 4px;
  border: 1px solid var(--report-gold);
  color: var(--report-gold);
  font-size: 9px;
  font-weight: 400;
}

.scenario-card header {
  display: flex;
  align-items: baseline;
  gap: 10px;
}

.scenario-card .prob {
  margin-left: auto;
  font-family: var(--report-display);
  font-size: 20px;
  font-weight: 700;
}

.prob-bar {
  height: 4px;
  margin: 6px 0 8px;
  background: var(--report-line-soft);
}

.prob-bar i {
  display: block;
  height: 100%;
}

.bar-bullish { background: #22c55e; }
.bar-neutral { background: var(--report-gold); }
.bar-bearish { background: #ef4444; }

.anchors {
  margin: 6px 0;
  color: var(--path-ice);
  font-family: var(--font-mono);
  font-size: 11px;
}

.scenario-card dl {
  display: grid;
  grid-template-columns: 36px minmax(0, 1fr);
  gap: 3px 8px;
  font-size: 11px;
}

.scenario-card dt {
  color: var(--report-muted);
}

.indicator-grid {
  display: grid;
  grid-template-columns: repeat(auto-fill, minmax(150px, 1fr));
  gap: 10px;
}

.indicator-cell {
  padding: 10px;
  border: 1px solid var(--report-line-soft);
}

.indicator-cell span {
  color: var(--report-muted);
  font-size: 10px;
}

.indicator-cell strong {
  display: block;
  margin: 3px 0;
  font-size: 15px;
  font-variant-numeric: tabular-nums;
}

.indicator-cell p {
  color: var(--report-muted);
  font-size: 10px;
  line-height: 1.5;
}

.stance-positive { color: #22c55e; }
.stance-negative { color: #ef4444; }
.stance-mixed { color: var(--report-gold); }

.revision-title {
  margin-bottom: 6px;
  font-size: 13px;
  font-weight: 700;
}

.change-table {
  width: 100%;
  margin-top: 10px;
  border-collapse: collapse;
  font-size: 11px;
}

.change-table th,
.change-table td {
  padding: 6px 8px;
  border-bottom: 1px solid var(--report-line-soft);
  text-align: left;
  vertical-align: top;
}

.change-table th {
  color: var(--report-muted);
  font-weight: 400;
}

.level-list {
  display: grid;
  gap: 6px;
  list-style: none;
}

.level-list li {
  display: grid;
  grid-template-columns: 40px 64px minmax(0, 1fr);
  align-items: baseline;
  gap: 8px;
  font-size: 12px;
}

.level-list strong {
  font-variant-numeric: tabular-nums;
}

.level-list small {
  color: var(--report-muted);
  font-size: 10px;
}

.level-resistance { color: #ef8f80; }
.level-support { color: #6fcf97; }
.level-neckline { color: var(--report-gold); }
.level-target { color: var(--path-ice); }

.plain-list {
  display: grid;
  gap: 4px;
  padding-left: 16px;
  font-size: 11px;
  line-height: 1.6;
}

.plain-list.rules {
  margin-top: 8px;
  color: var(--report-muted);
}

.invalidation-hit {
  margin-top: 6px;
  color: #e07a6d;
  font-size: 11px;
}

.outcome {
  margin-top: 10px;
  font-size: 11px;
  line-height: 1.7;
}

details summary {
  cursor: pointer;
  font-size: 12px;
}

.experience-list {
  display: grid;
  gap: 8px;
  margin-top: 10px;
  list-style: none;
  font-size: 11px;
}

.experience-list span {
  margin-left: 6px;
  color: var(--report-muted);
}

.experience-list p {
  color: var(--report-muted);
  line-height: 1.5;
}

.footnote {
  margin: 18px 0 8px;
  color: var(--report-muted);
  font-size: 10px;
}

@media (max-width: 1120px) {
  .path-grid {
    grid-template-columns: minmax(0, 1fr);
  }
}

@media (max-width: 820px) {
  .path-hero {
    grid-template-columns: minmax(0, 1fr);
    gap: 16px;
  }

  .date-block {
    border-right: 0;
  }
}
</style>
