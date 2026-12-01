<template>
  <div class="indicator-chart">
    <div v-if="latestIndex >= 0" class="summary">
      <div class="summary-head">
        <span class="summary-date">{{ dates[latestIndex] }}</span>
        <span
          v-for="component in components"
          :key="component.key"
          class="value-chip"
          :style="{ borderColor: chipColor(component, latestValue(component.key)) }"
        >
          <span class="value-label">{{ component.label }}</span>
          <span class="value-num mono" :style="{ color: chipColor(component, latestValue(component.key)) }">
            {{ chipText(component, latestValue(component.key)) }}
          </span>
        </span>
      </div>
      <ul v-if="descriptions.length > 0" class="summary-list">
        <li v-for="line in descriptions" :key="line">{{ line }}</li>
      </ul>
      <p class="summary-note">以上为指标形态描述，仅用于研究阅读，不构成交易信号。</p>
    </div>
    <div ref="chartEl" class="chart-box" :class="heightClass"></div>
  </div>
</template>

<script setup lang="ts">
/**
 * 因子专属指标图（MACD、KDJ、RSI、多均线、通道、量比、估值分位、形态事件等）。
 *
 * 上方为指数 K 线主图（可叠加均线、通道、背景高亮，突破 / 穿越 / 形态事件标记与背离连线），
 * 下方为指标副图（折线 / 阈值着色柱体 / 面积、参考线、色带、均值 ±σ 或分位线、
 * 成交量柱、交叉、阈值穿越与背离标注），两图共用时间轴并联动缩放；图表上方给出最新取值
 * 与形态描述。数据由父页面按预设分量查询后传入，派生分量在本组件内计算；
 * 系列与标注的构建逻辑在 utils/indicatorSeries.ts，与指数详情页多副图共用。
 */

import { computed, ref, watch } from 'vue'

import type { DailyBar, FactorRow } from '../../types/api'
import { useChart } from '../../composables/useChart'
import { FALL_COLOR, RISE_COLOR, type IndicatorComponent, type IndicatorPreset } from '../../utils/factorPresets'
import {
  barTooltipLines,
  buildCandleDivergenceLines,
  buildCandleEventPoints,
  buildChannelSeries,
  buildComponentSeries,
  buildIndicatorContext,
  buildMainHighlightData,
  chipColor,
  chipText,
  describeIndicator,
  formatVolume,
  indicatorTooltipLines,
  latestIndexOf,
} from '../../utils/indicatorSeries'

const props = defineProps<{
  /** 专属展示预设 */
  preset: IndicatorPreset
  /** 按查询时参数解析出的分量列表（与 series 一一对应） */
  components: IndicatorComponent[]
  /** 指数日线（为空时所有分量画在同一张图） */
  bars: DailyBar[]
  /** 各分量的时间序列，键为分量键 */
  series: Record<string, FactorRow[]>
}>()

const chartEl = ref<HTMLElement | null>(null)
const chart = useChart(chartEl)

/** 是否有 K 线数据 */
const hasBars = computed(() => props.bars.length > 0)

/** 是否存在副图（有副图分量或量能柱） */
const hasSubPane = computed(
  () => Boolean(props.preset.volumePane) || props.components.some(c => (c.pane ?? 'sub') === 'sub'),
)

/** 图表高度档位 */
const heightClass = computed(() => {
  if (!hasBars.value) return 'h-single'
  return hasSubPane.value ? 'h-dual' : 'h-main'
})

/** 渲染上下文：时间轴、对齐序列与事件 */
const ctx = computed(() => buildIndicatorContext(props.preset, props.components, props.bars, props.series))

/** 时间轴 */
const dates = computed(() => ctx.value.dates)

/** 「最新」日期下标 */
const latestIndex = computed(() => latestIndexOf(ctx.value))

/** 最新形态描述 */
const descriptions = computed(() => describeIndicator(ctx.value))

/**
 * 取分量在最新日期的值。
 *
 * @param key - 分量键
 * @returns 取值，缺失时为 null
 */
function latestValue(key: string): number | null {
  if (latestIndex.value < 0) return null
  return ctx.value.aligned[key]?.[latestIndex.value] ?? null
}

