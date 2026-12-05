<template>
  <div class="page">
    <div v-if="loading" class="loading">加载中...</div>
    <template v-else>
      <div class="page-header">
        <div class="header-main">
          <RouterLink to="/indexes" class="back-link">← 返回指数列表</RouterLink>
          <h1 class="page-title">{{ indexName }}</h1>
          <span class="code-badge">{{ indexCode }}</span>
        </div>
        <div class="stat-row">
          <div v-if="latestBar" class="stat-item">
            <span class="stat-label">最新收盘</span>
            <span class="stat-value">{{ latestBar.close_price?.toFixed(2) ?? '—' }}</span>
            <span class="stat-sub" :class="changePctClass">
              {{ formatPct(latestBar.change_pct) }}
            </span>
          </div>
          <div v-if="latestValuation" class="stat-item">
            <span class="stat-label">PE(TTM) <HelpTip :text="mktHelp('pe')" /></span>
            <span class="stat-value">{{ latestValuation.pe?.toFixed(1) ?? '—' }}</span>
            <span class="stat-sub">分位 {{ pctText(latestValuation.pe_percentile, 0) }}</span>
          </div>
          <div v-if="latestValuation" class="stat-item">
            <span class="stat-label">PB <HelpTip :text="mktHelp('pb')" /></span>
            <span class="stat-value">{{ latestValuation.pb?.toFixed(2) ?? '—' }}</span>
            <span class="stat-sub">分位 {{ pctText(latestValuation.pb_percentile, 0) }}</span>
          </div>
          <!-- 当前各数据源均未提供股息率，有值时才展示 -->
          <div v-if="latestValuation && latestValuation.dividend_yield != null" class="stat-item">
            <span class="stat-label">股息率 <HelpTip :text="mktHelp('dividend_yield')" /></span>
            <span class="stat-value">{{ pctText(latestValuation.dividend_yield, 2) }}</span>
          </div>
        </div>
        <div v-if="freshnessMsg" class="freshness" :class="{ stale: isStale }">
          {{ freshnessMsg }}
          <span v-if="isStale" class="stale-badge">数据滞后</span>
        </div>
        <div v-if="noDataMsg" class="no-valuation">{{ noDataMsg }}</div>
      </div>

      <div class="chart-card">
        <div class="card-header">
          <span class="card-title">K 线图</span>
          <span v-if="rangeError" class="range-error">{{ rangeError }}</span>
          <div class="range-controls">
            <button
              v-for="preset in rangePresets"
              :key="preset.label"
              class="range-btn"
              :class="{ active: activePreset === preset.label }"
              @click="applyPreset(preset)"
            >{{ preset.label }}</button>
            <span class="range-sep">|</span>
            <input type="date" class="date-input" v-model="barStartDate" :min="dateRange.min_date ?? undefined" :max="dateRange.max_date ?? undefined" />
            <span class="range-tilde">~</span>
            <input type="date" class="date-input" v-model="barEndDate" :min="dateRange.min_date ?? undefined" :max="dateRange.max_date ?? undefined" />
            <button class="range-btn" @click="applyCustomRange">查询</button>
          </div>
        </div>
        <div class="overlay-bar">
          <span class="overlay-title">指标</span>
          <IndicatorPicker :specs="factorSpecs" :specs-error="specsError" @add="addItem" />
          <span class="text-muted">
            可叠加到 K 线或作为副图并列；点击指标名称或 ◎ 开关该指标在 K 线上的标注（可同时打开多个，星标默认项自动打开），悬浮时间线全图同步
          </span>
          <span v-if="focusLoading" class="text-muted">标注计算中...</span>
          <span v-else-if="focusError" class="range-error">
            {{ focusError }}
            <button class="retry-btn" @click="retryFocus()">重试</button>
          </span>
        </div>
        <div v-if="barsError && bars.length > 0" class="inline-error">
          本次加载失败，仍显示上一次数据
          <button class="retry-btn" @click="loadBars()">重试</button>
        </div>
        <div v-if="barsLoading && bars.length === 0" class="chart-placeholder">加载中...</div>
        <div v-else-if="barsError && bars.length === 0" class="chart-placeholder">
          行情数据加载失败
          <br />
          <button class="retry-btn" @click="loadBars()">重试</button>
        </div>
        <div v-else-if="bars.length === 0" class="chart-placeholder">
          暂无行情数据，请到<router-link to="/data-management">数据管理页</router-link>执行同步
        </div>
        <IndexMultiPaneChart
          v-else
          :bars="bars"
          :items="itemViews"
          :main-extras="NO_EXTRAS"
          :focus-uids="focusUids"
          :focus-extras="focusExtras"
          @remove="removeItem"
          @toggle="togglePlacement"
          @edit="editingUid = $event"
          @retry="retryItem"
          @move="moveItem"
          @focus="toggleAnnotation"
        />
        <IndicatorParamsDialog
          v-if="editingItem"
          :title="editingTitle"
          :spec="specMap.get(editingItem.factorId)"
          :params="editingItem.params"
          :locked="lockedParamNames(editingItem, specMap.get(editingItem.factorId))"
          @save="saveParams"
          @close="editingUid = null"
        />
      </div>

      <div class="chart-card">
        <div class="card-header">
          <span class="card-title">PE / PB 历史分位</span>
          <div class="range-controls">
            <button
              v-for="preset in rangePresets"
              :key="'v-' + preset.label"
              class="range-btn"
              :class="{ active: valuationActivePreset === preset.label }"
              @click="applyValuationPreset(preset)"
            >{{ preset.label }}</button>
          </div>
        </div>
        <div v-if="valuationError && valuation.length > 0" class="inline-error">
          本次加载失败，仍显示上一次数据
          <button class="retry-btn" @click="loadValuation(currentValuationRange)">重试</button>
        </div>
        <div v-if="valuationLoading && valuation.length === 0" class="chart-placeholder">加载中...</div>
        <div v-else-if="valuationError && valuation.length === 0" class="chart-placeholder">
          估值数据加载失败
          <br />
          <button class="retry-btn" @click="loadValuation(currentValuationRange)">重试</button>
        </div>
        <div v-else-if="valuation.length === 0" class="chart-placeholder">
          暂无估值数据：部分指数上游不提供估值；可到<router-link to="/data-management">数据管理页</router-link>执行同步
        </div>
        <div v-else ref="valuationChartEl" class="chart-container"></div>
      </div>

      <IndexConstituentPanel :index-code="indexCode" />
    </template>
  </div>
