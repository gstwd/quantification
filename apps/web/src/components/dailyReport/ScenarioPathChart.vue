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
    <p class="path-chart-note">虚线为按形态推演的模拟路径，不是行情数据；淡色为前几版路径，用来对照判断如何演变。</p>
  </div>
</template>

<script setup lang="ts">
/**
 * 情景路径主图：主指数实际收盘（含预测期内已实现部分）、当日各情景模拟路径、
 * 关键价位，以及可开关的前几版路径淡色叠加。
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
const showHistory = ref(true)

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

const scenarios = computed(() => props.forecast.scenarios)
const previousVersions = computed(() =>
  props.history.filter(item => item.as_of_trade_date < props.forecast.as_of_trade_date),
)
const historyCount = computed(() => previousVersions.value.length)
const hasData = computed(() => props.bars.length > 0)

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
    z: 5,
    lineStyle: { color: ACTUAL, width: 2 },
    itemStyle: { color: ACTUAL },
    markLine: {
      silent: true,
      symbol: 'none',
      data: props.forecast.key_levels.map(level => ({
        yAxis: level.price,
        name: `${level.label} ${level.price}`,
        lineStyle: { color: LEVEL_COLORS[level.kind], type: 'dashed', width: 1, opacity: 0.75 },
        label: {
          color: LEVEL_COLORS[level.kind],
          fontSize: 10,
          formatter: '{b}',
          // 压力与目标标在线上方、支撑与颈线标在线下方，避免相邻价位标签重叠
          position: level.kind === 'resistance' || level.kind === 'target' ? 'insideStartTop' : 'insideStartBottom',
        },
      })),
    },
    markArea: {
      silent: true,
      itemStyle: { color: 'rgba(126, 181, 255, 0.05)' },
      data: [[{ xAxis: asOf }, { xAxis: props.forecast.path_dates[props.forecast.path_dates.length - 1] }]],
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
      lineStyle: { color, width: isBase ? 2.5 : 1.8, type: dashStyle(scenario.key) },
      itemStyle: { color },
      endLabel: {
        show: true,
        color,
        fontSize: 11,
        formatter: () => `${scenario.label} ${scenario.probability_pct.toFixed(0)}%`,
      },
    })
  })

  const values = [
    ...props.bars.map(bar => bar.close_price).filter((value): value is number => value != null),
    ...scenarios.value.flatMap(item => item.path_points.map(point => point.close)),
    ...props.forecast.key_levels.map(level => level.price),
  ]
  const low = Math.min(...values)
  const high = Math.max(...values)
  const pad = (high - low) * 0.06

  return {
    backgroundColor: 'transparent',
    animation: false,
    grid: { left: 58, right: 132, top: 20, bottom: 32 },
    tooltip: {
      trigger: 'axis',
      axisPointer: { type: 'line' },
      formatter: tooltipHtml,
    },
    xAxis: {
      type: 'time',
      axisLine: { lineStyle: { color: BORDER } },
      axisLabel: { color: MUTED, fontSize: 11, formatter: '{MM}-{dd}', hideOverlap: true },
      splitLine: { show: false },
    },
    yAxis: {
      type: 'value',
      min: Math.floor(low - pad),
      max: Math.ceil(high + pad),
      axisLabel: { color: MUTED, fontSize: 11 },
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
  margin-bottom: 8px;
  color: var(--report-muted);
  font-size: 11px;
}

.path-legend {
  display: flex;
  flex-wrap: wrap;
  gap: 14px;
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
  height: 420px;
}

.path-chart-empty {
  display: grid;
  place-items: center;
  height: 240px;
  color: var(--report-muted);
  font-size: 12px;
}

.path-chart-note {
  margin-top: 6px;
  color: var(--report-muted);
  font-size: 10px;
}

@media (max-width: 820px) {
  .path-chart-canvas {
    height: 320px;
  }
}
</style>
