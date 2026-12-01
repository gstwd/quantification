<template>
  <div class="chart-card">
    <div class="card-header">
      <span class="card-title">{{ title }}<HelpTip v-if="help" :text="help" /></span>
      <div class="card-header-right">
        <span v-for="badge in badges" :key="badge" class="card-badge">{{ badge }}</span>
      </div>
    </div>
    <div v-if="!hasData" class="chart-placeholder">
      暂无数据，请到<RouterLink :to="`/data-management?dataset=${dataset}`">数据管理页</RouterLink>执行同步
    </div>
    <div v-else ref="chartEl" class="chart-container" :style="{ height: `${chartHeight}px` }"></div>
  </div>
</template>

<script setup lang="ts">
/**
 * 宏观看板图表卡片：一个或多个上下堆叠的面板共用时间轴（小多图），
 * 每个面板一个纵轴与单位，不使用双纵轴。
 */
import { computed, ref, watch } from 'vue'
import { RouterLink } from 'vue-router'
import type { EChartsCoreOption } from 'echarts'

import HelpTip from '../HelpTip.vue'
import { useChart } from '../../composables/useChart'
import type { MacroChartPanel } from '../../utils/macroSeries'

const props = withDefaults(defineProps<{
  title: string
  help?: string
  panels: MacroChartPanel[]
  /** 标题右侧徽标（最新读数） */
  badges?: string[]
  /** 空数据时跳转的数据集 */
  dataset?: string
  /** 数值小数位 */
  digits?: number
}>(), { help: '', badges: () => [], dataset: 'macro_indicator', digits: 2 })

const chartEl = ref<HTMLElement | null>(null)
const chart = useChart(chartEl)

const hasData = computed(() => props.panels.some(p => p.series.some(s => s.data.length > 0)))
const chartHeight = computed(() => (props.panels.length === 1 ? 330 : 90 + props.panels.length * 170))

const MUTED = '#94a3b8'
const BORDER = '#334155'

/** 构建 ECharts 配置 */
function buildOption(): EChartsCoreOption {
  const n = props.panels.length
  const top = 44
  const bottom = 64
  const gap = 40
  const plotHeight = chartHeight.value - top - bottom
  const panelHeight = (plotHeight - gap * (n - 1)) / n
  const grids = props.panels.map((_, i) => ({
    left: 64, right: 28, top: top + i * (panelHeight + gap), height: panelHeight,
  }))
  const xAxes = props.panels.map((_, i) => ({
    type: 'time', gridIndex: i,
    axisLine: { lineStyle: { color: BORDER } },
    axisLabel: { color: MUTED, fontSize: 11, show: i === n - 1 },
    axisTick: { show: i === n - 1 },
    splitLine: { show: false },
  }))
  const yAxes = props.panels.map((panel, i) => ({
    type: 'value', gridIndex: i, scale: true, name: panel.unit,
    nameTextStyle: { color: MUTED, fontSize: 11, align: 'right' },
    axisLabel: { color: MUTED, fontSize: 11 },
    splitLine: { lineStyle: { color: BORDER, type: 'dashed', opacity: 0.6 } },
  }))
  const units = new Map<string, string>()
  const series = props.panels.flatMap((panel, i) => {
    const items: Record<string, unknown>[] = panel.series.map(s => {
      units.set(s.name, panel.unit)
      return {
        name: s.name,
        type: s.type ?? 'line',
        xAxisIndex: i,
        yAxisIndex: i,
        data: s.data,
        step: s.step ? 'end' : false,
        symbol: 'none',
        showSymbol: false,
        lineStyle: { color: s.color, width: 2 },
        itemStyle: { color: s.color, borderRadius: [2, 2, 0, 0] },
        barMaxWidth: 8,
      }
    })
    if (panel.markLines?.length) {
      items.push({
        type: 'line', xAxisIndex: i, yAxisIndex: i, data: [], silent: true,
        markLine: {
          silent: true, symbol: 'none',
          lineStyle: { color: MUTED, type: 'dashed', width: 1 },
          label: { color: MUTED, fontSize: 11, formatter: '{b}', position: 'insideEndTop' },
          data: panel.markLines.map(m => ({ yAxis: m.value, name: m.label })),
        },
      })
    }
    return items
  })
  const names = props.panels.flatMap(p => p.series.map(s => s.name))
  const axisIndexes = props.panels.map((_, i) => i)
  return {
    backgroundColor: 'transparent',
    animation: false,
    legend: names.length > 1 ? { data: names, top: 4, textStyle: { color: MUTED, fontSize: 12 } } : undefined,
    axisPointer: { link: [{ xAxisIndex: 'all' }] },
    tooltip: {
      trigger: 'axis',
      axisPointer: { type: 'line' },
      formatter: (params: unknown) => tooltipHtml(params, units),
    },
    grid: grids,
    xAxis: xAxes,
    yAxis: yAxes,
    dataZoom: [
      { type: 'inside', xAxisIndex: axisIndexes },
      {
        type: 'slider', xAxisIndex: axisIndexes, bottom: 8, height: 18,
        borderColor: BORDER, fillerColor: 'rgba(59,130,246,0.1)', textStyle: { color: MUTED, fontSize: 10 },
      },
    ],
    series,
  }
}

/** tooltip 内容：日期 + 每条序列的值与单位 */
function tooltipHtml(params: unknown, units: Map<string, string>): string {
  const list = Array.isArray(params) ? params : [params]
  const rows: string[] = []
  let day = ''
  for (const item of list) {
    if (typeof item !== 'object' || item === null) continue
    const record = item as { seriesName?: string; value?: unknown; marker?: string }
    if (!record.seriesName || !Array.isArray(record.value)) continue
    const [x, y] = record.value as [string, number]
    day = day || String(x).slice(0, 10)
    const unit = units.get(record.seriesName) ?? ''
    rows.push(`${record.marker ?? ''}${record.seriesName}：${Number(y).toFixed(props.digits)} ${unit}`)
  }
  return day ? [`<b>${day}</b>`, ...rows].join('<br/>') : ''
}

watch([() => props.panels, chartEl], () => {
  if (chartEl.value && hasData.value) void chart.render(buildOption())
}, { flush: 'post', immediate: true })
</script>

<style scoped>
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
  padding: 12px 18px;
  border-bottom: 1px solid var(--border);
}
.card-title { font-size: 14px; font-weight: 600; }
.card-header-right { display: flex; flex-wrap: wrap; gap: 6px; margin-left: auto; justify-content: flex-end; }
.card-badge {
  font-size: 12px;
  font-weight: 600;
  color: var(--text);
  background: var(--surface-2);
  padding: 2px 8px;
  border-radius: 20px;
}
.chart-placeholder { padding: 48px; text-align: center; color: var(--text-muted); font-size: 13px; }
.chart-container { width: 100%; padding: 8px; }
</style>