</template>

<script setup lang="ts">
import { computed, onMounted, ref, watch } from 'vue'
import { RouterLink, useRoute, useRouter } from 'vue-router'

import {
  fetchIndexDailyBars,
  fetchIndexDateRange,
  fetchIndexSummaries,
  fetchIndexValuation,
  fetchPreviousTradingDay,
} from '../api/market_data'
import { fetchFactorSpecs, fetchFactorTimeSeries } from '../api/factors'
import { getErrorMessage } from '../api/client'
import type {
  DailyBar,
  DateRange,
  FactorParameterValue,
  FactorRow,
  FactorSpec,
  IndexSummary,
  IndexValuation,
} from '../types/api'
import HelpTip from '../components/HelpTip.vue'
import IndexConstituentPanel from '../components/market/IndexConstituentPanel.vue'
import IndexMultiPaneChart from '../components/market/IndexMultiPaneChart.vue'
import IndicatorParamsDialog from '../components/market/IndicatorParamsDialog.vue'
import IndicatorPicker from '../components/market/IndicatorPicker.vue'
import { emptyParts } from '../utils/chartAnnotations'
import { getIndicator } from '../utils/indicatorDescriptions'
import { shiftDateCn, todayCn } from '../utils/date'
import { useAnnotationFocus } from '../composables/useAnnotationFocus'
import { useChart } from '../composables/useChart'
import type { PresetParams } from '../utils/factorPresets'
import { buildIndicatorContext } from '../utils/indicatorSeries'
import {
  canTogglePlacement,
  decodeItems,
  defaultItems,
  defaultPlacement,
  encodeItems,
  lockedParamNames,
  nextItemUid,
  resolveItemDef,
  type ChartItemView,
  type IndexChartItem,
} from '../utils/indexChartItems'

/** 获取指标描述的快捷方法 */
function mktHelp(key: string): string {
  return getIndicator('market_data', key)?.description ?? ''
}

const props = defineProps<{ indexCode: string }>()

const route = useRoute()
const router = useRouter()

const bars = ref<DailyBar[]>([])
const valuation = ref<IndexValuation[]>([])
const barsLoading = ref(false)
const valuationLoading = ref(false)
const barsError = ref(false)
const valuationError = ref(false)
const loading = ref(true)
const indexName = ref(props.indexCode)

