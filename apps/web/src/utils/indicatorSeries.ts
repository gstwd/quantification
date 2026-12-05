/**
 * 因子专属指标图的纯渲染函数。
 *
 * 因子详情页的专属图（单副图）与指数详情页的多副图都按「预设 + 分量 + 对齐序列」绘制，
 * 这里集中实现分量对齐、事件识别、ECharts 系列与标注、tooltip 文本等不依赖布局的逻辑；
 * 坐标轴 / grid 布局由各自组件决定，通过 axisOf 回调指定分量所在坐标轴。
 */

import type { DailyBar, FactorRow } from '../types/api'
import {
  FALL_COLOR,
  RISE_COLOR,
  barColor,
  detectBreakouts,
  detectCrosses,
  detectDivergences,
  detectThresholdHits,
  eventTriggers,
  lastValidIndex,
  rangesAbove,
  seriesQuantile,
  seriesStats,
  type IndicatorBreakout,
  type IndicatorComponent,
  type IndicatorCross,
  type IndicatorDivergence,
  type IndicatorPreset,
  type IndicatorThresholdHit,
} from './factorPresets'

/** 事件分量的一次触发 */
export interface IndicatorEventHit {
  idx: number
  component: IndicatorComponent
}

/** 按对齐序列识别出的各类事件 */
export interface IndicatorEvents {
  eventHits: IndicatorEventHit[]
  priceCrosses: IndicatorCross[]
  crosses: IndicatorCross[]
  thresholdHits: IndicatorThresholdHit[]
  breakouts: IndicatorBreakout[]
  divergences: IndicatorDivergence[]
}

/** 背离连线与标记的颜色：顶背离用下跌色，底背离用上涨色 */
const DIVERGENCE_COLOR = { top: FALL_COLOR, bottom: RISE_COLOR }

/** 渲染一个预设所需的全部输入 */
export interface IndicatorContext {
  preset: IndicatorPreset
  components: IndicatorComponent[]
  /** 指数日线（可为空） */
  bars: DailyBar[]
  /** 时间轴 */
  dates: string[]
  /** 收盘价（与时间轴对齐；无 K 线时全为 null） */
  closes: (number | null)[]
  /** 各分量对齐后的取值 */
  aligned: Record<string, (number | null)[]>
  events: IndicatorEvents
}

/** 构建分量系列的可选项 */
export interface ComponentSeriesOptions {
  /** 系列 id 前缀，同一图上画多个预设时用于区分 */
  idPrefix?: string
  /** 线条与柱体不透明度（叠加在 K 线主图上时降低） */
  opacity?: number
  /** 是否在首个副图分量上附带预设的固定参考线与区间带，默认 true */
  withReference?: boolean
  /** 是否在该分量系列上画事件标记（交叉、阈值穿越、背离、极值），缺省都画 */
  marksFor?: (component: IndicatorComponent) => boolean
}

/**
 * 生成时间轴：优先使用 K 线交易日，缺 K 线时取各分量日期并集。
 *
 * @param bars - 指数日线
 * @param series - 各分量时间序列
 * @returns 升序交易日
 */
export function buildDates(bars: DailyBar[], series: Record<string, FactorRow[]>): string[] {
  if (bars.length > 0) return bars.map(b => b.trade_date)
  const all = new Set<string>()
  for (const rows of Object.values(series)) {
    for (const row of rows) all.add(row.trade_date)
  }
  return [...all].sort()
}

/**
 * 把各分量按时间轴对齐；派生分量按顺序在已有分量之上计算。
 *
 * @param components - 分量列表
 * @param series - 各分量时间序列，键为分量键
 * @param dates - 时间轴
 * @param closes - 收盘价
 * @returns 分量键 → 对齐序列
 */
