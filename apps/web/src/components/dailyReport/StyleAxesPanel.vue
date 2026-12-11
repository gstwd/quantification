<template>
  <section class="style-panel" aria-labelledby="style-axes-title">
    <div class="style-head">
      <h3 id="style-axes-title">风格对照</h3>
      <span v-if="alignment" class="alignment" :class="`alignment-${alignment}`">
        {{ alignment === 'aligned' ? '两轴一致' : '两轴背离' }}
      </span>
      <span v-else class="alignment">有轴为中性</span>
    </div>
    <p class="style-note">
      分子都在大盘 / 防御一侧。比值 20 日变化超出中性带记为一侧占优（规模轴 ±{{ STYLE_PAIR_META.size.bandPct }}%，
      风险轴 ±{{ STYLE_PAIR_META.risk.bandPct }}%）；两轴同侧为一致，背离时主线常在大盘成长或小盘价值。
    </p>
    <div v-if="loadError" class="style-error">{{ loadError }}</div>

    <div class="style-cards">
    <article v-for="view in views" :key="view.pair_key" class="style-card">
      <header>
        <strong>{{ STYLE_PAIR_META[view.pair_key].label }}</strong>
        <span class="pair-name">
          {{ STYLE_PAIR_META[view.pair_key].numerator }} / {{ STYLE_PAIR_META[view.pair_key].denominator }}
        </span>
        <em :class="`call-${view.call}`">{{ callLabel(view) }}</em>
        <span class="prob">{{ view.call_probability_pct.toFixed(0) }}%</span>
      </header>
      <div class="tri-bar" role="img" :aria-label="triLabel(view)">
        <i class="seg-numerator" :style="{ width: `${view.probabilities.numerator}%` }"></i>
        <i class="seg-neutral" :style="{ width: `${view.probabilities.neutral}%` }"></i>
        <i class="seg-denominator" :style="{ width: `${view.probabilities.denominator}%` }"></i>
      </div>
      <p class="tri-legend">
        <span>{{ STYLE_PAIR_META[view.pair_key].numerator }}占优 {{ view.probabilities.numerator.toFixed(0) }}%</span>
        <span>中性 {{ view.probabilities.neutral.toFixed(0) }}%</span>
        <span>{{ STYLE_PAIR_META[view.pair_key].denominator }}占优 {{ view.probabilities.denominator.toFixed(0) }}%</span>
      </p>
      <StyleRatioChart
        v-if="!loading"
        :points="ratioPoints[view.pair_key] ?? []"
        :as-of="asOf"
        :end-date="endDate"
        :last-ratio="view.last_ratio"
        :band-pct="STYLE_PAIR_META[view.pair_key].bandPct"
        :key-levels="view.key_levels"
      />
      <div v-else class="chart-loading">加载比值...</div>
      <dl>
        <dt>基准比值</dt><dd>{{ view.last_ratio.toFixed(4) }}</dd>
        <dt>确认</dt><dd>{{ view.confirmation }}</dd>
        <dt>失效</dt><dd>{{ view.invalidation }}</dd>
        <template v-if="view.reference_base_rate_pct != null">
          <dt>历史基率</dt>
          <dd>
            同类别 {{ view.reference_base_rate_pct.toFixed(0) }}%
            <template v-if="view.base_rate_deviation_note">· {{ view.base_rate_deviation_note }}</template>
          </dd>
        </template>
        <template v-if="view.change_reason">
          <dt>本版调整</dt><dd>{{ view.change_reason }}</dd>
        </template>
      </dl>
      <details class="structure-block">
        <summary>比值与两条腿的形态分析</summary>
        <p class="body-text">{{ view.technical_analysis }}</p>
        <div class="ratio-patterns">
          <h4>比值形态 <small>比值先于两条腿转向，是最早的切换信号</small></h4>
          <StylePatternList :patterns="view.ratio_patterns" :digits="4" empty-text="比值暂无成形结构" />
        </div>
        <div class="legs">
          <div v-for="leg in sortedLegs(view)" :key="leg.index_code" class="leg-card">
            <div class="leg-head">
              <strong>{{ legName(view.pair_key, leg) }}</strong>
              <span class="leg-code">{{ leg.index_code }}</span>
              <span class="trend" :class="`trend-${leg.trend}`">{{ TREND_LABELS[leg.trend] }}</span>
              <RouterLink class="kline-link" :to="`/indexes/${leg.index_code}`">K 线</RouterLink>
            </div>
            <p class="leg-summary">{{ leg.summary }}</p>
            <StylePatternList :patterns="leg.patterns" />
          </div>
        </div>
      </details>
      <p v-if="scoreFor(view.pair_key)" class="style-outcome" :class="outcomeClass(view.pair_key)">
        {{ outcomeText(view.pair_key) }}
      </p>
    </article>
    </div>
  </section>
