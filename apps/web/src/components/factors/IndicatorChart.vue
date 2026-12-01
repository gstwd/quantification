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
 * 上方为指数 K 线主图（可叠加均线、通道、背景高亮，以及突破 / 穿越 / 形态事件标记），
 * 下方为指标副图（折线 / 阈值着色柱体 / 面积、参考线、色带、均值 ±σ 或分位线、
 * 成交量柱、交叉与阈值穿越标注），两图共用时间轴并联动缩放；图表上方给出最新取值
 * 与形态描述。数据由父页面按预设分量查询后传入，派生分量在本组件内计算。
 */

import { computed, ref, watch } from 'vue'

import type { DailyBar, FactorRow } from '../../types/api'
import { useChart } from '../../composables/useChart'
import {
  FALL_COLOR,
  RISE_COLOR,
  barColor,
  detectBreakouts,
  detectCrosses,
  detectThresholdHits,
  eventTriggers,
  lastValidIndex,
  rangesAbove,
  seriesQuantile,
  seriesStats,
  type IndicatorComponent,
  type IndicatorPreset,
} from '../../utils/factorPresets'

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

/** 时间轴：优先使用 K 线交易日，缺 K 线时取各分量日期并集 */
const dates = computed<string[]>(() => {
  if (props.bars.length > 0) return props.bars.map(b => b.trade_date)
  const all = new Set<string>()
  for (const rows of Object.values(props.series)) {
    for (const row of rows) all.add(row.trade_date)
  }
  return [...all].sort()
})

/** 收盘价（与时间轴对齐；无 K 线时全为 null） */
const closes = computed<(number | null)[]>(() =>
  hasBars.value ? props.bars.map(b => b.close_price) : dates.value.map(() => null),
)

/** 各分量按时间轴对齐后的取值；派生分量按顺序在已有分量之上计算 */
const aligned = computed<Record<string, (number | null)[]>>(() => {
  const result: Record<string, (number | null)[]> = {}
  for (const component of props.components) {
    if (component.compute) {
      result[component.key] = component.compute({ values: result, closes: closes.value })
      continue
    }
    const byDate = new Map<string, number | null>()
    for (const row of props.series[component.key] ?? []) byDate.set(row.trade_date, row.factor_value_numeric)
    result[component.key] = dates.value.map(d => byDate.get(d) ?? null)
  }
  return result
})

/** 画成线 / 柱 / 面积的分量（事件分量只在 K 线上打标记） */
const plotComponents = computed(() => props.components.filter(c => c.kind !== 'event'))

/** 事件分量的触发点 */
const eventHits = computed(() =>
  props.components
    .filter(c => c.kind === 'event')
    .flatMap(c => eventTriggers(aligned.value[c.key] ?? []).map(idx => ({ idx, component: c }))),
)

/** 收盘价穿越分量事件 */
const priceCrosses = computed(() => {
  const pc = props.preset.priceCross
  if (!pc || !hasBars.value) return []
  return detectCrosses(dates.value, closes.value, aligned.value[pc.key] ?? [])
})

/** 快慢线交叉事件 */
const crosses = computed(() => {
  const pair = props.preset.crossPair
  if (!pair) return []
  return detectCrosses(dates.value, aligned.value[pair[0]] ?? [], aligned.value[pair[1]] ?? [])
})

/** 阈值穿越事件 */
const thresholdHits = computed(() =>
  detectThresholdHits(dates.value, aligned.value, props.preset.thresholdEvents ?? []),
)

/** 通道突破事件（需要 K 线收盘价） */
const breakouts = computed(() => {
  const channel = props.preset.channel
  if (!channel || !hasBars.value) return []
  return detectBreakouts(
    dates.value,
    closes.value,
    aligned.value[channel.upperKey] ?? [],
    aligned.value[channel.lowerKey] ?? [],
  )
})

/** 各分量最后一个有效值下标中的最大者，作为「最新」日期 */
const latestIndex = computed(() => {
  let best = -1
  for (const component of props.components) {
    best = Math.max(best, lastValidIndex(aligned.value[component.key] ?? []))
  }
  return best
})