export function alignComponents(
  components: IndicatorComponent[],
  series: Record<string, FactorRow[]>,
  dates: string[],
  closes: (number | null)[],
): Record<string, (number | null)[]> {
  const result: Record<string, (number | null)[]> = {}
  for (const component of components) {
    if (component.compute) {
      result[component.key] = component.compute({ values: result, closes })
      continue
    }
    const byDate = new Map<string, number | null>()
    for (const row of series[component.key] ?? []) byDate.set(row.trade_date, row.factor_value_numeric)
    result[component.key] = dates.map(d => byDate.get(d) ?? null)
  }
  return result
}

/**
 * 识别预设声明的各类事件。
 *
 * @param preset - 预设
 * @param components - 分量列表
 * @param dates - 时间轴
 * @param closes - 收盘价
 * @param aligned - 对齐序列
 * @param bars - 指数日线（价格类事件与背离需要；为空时不识别）
 * @returns 事件集合
 */
export function computeIndicatorEvents(
  preset: IndicatorPreset,
  components: IndicatorComponent[],
  dates: string[],
  closes: (number | null)[],
  aligned: Record<string, (number | null)[]>,
  bars: DailyBar[],
): IndicatorEvents {
  const hasBars = bars.length > 0
  const eventHits = components
    .filter(c => c.kind === 'event')
    .flatMap(c => eventTriggers(aligned[c.key] ?? []).map(idx => ({ idx, component: c })))
  const pc = preset.priceCross
  const priceCrosses = pc && hasBars ? detectCrosses(dates, closes, aligned[pc.key] ?? []) : []
  const pair = preset.crossPair
  const crosses = pair ? detectCrosses(dates, aligned[pair[0]] ?? [], aligned[pair[1]] ?? []) : []
  const thresholdHits = detectThresholdHits(dates, aligned, preset.thresholdEvents ?? [])
  const channel = preset.channel
  const breakouts = channel && hasBars
    ? detectBreakouts(dates, closes, aligned[channel.upperKey] ?? [], aligned[channel.lowerKey] ?? [])
    : []
  const div = preset.divergence
  const divergences = div && hasBars
    ? detectDivergences(bars.map(b => b.high_price), bars.map(b => b.low_price), aligned[div.key] ?? [], div)
    : []
  return { eventHits, priceCrosses, crosses, thresholdHits, breakouts, divergences }
}

/**
 * 组装渲染上下文。
 *
 * @param preset - 预设
 * @param components - 分量列表
 * @param bars - 指数日线（升序）
 * @param series - 各分量时间序列
 * @returns 渲染上下文
 */
export function buildIndicatorContext(
  preset: IndicatorPreset,
  components: IndicatorComponent[],
  bars: DailyBar[],
  series: Record<string, FactorRow[]>,
): IndicatorContext {
  const dates = buildDates(bars, series)
  const closes = bars.length > 0 ? bars.map(b => b.close_price) : dates.map(() => null)
  const aligned = alignComponents(components, series, dates, closes)
  const events = computeIndicatorEvents(preset, components, dates, closes, aligned, bars)
  return { preset, components, bars, dates, closes, aligned, events }
}

/**
 * 各分量最后一个有效值下标中的最大者，作为「最新」日期。
 *
 * @param ctx - 渲染上下文
 * @returns 下标，全部缺失时为 -1
 */
export function latestIndexOf(ctx: IndicatorContext): number {
  let best = -1
  for (const component of ctx.components) {
    best = Math.max(best, lastValidIndex(ctx.aligned[component.key] ?? []))
  }
  return best
}

/**
 * 生成预设的最新形态描述。
 *
 * @param ctx - 渲染上下文
 * @returns 描述文案列表
 */
export function describeIndicator(ctx: IndicatorContext): string[] {
  return ctx.preset.describe({
    dates: ctx.dates,
    values: ctx.aligned,
    closes: ctx.closes,
    crosses: ctx.events.crosses,
    thresholdHits: ctx.events.thresholdHits,
    breakouts: ctx.events.breakouts,
    priceCrosses: ctx.events.priceCrosses,
    divergences: ctx.events.divergences,
  })
}

