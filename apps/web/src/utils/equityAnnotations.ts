/**
 * 回测权益曲线的关键点与区间统计（纯前端展示计算）。
 *
 * 输入为逐日结果的累计收益率序列（%，毛口径），下标与逐日结果数组一一对应；
 * 只用于图表标注和缩放区间的展示统计，不替代后端汇总指标。
 */

/** 一段回撤（下标基于逐日结果数组） */
export interface DrawdownEpisode {
  /** 回撤开始前的净值高点下标 */
  peakIndex: number
  /** 回撤最深处下标 */
  troughIndex: number
  /** 净值重新回到前高的下标；区间结束时仍未修复为 null */
  recoveryIndex: number | null
  /** 回撤深度（%，负数） */
  depthPct: number
  /** 水下（净值低于前高）持续的交易日数，与后端 max_drawdown_days 口径一致 */
  durationDays: number
}

/** 缩放区间的展示统计 */
export interface RangeStats {
  startIndex: number
  endIndex: number
  /** 区间内交易日数 */
  tradingDays: number
  /** 区间累计收益（%） */
  returnPct: number
  /** 区间年化收益（%）；交易日不足时为 null，避免短区间年化失真 */
  annualizedPct: number | null
  /** 区间内最大回撤（%，负数或 0） */
  maxDrawdownPct: number
  /** 基准区间累计收益（%）；无基准时为 null */
  benchmarkReturnPct: number | null
}

/** 年化收益所需的最少交易日数，与分年度表「不足一年」阈值一致 */
const MIN_ANNUALIZE_DAYS = 60

/** 每年交易日数（年化换算） */
const TRADING_DAYS_PER_YEAR = 252

/**
 * 累计收益率（%）转净值。
 *
 * @param cumPct - 累计收益率（%）
 * @returns 以 1 为起点的净值
 */
function toNav(cumPct: number): number {
  return 1 + cumPct / 100
}

/**
 * 扫描全部回撤段（净值低于此前高点的连续区间）。
 *
 * 起始净值按 1 计入高点，首日即下跌也会被识别为回撤（前高下标记为 0）。
 *
 * @param cumReturns - 累计收益率序列（%）
 * @returns 按时间顺序排列的回撤段
 */
export function scanDrawdownEpisodes(cumReturns: number[]): DrawdownEpisode[] {
  const episodes: DrawdownEpisode[] = []
  const lastIndex = cumReturns.length - 1
  let peakNav = 1
  let peakIndex = 0
  let current: DrawdownEpisode | null = null
  // 当前回撤段第一个水下日下标，用于按水下天数计持续时间
  let underwaterStart = 0

  for (let i = 0; i < cumReturns.length; i++) {
    const nav = toNav(cumReturns[i])
    // 持平前高不算水下，与后端回撤持续天数口径一致
    if (nav >= peakNav) {
      if (current) {
        current.recoveryIndex = i
        current.durationDays = i - underwaterStart
        episodes.push(current)
        current = null
      }
      peakNav = nav
      peakIndex = i
      continue
    }
    const depthPct = (nav / peakNav - 1) * 100
    if (!current) {
      current = { peakIndex, troughIndex: i, recoveryIndex: null, depthPct, durationDays: 0 }
      underwaterStart = i
    } else if (depthPct < current.depthPct) {
      current.troughIndex = i
      current.depthPct = depthPct
    }
  }
  if (current) {
    current.durationDays = lastIndex - underwaterStart + 1
    episodes.push(current)
  }
  return episodes
}

/**
 * 找出最深的回撤段。
 *
 * @param episodes - scanDrawdownEpisodes 的结果
 * @returns 最深回撤段；没有回撤时为 null
 */
export function deepestEpisode(episodes: DrawdownEpisode[]): DrawdownEpisode | null {
  let best: DrawdownEpisode | null = null
  for (const ep of episodes) {
    if (!best || ep.depthPct < best.depthPct) best = ep
  }
  return best
}

/**
 * 找出水下持续时间最长的回撤段（未修复按到区间末计）。
 *
 * @param episodes - scanDrawdownEpisodes 的结果
 * @returns 最长回撤段；没有回撤时为 null
 */
export function longestEpisode(episodes: DrawdownEpisode[]): DrawdownEpisode | null {
  let best: DrawdownEpisode | null = null
  for (const ep of episodes) {
    if (!best || ep.durationDays > best.durationDays) best = ep
  }
  return best
}

/**
 * 序列最大值下标（并列取最早）。
 *
 * @param values - 数值序列
 * @returns 下标；空序列为 -1
 */
export function argMax(values: number[]): number {
  let idx = -1
  for (let i = 0; i < values.length; i++) {
    if (idx < 0 || values[i] > values[idx]) idx = i
  }
  return idx
}

/**
 * 计算缩放区间 [startIndex, endIndex] 的收益、年化与最大回撤。
 *
 * 区间收益按「区间末净值 / 区间前一日净值 − 1」复利，覆盖区间内每一行的逐日收益；
 * 全区间时与回测累计收益一致。
 *
 * @param cumReturns - 策略累计收益率序列（%）
 * @param benchmarkCum - 基准累计收益率序列（%）；无基准传 null
 * @param startIndex - 区间起点下标（含）
 * @param endIndex - 区间终点下标（含）
 * @returns 区间统计；区间无效时为 null
 */
export function computeRangeStats(
  cumReturns: number[],
  benchmarkCum: number[] | null,
  startIndex: number,
  endIndex: number,
): RangeStats | null {
  const n = cumReturns.length
  const s = Math.max(0, Math.min(startIndex, n - 1))
  const e = Math.max(s, Math.min(endIndex, n - 1))
  if (n === 0) return null

  const baseNav = s > 0 ? toNav(cumReturns[s - 1]) : 1
  const returnPct = (toNav(cumReturns[e]) / baseNav - 1) * 100
  const tradingDays = e - s + 1

  let peak = baseNav
  let maxDrawdownPct = 0
  for (let i = s; i <= e; i++) {
    const nav = toNav(cumReturns[i])
    if (nav > peak) peak = nav
    const dd = (nav / peak - 1) * 100
    if (dd < maxDrawdownPct) maxDrawdownPct = dd
  }

  const annualizedPct = tradingDays >= MIN_ANNUALIZE_DAYS
    ? (Math.pow(1 + returnPct / 100, TRADING_DAYS_PER_YEAR / tradingDays) - 1) * 100
    : null

  let benchmarkReturnPct: number | null = null
  if (benchmarkCum && benchmarkCum.length === n) {
    const benchBase = s > 0 ? toNav(benchmarkCum[s - 1]) : 1
    benchmarkReturnPct = (toNav(benchmarkCum[e]) / benchBase - 1) * 100
  }

  return { startIndex: s, endIndex: e, tradingDays, returnPct, annualizedPct, maxDrawdownPct, benchmarkReturnPct }
}