const valuationChartEl = ref<HTMLElement | null>(null)
/** 图表实例由 useChart 管理：容器重建时重新初始化，尺寸变化自动 resize，卸载时释放 */
const valuationChart = useChart(valuationChartEl)

/** 页头最新快照（独立于图表区间，一次性拉取后保持不变） */
const snapshot = ref<IndexSummary | null>(null)
/** 前一交易日（来自交易日历，用于数据新鲜度判断） */
const prevTradingDay = ref<string | null>(null)

/** 最新收盘（来自独立快照，不随图表区间变化） */
const latestBar = computed(() =>
  snapshot.value
    ? { close_price: snapshot.value.close_price, change_pct: snapshot.value.change_pct }
    : null,
)

/** 最新估值（来自独立快照，不随图表区间变化）；没有估值日期即视为无估值数据 */
const latestValuation = computed(() =>
  snapshot.value && snapshot.value.valuation_date
    ? {
        pe: snapshot.value.pe,
        pe_percentile: snapshot.value.pe_percentile,
        pb: snapshot.value.pb,
        pb_percentile: snapshot.value.pb_percentile,
        dividend_yield: snapshot.value.dividend_yield,
      }
    : null,
)

const changePctClass = computed(() => {
  const pct = latestBar.value?.change_pct
  if (pct === null || pct === undefined) return ''
  return pct >= 0 ? 'text-rise' : 'text-fall'
})

/** 页头数据缺失提示：完全无数据 / 有行情无估值 / 正常时不显示 */
const noDataMsg = computed(() => {
  if (!latestBar.value && !latestValuation.value) return '暂无数据'
  if (!latestValuation.value) return '暂无估值数据'
  return ''
})

/** 数据新鲜度提示文案（行情/估值各自的数据截至日期） */
const freshnessMsg = computed(() => {
  const s = snapshot.value
  if (!s) return ''
  const parts: string[] = []
  if (s.bar_date) parts.push(`行情截至 ${s.bar_date}`)
  if (s.valuation_date) parts.push(`估值截至 ${s.valuation_date}`)
  return parts.join(' · ')
})

/** 是否数据滞后：任一数据日期早于前一交易日 */
const isStale = computed(() => {
  if (!prevTradingDay.value) return false
  const dates = [snapshot.value?.bar_date, snapshot.value?.valuation_date].filter((d): d is string => !!d)
  return dates.length > 0 && dates.some(d => d < prevTradingDay.value!)
})

/** 日期范围元数据 */
const dateRange = ref<DateRange>({ min_date: null, max_date: null })

/** K 线日期选择器 */
const barStartDate = ref('')
const barEndDate = ref('')
const activePreset = ref('近半年')
/** 自定义区间校验错误 */
const rangeError = ref('')

/** 因子模板元数据（指标选择与参数表单使用；加载失败时只能添加成交量与专属指标） */
const factorSpecs = ref<FactorSpec[]>([])
const specsError = ref('')
/** K 线图展示项（同步到 URL query 的 ind；无 ind 时取成交量 + 因子中心星标因子） */
const chartItems = ref<IndexChartItem[]>(defaultItems())

/** 展示项的数据与加载状态 */
interface ItemData {
  series: Record<string, FactorRow[]>
  loading: boolean
  error: string
}
const itemData = ref<Record<string, ItemData>>({})
/** 正在编辑参数的展示项 */
const editingUid = ref<string | null>(null)
/** 每个展示项最近一次请求的序号，丢弃过期响应 */
const itemTokens = new Map<string, number>()
/** 时间序列请求去重缓存：相同指数、区间、模板与参数只请求一次 */
const seriesCache = new Map<string, Promise<FactorRow[]>>()

/** 估值图快捷切换 */
const valuationActivePreset = ref('近半年')

/** 快捷按钮配置 */
const rangePresets = [
  { label: '近30日', days: 30 },
  { label: '近60日', days: 60 },
  { label: '近半年', days: 180 },
  { label: '近1年', days: 365 },
  { label: '全部', days: 0 },
]

/** 当前估值区间参数（由激活的快捷预设推导，供重试复用） */
const currentValuationRange = computed(() => {
  const preset = rangePresets.find(p => p.label === valuationActivePreset.value)
  return calcRange(preset?.days ?? 180)
})

/** 百分数文本：空值显示 —，不拼接 % */
function pctText(value: number | null | undefined, digits: number): string {
  return value === null || value === undefined ? '—' : `${value.toFixed(digits)}%`
}