/**
 * 格式化指标数值。
 *
 * @param value - 数值
 * @returns 保留 2 位小数的文本，缺失时为 —
 */
export function formatValue(value: number | null | undefined): string {
  return value === null || value === undefined ? '—' : value.toFixed(2)
}

/**
 * 格式化成交量 / 成交额（万、亿）。
 *
 * @param value - 原始数值
 * @param digits - 小数位数，坐标轴刻度用 0
 * @returns 带单位的文本
 */
export function formatVolume(value: number | null | undefined, digits = 2): string {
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
export function chipColor(component: IndicatorComponent, value: number | null): string {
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
export function chipText(component: IndicatorComponent, value: number | null): string {
  if (component.kind === 'event') return value === 1 ? '有效' : '—'
  return formatValue(value)
}

/**
 * 柱体颜色：按价格着色时取当日涨跌，否则按阈值。
 *
 * @param component - 分量
 * @param value - 取值
 * @param bar - 当日 K 线
 * @returns 颜色
 */
function barItemColor(component: IndicatorComponent, value: number | null, bar: DailyBar | undefined): string {
  if (component.barColorByPrice) {
    const pct = bar?.change_pct ?? null
    return pct === null ? '#64748b' : pct >= 0 ? RISE_COLOR : FALL_COLOR
  }
  return barColor(value, component.barThresholds)
}

/**
 * 某分量系列上的事件标记：交叉（挂在快线）、阈值穿越、背离（挂在后一个指标极值）与区间极值。
 *
 * @param ctx - 渲染上下文
 * @param key - 分量键
 * @returns markPoint 数据项
 */
function markPointsFor(ctx: IndicatorContext, key: string): Record<string, unknown>[] {
  const points: Record<string, unknown>[] = []
  if (ctx.preset.crossPair?.[0] === key) {
    for (const c of ctx.events.crosses) {
      points.push({
        coord: [c.trade_date, c.value],
        value: c.kind === 'golden' ? '金' : '死',
        itemStyle: { color: c.kind === 'golden' ? RISE_COLOR : FALL_COLOR },
      })
    }
  }
  for (const hit of ctx.events.thresholdHits) {
    if (hit.event.key !== key) continue
    points.push({ coord: [hit.trade_date, hit.value], value: hit.event.short, itemStyle: { color: hit.event.color } })
  }
  if (ctx.preset.divergence?.key === key) {
    const values = ctx.aligned[key] ?? []
    for (const d of ctx.events.divergences) {
      points.push({
        coord: [ctx.dates[d.valueTo], values[d.valueTo]],
        value: d.kind === 'top' ? '顶' : '底',
        itemStyle: { color: DIVERGENCE_COLOR[d.kind] },
      })
    }
  }
  const extreme = ctx.components.find(c => c.key === key)?.markExtreme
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
 * 某分量系列上的参考线：首个副图分量承载固定参考线，统计分量承载均值 ±kσ 或分位线，
 * 背离分量承载指标极值间的背离连线。
 *
 * @param ctx - 渲染上下文
 * @param key - 分量键
 * @param withReference - 是否附带预设的固定参考线
 * @returns markLine 数据项（水平线为单个对象，连线为起止两点）
 */
function markLinesFor(ctx: IndicatorContext, key: string, withReference: boolean): unknown[] {
  const lines: unknown[] = withReference
    ? ctx.preset.referenceLines.map(line => ({ yAxis: line.value, name: line.label }))
    : []
  const dyn = ctx.preset.dynamicBands
  if (dyn && dyn.key === key && dyn.quantiles) {
    for (const q of dyn.quantiles) {
      const value = seriesQuantile(ctx.aligned[key] ?? [], q)
      if (value === null) continue
      const color = q === 0.5 ? '#94a3b8' : '#f59e0b'
      lines.push({
        yAxis: value,
        lineStyle: { color, type: q === 0.5 ? 'solid' : 'dashed' },
        label: { formatter: `${(q * 100).toFixed(0)}%分位` },
      })
    }
  } else if (dyn && dyn.key === key) {
    const stats = seriesStats(ctx.aligned[key] ?? [])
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
  if (ctx.preset.divergence?.key === key) {
    const values = ctx.aligned[key] ?? []
    lines.push(...ctx.events.divergences.map(d =>
      divergenceSegment(d.kind, [ctx.dates[d.valueFrom], values[d.valueFrom]], [ctx.dates[d.valueTo], values[d.valueTo]]),
    ))
  }
  return lines
}

/**
 * 背离连线（markLine 的线段数据项）。
 *
 * @param kind - 背离方向
 * @param from - 起点 [日期, 取值]
 * @param to - 终点 [日期, 取值]
 * @returns 线段数据项
 */
function divergenceSegment(
  kind: 'top' | 'bottom',
  from: [string, number | null | undefined],
  to: [string, number | null | undefined],
): [Record<string, unknown>, Record<string, unknown>] {
  return [
    {
      coord: from,
      lineStyle: { color: DIVERGENCE_COLOR[kind], type: 'solid', width: 1.5 },
      label: { show: false },
    },
    { coord: to },
  ]
}

/**
 * K 线主图上的背离连线：顶背离连接两个最高价，底背离连接两个最低价。
 *
 * @param ctx - 渲染上下文
 * @returns candlestick 的 markLine 数据项（每项为起止两点）
 */
export function buildCandleDivergenceLines(ctx: IndicatorContext): unknown[] {
  return ctx.events.divergences.map((d) => {
    const priceOf = (i: number): number | null | undefined =>
      d.kind === 'top' ? ctx.bars[i]?.high_price : ctx.bars[i]?.low_price
    return divergenceSegment(
      d.kind,
      [ctx.dates[d.priceFrom], priceOf(d.priceFrom)],
      [ctx.dates[d.priceTo], priceOf(d.priceTo)],
    )
  })
}

/**
 * 构建分量系列（事件分量不画线，只在 K 线上打标记）。
 *
 * @param ctx - 渲染上下文
 * @param axisOf - 分量所在坐标轴：xAxis / yAxis 下标
 * @param options - 可选项
 * @returns ECharts series 配置
 */
export function buildComponentSeries(
  ctx: IndicatorContext,
  axisOf: (c: IndicatorComponent) => { x: number; y: number },
  options: ComponentSeriesOptions = {},
): Record<string, unknown>[] {
  const plotComponents = ctx.components.filter(c => c.kind !== 'event')
  const opacity = options.opacity ?? 1
  // 参考线与区间带挂在第一个副图分量上
  const firstSub = options.withReference === false
    ? undefined
    : plotComponents.find(c => (c.pane ?? 'sub') === 'sub')
  return plotComponents.map((component) => {
    const values = ctx.aligned[component.key] ?? []
    const axis = axisOf(component)
    const base: Record<string, unknown> = {
      name: component.label,
      xAxisIndex: axis.x,
      yAxisIndex: axis.y,
      markPoint: {
        symbol: 'circle',
        symbolSize: 14,
        animation: false,
        label: { color: '#0f172a', fontSize: 9, fontWeight: 'bold' },
        data: options.marksFor && !options.marksFor(component) ? [] : markPointsFor(ctx, component.key),
      },
    }
    if (options.idPrefix) base.id = `${options.idPrefix}:${component.key}`
    if (component.kind === 'bar') {
      Object.assign(base, {
        type: 'bar',
        barMaxWidth: 6,
        // 系列级颜色供图例使用，单根柱体按阈值覆盖
        itemStyle: { color: RISE_COLOR, opacity },
        data: values.map((v, i) => ({ value: v, itemStyle: { color: barItemColor(component, v, ctx.bars[i]) } })),
      })
    } else {
      Object.assign(base, {
        type: 'line',
        data: values,
        showSymbol: false,
        connectNulls: false,
        lineStyle: { color: component.color, width: component.width ?? 1.4, opacity },
        itemStyle: { color: component.color },
      })
      if (component.step) base.step = 'middle'
      if (component.kind === 'area') {
        base.areaStyle = { color: component.areaColor ?? component.color, origin: 'auto' }
        if (opacity < 1) (base.areaStyle as Record<string, unknown>).opacity = opacity
      }
    }
    const markLines = markLinesFor(ctx, component.key, component === firstSub)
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
    if (component === firstSub && ctx.preset.bands.length > 0) {
      base.markArea = {
        silent: true,
        label: { color: '#94a3b8', fontSize: 10, position: 'insideTopLeft' },
        data: ctx.preset.bands.map(band => [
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
 * @param ctx - 渲染上下文
 * @param axis - 所在坐标轴下标
 * @param stackId - 堆叠组名，同图多个通道时须互不相同
 * @returns ECharts series 配置
 */
export function buildChannelSeries(
  ctx: IndicatorContext,
  axis: number,
  stackId = '__channel',
): Record<string, unknown>[] {
  const channel = ctx.preset.channel
  if (!channel) return []
  const upper = ctx.aligned[channel.upperKey] ?? []
  const lower = ctx.aligned[channel.lowerKey] ?? []
  const common = {
    type: 'line',
    xAxisIndex: axis,
    yAxisIndex: axis,
    stack: stackId,
    showSymbol: false,
    silent: true,
    lineStyle: { opacity: 0 },
    tooltip: { show: false },
  }
  return [
    { ...common, name: `${stackId}_base`, data: lower },
    {
      ...common,
      name: `${stackId}_fill`,
      areaStyle: { color: channel.fill },
      data: upper.map((u, i) => {
        const l = lower[i]
        return u === null || l === null ? null : u - l
      }),
    },
  ]
}

/**
 * 主图背景高亮：分量高于阈值的连续区间。
 *
 * @param ctx - 渲染上下文
 * @returns markArea 数据项（未声明时为空）
 */
export function buildMainHighlightData(ctx: IndicatorContext): unknown[] {
  const hl = ctx.preset.mainHighlight
  if (!hl) return []
  const ranges = rangesAbove(ctx.dates, ctx.aligned[hl.key] ?? [], hl.above)
  return ranges.map(([start, end]) => [
    { xAxis: start, name: hl.label, itemStyle: { color: hl.color }, label: { show: false } },
    { xAxis: end },
  ])
}

/** 通道突破文案 */
export function channelLabels(
  preset: IndicatorPreset,
): { up: string; down: string; upShort: string; downShort: string } {
  return preset.channel?.labels ?? { up: '收盘突破上轨', down: '收盘跌破下轨', upShort: '突', downShort: '破' }
}

/**
 * K 线上的事件标记：通道突破、形态事件触发点（标在最高价上方）与收盘价穿越点。
 *
 * @param ctx - 渲染上下文
 * @returns candlestick 的 markPoint 数据项（symbol 为 pin）
 */
export function buildCandleEventPoints(ctx: IndicatorContext): Record<string, unknown>[] {
  const labels = channelLabels(ctx.preset)
  const barAt = (date: string): DailyBar | undefined => ctx.bars[ctx.dates.indexOf(date)]
  const points: Record<string, unknown>[] = ctx.events.breakouts.map((b) => {
    const bar = barAt(b.trade_date)
    return {
      coord: [b.trade_date, b.kind === 'up' ? bar?.high_price : bar?.low_price],
      value: b.kind === 'up' ? labels.upShort : labels.downShort,
      symbolRotate: b.kind === 'up' ? 0 : 180,
      label: { offset: [0, b.kind === 'up' ? 0 : 6] },
      itemStyle: { color: b.kind === 'up' ? RISE_COLOR : FALL_COLOR },
    }
  })
  for (const { idx, component } of ctx.events.eventHits) {
    points.push({
      coord: [ctx.dates[idx], ctx.bars[idx]?.high_price],
      value: component.eventShort ?? component.label.slice(0, 1),
      itemStyle: { color: component.color },
    })
  }
  const pc = ctx.preset.priceCross
  if (pc) {
    for (const c of ctx.events.priceCrosses) {
      const bar = barAt(c.trade_date)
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

/**
 * K 线当日的 tooltip 行：OHLC 与涨跌幅。
 *
 * @param bar - 当日 K 线
 * @returns HTML 行
 */
export function barTooltipLines(bar: DailyBar): string[] {
  const pct = bar.change_pct
  const pctColor = pct === null ? '#94a3b8' : pct >= 0 ? RISE_COLOR : FALL_COLOR
  return [
    `开 ${formatValue(bar.open_price)}　高 ${formatValue(bar.high_price)}`,
    `低 ${formatValue(bar.low_price)}　收 ${formatValue(bar.close_price)}`,
    `涨跌 <span style="color:${pctColor}">${pct === null ? '—' : `${pct.toFixed(2)}%`}</span>`,
  ]
}

/**
 * 预设在某日的 tooltip 行：各分量取值与当日事件。
 *
 * @param ctx - 渲染上下文
 * @param idx - 时间轴下标
 * @returns HTML 行
 */
export function indicatorTooltipLines(ctx: IndicatorContext, idx: number): string[] {
  const date = ctx.dates[idx]
  const lines: string[] = []
  for (const component of ctx.components) {
    const value = ctx.aligned[component.key]?.[idx] ?? null
    // 事件分量只在有效期内列出，避免五行「—」淹没其他信息
    if (component.kind === 'event' && value !== 1) continue
    const dot = `<span style="color:${chipColor(component, value)}">●</span>`
    lines.push(`${dot} ${component.label}：<b>${chipText(component, value)}</b>`)
  }
  for (const hit of ctx.events.eventHits) {
    if (hit.idx === idx) lines.push(`<span style="color:${hit.component.color}">触发：${hit.component.label}</span>`)
  }
  const priceCross = ctx.events.priceCrosses.find(c => c.trade_date === date)
  if (priceCross && ctx.preset.priceCross) {
    const color = priceCross.kind === 'golden' ? RISE_COLOR : FALL_COLOR
    const text = ctx.preset.priceCross.labels[priceCross.kind === 'golden' ? 'up' : 'down']
    lines.push(`<span style="color:${color}">${text}</span>`)
  }
  const cross = ctx.events.crosses.find(c => c.trade_date === date)
  if (cross && ctx.preset.crossLabels) {
    const color = cross.kind === 'golden' ? RISE_COLOR : FALL_COLOR
    lines.push(`<span style="color:${color}">${ctx.preset.crossLabels[cross.kind]}</span>`)
  }
  for (const hit of ctx.events.thresholdHits) {
    if (hit.trade_date === date) lines.push(`<span style="color:${hit.event.color}">${hit.event.label}</span>`)
  }
  const breakout = ctx.events.breakouts.find(b => b.trade_date === date)
  if (breakout) {
    const color = breakout.kind === 'up' ? RISE_COLOR : FALL_COLOR
    lines.push(`<span style="color:${color}">${channelLabels(ctx.preset)[breakout.kind]}</span>`)
  }
  const label = ctx.preset.divergence?.label ?? ''
  for (const d of ctx.events.divergences) {
    if (d.priceTo !== idx) continue
    const text = d.kind === 'top'
      ? `顶背离：价格高点抬高、${label} 高点走低（${ctx.dates[d.priceFrom]} 起）`
      : `底背离：价格低点下移、${label} 低点抬高（${ctx.dates[d.priceFrom]} 起）`
    lines.push(`<span style="color:${DIVERGENCE_COLOR[d.kind]}">${text}</span>`)
  }
  return lines
}