</template>

<script setup lang="ts">
/**
 * 风格对照面板：两轴并排展示规模轴（上证50 / 中证1000）与风险轴（红利低波 / 创业板50）的
 * 三分类判断、比值走势与中性带、确认与失效条件和两轴一致性；技术分析、比值形态与两条腿各自的
 * 形态默认折叠，到期后显示结算结果。比值由两条腿日线在前端计算。
 */
import { computed, ref, watch } from 'vue'

import StylePatternList from './StylePatternList.vue'
import StyleRatioChart from './StyleRatioChart.vue'
import { getErrorMessage } from '../../api/client'
import { fetchIndexDailyBars } from '../../api/market_data'
import { demoStyleBars } from '../../demo/personalResearchDemo'
import { shiftDateCn } from '../../utils/date'
import type {
  DailyBar,
  StylePairKey,
  StyleRatioPoint,
  StyleLegView,
  StyleScore,
  StyleView,
} from '../../types/api'

const props = withDefaults(
  defineProps<{
    views: StyleView[]
    asOf: string
    endDate: string
    scores?: StyleScore[] | null
    demo?: boolean
  }>(),
  { scores: null, demo: false },
)

/** 与后端 STYLE_PAIRS 一致的风格对名称与中性带 */
const STYLE_PAIR_META: Record<
  StylePairKey,
  { label: string; numerator: string; denominator: string; numeratorCode: string; denominatorCode: string; bandPct: number }
> = {
  size: {
    label: '规模轴',
    numerator: '上证50',
    denominator: '中证1000',
    numeratorCode: '000016',
    denominatorCode: '000852',
    bandPct: 2.5,
  },
  risk: {
    label: '风险轴',
    numerator: '红利低波',
    denominator: '创业板50',
    numeratorCode: 'H30269',
    denominatorCode: '399673',
    bandPct: 3.5,
  },
}

const loading = ref(false)
const loadError = ref<string | null>(null)
const ratioPoints = ref<Partial<Record<StylePairKey, StyleRatioPoint[]>>>({})

/** 两轴一致性：都非中性且同侧为一致，异侧为背离 */
const alignment = computed<'aligned' | 'diverged' | null>(() => {
  const calls = props.views.map(view => view.call)
  if (calls.length < 2 || calls.some(call => call === 'neutral')) return null
  return new Set(calls).size === 1 ? 'aligned' : 'diverged'
})

/**
 * 按交易日对齐两条腿并计算比值。
 *
 * @param numerator - 分子日线
 * @param denominator - 分母日线
 * @returns 升序比值序列
 */
function toRatio(numerator: DailyBar[], denominator: DailyBar[]): StyleRatioPoint[] {
  const denominatorByDate = new Map(denominator.map(bar => [bar.trade_date, bar.close_price]))
  return numerator
    .map(bar => {
      const den = denominatorByDate.get(bar.trade_date)
      return den && bar.close_price ? { trade_date: bar.trade_date, ratio: bar.close_price / den } : null
    })
    .filter((point): point is StyleRatioPoint => point !== null)
    .sort((a, b) => a.trade_date.localeCompare(b.trade_date))
}