/** 格式化涨跌幅文本 */
function formatPct(pct: number | null | undefined): string {
  if (pct === null || pct === undefined) return '—'
  return (pct >= 0 ? '+' : '') + pct.toFixed(2) + '%'
}

/** 计算日期范围 */
function calcRange(days: number): { startDate?: string; endDate?: string; limit?: number } {
  if (days === 0) {
    if (dateRange.value.min_date && dateRange.value.max_date) {
      return { startDate: dateRange.value.min_date, endDate: dateRange.value.max_date }
    }
    return { limit: 2000 }
  }
  // 业务日期统一按北京时间计算，与行业详情页的「近 N 日」口径一致（自然日）
  const end = todayCn()
  return { startDate: shiftDateCn(end, -days), endDate: end }
}

/** 将当前选择同步到 URL query，便于分享与刷新恢复 */
function syncRangeQuery() {
  const query: Record<string, string> = {}
  if (activePreset.value) {
    query.preset = activePreset.value
  } else {
    if (barStartDate.value) query.start = barStartDate.value
    if (barEndDate.value) query.end = barEndDate.value
  }
  if (valuationActivePreset.value) query.vp = valuationActivePreset.value
  query.ind = encodeItems(chartItems.value)
  // an：打开 K 线标注的展示项下标；始终写入（可为空），以区分「全部关闭」与「未指定」
  query.an = chartItems.value
    .map((item, i) => (focusUids.value.includes(item.uid) ? String(i) : ''))
    .filter(Boolean)
    .join(',')
  router.replace({ query })
}

/** 从 URL query 恢复用户上次的区间选择 */
function restoreRangeFromQuery() {
  const q = route.query
  const presetLabel = typeof q.preset === 'string' ? q.preset : ''
  const start = typeof q.start === 'string' ? q.start : ''
  const end = typeof q.end === 'string' ? q.end : ''
  const vp = typeof q.vp === 'string' ? q.vp : ''

  const preset = rangePresets.find(p => p.label === presetLabel)
  if (preset) {
    const range = calcRange(preset.days)
    barStartDate.value = range.startDate ?? ''
    barEndDate.value = range.endDate ?? ''
    activePreset.value = preset.label
  } else if (start && end && start <= end) {
    barStartDate.value = start
    barEndDate.value = end
    activePreset.value = ''
  } else {
    const range = calcRange(180)
    barStartDate.value = range.startDate ?? ''
    barEndDate.value = range.endDate ?? ''
    activePreset.value = '近半年'
  }

  const vPreset = rangePresets.find(p => p.label === vp)
  valuationActivePreset.value = vPreset ? vPreset.label : '近半年'

  const decoded = decodeItems(q.ind, specMap.value)
  chartItems.value = decoded ?? defaultItems(factorSpecs.value)
  // K 线标注：an 记录打开标注的展示项下标；没有 an 时，星标默认项自动打开
  if (typeof q.an === 'string') {
    const indices = new Set(q.an.split(',').map(Number))
    focusUids.value = chartItems.value.filter((_, i) => indices.has(i)).map(i => i.uid)
  } else {
    focusUids.value = []
    if (!decoded) focusAnnotatable(chartItems.value)
  }
  // af=<模板 ID>：从因子详情页跳转时额外打开该指标的 K 线标注
  const af = typeof q.af === 'string' ? q.af : ''
  const target = af ? chartItems.value.find(i => i.factorId === af) : undefined
  if (target && !focusUids.value.includes(target.uid)) focusUids.value = [...focusUids.value, target.uid]
}

/** 加载 K 线并按新区间重新加载全部展示项 */
async function loadChart() {
  await loadBars()
  await loadAllItems()
}

/** 应用 K 线快捷日期范围 */
async function applyPreset(preset: { label: string; days: number }) {
  activePreset.value = preset.label
  rangeError.value = ''
  const range = calcRange(preset.days)
  barStartDate.value = range.startDate ?? ''
  barEndDate.value = range.endDate ?? ''
  syncRangeQuery()
  await loadChart()
}

/** 应用自定义日期范围 */
async function applyCustomRange() {
  rangeError.value = ''
  if (barStartDate.value && barEndDate.value && barStartDate.value > barEndDate.value) {
    rangeError.value = '起始日期不能晚于结束日期'
    return
  }
  activePreset.value = ''
  syncRangeQuery()
  await loadChart()
}

