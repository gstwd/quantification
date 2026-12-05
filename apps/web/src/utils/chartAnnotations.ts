/**
 * K 线主图上的结构类标注：技术结构（趋势线、支撑阻挡、摆动点、形态事件）与跳空缺口。
 *
 * 这些标注的几何数据来自后端叠加接口（与对应因子模板同一口径），在前端转换为 candlestick 的
 * markLine / markArea / markPoint 与散点系列，只在 K 线上选中 trendline / price_level /
 * price_gap 展示项时请求并绘制。
 */

import { fetchIndexGapOverlay, fetchIndexTechnicalOverlay } from '../api/market_data'
import type { OverlayGap, OverlayLine, TechnicalOverlay } from '../types/api'
import type { PresetParams } from './factorPresets'

/** 叠加在 K 线主图上的 ECharts 片段 */
export interface MainOverlayParts {
  lines: unknown[]
  zones: unknown[]
  events: unknown[]
  series: unknown[]
  legend: string[]
}

/** 技术结构各图层的显示开关 */
export interface StructureLayers {
  lines: boolean
  zones: boolean
  pivots: boolean
  events: boolean
}

/** 叠加图层配色：上升 / 支撑沿用涨色，下降 / 阻挡沿用跌色 */
const OVERLAY_UP = '#22c55e'
const OVERLAY_DOWN = '#ef4444'
const OVERLAY_EVENT = '#f59e0b'

/**
 * 空的叠加片段。
 *
 * @returns 各图层均为空的片段
 */
export function emptyParts(): MainOverlayParts {
  return { lines: [], zones: [], events: [], series: [], legend: [] }
}

/** 趋势线在显示区间内的一段（坐标 + 是否为破位后的延长段） */
interface LineSegment {
  from: [string, number]
  to: [string, number]
  extension: boolean
}

/**
 * 计算趋势线在显示区间内的线段。
 *
 * 趋势线在对数价格上按交易日线性，任一显示日的线值从截止日按日均斜率回推；起点早于显示区间时
 * 从区间首日画起。已破位的线拆成「起点 → 破位日」主段与「破位日 → 截止日」延长段。
 *
 * @param line - 趋势线
 * @param dates - 当前显示的交易日序列
 * @returns 线段列表；截止日不在显示区间内时为空
 */
function lineSegments(line: OverlayLine, dates: string[]): LineSegment[] {
  const endIdx = dates.indexOf(line.end_date)
  if (endIdx < 0) return []
  const daily = 1 + line.slope_pct_per_day / 100
  const valueAt = (idx: number): number => line.end_value / Math.pow(daily, endIdx - idx)
  const anchorIdx = dates.indexOf(line.start_date)
  const startIdx = anchorIdx < 0 ? 0 : anchorIdx
  if (startIdx >= endIdx) return []
  const point = (idx: number): [string, number] => [dates[idx], idx === anchorIdx ? line.start_value : valueAt(idx)]
  const breakIdx = line.break_date ? dates.indexOf(line.break_date) : -1
  if (breakIdx > startIdx && breakIdx < endIdx) {
    return [
      { from: point(startIdx), to: point(breakIdx), extension: false },
      { from: point(breakIdx), to: point(endIdx), extension: true },
    ]
  }
  return [{ from: point(startIdx), to: point(endIdx), extension: false }]
}

/**
 * 把技术结构叠加转换为 K 线图的 markLine / markArea / markPoint 与摆动点散点。
 * 形态事件由 pattern_event 展示项的事件分量直接标注，这里的 events 图层只供需要时使用。
 *
 * @param ov - 技术结构叠加；未加载时为 null
 * @param dates - 当前显示的交易日序列
 * @param layers - 各图层显示开关
 * @param directions - 绘制的趋势线方向，缺省两个方向都画
 * @returns 各图层片段；未加载叠加或图层关闭时为空
 */