/** 加载各轴两条腿的日线（基准日前约 120 个交易日至路径终点） */
async function loadRatios(): Promise<void> {
  loadError.value = null
  const keys = props.views.map(view => view.pair_key)
  if (props.demo) {
    ratioPoints.value = Object.fromEntries(
      keys.map(key => {
        const meta = STYLE_PAIR_META[key]
        return [key, toRatio(demoStyleBars[meta.numeratorCode] ?? [], demoStyleBars[meta.denominatorCode] ?? [])]
      }),
    )
    return
  }
  loading.value = true
  try {
    const startDate = shiftDateCn(props.asOf, -180)
    const entries = await Promise.all(
      keys.map(async key => {
        const meta = STYLE_PAIR_META[key]
        const [numerator, denominator] = await Promise.all([
          fetchIndexDailyBars(meta.numeratorCode, { startDate, endDate: props.endDate }),
          fetchIndexDailyBars(meta.denominatorCode, { startDate, endDate: props.endDate }),
        ])
        return [key, toRatio(numerator, denominator)] as const
      }),
    )
    ratioPoints.value = Object.fromEntries(entries)
  } catch (error) {
    ratioPoints.value = {}
    loadError.value = getErrorMessage(error, '风格对日线加载失败')
  } finally {
    loading.value = false
  }
}

watch(() => [props.asOf, props.views.map(view => view.pair_key).join(',')], () => void loadRatios(), {
  immediate: true,
})

/**
 * 判断类别中文。
 *
 * @param view - 风格对判断
 * @returns 例如「上证50 占优」
 */
function callLabel(view: StyleView): string {
  const meta = STYLE_PAIR_META[view.pair_key]
  return { numerator: `${meta.numerator}占优`, neutral: '中性', denominator: `${meta.denominator}占优` }[view.call]
}

const TREND_LABELS: Record<StyleLegView['trend'], string> = {
  up: '上升趋势',
  down: '下降趋势',
  sideways: '横盘',
}

/** 两条腿按分子在前排列 */
function sortedLegs(view: StyleView): StyleLegView[] {
  return [...view.legs].sort((a, b) => (a.role === b.role ? 0 : a.role === 'numerator' ? -1 : 1))
}

/** 腿的中文名 */
function legName(key: StylePairKey, leg: StyleLegView): string {
  const meta = STYLE_PAIR_META[key]
  return leg.role === 'numerator' ? meta.numerator : meta.denominator
}

/** 三分类概率条的无障碍描述 */
function triLabel(view: StyleView): string {
  const meta = STYLE_PAIR_META[view.pair_key]
  const p = view.probabilities
  return `${meta.numerator}占优 ${p.numerator}%，中性 ${p.neutral}%，${meta.denominator}占优 ${p.denominator}%`
}

/** 取该轴结算结果 */
function scoreFor(key: StylePairKey): StyleScore | undefined {
  return props.scores?.find(item => item.pair_key === key)
}

/** 结算结果样式 */
function outcomeClass(key: StylePairKey): string {
  const score = scoreFor(key)
  if (!score || score.call_hit == null) return 'pending'
  return score.call_hit ? 'hit' : 'miss'
}

/** 结算结果描述 */
function outcomeText(key: StylePairKey): string {
  const score = scoreFor(key)
  if (!score) return ''
  if (score.change_pct == null || score.realized == null) return '结算：行情缺失，无法计分'
  const meta = STYLE_PAIR_META[key]
  const realized = { numerator: `${meta.numerator}占优`, neutral: '中性', denominator: `${meta.denominator}占优` }[
    score.realized
  ]
  const change = `${score.change_pct >= 0 ? '+' : ''}${score.change_pct.toFixed(2)}%`
  return `结算：比值 ${change}，实际${realized} · ${score.call_hit ? '命中' : '未命中'}`
}
</script>

<style scoped>
.style-panel {
  padding: 16px 18px;
  border: 1px solid var(--report-line);
  background: #101a2b;
}

.style-head {
  display: flex;
  align-items: center;
  justify-content: space-between;
  gap: 12px;
}

.style-head h3 {
  font-size: 16px;
  letter-spacing: 0.04em;
}

.alignment {
  padding: 2px 8px;
  border: 1px solid var(--report-line);
  color: var(--report-muted);
  font-size: 12px;
}

.alignment-aligned {
  border-color: rgba(213, 166, 74, 0.6);
  color: var(--report-gold);
}