/** 当日量能（成交量或成交额） */
function volumeOf(bar: DailyBar): number | null {
  return props.preset.volumePane === 'amount' ? bar.turnover : bar.volume
}

/**
 * 生成 tooltip 文本：K 线 OHLC、涨跌幅、量能、各分量取值与当日事件。
 *
 * @param raw - ECharts 回调参数
 * @returns HTML 文本
 */
function tooltipFormatter(raw: unknown): string {
  const list = (Array.isArray(raw) ? raw : [raw]) as { dataIndex?: number }[]
  const idx = list[0]?.dataIndex
  if (idx === undefined) return ''
  const lines = [`<b>${dates.value[idx]}</b>`]
  const bar = props.bars[idx]
  if (bar) {
    lines.push(...barTooltipLines(bar))
    if (props.preset.volumePane) {
      lines.push(`${props.preset.volumePane === 'amount' ? '成交额' : '成交量'} ${formatVolume(volumeOf(bar))}`)
    }
  }
  lines.push(...indicatorTooltipLines(ctx.value, idx))
  return lines.join('<br/>')
}

/** 渲染主图与副图 */
async function render(): Promise<void> {
  const c = ctx.value
  if (!chartEl.value || c.dates.length === 0) return
  const axisCommon = {
    type: 'category',
    data: c.dates,
    boundaryGap: true,
    axisLine: { lineStyle: { color: '#334155' } },
  }
  const axisLabel = { color: '#94a3b8', fontSize: 11 }
  const splitLine = { lineStyle: { color: '#334155', type: 'dashed' } }
  const componentLegend = props.components.filter(x => x.kind !== 'event').map(x => x.label)
  const zoomSlider = {
    type: 'slider',
    bottom: 8,
    height: 22,
    borderColor: '#334155',
    fillerColor: 'rgba(59,130,246,0.1)',
    handleStyle: { color: '#3b82f6' },
    textStyle: { color: '#94a3b8' },
  }
  const axisAt = (n: number) => () => ({ x: n, y: n })

  if (!hasBars.value) {
    await chart.render({
      tooltip: { trigger: 'axis', formatter: tooltipFormatter },
      legend: { data: componentLegend, top: 4 },
      grid: { left: 60, right: 24, top: 36, bottom: 60 },
      xAxis: { ...axisCommon, axisLabel },
      yAxis: { scale: true, splitLine },
      dataZoom: [{ type: 'inside' }, zoomSlider],
      series: [...buildChannelSeries(c, 0), ...buildComponentSeries(c, axisAt(0))],
    })
    return
  }

  const highlight = buildMainHighlightData(c)
  const divergenceLines = buildCandleDivergenceLines(c)
  const candleSeries = {
    name: 'K线',
    type: 'candlestick',
    xAxisIndex: 0,
    yAxisIndex: 0,
    data: props.bars.map(b => [b.open_price, b.close_price, b.low_price, b.high_price]),
    itemStyle: { color: RISE_COLOR, color0: FALL_COLOR, borderColor: RISE_COLOR, borderColor0: FALL_COLOR },
    markPoint: {
      symbol: 'pin',
      symbolSize: 28,
      animation: false,
      label: { color: '#0f172a', fontSize: 10, fontWeight: 'bold' },
      data: buildCandleEventPoints(c),
    },
    markArea: highlight.length > 0 ? { silent: true, data: highlight } : undefined,
    markLine: divergenceLines.length > 0
      ? { symbol: 'none', silent: true, animation: false, data: divergenceLines }
      : undefined,
  }
  const tooltip = {
    trigger: 'axis',
    axisPointer: { type: 'cross', link: [{ xAxisIndex: 'all' }] },
    formatter: tooltipFormatter,
  }

  if (!hasSubPane.value) {
    await chart.render({
      tooltip,
      legend: { data: ['K线', ...componentLegend], top: 4 },
      grid: { left: 64, right: 24, top: 36, bottom: 60 },
      xAxis: { ...axisCommon, axisLabel },
      yAxis: { scale: true, splitLine },
      dataZoom: [{ type: 'inside' }, zoomSlider],
      series: [candleSeries, ...buildChannelSeries(c, 0), ...buildComponentSeries(c, axisAt(0))],
    })
    return
  }

  const volumePane = props.preset.volumePane
  const volumeLabel = volumePane === 'amount' ? '成交额' : '成交量'
  const yAxis: Record<string, unknown>[] = [
    { gridIndex: 0, scale: true, splitLine },
    {
      gridIndex: 1,
      scale: true,
      splitNumber: 4,
      min: props.preset.yRange?.[0] ?? undefined,
      max: props.preset.yRange?.[1] ?? undefined,
      // 有量能柱时指标放右轴，左轴留给量能
      position: volumePane ? 'right' : 'left',
      name: props.preset.title,
      nameTextStyle: { color: '#94a3b8', align: volumePane ? 'right' : 'left' },
      splitLine: volumePane ? { show: false } : splitLine,
    },
  ]
  const series: Record<string, unknown>[] = [
    candleSeries,
    ...buildChannelSeries(c, 0),
    ...buildComponentSeries(c, (x) => {
      const n = (x.pane ?? 'sub') === 'main' ? 0 : 1
      return { x: n, y: n }
    }),
  ]
  if (volumePane) {
    yAxis.push({
      gridIndex: 1,
      position: 'left',
      splitNumber: 3,
      splitLine,
      axisLabel: { color: '#94a3b8', fontSize: 10, formatter: (v: number) => formatVolume(v, 0) },
    })
    series.push({
      name: volumeLabel,
      type: 'bar',
      xAxisIndex: 1,
      yAxisIndex: 2,
      barMaxWidth: 6,
      z: 1,
      itemStyle: { color: 'rgba(148,163,184,0.45)' },
      data: props.bars.map(b => ({
        value: volumeOf(b),
        itemStyle: {
          // 量能柱按当日涨跌着色，与 K 线颜色一致
          color: (b.close_price ?? 0) >= (b.open_price ?? 0) ? 'rgba(34,197,94,0.45)' : 'rgba(239,68,68,0.45)',
        },
      })),
    })
  }

  await chart.render({
    tooltip,
    axisPointer: { link: [{ xAxisIndex: 'all' }] },
    legend: { data: ['K线', ...componentLegend, ...(volumePane ? [volumeLabel] : [])], top: 4 },
    grid: [
      { left: 64, right: volumePane ? 56 : 24, top: 36, height: '46%' },
      { left: 64, right: volumePane ? 56 : 24, top: '62%', bottom: 60 },
    ],
    xAxis: [
      { ...axisCommon, gridIndex: 0, axisLabel: { show: false } },
      { ...axisCommon, gridIndex: 1, axisLabel },
    ],
    yAxis,
    dataZoom: [
      { type: 'inside', xAxisIndex: [0, 1] },
      { ...zoomSlider, xAxisIndex: [0, 1] },
    ],
    series,
  })
}

