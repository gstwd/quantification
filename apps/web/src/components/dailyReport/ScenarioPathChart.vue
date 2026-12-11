<template>
  <div class="path-chart">
    <div class="path-chart-toolbar">
      <span class="path-legend">
        <span class="legend-actual"><i></i>实际收盘</span>
        <span v-for="item in scenarios" :key="item.key" class="legend-scenario">
          <i :style="{ borderColor: directionColor(item.direction), borderTopStyle: dashStyle(item.key) }"></i>
          {{ item.label }} {{ item.probability_pct.toFixed(0) }}%
        </span>
      </span>
      <label v-if="historyCount > 0" class="history-toggle">
        <input v-model="showHistory" type="checkbox" />
        叠加前 {{ historyCount }} 版路径
      </label>
    </div>
    <div v-if="!hasData" class="path-chart-empty">暂无主指数日线，无法绘制路径</div>
    <div v-else ref="chartEl" class="path-chart-canvas"></div>
    <p class="path-chart-note">
      虚线为按形态推演的模拟路径，不是行情数据。图上只画推翻线、颈线、最近的支撑与压力和区间内的测算目标，完整价位见关键价位列表。
    </p>
  </div>
</template>

<script setup lang="ts">
/**
 * 情景路径主图：主指数实际收盘（含预测期内已实现部分）、当日各情景模拟路径、
 * 决定判断的少数价位（推翻线、颈线、最近支撑与压力、区间内测算目标），以及可开关的前几版路径淡色叠加。
 * 关键价位往往十几个且挤在几个百分点内，全部画上会互相遮挡，完整列表由外层视图展示。
 */
import { computed, onMounted, ref, watch } from 'vue'
import type { EChartsCoreOption } from 'echarts'

import { useChart } from '../../composables/useChart'
import type {
  DailyBar,
  ForecastPathHistoryItem,
  PersonalForecastDirection,
  ScenarioKeyLevel,
  ScenarioPathForecast,
} from '../../types/api'

const props = withDefaults(
  defineProps<{
    forecast: ScenarioPathForecast
    bars: DailyBar[]
    /** 最近若干版情景路径（基准日升序，可含当前版本） */
    history?: ForecastPathHistoryItem[]
  }>(),
  { history: () => [] },
)

const chartEl = ref<HTMLElement | null>(null)
const chart = useChart(chartEl)
// 前几版路径会让当前情景难以辨认，默认关闭
const showHistory = ref(false)

const MUTED = '#94a3b8'
const BORDER = '#334155'
const ACTUAL = '#e2e8f0'
const DIRECTION_COLORS: Record<PersonalForecastDirection, string> = {
  bullish: '#22c55e',
  neutral: '#d5a64a',
  bearish: '#ef4444',
}
const LEVEL_COLORS: Record<ScenarioKeyLevel['kind'], string> = {
  resistance: '#ef8f80',
  support: '#6fcf97',
  neckline: '#d5a64a',
  target: '#7eb5ff',
}
const INVALIDATION_COLOR = '#c4a7ff'
const LABEL_BG = 'rgba(16, 26, 43, 0.85)'
/** 图上价位之间的最小间距（占数据区间的比例），小于它的低优先级价位不画，避免标签重叠 */
const LEVEL_MIN_GAP_RATIO = 0.04
/** 测算目标离数据区间超过该比例时不画，避免为了一条线压扁走势 */
const TARGET_RANGE_RATIO = 0.03

/** 图上绘制的价位：优先级越小越先保留 */
interface ChartLevel {
  price: number
  label: string
  color: string
  priority: number
}

const scenarios = computed(() => props.forecast.scenarios)
const previousVersions = computed(() =>
  props.history.filter(item => item.as_of_trade_date < props.forecast.as_of_trade_date),
)
const historyCount = computed(() => previousVersions.value.length)
const hasData = computed(() => props.bars.length > 0)

/** 实际收盘与各情景路径的数值区间 */
const dataRange = computed<{ low: number; high: number }>(() => {
  const values = [
    props.forecast.last_close,
    ...props.bars.map(bar => bar.close_price).filter((value): value is number => value != null),
    ...scenarios.value.flatMap(item => item.path_points.map(point => point.close)),
  ]
  return { low: Math.min(...values), high: Math.max(...values) }
})

/**
 * 挑选画在图上的价位：推翻线（结构化推翻条件中的收盘阈值）、颈线、紧邻基准收盘的
 * 一档支撑与一档压力，以及落在数据区间附近的测算目标；彼此过近时保留优先级高的一条。
 */
