/**
 * 宏观看板的序列计算工具（纯函数）：派生序列、读数摘要与图表坐标。
 *
 * 宏观指标以参考期（ref_date）作横坐标，日频市场指标以 A 股交易日作横坐标；
 * 派生量（剪刀差、中美利差、社融存量同比等）只在前端按日期对齐现算，不入库。
 */

import type { MacroDashboardPoint, MacroDashboardSeries } from '../types/api'

/** 图表用观测：[日期, 数值] */
export type SeriesPoint = [string, number]

/** 一条折线 / 柱 */
export interface MacroChartSeries {
  name: string
  data: SeriesPoint[]
  color: string
  /** 默认 line */
  type?: 'line' | 'bar'
  /** 阶梯线（月度宏观按台阶展示） */
  step?: boolean
}

/** 一个面板（独立纵轴） */
export interface MacroChartPanel {
  /** 纵轴单位 */
  unit: string
  series: MacroChartSeries[]
  /** 水平参考线（如 PMI 荣枯线 50、利差 0 轴） */
  markLines?: { value: number; label: string }[]
}

/** 读数摘要 */
export interface SeriesSummary {
  /** 最新值 */
  latest: number
  /** 最新观测的参考期 / 交易日 */
  refDate: string
  /** 最新观测的可见日（宏观为发布可见日） */
  availableDate: string
  /** 相对 lookback 期前的差值；样本不足时为 null */
  change: number | null
  /** 最新值在窗口内的历史分位（0~100，含最新值） */
  percentile: number | null
}

/**
 * 从看板序列中按代码取观测（未返回或未同步时为空数组）。
 *
 * @param all - 看板序列
 * @param code - 指标代码
 * @returns 观测列表（按日期升序）
 */
export function pointsOf(all: MacroDashboardSeries[], code: string): MacroDashboardPoint[] {
  return all.find(s => s.code === code)?.points ?? []
}

/**
 * 观测 → 图表坐标。
 *
 * @param points - 观测
 * @returns [日期, 数值] 列表
 */
export function toSeries(points: MacroDashboardPoint[]): SeriesPoint[] {
  return points.map(p => [p.ref_date, p.value])
}

/**
 * 两条序列按相同日期做差（a − b），只保留两边都有观测的日期。
 *
 * @param a - 被减序列
 * @param b - 减数序列
 * @returns 差值序列
 */
export function diffSeries(a: MacroDashboardPoint[], b: MacroDashboardPoint[]): MacroDashboardPoint[] {
  const right = new Map(b.map(p => [p.ref_date, p]))
  const result: MacroDashboardPoint[] = []
  for (const p of a) {
    const q = right.get(p.ref_date)
    if (q) {
      result.push({
        ref_date: p.ref_date,
        available_date: p.available_date > q.available_date ? p.available_date : q.available_date,
        value: p.value - q.value,
      })
    }
  }
  return result
}

/**
 * 月度存量序列的同比（%）：与 12 个月前同月比较，缺同月基数的月份不出值。
 *
 * @param points - 月度存量观测（ref_date 为当月首日）
 * @returns 同比序列
 */
export function yoyOfMonthly(points: MacroDashboardPoint[]): MacroDashboardPoint[] {
  const byMonth = new Map(points.map(p => [p.ref_date.slice(0, 7), p.value]))
  const result: MacroDashboardPoint[] = []
  for (const p of points) {
    const [year, month] = p.ref_date.slice(0, 7).split('-')
    const base = byMonth.get(`${Number(year) - 1}-${month}`)
    if (base) result.push({ ...p, value: (p.value / base - 1) * 100 })
  }
  return result
}

/**
 * 以窗口内第一个观测为 100 重新定基（用于不同点位的指数放在同一坐标比较）。
 *
 * @param points - 观测
 * @returns 定基序列；首个观测非正时返回空数组
 */
export function rebase(points: MacroDashboardPoint[]): MacroDashboardPoint[] {
  const first = points[0]?.value
  if (!first || first <= 0) return []
  return points.map(p => ({ ...p, value: (p.value / first) * 100 }))
}

/**
 * 计算读数摘要：最新值、相对 lookback 期前的变化、窗口内历史分位。
 *
 * @param points - 观测（升序）
 * @param lookback - 变化的回看期数（月度序列为月数，日频序列为交易日数）
 * @returns 摘要；无观测时为 null
 */
export function summarize(points: MacroDashboardPoint[], lookback: number): SeriesSummary | null {
  const last = points[points.length - 1]
  if (!last) return null
  const base = points.length > lookback ? points[points.length - 1 - lookback] : null
  const below = points.filter(p => p.value <= last.value).length
  return {
    latest: last.value,
    refDate: last.ref_date,
    availableDate: last.available_date,
    change: base ? last.value - base.value : null,
    percentile: points.length >= 12 ? (below / points.length) * 100 : null,
  }
}

/**
 * 数值格式化（null 显示为 —）。
 *
 * @param value - 数值
 * @param digits - 小数位
 * @param signed - 是否带正号
 * @returns 文本
 */
export function formatNumber(value: number | null | undefined, digits: number, signed = false): string {
  if (value === null || value === undefined || !Number.isFinite(value)) return '—'
  const text = value.toFixed(digits)
  return signed && value > 0 ? `+${text}` : text
}