/** 最新形态描述 */
const descriptions = computed(() =>
  props.preset.describe({
    dates: dates.value,
    values: aligned.value,
    closes: closes.value,
    crosses: crosses.value,
    thresholdHits: thresholdHits.value,
    breakouts: breakouts.value,
    priceCrosses: priceCrosses.value,
  }),
)

/** 通道突破文案 */
const channelLabels = computed(() => props.preset.channel?.labels ?? {
  up: '收盘突破上轨',
  down: '收盘跌破下轨',
  upShort: '突',
  downShort: '破',
})

/**
 * 取分量在最新日期的值。
 *
 * @param key - 分量键
 * @returns 取值，缺失时为 null
 */
function latestValue(key: string): number | null {
  if (latestIndex.value < 0) return null
  return aligned.value[key]?.[latestIndex.value] ?? null
}

/**
 * 格式化指标数值。
 *
 * @param value - 数值
 * @returns 保留 2 位小数的文本，缺失时为 —
 */
function formatValue(value: number | null | undefined): string {
  return value === null || value === undefined ? '—' : value.toFixed(2)
}

/**
 * 格式化成交量 / 成交额（万、亿）。
 *
 * @param value - 原始数值
 * @param digits - 小数位数，坐标轴刻度用 0
 * @returns 带单位的文本
 */
function formatVolume(value: number | null | undefined, digits = 2): string {
  if (value === null || value === undefined) return '—'
  const abs = Math.abs(value)
  if (abs >= 1e8) return `${(value / 1e8).toFixed(digits)}亿`
  if (abs >= 1e4) return `${(value / 1e4).toFixed(digits)}万`
  return value.toFixed(0)
}

/**
 * 分量取值的展示颜色：柱体按阈值着色，折线用自身颜色。
 *
 * @param component - 分量
 * @param value - 当前取值
 * @returns 颜色
 */
function chipColor(component: IndicatorComponent, value: number | null): string {
  if (component.kind === 'event') return value === 1 ? component.color : '#64748b'
  if (component.kind === 'bar' && component.barColorByPrice) return '#94a3b8'
  return component.kind === 'bar' ? barColor(value, component.barThresholds) : component.color
}

/**
 * 分量取值的展示文本：事件分量显示是否处于有效期。
 *
 * @param component - 分量
 * @param value - 当前取值
 * @returns 文本
 */
function chipText(component: IndicatorComponent, value: number | null): string {
  if (component.kind === 'event') return value === 1 ? '有效' : '—'
  return formatValue(value)
}

/**
 * 柱体颜色：按价格着色时取当日涨跌，否则按阈值。
 *
 * @param component - 分量
 * @param value - 取值
 * @param idx - 时间轴下标
 * @returns 颜色
 */
function barItemColor(component: IndicatorComponent, value: number | null, idx: number): string {
  if (component.barColorByPrice) {
    const pct = props.bars[idx]?.change_pct ?? null
    return pct === null ? '#64748b' : pct >= 0 ? RISE_COLOR : FALL_COLOR
  }
  return barColor(value, component.barThresholds)
}

/** 当日量能（成交量或成交额） */
function volumeOf(bar: DailyBar): number | null {
  return props.preset.volumePane === 'amount' ? bar.turnover : bar.volume
}

/**
 * 某分量系列上的事件标记：交叉（挂在快线）与阈值穿越。
 *
 * @param key - 分量键
 * @returns markPoint 数据项
 */
function markPointsFor(key: string): Record<string, unknown>[] {
  const points: Record<string, unknown>[] = []
  if (props.preset.crossPair?.[0] === key) {
    for (const c of crosses.value) {
      points.push({
        coord: [c.trade_date, c.value],
        value: c.kind === 'golden' ? '金' : '死',
        itemStyle: { color: c.kind === 'golden' ? RISE_COLOR : FALL_COLOR },
      })
    }
  }
  for (const hit of thresholdHits.value) {
    if (hit.event.key !== key) continue
    points.push({ coord: [hit.trade_date, hit.value], value: hit.event.short, itemStyle: { color: hit.event.color } })
  }
  const extreme = props.components.find(c => c.key === key)?.markExtreme
  if (extreme) {
    points.push({
      type: extreme.mode,
      name: extreme.label,
      symbol: 'pin',
      symbolSize: 40,
      itemStyle: { color: FALL_COLOR },
      label: { color: '#f8fafc', fontSize: 9, formatter: (p: { value?: unknown }) => formatValue(Number(p.value)) },
    })
  }
  return points
}