const chartLevels = computed<ChartLevel[]>(() => {
  const { low, high } = dataRange.value
  const span = Math.max(high - low, 1)
  const lastClose = props.forecast.last_close
  const candidates: ChartLevel[] = []

  for (const rule of props.forecast.invalidation_rules) {
    if (rule.index_code !== props.forecast.primary_index_code) continue
    for (const condition of rule.conditions) {
      if (condition.feature.source === 'index' && condition.feature.key === 'close') {
        candidates.push({
          price: condition.threshold,
          label: `推翻 ${condition.threshold}`,
          color: INVALIDATION_COLOR,
          priority: 0,
        })
      }
    }
  }
  for (const level of props.forecast.key_levels) {
    if (level.kind === 'neckline') {
      candidates.push({ price: level.price, label: `颈线 ${level.price}`, color: LEVEL_COLORS.neckline, priority: 1 })
    }
  }
  const nearestResistance = props.forecast.key_levels
    .filter(level => level.kind === 'resistance' && level.price > lastClose)
    .sort((a, b) => a.price - b.price)[0]
  const nearestSupport = props.forecast.key_levels
    .filter(level => level.kind === 'support' && level.price < lastClose)
    .sort((a, b) => b.price - a.price)[0]
  if (nearestResistance) {
    candidates.push({
      price: nearestResistance.price,
      label: `压力 ${nearestResistance.price}`,
      color: LEVEL_COLORS.resistance,
      priority: 2,
    })
  }
  if (nearestSupport) {
    candidates.push({
      price: nearestSupport.price,
      label: `支撑 ${nearestSupport.price}`,
      color: LEVEL_COLORS.support,
      priority: 2,
    })
  }
  for (const level of props.forecast.key_levels) {
    const inRange = level.price >= low - span * TARGET_RANGE_RATIO && level.price <= high + span * TARGET_RANGE_RATIO
    if (level.kind === 'target' && inRange) {
      candidates.push({ price: level.price, label: `目标 ${level.price}`, color: LEVEL_COLORS.target, priority: 3 })
    }
  }

  const minGap = span * LEVEL_MIN_GAP_RATIO
  const kept: ChartLevel[] = []
  for (const candidate of candidates.sort((a, b) => a.priority - b.priority)) {
    if (kept.every(item => Math.abs(item.price - candidate.price) >= minGap)) kept.push(candidate)
  }
  return kept
})

/**
 * 情景方向对应的颜色（沿用全站红跌绿涨）。
 *
 * @param direction - 情景方向
 * @returns 颜色
 */
function directionColor(direction: PersonalForecastDirection): string {
  return DIRECTION_COLORS[direction]
}

/**
 * 情景在图例中的线型，按情景顺序区分，避免只靠颜色。
 *
 * @param key - 情景键
 * @returns CSS border-style
 */
function dashStyle(key: string): 'dashed' | 'dotted' {
  const index = scenarios.value.findIndex(item => item.key === key)
  return index % 2 === 0 ? 'dashed' : 'dotted'
}