/** 应用估值快捷日期范围 */
async function applyValuationPreset(preset: { label: string; days: number }) {
  valuationActivePreset.value = preset.label
  syncRangeQuery()
  await loadValuation(calcRange(preset.days))
}

/** 加载 K 线数据（失败时保留旧数据，仅标记错误） */
async function loadBars() {
  barsLoading.value = true
  barsError.value = false
  try {
    if (barStartDate.value && barEndDate.value) {
      bars.value = await fetchIndexDailyBars(props.indexCode, {
        startDate: barStartDate.value,
        endDate: barEndDate.value,
      })
    } else {
      bars.value = await fetchIndexDailyBars(props.indexCode, { limit: 60 })
    }
  } catch {
    barsError.value = true
  } finally {
    barsLoading.value = false
  }
}

/** 加载估值数据（失败时保留旧数据，仅标记错误） */
async function loadValuation(params: { limit?: number; startDate?: string; endDate?: string } = { limit: 60 }) {
  valuationLoading.value = true
  valuationError.value = false
  try {
    valuation.value = await fetchIndexValuation(props.indexCode, params)
  } catch {
    valuationError.value = true
  } finally {
    valuationLoading.value = false
  }
}

/** 加载页头最新快照（指数名称 + 最新行情/估值 + 数据新鲜度） */
async function loadSnapshot() {
  try {
    const [summaries, dr, prevDay] = await Promise.all([
      fetchIndexSummaries().catch(() => [] as IndexSummary[]),
      fetchIndexDateRange(props.indexCode).catch(() => ({ min_date: null, max_date: null })),
      fetchPreviousTradingDay().catch(() => null),
    ])
    const found = summaries.find(i => i.index_code === props.indexCode)
    if (found) indexName.value = found.index_name
    snapshot.value = found ?? null
    dateRange.value = dr
    prevTradingDay.value = prevDay
  } catch {
    // 元数据获取失败不影响主流程
  }
}

/** 渲染 PE/PB 分位图（首次初始化并挂载尺寸监听，后续增量更新数据） */
async function renderValuationChart() {
  if (!valuationChartEl.value || valuation.value.length === 0) return
  const dates = valuation.value.map(v => v.trade_date)
  await valuationChart.render({
    backgroundColor: 'transparent',
    tooltip: {
      trigger: 'axis',
      backgroundColor: '#1e293b',
      borderColor: '#334155',
      textStyle: { color: '#f1f5f9', fontSize: 12 },
      formatter: (params: unknown) => {
        const list = (Array.isArray(params) ? params : [params]) as Array<{
          axisValue?: string
          marker?: string
          seriesName?: string
          value?: number | null
        }>
        let html = `<div style="margin-bottom:4px">${list[0]?.axisValue ?? ''}</div>`
        for (const p of list) {
          const val = p.value !== null && p.value !== undefined ? Number(p.value).toFixed(1) + '%' : '—'
          html += `<div>${p.marker ?? ''} ${p.seriesName ?? ''}: ${val}</div>`
        }
        return html
      },
    },
    legend: { data: ['PE分位', 'PB分位'], textStyle: { color: '#94a3b8' }, top: 4 },
    grid: { left: 60, right: 60, top: 40, bottom: 30 },
    xAxis: { type: 'category', data: dates, axisLine: { lineStyle: { color: '#334155' } }, axisLabel: { color: '#94a3b8', fontSize: 11 } },
    yAxis: {
      min: 0,
      max: 100,
      splitLine: { lineStyle: { color: '#334155', type: 'dashed' } },
      axisLabel: { color: '#94a3b8', fontSize: 11, formatter: '{value}%' },
    },
    series: [
      {
        name: 'PE分位',
        type: 'line',
        data: valuation.value.map(v => v.pe_percentile),
        smooth: true,
        lineStyle: { color: '#3b82f6', width: 2 },
        itemStyle: { color: '#3b82f6' },
        symbol: 'none',
        areaStyle: { color: { type: 'linear', x: 0, y: 0, x2: 0, y2: 1, colorStops: [{ offset: 0, color: 'rgba(59,130,246,0.15)' }, { offset: 1, color: 'rgba(59,130,246,0)' }] } },
      },
      {
        name: 'PB分位',
        type: 'line',
        data: valuation.value.map(v => v.pb_percentile),
        smooth: true,
        lineStyle: { color: '#f59e0b', width: 2 },
        itemStyle: { color: '#f59e0b' },
        symbol: 'none',
        areaStyle: { color: { type: 'linear', x: 0, y: 0, x2: 0, y2: 1, colorStops: [{ offset: 0, color: 'rgba(245,158,11,0.15)' }, { offset: 1, color: 'rgba(245,158,11,0)' }] } },
      },
    ],
  })
}

