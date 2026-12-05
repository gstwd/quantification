<template>
  <div class="multi-pane">
    <div v-if="overlayItems.length > 0" class="overlay-chips">
      <span class="chips-title">主图叠加</span>
      <span
        v-for="view in overlayItems"
        :key="view.item.uid"
        class="item-chip"
        :class="{ focused: isFocused(view) }"
      >
        <span
          class="item-title"
          :class="{ clickable: annotatable(view) }"
          :title="titleHint(view)"
          @click="onTitleClick(view)"
        >{{ view.title }}</span>
        <span v-for="entry in valueEntries(view)" :key="entry.label" class="item-value" :style="{ color: entry.color }">
          {{ entry.label }} {{ entry.text }}
        </span>
        <span v-if="view.loading" class="item-status">计算中...</span>
        <span v-else-if="view.error" class="item-error">
          {{ view.error }}
          <button class="icon-btn" title="重试" @click="emit('retry', view.item.uid)">↻</button>
        </span>
        <button
          v-if="annotatable(view)"
          class="icon-btn focus-btn"
          :class="{ active: isFocused(view) }"
          :title="isFocused(view) ? '隐藏 K 线标注' : '在 K 线上显示本指标的标注'"
          @click="emit('focus', view.item.uid)"
        >◎</button>
        <button v-if="view.hasParams" class="icon-btn" title="参数" @click="emit('edit', view.item.uid)">⚙</button>
        <button v-if="view.canToggle" class="icon-btn" title="移到独立副图" @click="emit('toggle', view.item.uid)">⇣</button>
        <button class="icon-btn danger" title="删除" @click="emit('remove', view.item.uid)">×</button>
      </span>
    </div>
    <div class="chart-wrap" :style="{ height: `${layout.total}px` }">
      <div ref="chartEl" class="chart-box"></div>
      <div
        v-for="(view, i) in paneItems"
        :key="view.item.uid"
        class="pane-header"
        :class="{ focused: isFocused(view) }"
        :style="{ top: `${layout.panes[i].top - 24}px` }"
      >
        <span
          class="item-title"
          :class="{ clickable: annotatable(view) }"
          :title="titleHint(view)"
          @click="onTitleClick(view)"
        >{{ view.title }}</span>
        <span v-if="isFocused(view)" class="focus-tag">K 线标注中</span>
        <span v-for="entry in valueEntries(view)" :key="entry.label" class="item-value" :style="{ color: entry.color }">
          {{ entry.label }} {{ entry.text }}
        </span>
        <span v-if="view.loading" class="item-status">计算中...</span>
        <span v-else-if="view.error" class="item-error">
          {{ view.error }}
          <button class="icon-btn" title="重试" @click="emit('retry', view.item.uid)">↻</button>
        </span>
        <span class="pane-actions">
          <button v-if="i > 0" class="icon-btn" title="上移" @click="emit('move', view.item.uid, -1)">↑</button>
          <button
            v-if="i < paneItems.length - 1"
            class="icon-btn"
            title="下移"
            @click="emit('move', view.item.uid, 1)"
          >↓</button>
          <button
            v-if="annotatable(view)"
            class="icon-btn focus-btn"
            :class="{ active: isFocused(view) }"
            :title="isFocused(view) ? '隐藏 K 线标注' : '在 K 线上显示本指标的标注'"
            @click="emit('focus', view.item.uid)"
          >◎</button>
          <button v-if="view.hasParams" class="icon-btn" title="参数" @click="emit('edit', view.item.uid)">⚙</button>
          <button
            v-if="view.canToggle"
            class="icon-btn"
            title="叠加到 K 线主图"
            @click="emit('toggle', view.item.uid)"
          >⇡</button>
          <button class="icon-btn danger" title="删除" @click="emit('remove', view.item.uid)">×</button>
        </span>
      </div>
    </div>
  </div>
</template>

<script setup lang="ts">
/**
 * 指数 K 线多副图。
 *
 * 一个 ECharts 实例内画 K 线主图与 N 个垂直排列的副图：主图叠加页面传入的片段、
 * 预设的主图分量（均线、通道）以及选择「叠加」的副图分量（各自独立右侧纵轴）；选择「副图」
 * 的展示项各占一个 grid。K 线上的指标标注（事件标记、穿越、背离、高亮区间，以及页面按需
 * 请求的趋势线 / 支撑阻挡 / 缺口等几何标注）只画打开了标注的展示项，每项可单独开关，
 * 避免所有指标的标注同时堆在 K 线上；点击指标名称或 ◎ 切换。所有 x 轴共用交易日并通过 axisPointer.link 联动，悬浮时竖直时间线
 * 与 tooltip 在全部副图同步，缩放条同时作用于所有 x 轴。副图表头显示悬浮日（未悬浮时为最新日）
 * 的取值，并提供参数、叠加 / 副图切换、排序与删除操作。
 */