/** 构建 ECharts 配置 */
function buildOption(): EChartsCoreOption {
  const asOf = props.forecast.as_of_trade_date
  const before = props.bars.filter(bar => bar.trade_date <= asOf)
  const after = props.bars.filter(bar => bar.trade_date >= asOf)
  const anchor: [string, number] = [asOf, props.forecast.last_close]
  const series: Record<string, unknown>[] = []

  if (showHistory.value) {
    const total = previousVersions.value.length
    previousVersions.value.forEach((version, index) => {
      const opacity = 0.12 + (0.2 * (index + 1)) / Math.max(total, 1)
      for (const scenario of version.scenarios) {
        series.push({
          name: `历史-${version.as_of_trade_date}-${scenario.key}`,
          type: 'line',
          data: [
            [version.as_of_trade_date, version.last_close],
            ...scenario.path_points.map(point => [point.trade_date, point.close]),
          ],
          symbol: 'none',
          silent: true,
          z: 1,
          lineStyle: { color: directionColor(scenario.direction), width: 1, opacity, type: 'dashed' },
          tooltip: { show: false },
        })
      }
    })
  }

  series.push({
    name: '实际收盘',
    type: 'line',
    data: before.map(bar => [bar.trade_date, bar.close_price]),
    symbol: 'none',
    // 价位线层级固定为 5（ECharts 标记组件的全局层级，系列内设置无效），收盘线压在其下，标签底色才能盖住穿过它的线
    z: 4,
    lineStyle: { color: ACTUAL, width: 2 },
    itemStyle: { color: ACTUAL },
    markArea: {
      silent: true,
      itemStyle: { color: 'rgba(126, 181, 255, 0.05)' },
      data: [[{ xAxis: asOf }, { xAxis: props.forecast.path_dates[props.forecast.path_dates.length - 1] }]],
    },
  })

  series.push({
    name: '关键价位',
    type: 'line',
    data: [],
    silent: true,
    tooltip: { show: false },
    markLine: {
      silent: true,
      symbol: 'none',
      data: chartLevels.value.map(level => ({
        yAxis: level.price,
        name: level.label,
        lineStyle: { color: level.color, type: 'dashed', width: level.priority === 0 ? 1.4 : 1, opacity: 0.85 },
        label: {
          color: level.color,
          fontSize: 12,
          formatter: '{b}',
          position: 'insideStartTop',
          backgroundColor: LABEL_BG,
          padding: [2, 5],
        },
      })),
    },
  })

  if (after.length > 1) {
    series.push({
      name: '预测期实际',
      type: 'line',
      data: after.map(bar => [bar.trade_date, bar.close_price]),
      symbol: 'circle',
      symbolSize: 4,
      z: 6,
      lineStyle: { color: '#ffffff', width: 2.5 },
      itemStyle: { color: '#ffffff' },
    })
  }

  scenarios.value.forEach(scenario => {
    const color = directionColor(scenario.direction)
    const isBase = scenario.key === props.forecast.base_scenario_key
    const points = scenario.path_points.map(point => [point.trade_date, point.close])
    series.push({
      name: `${scenario.label} ${scenario.probability_pct.toFixed(0)}%`,
      type: 'line',
      data: [anchor, ...points],
      symbol: 'none',
      z: isBase ? 4 : 3,
      lineStyle: { color, width: isBase ? 3 : 2, type: dashStyle(scenario.key) },
      itemStyle: { color },
      endLabel: {
        show: true,
        color,
        fontSize: 13,
        fontWeight: isBase ? 'bold' : 'normal',
        formatter: () => `${scenario.label} ${scenario.probability_pct.toFixed(0)}%`,
      },
    })
  })

  const levelPrices = chartLevels.value.map(level => level.price)
  const low = Math.min(dataRange.value.low, ...levelPrices)
  const high = Math.max(dataRange.value.high, ...levelPrices)
  const pad = (high - low) * 0.06

  return {
    backgroundColor: 'transparent',
    animation: false,
    grid: { left: 60, right: 150, top: 24, bottom: 34 },
    tooltip: {
      trigger: 'axis',
      axisPointer: { type: 'line' },
      formatter: tooltipHtml,
    },
    xAxis: {
      type: 'time',
      axisLine: { lineStyle: { color: BORDER } },
      // 时间轴默认刻度过密，日期标签会挤在一起
      splitNumber: 6,
      axisLabel: { color: MUTED, fontSize: 12, formatter: '{M}/{d}', hideOverlap: true },
      splitLine: { show: false },
    },
    yAxis: {
      type: 'value',
      min: Math.floor(low - pad),
      max: Math.ceil(high + pad),
      axisLabel: { color: MUTED, fontSize: 12 },
      splitLine: { lineStyle: { color: BORDER, type: 'dashed', opacity: 0.5 } },
    },
    series,
  }
}

/** tooltip：日期 + 实际收盘与各情景点位（隐藏历史路径） */
function tooltipHtml(params: unknown): string {
  const list = Array.isArray(params) ? params : [params]
  const rows: string[] = []
  let day = ''
  for (const item of list) {
    if (typeof item !== 'object' || item === null) continue
    const record = item as { seriesName?: string; value?: unknown; marker?: string }
    if (!record.seriesName || record.seriesName.startsWith('历史-') || !Array.isArray(record.value)) continue
    const [x, y] = record.value as [string, number]
    day = typeof x === 'string' ? x.slice(0, 10) : day
    rows.push(`${record.marker ?? ''}${record.seriesName}：${Number(y).toFixed(0)}`)
  }
  return [day, ...rows].join('<br/>')
}

watch(
  () => [props.forecast, props.bars, props.history, showHistory.value, hasData.value],
  () => {
    if (hasData.value) void chart.render(buildOption())
  },
  { deep: true, flush: 'post' },
)

// 首次渲染必须等容器挂载；数据可能在挂载前就已就绪，不会再触发 watch。
onMounted(() => {
  if (hasData.value) void chart.render(buildOption())
})
</script>

<style scoped>
.path-chart-toolbar {
  display: flex;
  flex-wrap: wrap;
  align-items: center;
  justify-content: space-between;
  gap: 10px;
  margin-bottom: 10px;
  color: var(--report-muted);
  font-size: 13px;
}

.path-legend {
  display: flex;
  flex-wrap: wrap;
  gap: 18px;
}

.path-legend > span {
  display: inline-flex;
  align-items: center;
  gap: 6px;
}

.path-legend i {
  display: inline-block;
  width: 20px;
  border-top-width: 2px;
  border-top-style: solid;
}

.legend-actual i {
  border-color: #e2e8f0;
}

.history-toggle {
  display: inline-flex;
  align-items: center;
  gap: 6px;
  cursor: pointer;
}

.path-chart-canvas {
  width: 100%;
  height: 540px;
}

.path-chart-empty {
  display: grid;
  place-items: center;
  height: 240px;
  color: var(--report-muted);
  font-size: 12px;
}

.path-chart-note {
  margin-top: 8px;
  color: var(--report-muted);
  font-size: 12px;
}

@media (max-width: 820px) {
  .path-chart-canvas {
    height: 380px;
  }
}
</style>