.alignment-diverged {
  border-color: rgba(126, 181, 255, 0.6);
  color: #7eb5ff;
}

.style-note {
  margin: 8px 0 4px;
  color: var(--report-muted);
  font-size: 12px;
  line-height: 1.6;
}

.style-error {
  margin: 8px 0;
  color: #e07a6d;
  font-size: 11px;
}

.style-cards {
  display: grid;
  grid-template-columns: repeat(auto-fit, minmax(440px, 1fr));
  gap: 18px;
  margin-top: 12px;
}

.style-card {
  min-width: 0;
  padding: 14px 16px;
  border: 1px solid var(--report-line-soft);
}

.style-card header {
  display: flex;
  flex-wrap: wrap;
  align-items: baseline;
  gap: 10px;
}

.style-card header strong {
  font-size: 15px;
}

.pair-name {
  color: var(--report-muted);
  font-size: 13px;
}

.style-card em {
  font-style: normal;
  font-size: 14px;
  font-weight: 700;
}

.call-numerator { color: var(--report-gold); }
.call-neutral { color: var(--report-muted); }
.call-denominator { color: #7eb5ff; }

.prob {
  margin-left: auto;
  font-family: var(--report-display);
  font-size: 24px;
  font-weight: 700;
}

.tri-bar {
  display: flex;
  height: 6px;
  margin: 8px 0 4px;
  background: var(--report-line-soft);
}

.tri-bar i {
  display: block;
  height: 100%;
}

.seg-numerator { background: var(--report-gold); }
.seg-neutral { background: #64748b; }
.seg-denominator { background: #7eb5ff; }

.tri-legend {
  display: flex;
  flex-wrap: wrap;
  justify-content: space-between;
  gap: 6px 12px;
  margin-bottom: 6px;
  color: var(--report-muted);
  font-size: 12px;
}

.chart-loading {
  display: grid;
  place-items: center;
  height: 120px;
  color: var(--report-muted);
  font-size: 11px;
}

.body-text {
  margin-top: 6px;
  color: var(--report-text);
  font-size: 13px;
  line-height: 1.85;
  white-space: pre-line;
}

.style-card dl {
  display: grid;
  grid-template-columns: 64px minmax(0, 1fr);
  gap: 6px 10px;
  margin-top: 8px;
  font-size: 13px;
  line-height: 1.6;
}

.style-card dt {
  color: var(--report-muted);
}

.style-card dd {
  margin: 0;
}

.structure-block {
  margin-top: 12px;
  border-top: 1px solid var(--report-line-soft);
}

.structure-block summary {
  padding-top: 10px;
  color: var(--report-muted);
  font-size: 13px;
  cursor: pointer;
}

.structure-block[open] {
  display: grid;
  gap: 10px;
}

.structure-block h4 {
  color: var(--report-muted);
  font-size: 13px;
  font-weight: 600;
}

.structure-block h4 small {
  margin-left: 6px;
  font-size: 12px;
  font-weight: 400;
}

.legs {
  display: grid;
  grid-template-columns: repeat(auto-fit, minmax(200px, 1fr));
  gap: 10px;
}

.leg-card {
  padding: 8px 10px;
  border: 1px solid var(--report-line-soft);
}

.leg-head {
  display: flex;
  flex-wrap: wrap;
  align-items: baseline;
  gap: 8px;
  font-size: 14px;
}

.leg-code {
  color: var(--report-muted);
  font-size: 12px;
}

.trend {
  font-size: 12px;
}

.trend-up { color: #22c55e; }
.trend-down { color: #ef4444; }
.trend-sideways { color: var(--report-muted); }

.kline-link {
  margin-left: auto;
  color: #7eb5ff;
  font-size: 12px;
}

.leg-summary {
  margin: 4px 0;
  color: var(--report-text);
  font-size: 13px;
  line-height: 1.75;
}

.style-outcome {
  margin-top: 8px;
  font-size: 13px;
}

.style-outcome.hit { color: #22c55e; }
.style-outcome.miss { color: #ef4444; }
.style-outcome.pending { color: var(--report-muted); }
</style>