watch([valuation, valuationChartEl], () => {
  if (!valuationLoading.value && valuation.value.length > 0 && valuationChartEl.value) renderValuationChart()
}, { flush: 'post' })

/** 模板 ID → 元数据 */
const specMap = computed(() => new Map(factorSpecs.value.map(s => [s.factor_id, s])))

/** K 线标注开关：每个展示项单独开关，可同时打开多个 */
const { focusUids, focusExtras, focusLoading, focusError, toggleFocus, focusAnnotatable, retryFocus } =
  useAnnotationFocus({ indexCode: () => props.indexCode, bars, items: chartItems, specMap })

/**
 * 切换展示项的 K 线标注并同步到 URL。
 *
 * @param uid - 展示项键
 */
function toggleAnnotation(uid: string) {
  toggleFocus(uid)
  syncRangeQuery()
}

/** 页面级主图叠加为空：结构类标注由选中的指标（趋势线、支撑阻挡、缺口等）各自提供 */
const NO_EXTRAS = emptyParts()

/** 交给多副图组件的展示项视图 */
const itemViews = computed<ChartItemView[]>(() => chartItems.value.map((item, i) => {
  const spec = specMap.value.get(item.factorId)
  const def = resolveItemDef(item, spec, i)
  const data = itemData.value[item.uid]
  const locked = lockedParamNames(item, spec)
  const paramNames = Object.keys(spec?.parameter_schema ?? {}).filter(name => !locked.has(name))
  return {
    item,
    title: def?.title ?? '成交量',
    def,
    ctx: def && data && Object.keys(data.series).length > 0
      ? buildIndicatorContext(def.preset, def.components, bars.value, data.series)
      : null,
    loading: data?.loading ?? false,
    error: data?.error ?? '',
    canToggle: canTogglePlacement(item),
    hasParams: item.source !== 'volume' && paramNames.length > 0,
  }
}))

/** 正在编辑参数的展示项 */
const editingItem = computed(() => chartItems.value.find(i => i.uid === editingUid.value) ?? null)

/** 参数弹层标题 */
const editingTitle = computed(() => itemViews.value.find(v => v.item.uid === editingUid.value)?.title ?? '')

/** 加载因子模板元数据（失败只提示，不阻断 K 线） */
async function loadFactorSpecs() {
  try {
    factorSpecs.value = await fetchFactorSpecs()
    specsError.value = ''
  } catch (error) {
    specsError.value = getErrorMessage(error, '因子列表加载失败')
  }
}

/**
 * 带去重的因子时间序列查询；失败的请求从缓存移除以便重试。
 *
 * @param factorId - 因子模板 ID
 * @param params - 完整查询参数
 * @param start - 起始日
 * @param end - 截止日
 * @returns 时间序列
 */
function fetchSeriesCached(
  factorId: string,
  params: Record<string, FactorParameterValue>,
  start: string,
  end: string,
): Promise<FactorRow[]> {
  const sorted = Object.entries(params).sort(([a], [b]) => a.localeCompare(b))
  const key = `${props.indexCode}|${start}|${end}|${factorId}|${JSON.stringify(sorted)}`
  let task = seriesCache.get(key)
  if (!task) {
    task = fetchFactorTimeSeries(factorId, props.indexCode, start, end, params)
    task.catch(() => seriesCache.delete(key))
    seriesCache.set(key, task)
  }
  return task
}

/**
 * 加载单个展示项的数据：按当前显示区间查询各非派生分量。
 * 分量取本模板时参数覆盖到展示项参数上，取其他模板时只用分量自带参数。
 *
 * @param item - 展示项
 */