import { computed, ref, watch } from 'vue'
import type { ECharts } from 'echarts'

import type { DailyBar } from '../../types/api'
import { useChart } from '../../composables/useChart'
import type { MainOverlayParts } from '../../utils/chartAnnotations'
import { FALL_COLOR, RISE_COLOR, type IndicatorComponent } from '../../utils/factorPresets'
import { hasCandleAnnotation, paneLayout, type ChartItemView } from '../../utils/indexChartItems'
import {
  barTooltipLines,
  buildCandleDivergenceLines,
  buildCandleEventPoints,
  buildChannelSeries,
  buildComponentSeries,
  buildMainHighlightData,
  chipColor,
  chipText,
  describeIndicator,
  formatVolume,
  indicatorTooltipLines,
  latestIndexOf,
} from '../../utils/indicatorSeries'

/** 表头中的一项取值 */
interface ValueEntry {
  label: string
  text: string
  color: string
}

const props = defineProps<{
  /** 指数日线（升序） */
  bars: DailyBar[]
  /** 展示项 */
  items: ChartItemView[]
  /** 页面传入的主图叠加片段（与选中展示项无关，始终绘制） */
  mainExtras: MainOverlayParts
  /** 打开 K 线标注的展示项键 */
  focusUids?: string[]
  /** 打开标注的展示项按需请求的几何标注（趋势线、支撑阻挡、缺口等） */
  focusExtras?: MainOverlayParts | null
}>()

const emit = defineEmits<{
  remove: [uid: string]
  toggle: [uid: string]
  edit: [uid: string]
  retry: [uid: string]
  move: [uid: string, delta: number]
  focus: [uid: string]
}>()

const chartEl = ref<HTMLElement | null>(null)
const chart = useChart(chartEl)
/** 悬浮所在的时间轴下标；未悬浮时为 null */
const hoverIdx = ref<number | null>(null)
/** 已挂载悬浮监听的实例 */
let listenedInstance: ECharts | null = null

/** 交易日时间轴 */
const dates = computed(() => props.bars.map(b => b.trade_date))

/** 独立副图展示项（按列表顺序自上而下） */
const paneItems = computed(() => props.items.filter(v => v.item.placement === 'pane'))

/** 叠加在主图上的展示项 */
const overlayItems = computed(() => props.items.filter(v => v.item.placement === 'overlay'))

/** 像素布局 */
const layout = computed(() => paneLayout(paneItems.value.length))

/** 成交量表头取值使用的下标：悬浮日，未悬浮时为最后一根 K 线 */
const displayIdx = computed(() => hoverIdx.value ?? props.bars.length - 1)

/**
 * 当日量能柱颜色：按涨跌着色，与 K 线一致。
 *
 * @param bar - 当日 K 线
 * @returns 颜色
 */
function volumeColor(bar: DailyBar): string {
  return (bar.close_price ?? 0) >= (bar.open_price ?? 0) ? 'rgba(34,197,94,0.45)' : 'rgba(239,68,68,0.45)'
}

/**
 * 展示项在当前下标的取值列表。
 *
 * @param view - 展示项
 * @returns 取值项
 */
function valueEntries(view: ChartItemView): ValueEntry[] {
  if (view.item.source === 'volume') {
    const bar = props.bars[displayIdx.value]
    return bar ? [{ label: '', text: formatVolume(bar.volume), color: '#94a3b8' }] : []
  }
  const ctx = view.ctx
  if (!ctx) return []
  // 未悬浮时取该项最后一个有效日（估值类因子可能比 K 线晚一日）
  const idx = hoverIdx.value ?? latestIndexOf(ctx)
  if (idx < 0) return []
  return ctx.components
    .filter(c => c.kind !== 'event')
    .map((c: IndicatorComponent) => {
      const value = ctx.aligned[c.key]?.[idx] ?? null
      return { label: c.label === view.title ? '' : c.label, text: chipText(c, value), color: chipColor(c, value) }
    })
}

/**
 * 展示项的说明文本（读图说明 + 最新形态描述），作为标题悬浮提示。
 *
 * @param view - 展示项
 * @returns 文本
 */
function explainText(view: ChartItemView): string {
  if (!view.def) return '成交量柱按当日涨跌着色'
  const lines = [...view.def.preset.guide]
  if (view.ctx && latestIndexOf(view.ctx) >= 0) lines.push(...describeIndicator(view.ctx))
  return lines.join('\n')
}

