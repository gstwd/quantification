<template>
  <div class="trend-chart">
    <div v-if="points < 2" class="trend-empty">
      至少两版情景路径预测后显示概率趋势（当前 {{ points }} 版）
    </div>
    <div v-else ref="chartEl" class="trend-canvas"></div>
  </div>
</template>

<script setup lang="ts">
/**
 * 情景概率趋势：各情景（按稳定的情景键连接）概率随基准日的变化。
 */
import { computed, onMounted, ref, watch } from 'vue'
import type { EChartsCoreOption } from 'echarts'

import { useChart } from '../../composables/useChart'
import type { ForecastPathHistoryItem, PersonalForecastDirection } from '../../types/api'

const props = defineProps<{
  /** 最近若干版情景路径（基准日升序，含当前版本） */
  history: ForecastPathHistoryItem[]
}>()

const chartEl = ref<HTMLElement | null>(null)
const chart = useChart(chartEl)

const MUTED = '#94a3b8'
const BORDER = '#334155'
const DIRECTION_COLORS: Record<PersonalForecastDirection, string> = {
  bullish: '#22c55e',
  neutral: '#d5a64a',
  bearish: '#ef4444',
}
const SYMBOLS = ['circle', 'rect', 'triangle', 'diamond', 'pin']

const points = computed(() => props.history.length)

/** 构建 ECharts 配置 */
function buildOption(): EChartsCoreOption {
  const dates = props.history.map(item => item.as_of_trade_date)
  const meta = new Map<string, { label: string; direction: PersonalForecastDirection }>()
  for (const item of props.history) {
    for (const scenario of item.scenarios) {
      meta.set(scenario.key, { label: scenario.label, direction: scenario.direction })
    }
  }
  const series = [...meta.entries()].map(([key, info], index) => ({
    name: info.label,
    type: 'line',
    data: props.history.map(item => {
      const found = item.scenarios.find(scenario => scenario.key === key)
      return found ? found.probability_pct : null
    }),
    connectNulls: false,
    symbol: SYMBOLS[index % SYMBOLS.length],
    symbolSize: 7,
    lineStyle: { color: DIRECTION_COLORS[info.direction], width: 2 },
    itemStyle: { color: DIRECTION_COLORS[info.direction] },
  }))
  return {
    backgroundColor: 'transparent',
    animation: false,
    legend: { top: 0, textStyle: { color: MUTED, fontSize: 11 } },
    tooltip: {
      trigger: 'axis',
      valueFormatter: (value: unknown) => (value == null ? '—' : `${Number(value).toFixed(0)}%`),
    },
    grid: { left: 44, right: 20, top: 34, bottom: 28 },
    xAxis: {
      type: 'category',
      data: dates.map(day => day.slice(5)),
      axisLine: { lineStyle: { color: BORDER } },
      axisLabel: { color: MUTED, fontSize: 11 },
    },
    yAxis: {
      type: 'value',
      min: 0,
      max: (value: { max: number }) => Math.min(100, Math.ceil((value.max + 10) / 10) * 10),
      axisLabel: { color: MUTED, fontSize: 11, formatter: '{value}%' },
      splitLine: { lineStyle: { color: BORDER, type: 'dashed', opacity: 0.5 } },
    },
    series,
  }
}

watch(
  () => [props.history, points.value],
  () => {
    if (points.value >= 2) void chart.render(buildOption())
  },
  { deep: true, flush: 'post' },
)

// 首次渲染必须等容器挂载；数据可能在挂载前就已就绪，不会再触发 watch。
onMounted(() => {
  if (points.value >= 2) void chart.render(buildOption())
})
</script>

<style scoped>
.trend-canvas {
  width: 100%;
  height: 220px;
}

.trend-empty {
  display: grid;
  place-items: center;
  height: 120px;
  color: var(--report-muted);
  font-size: 11px;
}
</style>