async function loadItemData(item: IndexChartItem) {
  const def = resolveItemDef(item, specMap.value.get(item.factorId))
  const first = bars.value[0]
  const last = bars.value[bars.value.length - 1]
  if (!def || !first || !last) return
  const uid = item.uid
  const token = (itemTokens.get(uid) ?? 0) + 1
  itemTokens.set(uid, token)
  const prev = itemData.value[uid]
  itemData.value = { ...itemData.value, [uid]: { series: prev?.series ?? {}, loading: true, error: '' } }
  const fetched = def.components.filter(c => !c.compute)
  let next: ItemData
  try {
    const rows = await Promise.all(fetched.map((component) => {
      const factorId = component.factorId ?? item.factorId
      const queryParams = factorId === item.factorId ? { ...def.params, ...component.params } : component.params
      return fetchSeriesCached(factorId, queryParams, first.trade_date, last.trade_date)
    }))
    const series: Record<string, FactorRow[]> = {}
    fetched.forEach((component, i) => {
      series[component.key] = rows[i]
    })
    next = { series, loading: false, error: '' }
  } catch (error) {
    next = { series: prev?.series ?? {}, loading: false, error: getErrorMessage(error, '计算失败') }
  }
  // 已删除或有更新请求时丢弃本次结果
  if (itemTokens.get(uid) !== token || !chartItems.value.some(i => i.uid === uid)) return
  itemData.value = { ...itemData.value, [uid]: next }
}

/** 按当前显示区间重新加载全部展示项 */
async function loadAllItems() {
  seriesCache.clear()
  await Promise.all(chartItems.value.map(item => loadItemData(item)))
}

/**
 * 追加展示项。
 *
 * @param source - 展示项类型
 * @param factorId - 因子模板 ID
 */
async function addItem(source: IndexChartItem['source'], factorId: string) {
  const item: IndexChartItem = {
    uid: nextItemUid(),
    source,
    factorId,
    placement: defaultPlacement(source, factorId),
    params: {},
  }
  chartItems.value = [...chartItems.value, item]
  focusAnnotatable([item])
  syncRangeQuery()
  await loadItemData(item)
}

/**
 * 删除展示项。
 *
 * @param uid - 展示项键
 */
function removeItem(uid: string) {
  chartItems.value = chartItems.value.filter(i => i.uid !== uid)
  const rest = { ...itemData.value }
  delete rest[uid]
  itemData.value = rest
  itemTokens.delete(uid)
  syncRangeQuery()
}

/**
 * 在叠加主图与独立副图之间切换（只重绘，不重新请求）。
 *
 * @param uid - 展示项键
 */
function togglePlacement(uid: string) {
  chartItems.value = chartItems.value.map(i =>
    i.uid === uid ? { ...i, placement: i.placement === 'pane' ? 'overlay' : 'pane' } : i,
  )
  syncRangeQuery()
}

/**
 * 调整副图上下顺序：与相邻的副图交换位置。
 *
 * @param uid - 展示项键
 * @param delta - -1 上移，1 下移
 */
function moveItem(uid: string, delta: number) {
  const list = [...chartItems.value]
  const paneIdx = list.map((item, i) => ({ item, i })).filter(x => x.item.placement === 'pane').map(x => x.i)
  const pos = paneIdx.findIndex(i => list[i].uid === uid)
  const target = paneIdx[pos + delta]
  if (pos < 0 || target === undefined) return
  const from = paneIdx[pos]
  ;[list[from], list[target]] = [list[target], list[from]]
  chartItems.value = list
  syncRangeQuery()
}

/**
 * 保存参数并只重新加载该展示项。
 *
 * @param params - 与默认值不同的参数
 */
async function saveParams(params: PresetParams) {
  const uid = editingUid.value
  editingUid.value = null
  const index = chartItems.value.findIndex(i => i.uid === uid)
  if (index < 0) return
  const item = { ...chartItems.value[index], params }
  const list = [...chartItems.value]
  list[index] = item
  chartItems.value = list
  syncRangeQuery()
  await loadItemData(item)
}

/**
 * 重试单个展示项。
 *
 * @param uid - 展示项键
 */
async function retryItem(uid: string) {
  const item = chartItems.value.find(i => i.uid === uid)
  if (item) await loadItemData(item)
}

onMounted(async () => {
  await Promise.all([loadSnapshot(), loadFactorSpecs()])
  restoreRangeFromQuery()

  await Promise.all([loadChart(), loadValuation(currentValuationRange.value)])
  loading.value = false
})

</script>

<style scoped>
.page { display: flex; flex-direction: column; gap: 24px; }
.loading { padding: 60px; text-align: center; color: var(--text-muted); }

.page-header {
  background: var(--surface);
  border: 1px solid var(--border);
  border-radius: var(--radius);
  padding: 20px 24px;
  display: flex;
  flex-direction: column;
  gap: 16px;
}