export function buildStructureParts(
  ov: TechnicalOverlay | null,
  dates: string[],
  layers: StructureLayers,
  directions: ('up' | 'down')[] = ['up', 'down'],
): MainOverlayParts {
  const parts = emptyParts()
  if (!ov || dates.length === 0) return parts
  const visible = new Set(dates)
  const firstDate = dates[0]
  const lastDate = dates[dates.length - 1]

  if (layers.lines) {
    for (const line of [ov.up_line, ov.down_line]) {
      if (!line || !directions.includes(line.direction as 'up' | 'down')) continue
      const color = line.direction === 'up' ? OVERLAY_UP : OVERLAY_DOWN
      const suffix = line.broken ? '（已破位）' : line.valid ? '' : '（试验）'
      const name = `${line.direction === 'up' ? '上升线' : '下降线'}${suffix}`
      const segments = lineSegments(line, dates)
      segments.forEach((seg, i) => {
        const isLast = i === segments.length - 1
        parts.lines.push([
          { coord: seg.from, name },
          {
            coord: seg.to,
            // 主段：有效线加粗、试验线细实线；破位后的延长段：细虚线并降低不透明度
            lineStyle: seg.extension
              ? { color, width: 1, type: 'dashed', opacity: 0.45 }
              : { color, width: line.valid ? 2.5 : 1.5, type: 'solid' },
            // 标签水平右对齐到线末端、向绘图区内侧展开，避免超出右边距被裁切；
            // 上升线标在端点下方、下降线标在端点上方，避开 K 线
            label: {
              show: isLast,
              formatter: name,
              color,
              fontSize: 11,
              position: 'end',
              distance: [0, 0],
              align: 'right',
              verticalAlign: line.direction === 'up' ? 'top' : 'bottom',
              padding: [4, 0],
            },
          },
        ])
      })
    }
  }

  if (layers.zones) {
    for (const zone of ov.zones) {
      // 单次触达且非最近支撑 / 阻挡的区域信息量低，不画，避免图面杂乱
      if (zone.touches < 2 && !zone.nearest) continue
      const isSupport = zone.center <= ov.close
      const color = isSupport ? OVERLAY_UP : OVERLAY_DOWN
      const alpha = zone.nearest ? 0.22 : 0.1
      const lo = Math.min(zone.low, zone.center * 0.997)
      const hi = Math.max(zone.high, zone.center * 1.003)
      const startDate = visible.has(zone.first_date) ? zone.first_date : firstDate
      const swapped = zone.cross_dir !== 0 && zone.origin !== (isSupport ? 'support' : 'resistance')
      parts.zones.push([
        {
          xAxis: startDate,
          yAxis: lo,
          itemStyle: { color: isSupport ? `rgba(34,197,94,${alpha})` : `rgba(239,68,68,${alpha})` },
          label: {
            // 只标注最近的支撑 / 阻挡，其余区域靠颜色区分，避免右侧标签互相重叠
            show: Boolean(zone.nearest),
            position: 'insideRight',
            color,
            fontSize: 11,
            formatter: `${isSupport ? '支撑' : '阻挡'}${swapped ? '·互换' : ''} ×${zone.touches}`,
          },
        },
        { xAxis: lastDate, yAxis: hi },
      ])
    }
  }

  if (layers.events) {
    for (const ev of ov.events) {
      if (!visible.has(ev.confirm_date)) continue
      parts.events.push({
        name: ev.label,
        coord: [ev.confirm_date, ev.level],
        value: ev.label,
        itemStyle: { color: OVERLAY_EVENT },
        label: { show: true, formatter: ev.label.slice(0, 2), fontSize: 10, color: '#0f172a' },
      })
    }
  }

  if (layers.pivots) {
    const highs = ov.pivots.filter(p => p.kind === 'high' && visible.has(p.trade_date))
    const lows = ov.pivots.filter(p => p.kind === 'low' && visible.has(p.trade_date))
    parts.series.push(
      {
        name: '摆动高点', type: 'scatter', xAxisIndex: 0, yAxisIndex: 0, symbol: 'triangle', symbolRotate: 180,
        symbolSize: 9, itemStyle: { color: OVERLAY_DOWN }, data: highs.map(p => [p.trade_date, p.price]),
      },
      {
        name: '摆动低点', type: 'scatter', xAxisIndex: 0, yAxisIndex: 0, symbol: 'triangle',
        symbolSize: 9, itemStyle: { color: OVERLAY_UP }, data: lows.map(p => [p.trade_date, p.price]),
      },
    )
    parts.legend.push('摆动高点', '摆动低点')
  }
  return parts
}

/**
 * 把跳空缺口转换为 K 线上的矩形区域：从缺口当日画到回补日，未回补的画到显示区间末尾。
 *
 * 向上缺口用涨色、向下缺口用跌色；未回补的缺口颜色更深并在右端标注「未补」，
 * 已回补的缺口只保留浅色区域。
 *
 * @param gaps - 缺口列表
 * @param dates - 当前显示的交易日序列
 * @returns 叠加片段（只含 zones）
 */