/**
 * 某分量系列上的参考线：首个副图分量承载固定参考线，统计分量承载均值 ±kσ 线。
 *
 * @param key - 分量键
 * @param withReference - 是否附带预设的固定参考线
 * @returns markLine 数据项
 */
function markLinesFor(key: string, withReference: boolean): Record<string, unknown>[] {
  const lines: Record<string, unknown>[] = withReference
    ? props.preset.referenceLines.map(line => ({ yAxis: line.value, name: line.label }))
    : []
  const dyn = props.preset.dynamicBands
  if (dyn && dyn.key === key && dyn.quantiles) {
    for (const q of dyn.quantiles) {
      const value = seriesQuantile(aligned.value[key] ?? [], q)
      if (value === null) continue
      const color = q === 0.5 ? '#94a3b8' : '#f59e0b'
      lines.push({
        yAxis: value,
        lineStyle: { color, type: q === 0.5 ? 'solid' : 'dashed' },
        label: { formatter: `${(q * 100).toFixed(0)}%分位` },
      })
    }
  } else if (dyn && dyn.key === key) {
    const stats = seriesStats(aligned.value[key] ?? [])
    if (stats) {
      lines.push({
        yAxis: stats.mean,
        name: '均值',
        lineStyle: { color: '#94a3b8', type: 'solid', width: 1 },
        label: { formatter: `均值 ${stats.mean.toFixed(2)}` },
      })
      for (const k of dyn.multiples ?? []) {
        const color = k >= 2 ? '#ef4444' : '#f59e0b'
        lines.push(
          { yAxis: stats.mean + k * stats.std, lineStyle: { color, type: 'dashed' }, label: { formatter: `+${k}σ` } },
          { yAxis: stats.mean - k * stats.std, lineStyle: { color, type: 'dashed' }, label: { formatter: `−${k}σ` } },
        )
      }
    }
  }
  return lines
}

/**
 * 构建分量系列。
 *
 * @param axisOf - 分量所在坐标轴下标
 * @returns ECharts series 配置
 */
function buildComponentSeries(axisOf: (c: IndicatorComponent) => number): Record<string, unknown>[] {
  // 参考线与区间带挂在第一个副图分量上
  const firstSub = plotComponents.value.find(c => (c.pane ?? 'sub') === 'sub')
  return plotComponents.value.map((component) => {
    const values = aligned.value[component.key] ?? []
    const axis = axisOf(component)
    const base: Record<string, unknown> = {
      name: component.label,
      xAxisIndex: axis,
      yAxisIndex: axis,
      markPoint: {
        symbol: 'circle',
        symbolSize: 14,
        animation: false,
        label: { color: '#0f172a', fontSize: 9, fontWeight: 'bold' },
        data: markPointsFor(component.key),
      },
    }
    if (component.kind === 'bar') {
      Object.assign(base, {
        type: 'bar',
        barMaxWidth: 6,
        // 系列级颜色供图例使用，单根柱体按阈值覆盖
        itemStyle: { color: RISE_COLOR },
        data: values.map((v, i) => ({ value: v, itemStyle: { color: barItemColor(component, v, i) } })),
      })
    } else {
      Object.assign(base, {
        type: 'line',
        data: values,
        showSymbol: false,
        connectNulls: false,
        lineStyle: { color: component.color, width: component.width ?? 1.4 },
        itemStyle: { color: component.color },
      })
      if (component.step) base.step = 'middle'
      if (component.kind === 'area') {
        base.areaStyle = { color: component.areaColor ?? component.color, origin: 'auto' }
      }
    }
    const markLines = markLinesFor(component.key, component === firstSub)
    if (markLines.length > 0) {
      base.markLine = {
        symbol: 'none',
        silent: true,
        animation: false,
        lineStyle: { color: '#64748b', type: 'dashed', width: 1 },
        label: { color: '#94a3b8', fontSize: 10, position: 'insideEndTop' },
        data: markLines,
      }
    }
    if (component === firstSub) {
      base.markArea = {
        silent: true,
        label: { color: '#94a3b8', fontSize: 10, position: 'insideTopLeft' },
        data: props.preset.bands.map(band => [
          { yAxis: band.to, name: band.label, itemStyle: { color: band.color } },
          { yAxis: band.from },
        ]),
      }
    }
    return base
  })
}