.header-main { display: flex; align-items: center; gap: 12px; flex-wrap: wrap; }
.page-title { font-size: 20px; font-weight: 700; }

.code-badge {
  font-family: var(--font-mono);
  font-size: 13px;
  font-weight: 700;
  background: rgba(59, 130, 246, 0.15);
  color: var(--accent);
  padding: 3px 10px;
  border-radius: 20px;
}

.stat-row { display: flex; gap: 32px; flex-wrap: wrap; }
.stat-item { display: flex; flex-direction: column; gap: 2px; }
.stat-label { font-size: 11px; color: var(--text-muted); text-transform: uppercase; letter-spacing: 0.05em; }
.stat-value { font-size: 22px; font-weight: 700; }
.stat-sub { font-size: 12px; color: var(--text-muted); }
.text-rise { color: var(--rise); }
.text-fall { color: var(--fall); }

.no-valuation { font-size: 13px; color: var(--text-muted); padding: 8px 0; }

.chart-card {
  background: var(--surface);
  border: 1px solid var(--border);
  border-radius: var(--radius);
  overflow: hidden;
}

.card-header {
  display: flex;
  align-items: center;
  gap: 10px;
  padding: 14px 20px;
  border-bottom: 1px solid var(--border);
  flex-wrap: wrap;
}
.card-title { font-size: 14px; font-weight: 600; }
.card-sub { font-size: 12px; }
.text-muted { color: var(--text-muted); }

.range-controls {
  display: flex;
  align-items: center;
  gap: 6px;
  margin-left: auto;
  flex-wrap: wrap;
}

.range-btn {
  background: transparent;
  border: 1px solid var(--border);
  color: var(--text-muted);
  border-radius: var(--radius-sm);
  padding: 4px 10px;
  font-size: 12px;
  cursor: pointer;
  transition: all 0.15s;
}
.range-btn:hover { color: var(--text); border-color: var(--accent); }
.range-btn.active { background: rgba(59, 130, 246, 0.15); color: var(--accent); border-color: var(--accent); }

.range-sep { color: var(--border); font-size: 14px; margin: 0 2px; }
.range-tilde { color: var(--text-muted); font-size: 12px; }

.date-input {
  background: var(--surface-2, rgba(255,255,255,0.05));
  border: 1px solid var(--border);
  border-radius: var(--radius-sm);
  color: var(--text);
  padding: 3px 8px;
  font-size: 12px;
  outline: none;
  width: 130px;
  color-scheme: dark;
}
.date-input:focus { border-color: var(--accent); }

.chart-container { width: 100%; height: 380px; padding: 8px; }
.chart-placeholder { padding: 60px; text-align: center; color: var(--text-muted); }

.overlay-bar {
  display: flex;
  align-items: center;
  gap: 10px;
  flex-wrap: wrap;
  padding: 8px 20px;
  border-bottom: 1px solid var(--border);
  font-size: 12px;
  color: var(--text-muted);
}
.overlay-title { font-weight: 600; color: var(--text); }
.chart-placeholder .retry-btn { margin-top: 10px; }

.back-link {
  font-size: 13px;
  color: var(--text-muted);
  text-decoration: none;
  white-space: nowrap;
}
.back-link:hover { color: var(--accent); }

.freshness { font-size: 12px; color: var(--text-muted); }
.freshness.stale { color: #fbbf24; }
.stale-badge {
  font-size: 10px;
  font-weight: 600;
  margin-left: 6px;
  padding: 1px 8px;
  border-radius: 20px;
  background: rgba(245, 158, 11, 0.15);
  color: #fbbf24;
}

.range-error { font-size: 12px; color: #f87171; margin-left: 4px; }

.inline-error {
  display: flex;
  align-items: center;
  gap: 10px;
  padding: 8px 20px;
  font-size: 12px;
  color: #f87171;
  background: rgba(239, 68, 68, 0.08);
  border-bottom: 1px solid var(--border);
}

.retry-btn {
  background: rgba(239, 68, 68, 0.12);
  border: 1px solid rgba(239, 68, 68, 0.35);
  color: #f87171;
  border-radius: var(--radius-sm);
  padding: 2px 12px;
  font-size: 12px;
  cursor: pointer;
  transition: background 0.15s;
}
.retry-btn:hover { background: rgba(239, 68, 68, 0.22); }
</style>