/**
 * 展示项的 K 线标注是否已打开。
 *
 * @param view - 展示项
 * @returns 是否打开
 */
function isFocused(view: ChartItemView): boolean {
  return props.focusUids?.includes(view.item.uid) ?? false
}

/**
 * 展示项是否可选中显示 K 线标注。
 *
 * @param view - 展示项
 * @returns 是否可选中
 */
function annotatable(view: ChartItemView): boolean {
  return hasCandleAnnotation(view.item, view.def)
}

/**
 * 标题悬浮提示：可选中的展示项在说明文本前加操作提示。
 *
 * @param view - 展示项
 * @returns 文本
 */
function titleHint(view: ChartItemView): string {
  const text = explainText(view)
  if (!annotatable(view)) return text
  const action = isFocused(view) ? '点击隐藏 K 线标注' : '点击在 K 线上显示本指标的标注'
  return `${action}\n\n${text}`
}

/**
 * 点击标题：可选中的展示项切换 K 线标注。
 *
 * @param view - 展示项
 */
function onTitleClick(view: ChartItemView): void {
  if (annotatable(view)) emit('focus', view.item.uid)
}

/**
 * 生成 tooltip：K 线 OHLC、成交量与各展示项当日取值和事件。
 *
 * @param raw - ECharts 回调参数
 * @returns HTML 文本
 */
function tooltipFormatter(raw: unknown): string {
  const list = (Array.isArray(raw) ? raw : [raw]) as { dataIndex?: number }[]
  const idx = list[0]?.dataIndex
  if (idx === undefined) return ''
  const bar = props.bars[idx]
  const lines = [`<b>${dates.value[idx] ?? ''}</b>`]
  if (bar) lines.push(...barTooltipLines(bar))
  for (const view of props.items) {
    if (view.item.source === 'volume') {
      if (bar) lines.push(`成交量 ${formatVolume(bar.volume)}`)
      continue
    }
    if (!view.ctx) continue
    lines.push(`<span style="color:#94a3b8">— ${view.title} —</span>`, ...indicatorTooltipLines(view.ctx, idx))
  }
  return lines.join('<br/>')
}

/**
 * 读取当前缩放区间，重渲染后沿用，避免增删展示项时缩放被重置。
 *
 * @returns 起止百分比
 */
function currentZoom(): { start: number; end: number } {
  const option = chart.instance()?.getOption() as { dataZoom?: { start?: number; end?: number }[] } | undefined
  const zoom = option?.dataZoom?.[0]
  return { start: zoom?.start ?? 0, end: zoom?.end ?? 100 }
}

/**
 * 挂载悬浮监听：axisPointer 更新时记录下标，鼠标离开图表时恢复为最新日。
 *
 * @param instance - 图表实例
 */
function bindHover(instance: ECharts): void {
  if (listenedInstance === instance) return
  listenedInstance = instance
  instance.on('updateAxisPointer', (event: unknown) => {
    const info = (event as { axesInfo?: { axisDim?: string; value?: number }[] }).axesInfo
    const x = info?.find(a => a.axisDim === 'x')
    if (x && typeof x.value === 'number') hoverIdx.value = x.value
  })
  instance.getZr().on('globalout', () => {
    hoverIdx.value = null
  })
}

