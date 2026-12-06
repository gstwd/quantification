<template>
  <div class="ratio-chart">
    <div v-if="!points.length" class="ratio-chart-empty">暂无两条腿的日线，无法绘制比值</div>
    <div v-else ref="chartEl" class="ratio-chart-canvas"></div>
  </div>
</template>

<script setup lang="ts">
/**
 * 风格对比值小图：比值（分子收盘 / 分母收盘）与 MA20，预测窗口内标出以基准日比值为中心的
 * 中性带（落在带内到期记为中性），并画出判断给出的比值关键位。
 */
import { onMounted, ref, watch } from 'vue'
import type { EChartsCoreOption } from 'echarts'

import { useChart } from '../../composables/useChart'
import type { StyleKeyLevel, StyleRatioPoint } from '../../types/api'

const props = withDefaults(
  defineProps<{
    points: StyleRatioPoint[]
    asOf: string
    endDate: string
    lastRatio: number
    /** 20 日比值变化的中性带（%） */
    bandPct: number
    keyLevels?: StyleKeyLevel[]
  }>(),
  { keyLevels: () => [] },
)

const chartEl = ref<HTMLElement | null>(null)
const chart = useChart(chartEl)

const MUTED = '#94a3b8'
const BORDER = '#334155'
const LEVEL_COLORS: Record<StyleKeyLevel['kind'], string> = {
  resistance: '#ef8f80',
  support: '#6fcf97',
}

/**
 * 计算简单移动平均，样本不足时为空。
 *
 * @param values - 比值序列
 * @param period - 均线周期
 * @returns 与输入对齐的均线值
 */
function movingAverage(values: number[], period: number): Array<number | null> {
  return values.map((_, index) => {
    if (index + 1 < period) return null
    const window = values.slice(index - period + 1, index + 1)
    return window.reduce((sum, value) => sum + value, 0) / period
  })
}

/** 构建 ECharts 配置 */
function buildOption(): EChartsCoreOption {
  const ratios = props.points.map(point => point.ratio)
  const ma20 = movingAverage(ratios, 20)
  const before = props.points.filter(point => point.trade_date <= props.asOf)
  const after = props.points.filter(point => point.trade_date >= props.asOf)
  const upper = props.lastRatio * (1 + props.bandPct / 100)
  const lower = props.lastRatio * (1 - props.bandPct / 100)
  const values = [...ratios, upper, lower, ...props.keyLevels.map(level => level.ratio)]
  const low = Math.min(...values)
  const high = Math.max(...values)
  const pad = (high - low) * 0.08 || props.lastRatio * 0.01
  const series: Record<string, unknown>[] = [
    {
      name: '比值',
      type: 'line',
      data: before.map(point => [point.trade_date, point.ratio]),
      symbol: 'none',
      z: 4,
      lineStyle: { color: '#e2e8f0', width: 1.8 },
      itemStyle: { color: '#e2e8f0' },
      markArea: {
        silent: true,
        itemStyle: { color: 'rgba(213, 166, 74, 0.1)' },
        data: [[{ xAxis: props.asOf, yAxis: lower }, { xAxis: props.endDate, yAxis: upper }]],
      },
      markLine: {
        silent: true,
        symbol: 'none',
        data: props.keyLevels.map(level => ({
          yAxis: level.ratio,
          name: level.label,
          lineStyle: { color: LEVEL_COLORS[level.kind], type: 'dashed', width: 1, opacity: 0.75 },
          label: { color: LEVEL_COLORS[level.kind], fontSize: 10, formatter: '{b}', position: 'insideStartTop' },
        })),
      },
    },
    {
      name: 'MA20',
      type: 'line',
      data: props.points.map((point, index) => [point.trade_date, ma20[index]]),
      symbol: 'none',
      z: 3,
      lineStyle: { color: '#7eb5ff', width: 1, opacity: 0.8 },
      itemStyle: { color: '#7eb5ff' },
    },
  ]
  if (after.length > 1) {
    series.push({
      name: '预测期比值',
      type: 'line',
      data: after.map(point => [point.trade_date, point.ratio]),
      symbol: 'circle',
      symbolSize: 3,
      z: 5,
      lineStyle: { color: '#ffffff', width: 2.2 },
      itemStyle: { color: '#ffffff' },
    })
  }
  return {
    backgroundColor: 'transparent',
    animation: false,
    grid: { left: 52, right: 14, top: 12, bottom: 26 },
    tooltip: {
      trigger: 'axis',
      valueFormatter: (value: unknown) => (typeof value === 'number' ? value.toFixed(4) : '—'),
    },
    xAxis: {
      type: 'time',
      max: props.endDate,
      axisLine: { lineStyle: { color: BORDER } },
      axisLabel: { color: MUTED, fontSize: 10, formatter: '{MM}-{dd}', hideOverlap: true },
      splitLine: { show: false },
    },
    yAxis: {
      type: 'value',
      min: low - pad,
      max: high + pad,
      axisLabel: {
        color: MUTED,
        fontSize: 10,
        showMinLabel: false,
        showMaxLabel: false,
        formatter: (value: number) => value.toFixed(3),
      },
      splitLine: { lineStyle: { color: BORDER, type: 'dashed', opacity: 0.5 } },
    },
    series,
  }
}

watch(
  () => [props.points, props.keyLevels, props.lastRatio, props.bandPct],
  () => {
    if (props.points.length) void chart.render(buildOption())
  },
  { deep: true, flush: 'post' },
)

// 首次渲染必须等容器挂载；数据可能在挂载前就已就绪，不会再触发 watch。
onMounted(() => {
  if (props.points.length) void chart.render(buildOption())
})
</script>

<style scoped>
.ratio-chart-canvas {
  width: 100%;
  height: 200px;
}

.ratio-chart-empty {
  display: grid;
  place-items: center;
  height: 120px;
  color: var(--report-muted);
  font-size: 11px;
}
</style>