/**
 * 构建通道填充的辅助系列（下轨为基座，上下轨差值堆叠填充）。
 *
 * @param axis - 所在坐标轴下标
 * @returns ECharts series 配置
 */
function buildChannelSeries(axis: number): Record<string, unknown>[] {
  const channel = props.preset.channel
  if (!channel) return []
  const upper = aligned.value[channel.upperKey] ?? []
  const lower = aligned.value[channel.lowerKey] ?? []
  const common = {
    type: 'line',
    xAxisIndex: axis,
    yAxisIndex: axis,
    stack: '__channel',
    showSymbol: false,
    silent: true,
    lineStyle: { opacity: 0 },
    tooltip: { show: false },
  }
  return [
    { ...common, name: '__channel_base', data: lower },
    {
      ...common,
      name: '__channel_fill',
      areaStyle: { color: channel.fill },
      data: upper.map((u, i) => {
        const l = lower[i]
        return u === null || l === null ? null : u - l
      }),
    },
  ]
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
  const date = dates.value[idx]
  const lines = [`<b>${date}</b>`]
  const bar = props.bars[idx]
  if (bar) {
    const pct = bar.change_pct
    const pctColor = pct === null ? '#94a3b8' : pct >= 0 ? RISE_COLOR : FALL_COLOR
    lines.push(
      `开 ${formatValue(bar.open_price)}　高 ${formatValue(bar.high_price)}`,
      `低 ${formatValue(bar.low_price)}　收 ${formatValue(bar.close_price)}`,
      `涨跌 <span style="color:${pctColor}">${pct === null ? '—' : `${pct.toFixed(2)}%`}</span>`,
    )
    if (props.preset.volumePane) {
      lines.push(`${props.preset.volumePane === 'amount' ? '成交额' : '成交量'} ${formatVolume(volumeOf(bar))}`)
    }
  }
  for (const component of props.components) {
    const value = aligned.value[component.key]?.[idx] ?? null
    // 事件分量只在有效期内列出，避免五行「—」淹没其他信息
    if (component.kind === 'event' && value !== 1) continue
    lines.push(
      `<span style="color:${chipColor(component, value)}">●</span> ${component.label}：<b>${chipText(component, value)}</b>`,
    )
  }
  for (const hit of eventHits.value) {
    if (hit.idx === idx) lines.push(`<span style="color:${hit.component.color}">触发：${hit.component.label}</span>`)
  }
  const priceCross = priceCrosses.value.find(c => c.trade_date === date)
  if (priceCross && props.preset.priceCross) {
    const color = priceCross.kind === 'golden' ? RISE_COLOR : FALL_COLOR
    const text = props.preset.priceCross.labels[priceCross.kind === 'golden' ? 'up' : 'down']
    lines.push(`<span style="color:${color}">${text}</span>`)
  }
  const cross = crosses.value.find(c => c.trade_date === date)
  if (cross && props.preset.crossLabels) {
    const color = cross.kind === 'golden' ? RISE_COLOR : FALL_COLOR
    lines.push(`<span style="color:${color}">${props.preset.crossLabels[cross.kind]}</span>`)
  }
  for (const hit of thresholdHits.value) {
    if (hit.trade_date === date) lines.push(`<span style="color:${hit.event.color}">${hit.event.label}</span>`)
  }
  const breakout = breakouts.value.find(b => b.trade_date === date)
  if (breakout) {
    const color = breakout.kind === 'up' ? RISE_COLOR : FALL_COLOR
    lines.push(`<span style="color:${color}">${channelLabels.value[breakout.kind]}</span>`)
  }
  return lines.join('<br/>')
}

/**
 * 主图背景高亮：分量高于阈值的连续区间。
 *
 * @returns candlestick 的 markArea 配置；预设未声明时为 undefined
 */
function buildMainHighlight(): Record<string, unknown> | undefined {
  const hl = props.preset.mainHighlight
  if (!hl) return undefined
  const ranges = rangesAbove(dates.value, aligned.value[hl.key] ?? [], hl.above)
  return {
    silent: true,
    itemStyle: { color: hl.color },
    label: { show: false },
    data: ranges.map(([start, end]) => [{ xAxis: start, name: hl.label }, { xAxis: end }]),
  }
}