watch([ctx, chartEl], () => {
  void render()
}, { flush: 'post', immediate: true })
</script>

<style scoped>
.indicator-chart { display: flex; flex-direction: column; gap: 12px; }
.summary {
  border: 1px solid var(--border);
  border-radius: var(--radius-sm);
  background: rgba(255, 255, 255, 0.02);
  padding: 12px 14px;
  display: flex;
  flex-direction: column;
  gap: 8px;
}
.summary-head { display: flex; flex-wrap: wrap; align-items: center; gap: 8px; }
.summary-date { font-size: 13px; color: var(--text-muted); margin-right: 4px; }
.value-chip {
  display: inline-flex;
  align-items: baseline;
  gap: 6px;
  border: 1px solid var(--border);
  border-radius: 999px;
  padding: 2px 10px;
  font-size: 12px;
}
.value-label { color: var(--text-muted); }
.value-num { font-weight: 600; }
.mono { font-family: var(--font-mono, ui-monospace, monospace); }
.summary-list { margin: 0; padding-left: 18px; display: flex; flex-direction: column; gap: 2px; font-size: 13px; }
.summary-note { margin: 0; font-size: 11px; color: var(--text-muted); }
.chart-box { width: 100%; }
.chart-box.h-dual { height: 560px; }
.chart-box.h-main { height: 460px; }
.chart-box.h-single { height: 360px; }
</style>
