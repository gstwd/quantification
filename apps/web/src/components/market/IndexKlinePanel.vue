<template>
  <div class="kline-panel">
    <div class="panel-header">
      <RouterLink :to="`/indexes/${indexCode}`" class="panel-title" title="查看指数详情">{{ title }}</RouterLink>
      <span class="code-badge">{{ indexCode }}</span>
      <template v-if="lastBar">
        <span class="last-close mono">{{ lastBar.close_price?.toFixed(2) ?? '—' }}</span>
        <span class="last-change mono" :class="changeClass">{{ formatPct(lastBar.change_pct) }}</span>
        <span class="text-muted last-date">{{ lastBar.trade_date }}</span>
      </template>
      <div class="range-controls">
        <button
          v-for="preset in rangePresets"
          :key="preset.label"
          class="range-btn"
          :class="{ active: activePreset === preset.label }"
          @click="applyPreset(preset)"
        >{{ preset.label }}</button>
      </div>
    </div>
    <div class="indicator-bar">
      <span class="indicator-title">指标</span>
      <IndicatorPicker :specs="factorSpecs" :specs-error="specsError" @add="addItem" />
      <span class="text-muted">默认 MA5/10/20/60 · 成交量 · MACD · KDJ；点击指标名称或 ◎ 开关其 K 线标注</span>
      <span v-if="focusLoading" class="text-muted">标注计算中...</span>
      <span v-else-if="focusError" class="inline-error">
        {{ focusError }}
        <button class="retry-btn" @click="retryFocus()">重试</button>
      </span>
    </div>
    <div v-if="barsError && bars.length > 0" class="inline-error">
      本次加载失败，仍显示上一次数据
      <button class="retry-btn" @click="loadChart()">重试</button>
    </div>
    <div v-if="barsLoading && bars.length === 0" class="chart-placeholder">加载中...</div>
    <div v-else-if="barsError && bars.length === 0" class="chart-placeholder">
      行情数据加载失败
      <br />
      <button class="retry-btn" @click="loadChart()">重试</button>
    </div>
    <div v-else-if="bars.length === 0" class="chart-placeholder">
      暂无{{ title }}行情数据，请到<RouterLink to="/data-management">数据管理页</RouterLink>添加并同步指数 {{ indexCode }}
    </div>
    <IndexMultiPaneChart
      v-else
      :bars="bars"
      :items="itemViews"
      :main-extras="EMPTY_EXTRAS"
      :focus-uids="focusUids"
      :focus-extras="focusExtras"
      @remove="removeItem"
      @toggle="togglePlacement"
      @edit="editingUid = $event"
      @retry="retryItem"
      @move="moveItem"
      @focus="toggleFocus"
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
</template>

<script setup lang="ts">
/**
 * 单指数 K 线面板（总览页大盘走势）。
 *
 * 复用指数详情页的多副图 K 线与指标展示项（含选中指标的 K 线标注），不含估值与 URL 同步；
 * 默认展示多均线、成交量、MACD 与 KDJ，可在面板内增删指标与调参（不持久化）。
 */

import { computed, onMounted, ref } from 'vue'
import { RouterLink } from 'vue-router'

import { getErrorMessage } from '../../api/client'
import { useAnnotationFocus } from '../../composables/useAnnotationFocus'
import { fetchFactorSpecs, fetchFactorTimeSeries } from '../../api/factors'
import { fetchIndexDailyBars } from '../../api/market_data'
import type { DailyBar, FactorParameterValue, FactorRow, FactorSpec } from '../../types/api'
import { shiftDateCn, todayCn } from '../../utils/date'
import type { PresetParams } from '../../utils/factorPresets'
import {
  canTogglePlacement,
  dashboardDefaultItems,
  defaultPlacement,
  lockedParamNames,
  nextItemUid,
  resolveItemDef,
  type ChartItemView,
  type IndexChartItem,
} from '../../utils/indexChartItems'
import { buildIndicatorContext } from '../../utils/indicatorSeries'
import IndexMultiPaneChart from './IndexMultiPaneChart.vue'
import IndicatorParamsDialog from './IndicatorParamsDialog.vue'
import IndicatorPicker from './IndicatorPicker.vue'

const props = withDefaults(defineProps<{
  /** 指数代码 */
  indexCode?: string
  /** 面板标题 */
  title?: string
}>(), { indexCode: '000001', title: '上证指数' })

/** 页面级主图叠加为空：结构类标注由选中的指标各自提供 */
const EMPTY_EXTRAS = { lines: [], zones: [], events: [], series: [], legend: [] }

/** 区间快捷按钮（自然日，北京时间） */
const rangePresets = [
  { label: '近60日', days: 60 },
  { label: '近半年', days: 180 },
  { label: '近1年', days: 365 },
]

const bars = ref<DailyBar[]>([])
const barsLoading = ref(false)
const barsError = ref(false)
const activePreset = ref('近半年')

const factorSpecs = ref<FactorSpec[]>([])
const specsError = ref('')
const chartItems = ref<IndexChartItem[]>(dashboardDefaultItems())

/** 展示项的数据与加载状态 */
interface ItemData {
  series: Record<string, FactorRow[]>
  loading: boolean
  error: string
}
const itemData = ref<Record<string, ItemData>>({})
const editingUid = ref<string | null>(null)
/** 每个展示项最近一次请求的序号，丢弃过期响应 */
const itemTokens = new Map<string, number>()
/** 时间序列请求去重缓存 */
const seriesCache = new Map<string, Promise<FactorRow[]>>()

/** 最新一根 K 线 */
const lastBar = computed(() => bars.value[bars.value.length - 1] ?? null)

const changeClass = computed(() => {
  const pct = lastBar.value?.change_pct
  if (pct === null || pct === undefined) return ''
  return pct >= 0 ? 'text-rise' : 'text-fall'
})