/**
 * K 线上的事件标记：形态事件触发点（标在最高价上方）与收盘价穿越点（上穿标在最低价、下穿标在最高价）。
 *
 * @returns candlestick 的 markPoint 数据项
 */
function buildEventPoints(): Record<string, unknown>[] {
  const points: Record<string, unknown>[] = eventHits.value.map(({ idx, component }) => ({
    coord: [dates.value[idx], props.bars[idx]?.high_price],
    value: component.eventShort ?? component.label.slice(0, 1),
    itemStyle: { color: component.color },
  }))
  const pc = props.preset.priceCross
  if (pc) {
    for (const c of priceCrosses.value) {
      const bar = props.bars[dates.value.indexOf(c.trade_date)]
      const up = c.kind === 'golden'
      points.push({
        coord: [c.trade_date, up ? bar?.low_price : bar?.high_price],
        value: up ? pc.shorts.up : pc.shorts.down,
        symbolRotate: up ? 180 : 0,
        label: { offset: [0, up ? 6 : 0] },
        itemStyle: { color: up ? RISE_COLOR : FALL_COLOR },
      })
    }
  }
  return points
}

/** 渲染主图与副图 */
async function render(): Promise<void> {
  if (!chartEl.value || dates.value.length === 0) return
  const axisCommon = {
    type: 'category',
    data: dates.value,
    boundaryGap: true,
    axisLine: { lineStyle: { color: '#334155' } },
  }
  const axisLabel = { color: '#94a3b8', fontSize: 11 }
  const splitLine = { lineStyle: { color: '#334155', type: 'dashed' } }
  const componentLegend = plotComponents.value.map(c => c.label)
  const zoomSlider = {
    type: 'slider',
    bottom: 8,
    height: 22,
    borderColor: '#334155',
    fillerColor: 'rgba(59,130,246,0.1)',
    handleStyle: { color: '#3b82f6' },
    textStyle: { color: '#94a3b8' },
  }

  if (!hasBars.value) {
    await chart.render({
      tooltip: { trigger: 'axis', formatter: tooltipFormatter },
      legend: { data: componentLegend, top: 4 },
      grid: { left: 60, right: 24, top: 36, bottom: 60 },
      xAxis: { ...axisCommon, axisLabel },
      yAxis: { scale: true, splitLine },
      dataZoom: [{ type: 'inside' }, zoomSlider],
      series: [...buildChannelSeries(0), ...buildComponentSeries(() => 0)],
    })
    return
  }

  const candleData = props.bars.map(b => [b.open_price, b.close_price, b.low_price, b.high_price])
  const breakoutPoints = breakouts.value.map((b) => {
    const bar = props.bars[dates.value.indexOf(b.trade_date)]
    return {
      coord: [b.trade_date, b.kind === 'up' ? bar?.high_price : bar?.low_price],
      value: b.kind === 'up' ? channelLabels.value.upShort : channelLabels.value.downShort,
      symbolRotate: b.kind === 'up' ? 0 : 180,
      label: { offset: [0, b.kind === 'up' ? 0 : 6] },
      itemStyle: { color: b.kind === 'up' ? RISE_COLOR : FALL_COLOR },
    }
  })
  const candleSeries = {
    name: 'K线',
    type: 'candlestick',
    xAxisIndex: 0,
    yAxisIndex: 0,
    data: candleData,
    itemStyle: { color: RISE_COLOR, color0: FALL_COLOR, borderColor: RISE_COLOR, borderColor0: FALL_COLOR },
    markPoint: {
      symbol: 'pin',
      symbolSize: 28,
      animation: false,
      label: { color: '#0f172a', fontSize: 10, fontWeight: 'bold' },
      data: [...breakoutPoints, ...buildEventPoints()],
    },
    markArea: buildMainHighlight(),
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
      series: [candleSeries, ...buildChannelSeries(0), ...buildComponentSeries(() => 0)],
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
    ...buildChannelSeries(0),
    ...buildComponentSeries(c => ((c.pane ?? 'sub') === 'main' ? 0 : 1)),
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

watch([() => props.bars, () => props.series, () => props.components, chartEl], () => {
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