/** 渲染主图与全部副图 */
async function render(): Promise<void> {
  if (!chartEl.value || props.bars.length === 0) return
  const zoom = currentZoom()
  const lay = layout.value
  const axisLine = { lineStyle: { color: '#334155' } }
  const axisLabel = { color: '#94a3b8', fontSize: 11 }
  const splitLine = { lineStyle: { color: '#334155', type: 'dashed' } }
  const gridSide = { left: 64, right: 64 }
  const panes = paneItems.value
  const overlays = overlayItems.value

  const grid: Record<string, unknown>[] = [
    { ...gridSide, top: lay.main.top, height: lay.main.height },
    ...lay.panes.map(p => ({ ...gridSide, top: p.top, height: p.height })),
  ]
  const lastGrid = grid.length - 1
  const xAxis = grid.map((_, i) => ({
    type: 'category',
    gridIndex: i,
    data: dates.value,
    boundaryGap: true,
    axisLine,
    axisTick: { show: i === lastGrid },
    axisLabel: i === lastGrid ? axisLabel : { show: false },
    // 竖线在所有副图同步，日期标签只在最底部显示，避免压住副图表头
    axisPointer: { label: { show: i === lastGrid } },
  }))
  const yAxis: Record<string, unknown>[] = [{ gridIndex: 0, scale: true, splitLine, axisLabel }]
  const series: Record<string, unknown>[] = []

  // 主图叠加的副图分量：每项一个独立右侧纵轴，只有第一个显示刻度
  const overlayAxis = new Map<string, number>()
  for (const view of overlays) {
    const needsAxis = view.item.source === 'volume'
      || (view.ctx?.components.some(c => c.kind !== 'event' && (c.pane ?? 'sub') === 'sub') ?? false)
    if (!needsAxis) continue
    const isVolume = view.item.source === 'volume'
    const maxVolume = Math.max(0, ...props.bars.map(b => b.volume ?? 0))
    const showLabel = overlayAxis.size === 0 && !isVolume
    overlayAxis.set(view.item.uid, yAxis.length)
    yAxis.push({
      gridIndex: 0,
      position: 'right',
      scale: !isVolume,
      // 成交量叠加时压在主图底部约四分之一高度
      max: isVolume && maxVolume > 0 ? maxVolume * 4 : undefined,
      splitLine: { show: false },
      axisLine: { show: false },
      axisLabel: showLabel ? { color: '#94a3b8', fontSize: 10 } : { show: false },
    })
  }

  // 副图：每项一个纵轴
  const paneAxis = new Map<string, { x: number; y: number }>()
  panes.forEach((view, i) => {
    const gridIndex = i + 1
    paneAxis.set(view.item.uid, { x: gridIndex, y: yAxis.length })
    const yRange = view.def?.preset.yRange
    yAxis.push({
      gridIndex,
      scale: true,
      splitNumber: 3,
      min: yRange?.[0] ?? undefined,
      max: yRange?.[1] ?? undefined,
      splitLine,
      axisLabel: view.item.source === 'volume'
        ? { color: '#94a3b8', fontSize: 10, formatter: (v: number) => formatVolume(v, 0) }
        : { color: '#94a3b8', fontSize: 10 },
    })
  })

  const extras = props.focusExtras ?? null
  const candlePoints: Record<string, unknown>[] = [
    ...(props.mainExtras.events as Record<string, unknown>[]),
    ...((extras?.events ?? []) as Record<string, unknown>[]),
  ]
  const highlights: unknown[] = []
  const divergenceLines: unknown[] = []
  for (const view of props.items) {
    const ctx = view.ctx
    if (view.item.source === 'volume') {
      const axis = view.item.placement === 'pane'
        ? paneAxis.get(view.item.uid)
        : { x: 0, y: overlayAxis.get(view.item.uid) ?? 0 }
      if (!axis) continue
      series.push({
        id: `${view.item.uid}:volume`,
        name: '成交量',
        type: 'bar',
        xAxisIndex: axis.x,
        yAxisIndex: axis.y,
        barMaxWidth: 8,
        z: 1,
        data: props.bars.map(b => ({ value: b.volume ?? 0, itemStyle: { color: volumeColor(b) } })),
      })
      continue
    }
    if (!ctx) continue
    const isPane = view.item.placement === 'pane'
    const focused = isFocused(view)
    const subAxis = isPane
      ? paneAxis.get(view.item.uid) ?? { x: 0, y: 0 }
      : { x: 0, y: overlayAxis.get(view.item.uid) ?? 0 }
    series.push(...buildChannelSeries(ctx, 0, `__ch_${view.item.uid}`))
    series.push(...buildComponentSeries(
      ctx,
      c => ((c.pane ?? 'sub') === 'main' ? { x: 0, y: 0 } : subAxis),
      {
        idPrefix: view.item.uid,
        opacity: isPane ? 1 : 0.8,
        withReference: isPane,
        // 画在 K 线主图上的分量只有选中时才带事件标记；副图分量的标记在自己的副图里，照常显示
        marksFor: c => focused || (isPane && (c.pane ?? 'sub') === 'sub'),
      },
    ))
    if (!focused) continue
    highlights.push(...buildMainHighlightData(ctx))
    divergenceLines.push(...buildCandleDivergenceLines(ctx))
    candlePoints.push(...buildCandleEventPoints(ctx).map(p => ({
      symbolSize: 28,
      ...p,
      label: {
        color: '#0f172a',
        fontSize: 10,
        fontWeight: 'bold',
        ...(p.label as Record<string, unknown> | undefined),
      },
    })))
  }

  const xIndices = xAxis.map((_, i) => i)
  const instance = await chart.render({
    backgroundColor: 'transparent',
    animation: false,
    tooltip: {
      trigger: 'axis',
      axisPointer: { type: 'cross', link: [{ xAxisIndex: 'all' }] },
      backgroundColor: '#1e293b',
      borderColor: '#334155',
      textStyle: { color: '#f1f5f9', fontSize: 12 },
      formatter: tooltipFormatter,
    },
    axisPointer: { link: [{ xAxisIndex: 'all' }] },
    legend: { data: ['K线', ...props.mainExtras.legend, ...(extras?.legend ?? [])], textStyle: { color: '#94a3b8' }, top: 4 },
    grid,
    xAxis,
    yAxis,
    dataZoom: [
      { type: 'inside', xAxisIndex: xIndices, start: zoom.start, end: zoom.end },
      {
        type: 'slider',
        xAxisIndex: xIndices,
        start: zoom.start,
        end: zoom.end,
        bottom: 8,
        height: 24,
        borderColor: '#334155',
        fillerColor: 'rgba(59,130,246,0.1)',
        handleStyle: { color: '#3b82f6' },
        textStyle: { color: '#94a3b8' },
      },
    ],
    series: [
      {
        name: 'K线',
        type: 'candlestick',
        xAxisIndex: 0,
        yAxisIndex: 0,
        data: props.bars.map(b => [b.open_price, b.close_price, b.low_price, b.high_price]),
        itemStyle: { color: RISE_COLOR, color0: FALL_COLOR, borderColor: RISE_COLOR, borderColor0: FALL_COLOR },
        markLine: {
          symbol: 'none',
          silent: true,
          animation: false,
          data: [...props.mainExtras.lines, ...(extras?.lines ?? []), ...divergenceLines],
        },
        markArea: { silent: true, data: [...highlights, ...props.mainExtras.zones, ...(extras?.zones ?? [])] },
        markPoint: { symbol: 'pin', symbolSize: 36, animation: false, data: candlePoints },
      },
      ...(props.mainExtras.series as Record<string, unknown>[]),
      ...((extras?.series ?? []) as Record<string, unknown>[]),
      ...series,
    ],
  })
  if (instance) bindHover(instance)
}