/** 格式化涨跌幅文本 */
function formatPct(pct: number | null | undefined): string {
  if (pct === null || pct === undefined) return '—'
  return (pct >= 0 ? '+' : '') + pct.toFixed(2) + '%'
}

/** 模板 ID → 元数据 */
const specMap = computed(() => new Map(factorSpecs.value.map(s => [s.factor_id, s])))

/** K 线标注开关：每个展示项单独开关，可同时打开多个 */
const { focusUids, focusExtras, focusLoading, focusError, toggleFocus, focusAnnotatable, retryFocus } =
  useAnnotationFocus({ indexCode: () => props.indexCode, bars, items: chartItems, specMap })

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

const editingItem = computed(() => chartItems.value.find(i => i.uid === editingUid.value) ?? null)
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

/** 加载当前区间的 K 线（失败时保留旧数据，仅标记错误） */
async function loadBars() {
  const preset = rangePresets.find(p => p.label === activePreset.value) ?? rangePresets[1]
  const end = todayCn()
  barsLoading.value = true
  barsError.value = false
  try {
    bars.value = await fetchIndexDailyBars(props.indexCode, { startDate: shiftDateCn(end, -preset.days), endDate: end })
  } catch {
    barsError.value = true
  } finally {
    barsLoading.value = false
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
  if (itemTokens.get(uid) !== token || !chartItems.value.some(i => i.uid === uid)) return
  itemData.value = { ...itemData.value, [uid]: next }
}

/** 加载 K 线并按新区间重新加载全部展示项 */
async function loadChart() {
  await loadBars()
  seriesCache.clear()
  await Promise.all(chartItems.value.map(item => loadItemData(item)))
}

/** 应用区间快捷按钮 */
async function applyPreset(preset: { label: string; days: number }) {
  activePreset.value = preset.label
  await loadChart()
}

/** 追加展示项 */
async function addItem(source: IndexChartItem['source'], factorId: string) {
  const item: IndexChartItem = { uid: nextItemUid(), source, factorId, placement: defaultPlacement(source, factorId), params: {} }
  chartItems.value = [...chartItems.value, item]
  focusAnnotatable([item])
  await loadItemData(item)
}

/** 删除展示项 */
function removeItem(uid: string) {
  chartItems.value = chartItems.value.filter(i => i.uid !== uid)
  const rest = { ...itemData.value }
  delete rest[uid]
  itemData.value = rest
  itemTokens.delete(uid)
}

/** 在叠加主图与独立副图之间切换 */
function togglePlacement(uid: string) {
  chartItems.value = chartItems.value.map(i =>
    i.uid === uid ? { ...i, placement: i.placement === 'pane' ? 'overlay' : 'pane' } : i,
  )
}

/** 与相邻副图交换位置 */
function moveItem(uid: string, delta: number) {
  const list = [...chartItems.value]
  const paneIdx = list.map((item, i) => ({ item, i })).filter(x => x.item.placement === 'pane').map(x => x.i)
  const pos = paneIdx.findIndex(i => list[i].uid === uid)
  const target = paneIdx[pos + delta]
  if (pos < 0 || target === undefined) return
  const from = paneIdx[pos]
  ;[list[from], list[target]] = [list[target], list[from]]
  chartItems.value = list
}

/** 保存参数并只重新加载该展示项 */
async function saveParams(params: PresetParams) {
  const uid = editingUid.value
  editingUid.value = null
  const index = chartItems.value.findIndex(i => i.uid === uid)
  if (index < 0) return
  const item = { ...chartItems.value[index], params }
  const list = [...chartItems.value]
  list[index] = item
  chartItems.value = list
  await loadItemData(item)
}

/** 重试单个展示项 */
async function retryItem(uid: string) {
  const item = chartItems.value.find(i => i.uid === uid)
  if (item) await loadItemData(item)
}

onMounted(async () => {
  await loadFactorSpecs()
  await loadChart()
})
</script>

<style scoped>
.kline-panel {
  background: var(--surface);
  border: 1px solid var(--border);
  border-radius: var(--radius);
  overflow: hidden;
}
.panel-header {
  display: flex;
  align-items: baseline;
  gap: 10px;
  padding: 14px 20px;
  border-bottom: 1px solid var(--border);
  flex-wrap: wrap;
}
.panel-title { font-size: 15px; font-weight: 700; color: var(--text); text-decoration: none; }
.panel-title:hover { color: var(--accent); }
.code-badge {
  font-family: var(--font-mono);
  font-size: 12px;
  font-weight: 700;
  background: rgba(59, 130, 246, 0.15);
  color: var(--accent);
  padding: 2px 8px;
  border-radius: 20px;
}
.mono { font-family: var(--font-mono); }
.last-close { font-size: 18px; font-weight: 700; }
.last-change { font-size: 13px; font-weight: 600; }
.last-date { font-size: 12px; }
.text-rise { color: var(--rise); }
.text-fall { color: var(--fall); }
.text-muted { color: var(--text-muted); }
.range-controls { display: flex; align-items: center; gap: 6px; margin-left: auto; flex-wrap: wrap; }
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
.indicator-bar {
  display: flex;
  align-items: center;
  gap: 10px;
  flex-wrap: wrap;
  padding: 8px 20px;
  border-bottom: 1px solid var(--border);
  font-size: 12px;
  color: var(--text-muted);
}
.indicator-title { font-weight: 600; color: var(--text); }
.chart-placeholder { padding: 60px; text-align: center; color: var(--text-muted); }
.chart-placeholder .retry-btn { margin-top: 10px; }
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
}
.retry-btn:hover { background: rgba(239, 68, 68, 0.22); }
</style>