export function buildGapParts(gaps: OverlayGap[], dates: string[]): MainOverlayParts {
  const parts = emptyParts()
  if (dates.length === 0) return parts
  const visible = new Set(dates)
  const lastDate = dates[dates.length - 1]
  for (const gap of gaps) {
    if (!visible.has(gap.trade_date)) continue
    const up = gap.direction > 0
    const open = gap.fill_date === null || !visible.has(gap.fill_date)
    const alpha = open ? 0.35 : 0.15
    const color = up ? OVERLAY_UP : OVERLAY_DOWN
    parts.zones.push([
      {
        xAxis: gap.trade_date,
        yAxis: gap.lower,
        itemStyle: {
          color: up ? `rgba(34,197,94,${alpha})` : `rgba(239,68,68,${alpha})`,
          borderColor: color,
          borderWidth: open ? 1 : 0,
          borderType: 'dashed',
        },
        label: {
          show: open,
          position: 'insideRight',
          color,
          fontSize: 10,
          formatter: `${up ? '↑' : '↓'}未补 ${Math.abs(gap.size_pct).toFixed(2)}%`,
        },
      },
      { xAxis: open ? lastDate : (gap.fill_date as string), yAxis: gap.upper },
    ])
  }
  return parts
}

/** 需要额外请求几何数据才能在 K 线上标注的模板 */
const EXTRA_ANNOTATION_TEMPLATES = new Set(['trendline', 'price_level', 'price_gap'])

/**
 * 模板是否有需要额外请求的 K 线标注。
 *
 * @param factorId - 因子模板 ID
 * @returns 是否有
 */
export function hasExtraAnnotation(factorId: string): boolean {
  return EXTRA_ANNOTATION_TEMPLATES.has(factorId)
}

/** 读取数值参数，缺失或非数值时为 undefined（由后端取默认值） */
function num(params: PresetParams, name: string): number | undefined {
  const value = params[name]
  return typeof value === 'number' ? value : undefined
}

/**
 * 按展示项参数请求并生成该模板的 K 线标注。
 *
 * - trendline：按模板参数计算截至显示区间末尾的趋势线，只画所选方向；
 * - price_level：按模板参数计算水平支撑 / 阻挡区域；
 * - price_gap：列出显示区间内形成的跳空缺口与回补日。
 *
 * @param factorId - 因子模板 ID
 * @param params - 展示项完整参数（默认值 + 覆盖）
 * @param indexCode - 指数代码
 * @param dates - 当前显示的交易日序列
 * @returns 叠加片段；模板没有额外标注或区间为空时为空片段
 */
export async function loadExtraAnnotation(
  factorId: string,
  params: PresetParams,
  indexCode: string,
  dates: string[],
): Promise<MainOverlayParts> {
  const first = dates[0]
  const last = dates[dates.length - 1]
  if (!first || !last) return emptyParts()
  if (factorId === 'price_gap') {
    const overlay = await fetchIndexGapOverlay(indexCode, first, last, num(params, 'min_gap_pct') ?? 0)
    return buildGapParts(overlay.gaps, dates)
  }
  if (factorId === 'trendline') {
    const overlay = await fetchIndexTechnicalOverlay(indexCode, {
      endDate: last,
      trendWindow: num(params, 'window'),
      swingSpan: num(params, 'swing_span'),
      trendTolerancePct: num(params, 'tolerance_pct'),
      breakPct: num(params, 'break_pct'),
      minTouches: num(params, 'min_touches'),
    })
    const direction = params.direction === 'down' ? 'down' : 'up'
    return buildStructureParts(overlay, dates, { lines: true, zones: false, pivots: true, events: false }, [direction])
  }
  if (factorId === 'price_level') {
    const overlay = await fetchIndexTechnicalOverlay(indexCode, {
      endDate: last,
      levelWindow: num(params, 'window'),
      swingSpan: num(params, 'swing_span'),
      levelTolerancePct: num(params, 'tolerance_pct'),
      breakPct: num(params, 'break_pct'),
    })
    return buildStructureParts(overlay, dates, { lines: false, zones: true, pivots: false, events: false })
  }
  return emptyParts()
}