watch([
  () => props.bars,
  () => props.items,
  () => props.mainExtras,
  () => props.focusUids,
  () => props.focusExtras,
  chartEl,
], () => {
  void render()
}, { flush: 'post', immediate: true })
</script>

<style scoped>
.multi-pane { display: flex; flex-direction: column; }
.overlay-chips {
  display: flex;
  flex-wrap: wrap;
  align-items: center;
  gap: 8px;
  padding: 8px 20px 0;
  font-size: 12px;
}
.chips-title { color: var(--text-muted); }
.item-chip {
  display: inline-flex;
  align-items: center;
  gap: 6px;
  border: 1px solid var(--border);
  border-radius: 999px;
  padding: 1px 4px 1px 10px;
}
.chart-wrap { position: relative; width: 100%; }
.chart-box { position: absolute; inset: 0 8px; }
.pane-header {
  position: absolute;
  left: 72px;
  right: 72px;
  height: 22px;
  display: flex;
  align-items: center;
  gap: 8px;
  font-size: 12px;
  pointer-events: none;
  white-space: nowrap;
  overflow: hidden;
}
.pane-header button, .pane-header .item-title { pointer-events: auto; }
.pane-actions { margin-left: auto; display: inline-flex; gap: 2px; }
.item-title { font-weight: 600; color: var(--text); cursor: help; }
.item-title.clickable { cursor: pointer; }
.item-title.clickable:hover { text-decoration: underline dotted; }
.focused .item-title { color: #60a5fa; }
.item-chip.focused { border-color: rgba(96, 165, 250, 0.6); }
.focus-tag {
  color: #60a5fa;
  border: 1px solid rgba(96, 165, 250, 0.5);
  border-radius: 999px;
  padding: 0 6px;
  font-size: 11px;
}
.focus-btn.active { color: #60a5fa; border-color: rgba(96, 165, 250, 0.5); }
.item-value { font-family: var(--font-mono, ui-monospace, monospace); }
.item-status { color: var(--text-muted); }
.item-error { color: #f87171; display: inline-flex; align-items: center; gap: 4px; }
.icon-btn {
  background: transparent;
  border: 1px solid transparent;
  color: var(--text-muted);
  border-radius: var(--radius-sm);
  width: 22px;
  height: 20px;
  line-height: 1;
  font-size: 12px;
  cursor: pointer;
  padding: 0;
}
.icon-btn:hover { color: var(--text); border-color: var(--border); background: rgba(255, 255, 255, 0.04); }
.icon-btn.danger:hover { color: #f87171; border-color: rgba(239, 68, 68, 0.4); }
</style>
