/**
 * 因子专属展示预设。
 *
 * 部分技术指标的单个分量难以单独解读，需要像行情软件那样把多个分量、参考线与 K 线
 * 放在一起看。预设按 factor_id 登记：每个分量对应一次时间序列查询（可覆盖参数、可取
 * 其他模板），分量可画在 K 线主图上（均线、通道）或指标副图上（振荡指标、量比），
 * 副图可附带成交量 / 成交额柱。未登记的因子继续使用通用折线图。
 * 预设只描述展示方式，不改变因子计算口径。
 */

import type { FactorParameterValue } from '../types/api'

/** 涨（正值）颜色，与 styles/theme.css 的 --rise 一致 */
export const RISE_COLOR = '#22c55e'
/** 跌（负值）颜色，与 styles/theme.css 的 --fall 一致 */
export const FALL_COLOR = '#ef4444'
/** 中性颜色（阈值区间内的柱体等） */
export const NEUTRAL_COLOR = '#64748b'

/** 模板参数字典 */
export type PresetParams = Record<string, FactorParameterValue>

/** 预设中的单个指标分量 */
export interface IndicatorComponent {
  /** 分量键，在预设内唯一 */
  key: string
  /** 图例名称 */
  label: string
  /**
   * 取值模板；缺省为当前详情页模板（此时 params 覆盖到页面参数上），
   * 指定其他模板时只使用 params 作为完整参数
   */
  factorId?: string
  /** 查询参数覆盖，如 output、period */
  params: PresetParams
  /**
   * 绘制方式：折线、柱体、面积（向 0 轴填充，如回撤水下图）或事件
   * （0/1 状态，由 0 变 1 的当日在 K 线上打标记，不画线）
   */
  kind: 'line' | 'bar' | 'area' | 'event'
  /** 绘制位置：main=叠加在 K 线主图，sub=指标副图；缺省为 sub */
  pane?: 'main' | 'sub'
  /** 折线颜色（柱体按阈值着色，忽略此项） */
  color: string
  /** 折线宽度，缺省 1.4 */
  width?: number
  /**
   * 柱体着色阈值 [下限, 上限]：高于上限为涨色、低于下限为跌色、之间为中性色；
   * 缺省 [0, 0] 即按正负着色
   */
  barThresholds?: [number, number]
  /** 面积填充颜色（kind=area 时使用） */
  areaColor?: string
  /** 标注区间极值点：min=最低点，max=最高点 */
  markExtreme?: { mode: 'min' | 'max'; label: string }
  /** 折线画成台阶（取值离散跳变时使用，如整数关口） */
  step?: boolean
  /** 柱体按当日 K 线涨跌着色（而非按取值正负），用于无符号的计数类因子 */
  barColorByPrice?: boolean
  /** 事件标记上显示的单字（kind=event 时使用） */
  eventShort?: string
  /**
   * 派生分量：不查询接口，由已取回分量与收盘价在前端计算（如 收盘 ± 2×ATR）。
   * 派生分量须排在其依赖分量之后。
   */
  compute?: (ctx: DerivedContext) => (number | null)[]
}

/** 派生分量的计算输入 */
export interface DerivedContext {
  /** 已对齐的分量序列（含排在前面的派生分量） */
  values: Record<string, (number | null)[]>
  /** 收盘价 */
  closes: (number | null)[]
}

/** 按当前查询区间统计的动态参考线：均值 ±kσ，或指定分位数 */
export interface IndicatorDynamicBands {
  /** 统计的分量键 */
  key: string
  /** σ 倍数，如 [1, 2]；与 quantiles 二选一 */
  multiples?: number[]
  /** 分位数（0~1），如 [0.2, 0.5, 0.8] */
  quantiles?: number[]
}

/** 主图背景高亮：某分量高于阈值的连续区间 */
export interface IndicatorMainHighlight {
  key: string
  above: number
  color: string
  label: string
}

/** 区间统计结果 */
export interface SeriesStats {
  mean: number
  std: number
  min: number
  max: number
  count: number
}

/** 副图上的水平参考线 */
export interface IndicatorReferenceLine {
  value: number
  label: string
}

/** 副图上的水平区间带（如超买 / 超卖区） */
export interface IndicatorBand {
  from: number
  to: number
  label: string
  color: string
}

/** 两条线的交叉事件 */
export interface IndicatorCross {
  trade_date: string
  /** golden=快线上穿慢线；dead=快线下穿慢线 */
  kind: 'golden' | 'dead'
  /** 交叉当日快线取值 */
  value: number
}

/** 分量穿越固定阈值的事件定义 */
export interface IndicatorThresholdEvent {
  /** 被监测的分量键 */
  key: string
  /** 阈值 */
  value: number
  /** up=由下向上穿越；down=由上向下穿越 */
  direction: 'up' | 'down'
  /** 事件中文名称（tooltip 与描述使用） */
  label: string
  /** 标记上显示的单字 */
  short: string
  color: string
}

/** 一次阈值穿越 */
export interface IndicatorThresholdHit {
  trade_date: string
  value: number
  event: IndicatorThresholdEvent
}

/** 主图通道：上下轨之间填充，并标注收盘突破 */
export interface IndicatorChannel {
  upperKey: string
  lowerKey: string
  /** 填充颜色 */
  fill: string
  /** 突破事件文案；缺省为「收盘突破上轨 / 收盘跌破下轨」，标记单字缺省为「突 / 破」 */
  labels?: { up: string; down: string; upShort: string; downShort: string }
}

/** 收盘价与主图某分量的穿越标注（如站上 / 跌破月线均线） */
export interface IndicatorPriceCross {
  key: string
  labels: { up: string; down: string }
  /** 标记单字 */
  shorts: { up: string; down: string }
}

/** 收盘价突破通道的事件 */
export interface IndicatorBreakout {
  trade_date: string
  /** up=收盘高于上轨；down=收盘低于下轨 */
  kind: 'up' | 'down'
}

/** 价格与指标的背离标注声明 */
export interface IndicatorDivergenceSpec {
  /** 与价格比较的分量键 */
  key: string
  /** 文案中的指标名称（如 DIF、RSI） */
  label: string
  /** 顶背离要求前一个指标高点高于该值（如 DIF > 0），缺省不限制 */
  topAbove?: number
  /** 底背离要求前一个指标低点低于该值（如 DIF < 0），缺省不限制 */
  bottomBelow?: number
}

/** 一次价格与指标的背离：两个相邻的价格摆动点与对应的指标极值 */
export interface IndicatorDivergence {
  /** top=顶背离（价格高点抬高、指标高点走低）；bottom=底背离（价格低点下移、指标低点抬高） */
  kind: 'top' | 'bottom'
  /** 前后两个价格摆动点的下标 */
  priceFrom: number
  priceTo: number
  /** 前后两个摆动点附近的指标极值下标 */
  valueFrom: number
  valueTo: number
}

/** 解读函数的输入：按日期对齐后的各分量序列与事件 */
export interface IndicatorSnapshot {
  dates: string[]
  values: Record<string, (number | null)[]>
  /** 收盘价（无 K 线时全为 null） */
  closes: (number | null)[]
  crosses: IndicatorCross[]
  thresholdHits: IndicatorThresholdHit[]
  breakouts: IndicatorBreakout[]
  /** 收盘价穿越分量的事件（golden=上穿，dead=下穿） */
  priceCrosses: IndicatorCross[]
  /** 价格与指标的背离（无 K 线或预设未声明时为空） */
  divergences: IndicatorDivergence[]
}

/** 因子专属展示预设 */
export interface IndicatorPreset {
  factorId: string
  /** 副图标题 / 切换按钮名称 */
  title: string
  /**
   * 根据页面当前模板参数生成分量列表。
   *
   * @param params - 页面当前模板参数
   * @returns 分量列表
   */
  components: (params: PresetParams) => IndicatorComponent[]
  referenceLines: IndicatorReferenceLine[]
  bands: IndicatorBand[]
  /** 副图纵轴固定范围（有界指标用，如 RSI 0~100；null 表示该端自动）；缺省按数据自动缩放 */
  yRange?: [number | null, number | null]
  /** 按查询区间统计的均值 ±kσ 参考线 */
  dynamicBands?: IndicatorDynamicBands
  /** 主图背景高亮区间 */
  mainHighlight?: IndicatorMainHighlight
  /** 收盘价穿越主图分量的标注 */
  priceCross?: IndicatorPriceCross
  /** 用于标注金叉 / 死叉的 [快线键, 慢线键] */
  crossPair?: [string, string]
  /** 交叉事件的中文名称 */
  crossLabels?: { golden: string; dead: string }
  /** 阈值穿越事件 */
  thresholdEvents?: IndicatorThresholdEvent[]
  /** 主图通道 */
  channel?: IndicatorChannel
  /** 价格与指标的顶 / 底背离标注（需要 K 线） */
  divergence?: IndicatorDivergenceSpec
  /** 副图附带的量能柱：成交量或成交额 */
  volumePane?: 'volume' | 'amount'
  /**
   * 图表组件的简短读图提示（指数详情页多副图的标题悬浮说明）。
   * 因子详情页的完整读图说明来自后端因子说明书 FactorSpec.guide.chart_reading。
   */
  guide: string[]
  /**
   * 根据最新数据生成形态描述。
   *
   * @param snapshot - 对齐后的分量序列与事件
   * @returns 形态描述文案列表
   */
  describe: (snapshot: IndicatorSnapshot) => string[]
}

/**
 * 取序列最后一个非空值的下标。
 *
 * @param series - 数值序列
 * @returns 最后一个非空值的下标，不存在时为 -1
 */
export function lastValidIndex(series: (number | null)[]): number {
  for (let i = series.length - 1; i >= 0; i -= 1) {
    if (series[i] !== null) return i
  }
  return -1
}

/**
 * 识别快慢两条线的交叉点；两线相等的日子不打断交叉判断。
 *
 * @param dates - 交易日序列
 * @param fast - 快线序列
 * @param slow - 慢线序列
 * @returns 按日期升序的交叉事件
 */
export function detectCrosses(
  dates: string[],
  fast: (number | null)[],
  slow: (number | null)[],
): IndicatorCross[] {
  const result: IndicatorCross[] = []
  let lastSign = 0
  for (let i = 0; i < dates.length; i += 1) {
    const f = fast[i]
    const s = slow[i]
    if (f === null || s === null) continue
    const sign = Math.sign(f - s)
    if (sign === 0) continue
    if (lastSign !== 0 && sign !== lastSign) {
      result.push({ trade_date: dates[i], kind: sign > 0 ? 'golden' : 'dead', value: f })
    }
    lastSign = sign
  }
  return result
}

/**
 * 识别分量穿越固定阈值的日期（与前一个有效值比较）。
 *
 * @param dates - 交易日序列
 * @param values - 各分量对齐后的序列
 * @param events - 阈值事件定义
 * @returns 按日期升序的穿越事件
 */
export function detectThresholdHits(
  dates: string[],
  values: Record<string, (number | null)[]>,
  events: IndicatorThresholdEvent[],
): IndicatorThresholdHit[] {
  const result: IndicatorThresholdHit[] = []
  for (const event of events) {
    const series = values[event.key] ?? []
    let prev: number | null = null
    for (let i = 0; i < dates.length; i += 1) {
      const cur = series[i]
      if (cur === null || cur === undefined) continue
      if (prev !== null) {
        const upHit = event.direction === 'up' && prev <= event.value && cur > event.value
        const downHit = event.direction === 'down' && prev >= event.value && cur < event.value
        if (upHit || downHit) result.push({ trade_date: dates[i], value: cur, event })
      }
      prev = cur
    }
  }
  return result.sort((a, b) => a.trade_date.localeCompare(b.trade_date))
}

/**
 * 识别收盘价突破通道的首日（连续突破只记第一天）。
 *
 * @param dates - 交易日序列
 * @param closes - 收盘价序列
 * @param upper - 上轨序列
 * @param lower - 下轨序列
 * @returns 按日期升序的突破事件
 */
export function detectBreakouts(
  dates: string[],
  closes: (number | null)[],
  upper: (number | null)[],
  lower: (number | null)[],
): IndicatorBreakout[] {
  const result: IndicatorBreakout[] = []
  let prevState: 'up' | 'down' | null = null
  for (let i = 0; i < dates.length; i += 1) {
    const c = closes[i]
    const u = upper[i]
    const l = lower[i]
    if (c === null || u === null || l === null) {
      prevState = null
      continue
    }
    const state = c > u ? 'up' : c < l ? 'down' : null
    if (state && state !== prevState) result.push({ trade_date: dates[i], kind: state })
    prevState = state
  }
  return result
}

/** 价格摆动点左右各需的 K 线数；摆动点在右侧满这么多根 K 线后才确认 */
export const PIVOT_SPAN = 5
/** 构成背离的两个摆动点最少相隔的交易日数，过近的高低点多为同一波段内的噪声 */
const DIVERGENCE_MIN_GAP = 10
/** 构成背离的两个摆动点最多相隔的交易日数，过远的高低点已不属于同一段行情 */
const DIVERGENCE_MAX_GAP = 80
/** 在价格摆动点前后这么多根 K 线内取指标极值，容纳指标相对价格的滞后 */
const DIVERGENCE_VALUE_SEARCH = 3

/**
 * 找出序列的摆动高点或低点：左侧 span 根严格低于（高于）、右侧 span 根不高于（不低于）当日；
 * 平台顶 / 底只记第一天。窗口内有缺失值时不认定。
 *
 * @param series - 价格序列（最高价或最低价）
 * @param mode - high=摆动高点；low=摆动低点
 * @param span - 左右窗口长度
 * @returns 摆动点下标（升序）
 */
export function findPivots(series: (number | null)[], mode: 'high' | 'low', span: number = PIVOT_SPAN): number[] {
  const result: number[] = []
  for (let i = span; i < series.length - span; i += 1) {
    const v = series[i]
    if (v === null) continue
    let ok = true
    for (let j = i - span; j <= i + span && ok; j += 1) {
      if (j === i) continue
      const w = series[j]
      if (w === null) ok = false
      else if (mode === 'high') ok = j < i ? w < v : w <= v
      else ok = j < i ? w > v : w >= v
    }
    if (ok) result.push(i)
  }
  return result
}

/**
 * 在指定下标附近找指标极值所在下标；右端不超过摆动点的确认日，避免用到未来数据。
 *
 * @param values - 指标序列
 * @param center - 价格摆动点下标
 * @param mode - high=取最大值；low=取最小值
 * @returns 极值下标，窗口内全部缺失时为 -1
 */
function extremeNear(values: (number | null)[], center: number, mode: 'high' | 'low'): number {
  let best = -1
  const end = Math.min(values.length - 1, center + DIVERGENCE_VALUE_SEARCH)
  for (let i = Math.max(0, center - DIVERGENCE_VALUE_SEARCH); i <= end; i += 1) {
    const v = values[i]
    if (v === null || v === undefined) continue
    const cur = best < 0 ? null : (values[best] as number)
    if (cur === null || (mode === 'high' ? v > cur : v < cur)) best = i
  }
  return best
}

/**
 * 识别价格与指标的顶 / 底背离：比较相邻两个价格摆动高点（低点），价格创出更高的高点
 * 而指标高点走低记为顶背离，价格创出更低的低点而指标低点抬高记为底背离。
 *
 * @param highs - 最高价序列
 * @param lows - 最低价序列
 * @param values - 指标序列
 * @param spec - 背离声明（含可选的指标位置过滤）
 * @returns 按后一个摆动点升序的背离列表
 */
export function detectDivergences(
  highs: (number | null)[],
  lows: (number | null)[],
  values: (number | null)[],
  spec: IndicatorDivergenceSpec,
): IndicatorDivergence[] {
  const result: IndicatorDivergence[] = []
  const scan = (kind: 'top' | 'bottom'): void => {
    const mode = kind === 'top' ? 'high' : 'low'
    const prices = kind === 'top' ? highs : lows
    const pivots = findPivots(prices, mode)
    for (let n = 1; n < pivots.length; n += 1) {
      const p1 = pivots[n - 1]
      const p2 = pivots[n]
      const gap = p2 - p1
      if (gap < DIVERGENCE_MIN_GAP || gap > DIVERGENCE_MAX_GAP) continue
      const v1 = extremeNear(values, p1, mode)
      const v2 = extremeNear(values, p2, mode)
      if (v1 < 0 || v2 < 0) continue
      const a = values[v1] as number
      const b = values[v2] as number
      const x = prices[p1] as number
      const y = prices[p2] as number
      const hit = kind === 'top'
        ? y > x && b < a && (spec.topAbove === undefined || a > spec.topAbove)
        : y < x && b > a && (spec.bottomBelow === undefined || a < spec.bottomBelow)
      if (hit) result.push({ kind, priceFrom: p1, priceTo: p2, valueFrom: v1, valueTo: v2 })
    }
  }
  scan('top')
  scan('bottom')
  return result.sort((a, b) => a.priceTo - b.priceTo)
}

/**
 * 统计序列非空值的均值、标准差（ddof=1）与极值。
 *
 * @param series - 数值序列
 * @returns 统计结果；有效值少于 2 个时为 null
 */
export function seriesStats(series: (number | null)[]): SeriesStats | null {
  const valid = series.filter((v): v is number => v !== null)
  if (valid.length < 2) return null
  const mean = valid.reduce((s, v) => s + v, 0) / valid.length
  const variance = valid.reduce((s, v) => s + (v - mean) ** 2, 0) / (valid.length - 1)
  return { mean, std: Math.sqrt(variance), min: Math.min(...valid), max: Math.max(...valid), count: valid.length }
}

/**
 * 计算序列非空值的分位数（线性插值）。
 *
 * @param series - 数值序列
 * @param q - 分位（0~1）
 * @returns 分位数；无有效值时为 null
 */
export function seriesQuantile(series: (number | null)[], q: number): number | null {
  const valid = series.filter((v): v is number => v !== null).sort((a, b) => a - b)
  if (valid.length === 0) return null
  const pos = (valid.length - 1) * q
  const lo = Math.floor(pos)
  const hi = Math.ceil(pos)
  return valid[lo] + (valid[hi] - valid[lo]) * (pos - lo)
}

/**
 * 计算某值在序列非空值中的百分位排名（低于该值的占比）。
 *
 * @param series - 数值序列
 * @param value - 目标值
 * @returns 0~100；无有效值时为 null
 */
export function percentRank(series: (number | null)[], value: number): number | null {
  const valid = series.filter((v): v is number => v !== null)
  if (valid.length === 0) return null
  return (valid.filter(v => v < value).length / valid.length) * 100
}

/**
 * 找出 0/1 事件序列由非 1 变为 1 的日期下标；区间首个有效值只作起点，
 * 不算触发（查询区间之前已触发的事件不会被误标在首日）。
 *
 * @param series - 事件状态序列
 * @returns 触发日下标列表
 */
export function eventTriggers(series: (number | null)[]): number[] {
  const result: number[] = []
  let prev: number | null = null
  for (let i = 0; i < series.length; i += 1) {
    const v = series[i]
    if (v === null) continue
    if (prev !== null && v === 1 && prev !== 1) result.push(i)
    prev = v
  }
  return result
}

/**
 * 找出分量高于阈值的连续区间。
 *
 * @param dates - 交易日序列
 * @param series - 分量序列
 * @param above - 阈值
 * @returns [起始日, 结束日] 列表
 */
export function rangesAbove(dates: string[], series: (number | null)[], above: number): [string, string][] {
  const result: [string, string][] = []
  let start: string | null = null
  let last: string | null = null
  for (let i = 0; i < dates.length; i += 1) {
    const v = series[i]
    if (v !== null && v !== undefined && v > above) {
      if (start === null) start = dates[i]
      last = dates[i]
    } else if (start !== null && last !== null) {
      result.push([start, last])
      start = null
    }
  }
  if (start !== null && last !== null) result.push([start, last])
  return result
}

/**
 * 按阈值返回柱体颜色。
 *
 * @param value - 柱体取值
 * @param thresholds - [下限, 上限]
 * @returns 颜色
 */
export function barColor(value: number | null, thresholds: [number, number] = [0, 0]): string {
  if (value === null) return NEUTRAL_COLOR
  const [low, high] = thresholds
  if (value > high || (low === high && value >= high)) return RISE_COLOR
  if (value < low) return FALL_COLOR
  return NEUTRAL_COLOR
}

/**
 * 统计序列末尾绝对值连续扩张或收敛的天数（同号区间内）。
 *
 * @param series - 柱体序列
 * @param end - 末尾下标
 * @returns 正数表示连续扩张天数，负数表示连续收敛天数，0 表示无法判断
 */
function trendRun(series: (number | null)[], end: number): number {
  let run = 0
  let direction = 0
  for (let i = end; i > 0; i -= 1) {
    const cur = series[i]
    const prev = series[i - 1]
    if (cur === null || prev === null || Math.sign(cur) !== Math.sign(prev) || cur === 0) break
    const step = Math.sign(Math.abs(cur) - Math.abs(prev))
    if (step === 0) break
    if (direction === 0) direction = step
    if (step !== direction) break
    run += 1
  }
  return run * direction
}

/**
 * 描述某日期距序列末尾的时间。
 *
 * @param dates - 交易日序列
 * @param date - 目标日期
 * @returns 「当日」或「N 个交易日前（日期）」
 */
function whenText(dates: string[], date: string): string {
  const idx = dates.indexOf(date)
  if (idx < 0) return date
  const ago = dates.length - 1 - idx
  return ago === 0 ? '当日' : `${ago} 个交易日前（${date}）`
}

/**
 * 生成最近一次交叉的描述文案。
 *
 * @param snapshot - 对齐后的数据
 * @param labels - 交叉名称
 * @param zoneOf - 根据交叉点取值描述所处位置（可选）
 * @returns 描述文案；区间内无交叉时为 null
 */
function describeLastCross(
  snapshot: IndicatorSnapshot,
  labels: { golden: string; dead: string },
  zoneOf?: (value: number) => string,
): string | null {
  const last = snapshot.crosses[snapshot.crosses.length - 1]
  if (!last) return null
  const zone = zoneOf ? zoneOf(last.value) : ''
  return `最近一次${zone}${labels[last.kind]}：${whenText(snapshot.dates, last.trade_date)}`
}

/**
 * 生成最近一次阈值穿越的描述文案。
 *
 * @param snapshot - 对齐后的数据
 * @returns 描述文案；区间内无穿越时为 null
 */
function describeLastHit(snapshot: IndicatorSnapshot): string | null {
  const last = snapshot.thresholdHits[snapshot.thresholdHits.length - 1]
  if (!last) return null
  return `最近一次${last.event.label}：${whenText(snapshot.dates, last.trade_date)}`
}

/**
 * 生成最近一次价格与指标背离的描述文案。
 *
 * @param snapshot - 对齐后的数据
 * @param label - 指标名称
 * @returns 描述文案；区间内无背离时为 null
 */
function describeLastDivergence(snapshot: IndicatorSnapshot, label: string): string | null {
  const last = snapshot.divergences[snapshot.divergences.length - 1]
  if (!last) return null
  const name = last.kind === 'top' ? '顶背离' : '底背离'
  const shape = last.kind === 'top' ? `价格高点抬高而 ${label} 高点走低` : `价格低点下移而 ${label} 低点抬高`
  const date = snapshot.dates[last.priceTo]
  return `最近一次${name}（${shape}）：${whenText(snapshot.dates, date)}`
}

/**
 * 读取参数中的整数周期。
 *
 * @param params - 模板参数
 * @param key - 参数名
 * @param fallback - 缺省值
 * @returns 周期
 */
function intParam(params: PresetParams, key: string, fallback: number): number {
  const value = Number(params[key])
  return Number.isFinite(value) ? Math.round(value) : fallback
}

const MACD_PRESET: IndicatorPreset = {
  factorId: 'macd',
  title: 'MACD',
  components: () => [
    { key: 'dif', label: 'DIF', params: { output: 'dif' }, kind: 'line', color: '#f1f5f9' },
    { key: 'dea', label: 'DEA', params: { output: 'dea' }, kind: 'line', color: '#f59e0b' },
    { key: 'hist', label: 'MACD 柱', params: { output: 'hist' }, kind: 'bar', color: RISE_COLOR },
  ],
  referenceLines: [{ value: 0, label: '零轴' }],
  bands: [],
  crossPair: ['dif', 'dea'],
  crossLabels: { golden: '金叉', dead: '死叉' },
  divergence: { key: 'dif', label: 'DIF', topAbove: 0, bottomBelow: 0 },
  guide: [
    'DIF = 快线 EMA − 慢线 EMA，反映短期均线相对长期均线的偏离；DEA 是 DIF 的平滑线；柱体 = 2 ×（DIF − DEA）。',
    'DIF 上穿 DEA 记为金叉（绿色标记），下穿记为死叉（红色标记）；DIF 在零轴上方说明快线 EMA 高于慢线 EMA。',
    '柱体由负转正、或绿柱连续放大，表示 DIF 相对 DEA 的领先在扩大；柱体收敛表示领先在缩小。',
    'K 线与 DIF 上的红色连线为顶背离（零轴上方），绿色连线为底背离（零轴下方）；摆动点需右侧 5 根 K 线确认。',
  ],
  describe(snapshot) {
    const dif = snapshot.values.dif ?? []
    const dea = snapshot.values.dea ?? []
    const hist = snapshot.values.hist ?? []
    const end = lastValidIndex(dif)
    if (end < 0) return []
    const lines: string[] = []
    const d = dif[end]
    const e = dea[end]
    if (d !== null && e !== null) {
      lines.push(d >= e ? 'DIF 位于 DEA 上方，处于金叉后的多头排列' : 'DIF 位于 DEA 下方，处于死叉后的空头排列')
      lines.push(d >= 0 ? 'DIF 位于零轴上方' : 'DIF 位于零轴下方')
    }
    const h = hist[end]
    if (h !== null) {
      const run = trendRun(hist, end)
      const color = h >= 0 ? '绿柱' : '红柱'
      if (run > 0) lines.push(`${color}连续 ${run} 日放大`)
      else if (run < 0) lines.push(`${color}连续 ${-run} 日缩短`)
      else lines.push(`当前为${color}`)
    }
    const cross = describeLastCross(snapshot, { golden: '金叉', dead: '死叉' }, (v) =>
      v >= 0 ? '零轴上方' : '零轴下方',
    )
    if (cross) lines.push(cross)
    const divergence = describeLastDivergence(snapshot, 'DIF')
    if (divergence) lines.push(divergence)
    return lines
  },
}

const KDJ_PRESET: IndicatorPreset = {
  factorId: 'kdj',
  title: 'KDJ',
  components: () => [
    { key: 'k', label: 'K', params: { output: 'k' }, kind: 'line', color: '#f1f5f9' },
    { key: 'd', label: 'D', params: { output: 'd' }, kind: 'line', color: '#f59e0b' },
    { key: 'j', label: 'J', params: { output: 'j' }, kind: 'line', color: '#a855f7' },
  ],
  referenceLines: [
    { value: 80, label: '80' },
    { value: 50, label: '50' },
    { value: 20, label: '20' },
  ],
  bands: [
    { from: 80, to: 100, label: '超买区', color: 'rgba(239, 68, 68, 0.08)' },
    { from: 0, to: 20, label: '超卖区', color: 'rgba(34, 197, 94, 0.08)' },
  ],
  crossPair: ['k', 'd'],
  crossLabels: { golden: '金叉', dead: '死叉' },
  guide: [
    'RSV 衡量收盘价在近 N 日高低区间中的位置（0~100）；K 是 RSV 的平滑，D 是 K 的平滑，J = 3K − 2D 对拐点最敏感。',
    'K、D 高于 80 处于超买区（浅红带），低于 20 处于超卖区（浅绿带）；J 可突破 0~100，越界说明短期价格位置极端。',
    'K 上穿 D 记为金叉（绿色标记），下穿记为死叉（红色标记）；发生在超卖区的金叉、超买区的死叉更常被关注。',
  ],
  describe(snapshot) {
    const k = snapshot.values.k ?? []
    const d = snapshot.values.d ?? []
    const j = snapshot.values.j ?? []
    const end = lastValidIndex(k)
    if (end < 0) return []
    const lines: string[] = []
    const kv = k[end]
    const dv = d[end]
    const jv = j[end]
    if (kv !== null && dv !== null) {
      const zone = (v: number): string => (v >= 80 ? '超买区' : v <= 20 ? '超卖区' : '中性区')
      lines.push(`K=${kv.toFixed(1)}、D=${dv.toFixed(1)}，K 处于${zone(kv)}`)
      lines.push(kv >= dv ? 'K 位于 D 上方' : 'K 位于 D 下方')
    }
    if (jv !== null) {
      if (jv > 100) lines.push(`J=${jv.toFixed(1)} 高于 100，短期价格位置处于极端高位`)
      else if (jv < 0) lines.push(`J=${jv.toFixed(1)} 低于 0，短期价格位置处于极端低位`)
    }
    const cross = describeLastCross(snapshot, { golden: '金叉', dead: '死叉' }, (v) =>
      v >= 80 ? '超买区' : v <= 20 ? '超卖区' : '',
    )
    if (cross) lines.push(cross)
    return lines
  },
}

const RSI_PRESET: IndicatorPreset = {
  factorId: 'rsi',
  title: 'RSI',
  components: (params) => [
    {
      key: 'rsi',
      label: `RSI(${intParam(params, 'period', 14)})`,
      params: {},
      kind: 'line',
      color: '#f1f5f9',
    },
  ],
  referenceLines: [
    { value: 70, label: '70' },
    { value: 50, label: '50' },
    { value: 30, label: '30' },
  ],
  bands: [
    { from: 70, to: 100, label: '超买区', color: 'rgba(239, 68, 68, 0.08)' },
    { from: 0, to: 30, label: '超卖区', color: 'rgba(34, 197, 94, 0.08)' },
  ],
  yRange: [0, 100],
  thresholdEvents: [
    { key: 'rsi', value: 30, direction: 'up', label: '自超卖区回升（上穿 30）', short: '升', color: RISE_COLOR },
    { key: 'rsi', value: 70, direction: 'down', label: '自超买区回落（下穿 70）', short: '落', color: FALL_COLOR },
  ],
  divergence: { key: 'rsi', label: 'RSI', topAbove: 50, bottomBelow: 50 },
  guide: [
    'RSI = 近 N 日平均涨幅 /（平均涨幅 + 平均跌幅）× 100，取值 0~100；50 表示涨跌力量相当。',
    '高于 70 处于超买区（浅红带），低于 30 处于超卖区（浅绿带）。',
    '自超卖区回升（上穿 30）记绿色「升」标记，自超买区回落（下穿 70）记红色「落」标记。',
    'K 线与 RSI 上的红色连线为顶背离（前高 RSI > 50），绿色连线为底背离（前低 RSI < 50）；摆动点需右侧 5 根 K 线确认。',
  ],
  describe(snapshot) {
    const rsi = snapshot.values.rsi ?? []
    const end = lastValidIndex(rsi)
    if (end < 0) return []
    const v = rsi[end] as number
    const zone = v >= 70 ? '超买区' : v <= 30 ? '超卖区' : v >= 50 ? '强势区（50~70）' : '弱势区（30~50）'
    const lines = [`RSI=${v.toFixed(1)}，处于${zone}`]
    const window = rsi.filter((x): x is number => x !== null)
    if (window.length > 1) {
      const above = window.filter(x => x >= 50).length
      lines.push(`区间内 ${((above / window.length) * 100).toFixed(0)}% 的交易日 RSI 不低于 50`)
    }
    const hit = describeLastHit(snapshot)
    if (hit) lines.push(hit)
    const divergence = describeLastDivergence(snapshot, 'RSI')
    if (divergence) lines.push(divergence)
    return lines
  },
}

/** 多均线固定周期（同花顺默认 MA5/10/20/60） */
const MA_PERIODS: { period: number; color: string }[] = [
  { period: 5, color: '#f1f5f9' },
  { period: 10, color: '#f59e0b' },
  { period: 20, color: '#a855f7' },
  { period: 60, color: '#06b6d4' },
]

const SMA_PRESET: IndicatorPreset = {
  factorId: 'sma',
  title: '多均线',
  components: (params) => {
    const current = intParam(params, 'period', 20)
    const list: IndicatorComponent[] = MA_PERIODS.map(item => ({
      key: `ma${item.period}`,
      label: `MA${item.period}`,
      params: { period: item.period },
      kind: 'line',
      pane: 'main',
      color: item.color,
      width: item.period === current ? 2.4 : 1.2,
    }))
    if (!MA_PERIODS.some(item => item.period === current)) {
      list.push({
        key: `ma${current}`,
        label: `MA${current}（当前）`,
        params: { period: current },
        kind: 'line',
        pane: 'main',
        color: '#3b82f6',
        width: 2.4,
      })
    }
    return list
  },
  referenceLines: [],
  bands: [],
  crossPair: ['ma5', 'ma20'],
  crossLabels: { golden: 'MA5 上穿 MA20', dead: 'MA5 下穿 MA20' },
  guide: [
    '主图叠加 MA5 / MA10 / MA20 / MA60 四条简单移动平均线，顶部参数指定的周期加粗显示（不在四条之列时额外绘制）。',
    '短均线依次在长均线上方为多头排列，依次在下方为空头排列，其余为均线交织。',
    'MA5 上穿 MA20 记绿色标记，下穿记红色标记。',
  ],
  describe(snapshot) {
    const end = lastValidIndex(snapshot.values.ma60 ?? [])
    const lines: string[] = []
    if (end >= 0) {
      const mas = MA_PERIODS.map(item => snapshot.values[`ma${item.period}`]?.[end] ?? null)
      if (mas.every((v): v is number => v !== null)) {
        const desc = mas.every((v, i) => i === 0 || mas[i - 1] >= v)
        const asc = mas.every((v, i) => i === 0 || mas[i - 1] <= v)
        lines.push(desc ? 'MA5 > MA10 > MA20 > MA60，均线多头排列' : asc ? 'MA5 < MA10 < MA20 < MA60，均线空头排列' : '均线交织，未形成单边排列')
        const close = snapshot.closes[end]
        if (close !== null) {
          const above = MA_PERIODS.filter((_, i) => close >= mas[i]).map(item => `MA${item.period}`)
          lines.push(above.length === 0 ? '收盘价位于全部均线下方' : above.length === MA_PERIODS.length ? '收盘价位于全部均线上方' : `收盘价位于 ${above.join('、')} 上方`)
        }
      }
    }
    const cross = describeLastCross(snapshot, { golden: 'MA5 上穿 MA20', dead: 'MA5 下穿 MA20' })
    if (cross) lines.push(cross)
    return lines
  },
}

/**
 * 构建 Donchian 通道预设；上轨、下轨两个模板共用同一展示。
 *
 * @param factorId - 当前详情页模板（donchian_high 或 donchian_low）
 * @returns 预设
 */
function makeDonchianPreset(factorId: string): IndicatorPreset {
  return {
    factorId,
    title: 'Donchian 通道',
    components: (params) => {
      const period = intParam(params, 'period', 20)
      return [
        {
          key: 'upper',
          label: `上轨(${period})`,
          factorId: 'donchian_high',
          params: { period },
          kind: 'line',
          pane: 'main',
          color: RISE_COLOR,
          width: 1.4,
        },
        {
          key: 'lower',
          label: `下轨(${period})`,
          factorId: 'donchian_low',
          params: { period },
          kind: 'line',
          pane: 'main',
          color: FALL_COLOR,
          width: 1.4,
        },
      ]
    },
    referenceLines: [],
    bands: [],
    channel: { upperKey: 'upper', lowerKey: 'lower', fill: 'rgba(59, 130, 246, 0.08)' },
    guide: [
      '上轨 = 当日之前 N 个交易日（不含当日）的最高价，下轨 = 同窗口最低价，两者之间填充为通道。',
      '收盘价高于上轨记「突」标记（突破前高），低于下轨记「破」标记（跌破前低）；连续多日只标第一天。',
      '上轨、下轨两个模板详情页展示同一张图，周期取顶部参数。',
    ],
    describe(snapshot) {
      const upper = snapshot.values.upper ?? []
      const lower = snapshot.values.lower ?? []
      const end = lastValidIndex(upper)
      if (end < 0) return []
      const u = upper[end]
      const l = lower[end]
      const c = snapshot.closes[end]
      const lines: string[] = []
      if (u !== null && l !== null) {
        lines.push(`上轨 ${u.toFixed(2)}，下轨 ${l.toFixed(2)}，通道宽度 ${(((u - l) / l) * 100).toFixed(1)}%`)
        if (c !== null) {
          if (c > u) lines.push('收盘价高于上轨，处于突破状态')
          else if (c < l) lines.push('收盘价低于下轨，处于跌破状态')
          else lines.push(`收盘价位于通道内，距上轨 ${(((u - c) / c) * 100).toFixed(1)}%、距下轨 ${(((c - l) / c) * 100).toFixed(1)}%`)
        }
      }
      const last = snapshot.breakouts[snapshot.breakouts.length - 1]
      if (last) {
        lines.push(`最近一次${last.kind === 'up' ? '突破上轨' : '跌破下轨'}：${whenText(snapshot.dates, last.trade_date)}`)
      }
      return lines
    },
  }
}

/**
 * 构建量比预设（成交量 / 成交额）。
 *
 * @param factorId - volume_ratio 或 amount_ratio
 * @param volumePane - 副图量能柱类型
 * @param name - 量能名称
 * @returns 预设
 */
function makeRatioPreset(factorId: string, volumePane: 'volume' | 'amount', name: string): IndicatorPreset {
  return {
    factorId,
    title: `${name}量比`,
    components: (params) => [
      {
        key: 'ratio',
        label: `${name}量比(${intParam(params, 'period', 20)})`,
        params: {},
        kind: 'line',
        color: '#f59e0b',
        width: 1.6,
      },
    ],
    referenceLines: [
      { value: 2, label: '2' },
      { value: 1, label: '1' },
    ],
    bands: [],
    thresholdEvents: [
      { key: 'ratio', value: 2, direction: 'up', label: '明显放量（量比上穿 2）', short: '放', color: '#f59e0b' },
    ],
    volumePane,
    guide: [
      `${name}量比 = 当日${name} / 此前 N 个交易日平均${name}；大于 1 为相对放量，小于 1 为相对缩量。`,
      `副图柱体为每日${name}（按 K 线涨跌着色，左轴），黄线为量比（右轴），虚线为 1 和 2 基准。`,
      '量比上穿 2 记「放」标记。',
    ],
    describe(snapshot) {
      const ratio = snapshot.values.ratio ?? []
      const end = lastValidIndex(ratio)
      if (end < 0) return []
      const v = ratio[end] as number
      const level = v >= 2 ? '明显放量' : v >= 1 ? '相对放量' : v >= 0.7 ? '相对缩量' : '明显缩量'
      const lines = [`${name}量比 ${v.toFixed(2)}，${level}`]
      let streak = 0
      for (let i = end; i >= 0; i -= 1) {
        const x = ratio[i]
        if (x === null || (x >= 1) !== (v >= 1)) break
        streak += 1
      }
      if (streak > 1) lines.push(`已连续 ${streak} 个交易日${v >= 1 ? '放量' : '缩量'}`)
      const hit = describeLastHit(snapshot)
      if (hit) lines.push(hit)
      return lines
    },
  }
}

/** RSRS 常用参考阈值（光大证券研报口径） */
const RSRS_THRESHOLD = 0.7

const RSRS_PRESET: IndicatorPreset = {
  factorId: 'rsrs',
  title: 'RSRS',
  components: () => [
    {
      key: 'rsrs',
      label: 'RSRS 标准分',
      params: {},
      kind: 'bar',
      color: RISE_COLOR,
      barThresholds: [-RSRS_THRESHOLD, RSRS_THRESHOLD],
    },
  ],
  referenceLines: [
    { value: RSRS_THRESHOLD, label: `+${RSRS_THRESHOLD}` },
    { value: 0, label: '0' },
    { value: -RSRS_THRESHOLD, label: `−${RSRS_THRESHOLD}` },
  ],
  bands: [],
  thresholdEvents: [
    { key: 'rsrs', value: RSRS_THRESHOLD, direction: 'up', label: `标准分上穿 +${RSRS_THRESHOLD}`, short: '强', color: RISE_COLOR },
    { key: 'rsrs', value: -RSRS_THRESHOLD, direction: 'down', label: `标准分下穿 −${RSRS_THRESHOLD}`, short: '弱', color: FALL_COLOR },
  ],
  guide: [
    'RSRS 用近 N 日最高价对最低价回归的斜率衡量支撑相对阻力的强度，乘以 R² 修正后再在近 M 日内做 z-score 标准化。',
    '±0.7 是研报中常用的参考阈值：柱体高于 +0.7 为绿色、低于 −0.7 为红色、之间为灰色；阈值仅作阅读参考，不代表系统策略口径。',
    '标准分上穿 +0.7 记「强」标记，下穿 −0.7 记「弱」标记。',
  ],
  describe(snapshot) {
    const rsrs = snapshot.values.rsrs ?? []
    const end = lastValidIndex(rsrs)
    if (end < 0) return []
    const v = rsrs[end] as number
    const zone = v > RSRS_THRESHOLD ? `高于 +${RSRS_THRESHOLD}，支撑相对强` : v < -RSRS_THRESHOLD ? `低于 −${RSRS_THRESHOLD}，阻力相对强` : '处于 ±0.7 之间的中性区'
    const lines = [`RSRS 标准分 ${v.toFixed(2)}，${zone}`]
    const hit = describeLastHit(snapshot)
    if (hit) lines.push(hit)
    return lines
  },
}

/**
 * 统计序列末尾连续满足条件的有效交易日数；缺值日跳过、不计数也不打断。
 *
 * @param series - 数值序列
 * @param end - 末尾下标
 * @param predicate - 条件
 * @returns 连续天数
 */
function streakOf(series: (number | null)[], end: number, predicate: (v: number) => boolean): number {
  let count = 0
  for (let i = end; i >= 0; i -= 1) {
    const v = series[i]
    if (v === null) continue
    if (!predicate(v)) break
    count += 1
  }
  return count
}

/**
 * 0~100 分位的区间描述。
 *
 * @param v - 分位值
 * @param low - 低区间名称
 * @param high - 高区间名称
 * @returns 区间名称
 */
function percentileZone(v: number, low: string, high: string): string {
  return v <= 20 ? low : v >= 80 ? high : '中间区'
}

/** 估值分位色带：0~20 低估、80~100 高估 */
const VALUATION_BANDS: IndicatorBand[] = [
  { from: 80, to: 100, label: '高估区', color: 'rgba(239, 68, 68, 0.08)' },
  { from: 0, to: 20, label: '低估区', color: 'rgba(34, 197, 94, 0.08)' },
]

/** 0~100 分位参考线 */
const PERCENTILE_LINES: IndicatorReferenceLine[] = [
  { value: 80, label: '80' },
  { value: 50, label: '50' },
  { value: 20, label: '20' },
]

/**
 * 构建估值分位预设：同一张图画 PE、PB 两条分位线。
 *
 * @param factorId - valuation_percentile / pe_percentile / pb_percentile
 * @returns 预设
 */
function makeValuationPreset(factorId: string): IndicatorPreset {
  const rolling = factorId === 'valuation_percentile'
  return {
    factorId,
    title: '估值分位',
    components: (params) => {
      if (rolling) {
        const window = intParam(params, 'window', 1250)
        return [
          { key: 'pe', label: `PE 分位(${window})`, params: { field: 'pe' }, kind: 'line', color: '#f59e0b', width: 1.8 },
          { key: 'pb', label: `PB 分位(${window})`, params: { field: 'pb' }, kind: 'line', color: '#06b6d4', width: 1.4 },
        ]
      }
      return [
        { key: 'pe', label: 'PE 分位', factorId: 'pe_percentile', params: {}, kind: 'line', color: '#f59e0b', width: factorId === 'pe_percentile' ? 1.8 : 1.2 },
        { key: 'pb', label: 'PB 分位', factorId: 'pb_percentile', params: {}, kind: 'line', color: '#06b6d4', width: factorId === 'pb_percentile' ? 1.8 : 1.2 },
      ]
    },
    referenceLines: PERCENTILE_LINES,
    bands: VALUATION_BANDS,
    yRange: [0, 100],
    guide: [
      rolling
        ? '分位为当日 PE / PB 在最近 window 个交易日估值中的百分位（0~100），顶部 window、min_periods 参数照常生效。'
        : '分位为当日 PE / PB 在该指数全部估值历史中的百分位（0~100，扩张窗口）。',
      'PE（黄线）与 PB（青线）画在同一张图：低于 20 处于低估区（浅绿带），高于 80 处于高估区（浅红带）。',
      '两条线同在低位说明盈利口径与净资产口径都显示便宜；背离时（如 PE 高、PB 低）多与盈利周期位置有关。',
    ],
    describe(snapshot) {
      const lines: string[] = []
      for (const [key, name] of [['pe', 'PE'], ['pb', 'PB']] as const) {
        const series = snapshot.values[key] ?? []
        const end = lastValidIndex(series)
        if (end < 0) {
          lines.push(`${name} 分位：查询区间内无数据`)
          continue
        }
        const v = series[end] as number
        const zone = percentileZone(v, '低估区', '高估区')
        const stats = seriesStats(series)
        const range = stats ? `，区间内 ${stats.min.toFixed(1)} ~ ${stats.max.toFixed(1)}` : ''
        lines.push(`${name} 分位 ${v.toFixed(1)}，处于${zone}${range}`)
      }
      return lines
    },
  }
}

const ERP_PRESET: IndicatorPreset = {
  factorId: 'erp',
  title: 'ERP',
  components: (params) => [
    {
      key: 'erp',
      label: `ERP（${params.rate_source === 'cgb10y' ? '10 年国债' : '1 年 LPR'}）`,
      params: {},
      kind: 'line',
      color: '#f59e0b',
      width: 1.8,
    },
  ],
  referenceLines: [],
  bands: [],
  dynamicBands: { key: 'erp', multiples: [1, 2] },
  guide: [
    'ERP =（1 / PE × 100）− 无风险利率（%），越高表示股票相对债券越有吸引力。',
    '实线为查询区间内 ERP 均值，虚线为均值 ±1σ、±2σ；统计只基于当前查询区间，建议把起始日期拉长到 3~5 年再看位置。',
    'ERP 位于 +1σ 上方常被视为股票相对债券性价比较高的区域，−1σ 下方则相反。',
  ],
  describe(snapshot) {
    const erp = snapshot.values.erp ?? []
    const end = lastValidIndex(erp)
    if (end < 0) return ['该指数在查询区间内无 ERP 数据']
    const v = erp[end] as number
    const lines = [`ERP ${v.toFixed(2)}%`]
    const stats = seriesStats(erp)
    if (stats && stats.std > 0) {
      const z = (v - stats.mean) / stats.std
      lines.push(`区间均值 ${stats.mean.toFixed(2)}%，当前偏离 ${z >= 0 ? '+' : ''}${z.toFixed(2)}σ（${stats.count} 个交易日样本）`)
    }
    return lines
  },
}

const ERP_PERCENTILE_PRESET: IndicatorPreset = {
  factorId: 'erp_percentile',
  title: 'ERP 分位',
  components: () => [
    { key: 'pct', label: 'ERP 分位', params: {}, kind: 'line', color: '#f59e0b', width: 1.8 },
  ],
  referenceLines: PERCENTILE_LINES,
  bands: [
    { from: 80, to: 100, label: '股票相对吸引', color: 'rgba(34, 197, 94, 0.08)' },
    { from: 0, to: 20, label: '股票相对不吸引', color: 'rgba(239, 68, 68, 0.08)' },
  ],
  yRange: [0, 100],
  guide: [
    'ERP 分位 = 当日 ERP 在此前 2 年 ERP 分布中的百分位（0~100）。',
    '方向与估值分位相反：分位越高表示股票相对债券越有吸引力（浅绿带），越低越不吸引（浅红带）。',
  ],
  describe(snapshot) {
    const pct = snapshot.values.pct ?? []
    const end = lastValidIndex(pct)
    if (end < 0) return ['该指数在查询区间内无 ERP 数据']
    const v = pct[end] as number
    const zone = percentileZone(v, '股票相对不吸引区', '股票相对吸引区')
    const lines = [`ERP 分位 ${v.toFixed(1)}，处于${zone}`]
    const streak = streakOf(pct, end, x => percentileZone(x, 'l', 'h') === percentileZone(v, 'l', 'h'))
    if (streak > 1) lines.push(`已连续 ${streak} 个交易日处于该区间`)
    return lines
  },
}

const DRAWDOWN_PRESET: IndicatorPreset = {
  factorId: 'drawdown',
  title: '回撤',
  components: (params) => [
    {
      key: 'dd',
      label: `${intParam(params, 'period', 60)} 日回撤`,
      params: {},
      kind: 'area',
      color: FALL_COLOR,
      areaColor: 'rgba(239, 68, 68, 0.25)',
      markExtreme: { mode: 'min', label: '最深' },
    },
  ],
  referenceLines: [],
  bands: [],
  yRange: [null, 0],
  guide: [
    '回撤 = 收盘价相对近 N 个交易日最高收盘价的跌幅（%），0 表示处于窗口新高，越往下越深。',
    '红色面积为「水下」部分，图钉标出查询区间内的最深回撤。',
    '水下天数按查询区间内回撤连续小于 0 的交易日数统计；回撤从区间起点就小于 0 时只给出下限。',
  ],
  describe(snapshot) {
    const dd = snapshot.values.dd ?? []
    const end = lastValidIndex(dd)
    if (end < 0) return []
    const v = dd[end] as number
    const lines = [v === 0 ? '收盘价处于窗口内最高收盘，无回撤' : `当前回撤 ${v.toFixed(2)}%`]
    if (v < 0) {
      // 时间序列接口不返回 payload，水下天数按查询区间内连续负值天数计；延伸到区间起点时只能给下限
      const streak = streakOf(dd, end, x => x < 0)
      const validCount = dd.filter(x => x !== null).length
      lines.push(streak >= validCount ? `查询区间内一直处于水下（至少 ${streak} 个交易日）` : `已连续 ${streak} 个交易日处于水下`)
    }
    const stats = seriesStats(dd)
    if (stats) {
      const idx = dd.indexOf(stats.min)
      lines.push(`查询区间最深回撤 ${stats.min.toFixed(2)}%（${snapshot.dates[idx]}）`)
    }
    return lines
  },
}

const PV_RESONANCE_PRESET: IndicatorPreset = {
  factorId: 'pv_resonance',
  title: '价量共振',
  components: () => [
    { key: 'ratio', label: '共振比', params: {}, kind: 'line', color: '#f59e0b', width: 1.6 },
  ],
  referenceLines: [{ value: 1, label: '1' }],
  bands: [],
  thresholdEvents: [
    { key: 'ratio', value: 1, direction: 'up', label: '共振比上穿 1', short: '振', color: RISE_COLOR },
    { key: 'ratio', value: 1, direction: 'down', label: '共振比跌破 1', short: '退', color: FALL_COLOR },
  ],
  mainHighlight: { key: 'ratio', above: 1, color: 'rgba(34, 197, 94, 0.08)', label: '共振比 > 1' },
  guide: [
    '共振比 = 价格 HMA 动量 × 量能 HMA 比值 ÷ 开仓阈值；阈值按 MA(fast)/MA(slow) 判定多头 / 空头市场分别取 bull / bear 阈值。',
    '共振比 > 1 为该因子的开仓条件：主图上对应区间以浅绿背景标出，副图上穿 1 标「振」、跌破 1 标「退」。',
  ],
  describe(snapshot) {
    const ratio = snapshot.values.ratio ?? []
    const end = lastValidIndex(ratio)
    if (end < 0) return []
    const v = ratio[end] as number
    const lines = [`共振比 ${v.toFixed(3)}，${v > 1 ? '高于 1，满足开仓条件' : '不高于 1，未满足开仓条件'}`]
    const streak = streakOf(ratio, end, x => (x > 1) === (v > 1))
    if (streak > 1) lines.push(`已连续 ${streak} 个交易日${v > 1 ? '高于' : '不高于'} 1`)
    const valid = ratio.filter((x): x is number => x !== null)
    if (valid.length > 0) {
      lines.push(`查询区间内 ${((valid.filter(x => x > 1).length / valid.length) * 100).toFixed(0)}% 的交易日共振比高于 1`)
    }
    return lines
  },
}

const TREND_REGIME_PRESET: IndicatorPreset = {
  factorId: 'trend_regime',
  title: '趋势与横盘',
  components: () => [
    { key: 'trend', label: '趋势强度', params: { output: 'trend_strength' }, kind: 'bar', color: RISE_COLOR },
    { key: 'range', label: '横盘强度', params: { output: 'range_strength' }, kind: 'line', color: '#a855f7', width: 1.6 },
  ],
  referenceLines: [{ value: 0, label: '0' }],
  bands: [],
  yRange: [-1, 1],
  guide: [
    '趋势强度 = 窗口净变动 / 路径长度（带符号效率比，−1~1）：绿柱向上为上行、红柱向下为下行，绝对值越大走势越"直"。',
    '横盘强度 = 1 − R²（对数价格对时间回归，0~1），越接近 1 越像无方向的横盘震荡。',
    '描述中的强弱分档（|趋势强度| ≥ 0.5 强、0.2~0.5 中、< 0.2 弱；横盘强度 ≥ 0.7 明显横盘）仅为阅读参考。',
  ],
  describe(snapshot) {
    const trend = snapshot.values.trend ?? []
    const range = snapshot.values.range ?? []
    const end = lastValidIndex(trend)
    if (end < 0) return []
    const t = trend[end] as number
    const abs = Math.abs(t)
    const level = abs >= 0.5 ? '强' : abs >= 0.2 ? '中等' : '弱'
    const lines = [`趋势强度 ${t.toFixed(2)}，${t >= 0 ? '上行' : '下行'}趋势${level}`]
    const r = range[end]
    if (r !== null && r !== undefined) {
      lines.push(`横盘强度 ${r.toFixed(2)}，${r >= 0.7 ? '横盘震荡特征明显' : r <= 0.3 ? '价格接近单边线性走势' : '介于趋势与横盘之间'}`)
    }
    return lines
  },
}

const BREADTH_PRESET: IndicatorPreset = {
  factorId: 'breadth_ma_pct',
  title: '市场宽度',
  components: (params) => [
    {
      key: 'breadth',
      label: `站上 MA${intParam(params, 'period', 20)} 占比`,
      params: {},
      kind: 'line',
      color: '#f59e0b',
      width: 1.8,
    },
  ],
  referenceLines: PERCENTILE_LINES,
  bands: [
    { from: 80, to: 100, label: '普遍走强', color: 'rgba(34, 197, 94, 0.08)' },
    { from: 0, to: 20, label: '普遍走弱', color: 'rgba(239, 68, 68, 0.08)' },
  ],
  yRange: [0, 100],
  thresholdEvents: [
    { key: 'breadth', value: 20, direction: 'up', label: '宽度自低位回升（上穿 20）', short: '升', color: RISE_COLOR },
    { key: 'breadth', value: 80, direction: 'down', label: '宽度自高位回落（下穿 80）', short: '落', color: FALL_COLOR },
  ],
  guide: [
    '市场宽度 = 全市场活跃指数中收盘价站上自身 N 日均线的占比（0~100），是市场级因子：任何指数查询得到的取值相同，K 线仅作对照。',
    '高于 80 表示上涨普遍扩散（浅绿带），低于 20 表示普遍走弱（浅红带）。',
    '上穿 20 标「升」，下穿 80 标「落」。',
  ],
  describe(snapshot) {
    const breadth = snapshot.values.breadth ?? []
    const end = lastValidIndex(breadth)
    if (end < 0) return []
    const v = breadth[end] as number
    const lines = [`市场宽度 ${v.toFixed(1)}，处于${percentileZone(v, '普遍走弱区', '普遍走强区')}`]
    const prev = end >= 5 ? breadth[end - 5] : null
    if (prev !== null && prev !== undefined) {
      const diff = v - prev
      lines.push(`较 5 个交易日前${diff >= 0 ? '上升' : '下降'} ${Math.abs(diff).toFixed(1)} 个百分点`)
    }
    const hit = describeLastHit(snapshot)
    if (hit) lines.push(hit)
    return lines
  },
}

const MA_DEVIATION_PRESET: IndicatorPreset = {
  factorId: 'ma_deviation',
  title: '乖离率',
  components: (params): IndicatorComponent[] => {
    const period = intParam(params, 'period', 60)
    return [
      { key: 'dev', label: `乖离率(${period})`, params: {}, kind: 'bar', color: RISE_COLOR },
      { key: 'ma', label: `MA${period}`, factorId: 'sma', params: { period }, kind: 'line', pane: 'main', color: '#a855f7', width: 1.6 },
    ]
  },
  referenceLines: [{ value: 0, label: '0' }],
  bands: [],
  dynamicBands: { key: 'dev', multiples: [1, 2] },
  guide: [
    '乖离率 = 收盘价相对 N 日均线的偏离百分比（%），主图紫线为对应的 N 日均线。',
    '副图柱体在均线上方为绿、下方为红；实线为查询区间内乖离率均值，虚线为 ±1σ、±2σ，用于判断偏离是否处于区间内的极端位置。',
  ],
  describe(snapshot) {
    const dev = snapshot.values.dev ?? []
    const end = lastValidIndex(dev)
    if (end < 0) return []
    const v = dev[end] as number
    const lines = [`收盘价位于 N 日均线${v >= 0 ? '上方' : '下方'} ${Math.abs(v).toFixed(2)}%`]
    const stats = seriesStats(dev)
    if (stats && stats.std > 0) {
      const z = (v - stats.mean) / stats.std
      const note = Math.abs(z) >= 2 ? '，处于区间极端位置' : Math.abs(z) >= 1 ? '，偏离较大' : ''
      lines.push(`相对区间均值偏离 ${z >= 0 ? '+' : ''}${z.toFixed(2)}σ${note}`)
    }
    return lines
  },
}

/** ATR 波动带倍数 */
const ATR_MULTIPLE = 2

/**
 * 计算以前一日收盘为中心的 ATR 波动带。
 *
 * @param closes - 收盘价
 * @param atr - ATR 序列
 * @param sign - +1 上沿，−1 下沿
 * @returns 波动带序列（首日为空）
 */
function atrBand(closes: (number | null)[], atr: (number | null)[], sign: 1 | -1): (number | null)[] {
  return closes.map((_, i) => {
    const c = i > 0 ? closes[i - 1] : null
    const a = i > 0 ? atr[i - 1] : null
    return c === null || a === null ? null : c + sign * ATR_MULTIPLE * a
  })
}

const ATR_PRESET: IndicatorPreset = {
  factorId: 'atr',
  title: 'ATR',
  components: (params) => [
    { key: 'atr', label: `ATR(${intParam(params, 'period', 14)})`, params: {}, kind: 'line', color: '#f59e0b', width: 1.6 },
    {
      key: 'upper',
      label: `前收 + ${ATR_MULTIPLE}ATR`,
      params: {},
      kind: 'line',
      pane: 'main',
      color: '#64748b',
      width: 1,
      compute: ({ values, closes }) => atrBand(closes, values.atr ?? [], 1),
    },
    {
      key: 'lower',
      label: `前收 − ${ATR_MULTIPLE}ATR`,
      params: {},
      kind: 'line',
      pane: 'main',
      color: '#64748b',
      width: 1,
      compute: ({ values, closes }) => atrBand(closes, values.atr ?? [], -1),
    },
  ],
  referenceLines: [],
  bands: [],
  channel: {
    upperKey: 'upper',
    lowerKey: 'lower',
    fill: 'rgba(148, 163, 184, 0.08)',
    labels: { up: `单日上涨超过 ${ATR_MULTIPLE} 倍 ATR`, down: `单日下跌超过 ${ATR_MULTIPLE} 倍 ATR`, upShort: '涨', downShort: '跌' },
  },
  guide: [
    'ATR = 近 N 日真实波幅的均值，单位为指数点，衡量日常波动幅度。',
    `主图灰色带 = 前一日收盘 ± ${ATR_MULTIPLE} × 前一日 ATR；收盘突破上沿标「涨」、跌破下沿标「跌」，表示当日波动明显超出近期常态。`,
  ],
  describe(snapshot) {
    const atr = snapshot.values.atr ?? []
    const end = lastValidIndex(atr)
    if (end < 0) return []
    const v = atr[end] as number
    const close = snapshot.closes[end]
    const lines = [close ? `ATR ${v.toFixed(2)} 点，约为收盘价的 ${((v / close) * 100).toFixed(2)}%` : `ATR ${v.toFixed(2)} 点`]
    const rank = percentRank(atr, v)
    if (rank !== null) lines.push(`高于查询区间内 ${rank.toFixed(0)}% 的交易日`)
    const last = snapshot.breakouts[snapshot.breakouts.length - 1]
    if (last) {
      lines.push(`最近一次${last.kind === 'up' ? '单日大涨' : '单日大跌'}（超 ${ATR_MULTIPLE}ATR）：${whenText(snapshot.dates, last.trade_date)}`)
    }
    return lines
  },
}

/**
 * 构建波动类预设：因子线 + 查询区间 20/50/80 分位线。
 *
 * @param factorId - volatility / return_std / high_low
 * @param name - 因子名称
 * @param unit - 数值单位
 * @param guide - 计算说明
 * @returns 预设
 */
function makeVolatilityPreset(factorId: string, name: string, unit: string, guide: string): IndicatorPreset {
  return {
    factorId,
    title: name,
    components: (params) => [
      { key: 'vol', label: `${name}(${intParam(params, 'period', 20)})`, params: {}, kind: 'line', color: '#f59e0b', width: 1.6 },
    ],
    referenceLines: [],
    bands: [],
    dynamicBands: { key: 'vol', quantiles: [0.2, 0.5, 0.8] },
    guide: [
      guide,
      '虚线为查询区间内的 20% / 50% / 80% 分位，用来判断当前波动处于区间内的高位还是低位；分位只基于当前查询区间，拉长起始日期可看更长期的位置。',
    ],
    describe(snapshot) {
      const vol = snapshot.values.vol ?? []
      const end = lastValidIndex(vol)
      if (end < 0) return []
      const v = vol[end] as number
      const rank = percentRank(vol, v)
      const lines = [`${name} ${v.toFixed(2)}${unit}`]
      if (rank !== null) {
        const zone = rank >= 80 ? '区间高位' : rank <= 20 ? '区间低位' : '区间中部'
        lines.push(`高于查询区间内 ${rank.toFixed(0)}% 的交易日，处于${zone}`)
      }
      const prev = end >= 5 ? vol[end - 5] : null
      if (prev !== null && prev !== undefined) {
        const diffUnit = unit === '%' ? ' 个百分点' : unit
        lines.push(`较 5 个交易日前${v >= prev ? '上升' : '下降'} ${Math.abs(v - prev).toFixed(2)}${diffUnit}`)
      }
      return lines
    },
  }
}

/** 形态事件定义：输出名、标签、标记单字、颜色 */
const PATTERN_EVENTS: { output: string; label: string; short: string; color: string }[] = [
  { output: 'pullback_hold', label: '趋势线回踩站稳', short: '回', color: RISE_COLOR },
  { output: 'breakout_retest_hold', label: '突破回踩站稳', short: '突', color: RISE_COLOR },
  { output: 'support_break_reclaim', label: '跌破收回', short: '收', color: '#06b6d4' },
  { output: 'double_bottom_confirmed', label: '双底确认', short: '底', color: RISE_COLOR },
  { output: 'double_top_confirmed', label: '双顶确认', short: '顶', color: FALL_COLOR },
]

const PATTERN_EVENT_PRESET: IndicatorPreset = {
  factorId: 'pattern_event',
  title: '形态事件',
  components: () =>
    PATTERN_EVENTS.map(e => ({
      key: e.output,
      label: e.label,
      params: { output: e.output },
      kind: 'event',
      pane: 'main',
      color: e.color,
      eventShort: e.short,
    })),
  referenceLines: [],
  bands: [],
  guide: [
    '五类形态事件各取一次 0/1 状态，状态由 0 变 1 的当日在 K 线上标出：回=趋势线回踩站稳、突=突破回踩站稳、收=跌破收回、底=双底确认、顶=双顶确认。',
    '事件确认后状态保持 event_window 个交易日，失效即归 0；窗口、摆动跨度、容差等参数取顶部设置。',
    '趋势线与水平区域可在指数详情页 K 线添加 trendline / price_level 指标后选中查看。',
  ],
  describe(snapshot) {
    const active: string[] = []
    const recent: string[] = []
    for (const e of PATTERN_EVENTS) {
      const series = snapshot.values[e.output] ?? []
      const end = lastValidIndex(series)
      if (end >= 0 && series[end] === 1) active.push(e.label)
      const triggers = eventTriggers(series)
      const last = triggers[triggers.length - 1]
      if (last !== undefined) recent.push(`${e.label}：${whenText(snapshot.dates, snapshot.dates[last])}`)
    }
    const lines = [active.length > 0 ? `当前处于有效期的事件：${active.join('、')}` : '当前没有处于有效期的形态事件']
    if (recent.length > 0) lines.push(`区间内最近触发 —— ${recent.join('；')}`)
    else lines.push('查询区间内未触发任何形态事件')
    return lines
  },
}

/** TD 序列主图事件定义：输出名、标签、标记文字、颜色 */
const TD_EVENTS: { output: string; label: string; short: string; color: string }[] = [
  { output: 'buy_setup', label: '买入结构 9', short: '9', color: FALL_COLOR },
  { output: 'sell_setup', label: '卖出结构 9', short: '9', color: RISE_COLOR },
  { output: 'buy_countdown_13', label: '买入计数 13', short: '13', color: FALL_COLOR },
  { output: 'sell_countdown_13', label: '卖出计数 13', short: '13', color: RISE_COLOR },
]

/**
 * 跳空缺口的 K 线事件：raw 为接口取回的 ±1/0 分量（+1 方向直接作为事件），
 * mirror 为由 raw 派生的 −1 方向事件。
 */
const GAP_EVENTS: {
  output: string
  up: { label: string; short: string; color: string }
  down: { label: string; short: string; color: string }
}[] = [
  {
    output: 'breakaway',
    up: { label: '向上突破缺口', short: '突', color: RISE_COLOR },
    down: { label: '向下突破缺口', short: '破', color: FALL_COLOR },
  },
  {
    output: 'island_reversal',
    up: { label: '底部岛形反转', short: '岛', color: RISE_COLOR },
    down: { label: '顶部岛形反转', short: '岛', color: FALL_COLOR },
  },
  {
    output: 'quick_fill',
    // 向上缺口被快速回补是偏空信号（竭尽 / 突破失败），配跌色；向下缺口被快速回补配涨色
    up: { label: '向上缺口快速回补', short: '补', color: FALL_COLOR },
    down: { label: '向下缺口快速回补', short: '补', color: RISE_COLOR },
  },
]

const PRICE_GAP_PRESET: IndicatorPreset = {
  factorId: 'price_gap',
  title: '跳空缺口',
  components: () => [
    { key: 'gap', label: '缺口幅度%', params: { output: 'gap_pct' }, kind: 'bar', color: RISE_COLOR },
    ...GAP_EVENTS.flatMap((e): IndicatorComponent[] => [
      {
        key: e.output,
        label: e.up.label,
        params: { output: e.output },
        kind: 'event' as const,
        pane: 'main' as const,
        color: e.up.color,
        eventShort: e.up.short,
      },
      {
        key: `${e.output}_down`,
        label: e.down.label,
        params: {},
        kind: 'event' as const,
        pane: 'main' as const,
        color: e.down.color,
        eventShort: e.down.short,
        compute: (ctx: DerivedContext) =>
          (ctx.values[e.output] ?? []).map(v => (v === null ? null : v === -1 ? 1 : 0)),
      },
    ]),
  ],
  referenceLines: [{ value: 0, label: '0' }],
  bands: [],
  guide: [
    '柱为当日严格缺口幅度（当日最低价高于前日最高价为向上缺口，镜像为向下缺口），无缺口为 0。',
    '选中本指标显示 K 线标注：缺口区间画到回补日，未回补的画到右端并标「未补」；突=向上突破缺口、破=向下突破缺口、岛=岛形反转、补=缺口在 fill_window 日内被快速回补。',
    '窗口、幅度下限、突破回望、回补与事件保持天数取参数设置；未补缺口串、隔夜跳空与缺口支撑 / 阻力距离不在图中绘制，可在策略规则中以 output 选用。',
  ],
  describe(snapshot) {
    const gap = snapshot.values.gap ?? []
    const end = lastValidIndex(gap)
    if (end < 0) return []
    const lines: string[] = []
    const g = gap[end] as number
    lines.push(g === 0 ? '最新交易日没有缺口' : `最新交易日${g > 0 ? '向上' : '向下'}缺口 ${Math.abs(g).toFixed(2)}%`)
    const count = gap.filter(v => v !== null && v !== 0).length
    lines.push(`查询区间内共 ${count} 个缺口`)
    let lastGap = -1
    for (let i = gap.length - 1; i >= 0; i -= 1) {
      if (gap[i] !== null && gap[i] !== 0) {
        lastGap = i
        break
      }
    }
    if (lastGap >= 0 && lastGap !== end) {
      lines.push(`区间内最近一次缺口：${whenText(snapshot.dates, snapshot.dates[lastGap])}`)
    }
    const recent: string[] = []
    for (const e of GAP_EVENTS) {
      for (const [key, label] of [[e.output, e.up.label], [`${e.output}_down`, e.down.label]] as const) {
        const triggers = eventTriggers(snapshot.values[key] ?? [])
        const last = triggers[triggers.length - 1]
        if (last !== undefined) recent.push(`${label}：${whenText(snapshot.dates, snapshot.dates[last])}`)
      }
    }
    if (recent.length > 0) lines.push(`区间内最近触发 —— ${recent.join('；')}`)
    return lines
  },
}

const TD_SEQUENTIAL_PRESET: IndicatorPreset = {
  factorId: 'td_sequential',
  title: 'TD 序列',
  components: () => [
    { key: 'setup', label: '结构计数', params: { output: 'setup_count' }, kind: 'bar', color: RISE_COLOR },
    { key: 'countdown', label: '计数 13 进度', params: { output: 'countdown' }, kind: 'line', color: '#a855f7', width: 1.6 },
    ...TD_EVENTS.map(e => ({
      key: e.output,
      label: e.label,
      params: { output: e.output },
      kind: 'event' as const,
      pane: 'main' as const,
      color: e.color,
      eventShort: e.short,
    })),
  ],
  referenceLines: [
    { value: 0, label: '0' },
    { value: 9, label: '9' },
    { value: -9, label: '-9' },
  ],
  bands: [],
  yRange: [-13, 13],
  guide: [
    '柱为结构计数：向下为买入结构（收盘连续低于 4 根前收盘），向上为卖出结构，±9 即结构完成（神奇九转只看这一部分）。',
    '紫线为计数 13 的进度：结构完成后统计收盘不高于（卖出为不低于）2 根前最低价（最高价）的 K 线，不要求连续，负为买入计数。',
    '主图在结构完成当日标「9」、计数 13 成立当日标「13」；状态在固定窗口内回放，参数取顶部设置。',
    'TDST 支撑 / 阻力距离不在图中绘制，可在策略规则或经验卡中以 output 选用。',
  ],
  describe(snapshot) {
    const setup = snapshot.values.setup ?? []
    const countdown = snapshot.values.countdown ?? []
    const end = lastValidIndex(setup)
    if (end < 0) return []
    const s = setup[end] as number
    const lines = [
      s === 0
        ? '当前没有进行中的结构计数'
        : `${s < 0 ? '买入' : '卖出'}结构计数 ${Math.abs(s)}${Math.abs(s) === 9 ? '（已完成）' : ''}`,
    ]
    const c = countdown[end]
    if (c !== null && c !== undefined && c !== 0) {
      lines.push(`${c < 0 ? '买入' : '卖出'}计数 13 进度 ${Math.abs(c)}/13`)
    }
    const recent: string[] = []
    for (const e of TD_EVENTS) {
      const triggers = eventTriggers(snapshot.values[e.output] ?? [])
      const last = triggers[triggers.length - 1]
      if (last !== undefined) recent.push(`${e.label}：${whenText(snapshot.dates, snapshot.dates[last])}`)
    }
    lines.push(recent.length > 0 ? `区间内最近触发 —— ${recent.join('；')}` : '查询区间内未出现 9 或 13')
    return lines
  },
}

const MONTHLY_MA_PRESET: IndicatorPreset = {
  factorId: 'monthly_ma',
  title: '月线均线',
  components: (params) => [
    { key: 'ma', label: `月线 MA${intParam(params, 'months', 10)}`, params: {}, kind: 'line', pane: 'main', color: '#a855f7', width: 2 },
  ],
  referenceLines: [],
  bands: [],
  priceCross: {
    key: 'ma',
    labels: { up: '收盘站上月线均线', down: '收盘跌破月线均线' },
    shorts: { up: '站', down: '破' },
  },
  guide: [
    '月线均线 = 近 N 个月月线收盘价的简单平均，从日线实时聚合（当月未走完时以最新收盘作为当月月线收盘）。',
    '收盘价上穿月线均线标「站」，下穿标「破」。',
  ],
  describe(snapshot) {
    const ma = snapshot.values.ma ?? []
    const end = lastValidIndex(ma)
    if (end < 0) return []
    const m = ma[end] as number
    const close = snapshot.closes[end]
    const lines = [`月线均线 ${m.toFixed(2)}`]
    if (close !== null) lines.push(`收盘价位于月线均线${close >= m ? '上方' : '下方'} ${(Math.abs(close - m) / m * 100).toFixed(2)}%`)
    const last = snapshot.priceCrosses[snapshot.priceCrosses.length - 1]
    if (last) lines.push(`最近一次${last.kind === 'golden' ? '站上' : '跌破'}：${whenText(snapshot.dates, last.trade_date)}`)
    return lines
  },
}

/**
 * 构建零轴柱类预设：正负着色柱 + 0 轴，描述当前符号与持续天数。
 *
 * @param factorId - 模板 ID
 * @param title - 标题
 * @param label - 根据参数生成的分量名
 * @param guide - 读图说明
 * @param options - 纵轴范围、按价格着色等可选项
 * @returns 预设
 */
function makeZeroBarPreset(
  factorId: string,
  title: string,
  label: (params: PresetParams) => string,
  guide: string[],
  options: { yRange?: [number | null, number | null]; barColorByPrice?: boolean; signed?: boolean } = {},
): IndicatorPreset {
  const signed = options.signed ?? true
  return {
    factorId,
    title,
    components: (params) => [
      { key: 'v', label: label(params), params: {}, kind: 'bar', color: RISE_COLOR, barColorByPrice: options.barColorByPrice },
    ],
    referenceLines: [{ value: 0, label: '0' }],
    bands: [],
    yRange: options.yRange,
    guide,
    describe(snapshot) {
      const series = snapshot.values.v ?? []
      const end = lastValidIndex(series)
      if (end < 0) return []
      const v = series[end] as number
      const digits = Number.isInteger(v) ? 0 : 2
      const lines = [`${title} ${v.toFixed(digits)}`]
      if (signed && v !== 0) {
        const streak = streakOf(series, end, x => Math.sign(x) === Math.sign(v))
        lines.push(`已连续 ${streak} 个交易日${v > 0 ? '为正' : '为负'}`)
      }
      const stats = seriesStats(series)
      if (stats) lines.push(`查询区间内 ${stats.min.toFixed(digits)} ~ ${stats.max.toFixed(digits)}，均值 ${stats.mean.toFixed(2)}`)
      return lines
    },
  }
}

const ZERO_BAR_PRESETS: IndicatorPreset[] = [
  makeZeroBarPreset(
    'days_beyond_upper_lower',
    '超越天数差',
    p => `超越天数差(${intParam(p, 'period', 21)})`,
    [
      '近 N 日收盘高于 均值+标准差 的天数，减去低于 均值−标准差 的天数。',
      '正值（绿柱）表示窗口内偏强的日子更多，负值（红柱）表示偏弱的日子更多。',
    ],
  ),
  makeZeroBarPreset(
    'price_position_ir',
    '日内位置 IR',
    p => `日内位置 IR(${intParam(p, 'period', 60)})`,
    [
      '日内位置 =（收盘 − 开盘）/（最高 − 最低），取近 N 日均值除以标准差（信息比率）。',
      '正值表示近期多以收在日内偏高位置结束，负值表示多收在偏低位置。',
    ],
  ),
  makeZeroBarPreset(
    'price_volume_corr',
    '量价相关',
    p => `量价相关(${intParam(p, 'period', 20)})`,
    [
      '量价相关 = −Corr(收盘价, 成交量, N)，取值 −1~1。',
      '正值（绿柱）表示量价背离（放量下跌 / 缩量上涨）占主导，负值表示量价同向。',
    ],
    { yRange: [-1, 1] },
  ),
  makeZeroBarPreset(
    'monthly_up_streak',
    '连续阴阳月',
    () => '连续阴阳月数',
    [
      '截至当日所在月（含未走完的当月）的连续同方向月数：正值为连续收阳月数，负值为连续收阴月数。',
      '同一个月内取值通常不变，月末前后才会切换。',
    ],
  ),
  makeZeroBarPreset(
    'days_down_up',
    '连续涨跌天数差',
    () => '连续涨跌天数差',
    [
      '取值 = |连续上涨天数 − 连续下跌天数| − 1，平盘当日为 −1；数值本身不区分涨跌方向。',
      '柱体按当日 K 线涨跌着色（绿涨红跌），柱越高表示单边连涨或连跌持续越久。',
    ],
    { barColorByPrice: true, signed: false },
  ),
]

/**
 * 计算最近整数关口，口径与后端 round_number_distance_pct 一致：floor(close / step + 0.5) × step。
 *
 * @param close - 收盘价
 * @param step - 关口步长
 * @returns 最近关口；非正时为 null
 */
function nearestRoundLevel(close: number | null, step: number): number | null {
  if (close === null || step <= 0) return null
  const level = Math.floor(close / step + 0.5) * step
  return level > 0 ? level : null
}

const ROUND_NUMBER_PRESET: IndicatorPreset = {
  factorId: 'round_number_distance',
  title: '整数关口',
  components: (params) => {
    const raw = Number(params.step)
    const step = Number.isFinite(raw) && raw > 0 ? raw : 100
    return [
      { key: 'dist', label: `关口距离（步长 ${step}）`, params: {}, kind: 'bar', color: RISE_COLOR },
      {
        key: 'level',
        label: '最近关口',
        params: {},
        kind: 'line',
        pane: 'main',
        color: '#f59e0b',
        width: 1.4,
        step: true,
        compute: ({ closes }) => closes.map(c => nearestRoundLevel(c, step)),
      },
    ]
  },
  referenceLines: [{ value: 0, label: '0' }],
  bands: [],
  guide: [
    '最近关口 = 离收盘价最近的步长整数倍（四舍五入），主图黄线为每日的最近关口，关口切换时呈台阶状。',
    '关口距离 =（收盘 / 最近关口 − 1）× 100（%）：绿柱表示收在关口上方，红柱表示收在关口下方，柱越短越贴近关口。',
  ],
  describe(snapshot) {
    const dist = snapshot.values.dist ?? []
    const level = snapshot.values.level ?? []
    const end = lastValidIndex(dist)
    if (end < 0) return []
    const d = dist[end] as number
    const l = level[end]
    const lines = [l !== null && l !== undefined
      ? `最近关口 ${l}，收盘位于关口${d >= 0 ? '上方' : '下方'} ${Math.abs(d).toFixed(2)}%`
      : `关口距离 ${d.toFixed(2)}%`]
    let switches = 0
    for (let i = 1; i < level.length; i += 1) {
      if (level[i] !== null && level[i - 1] !== null && level[i] !== level[i - 1]) switches += 1
    }
    if (switches > 0) lines.push(`查询区间内最近关口切换 ${switches} 次`)
    return lines
  },
}

/** 扩散慢线窗口（与后端 index_diffusion_ratio 默认参数一致） */
const DIFFUSION_SLOW_WINDOW = 25

/**
 * 计算简单移动平均；窗口内存在缺值时为空。
 *
 * @param series - 数值序列
 * @param window - 窗口长度
 * @returns 均线序列
 */
function simpleMovingAverage(series: (number | null)[], window: number): (number | null)[] {
  return series.map((_, i) => {
    if (i + 1 < window) return null
    const slice = series.slice(i - window + 1, i + 1)
    if (slice.some(v => v === null)) return null
    return (slice as number[]).reduce((s, v) => s + v, 0) / window
  })
}

const DIFFUSION_PRESET: IndicatorPreset = {
  factorId: 'index_diffusion_ratio',
  title: '成分扩散',
  components: () => [
    { key: 'fast', label: '扩散快线', params: {}, kind: 'line', color: '#f59e0b', width: 1.8 },
    {
      key: 'slow',
      label: `慢线（前端 MA${DIFFUSION_SLOW_WINDOW}）`,
      params: {},
      kind: 'line',
      color: '#06b6d4',
      width: 1.4,
      compute: ({ values }) => simpleMovingAverage(values.fast ?? [], DIFFUSION_SLOW_WINDOW),
    },
  ],
  referenceLines: PERCENTILE_LINES,
  bands: [
    { from: 80, to: 100, label: '扩散充分', color: 'rgba(34, 197, 94, 0.08)' },
    { from: 0, to: 20, label: '扩散不足', color: 'rgba(239, 68, 68, 0.08)' },
  ],
  yRange: [0, 100],
  crossPair: ['fast', 'slow'],
  crossLabels: { golden: '快线上穿慢线', dead: '快线下穿慢线' },
  guide: [
    '扩散快线 = 指数成分股收盘站上 160 日均线的占比再取 150 日平均（0~100，成分权重齐全时加权）。',
    `慢线 = 快线的 ${DIFFUSION_SLOW_WINDOW} 日均线；时间序列接口不返回后端 payload 中的慢线，这里在前端按同一口径对快线求均线，查询区间前 ${DIFFUSION_SLOW_WINDOW - 1} 个交易日无慢线，与后端在区间起点处可能略有差异。`,
    '快线上穿慢线标「金」，下穿标「死」。',
  ],
  describe(snapshot) {
    const fast = snapshot.values.fast ?? []
    const slow = snapshot.values.slow ?? []
    const end = lastValidIndex(fast)
    if (end < 0) return ['该指数在查询区间内无成分扩散数据']
    const f = fast[end] as number
    const lines = [`扩散快线 ${f.toFixed(1)}，处于${percentileZone(f, '扩散不足区', '扩散充分区')}`]
    const s = slow[end]
    if (s !== null && s !== undefined) lines.push(`快线${f >= s ? '高于' : '低于'}慢线（${s.toFixed(1)}）`)
    const cross = describeLastCross(snapshot, { golden: '快线上穿慢线', dead: '快线下穿慢线' })
    if (cross) lines.push(cross)
    return lines
  },
}

/**
 * 构建「成交额柱 + 因子线」预设。
 *
 * @param factorId - amount_volatility / constituent_turnover
 * @param title - 标题
 * @param label - 根据参数生成的分量名
 * @param unit - 数值单位
 * @param guide - 读图说明
 * @returns 预设
 */
function makeAmountLinePreset(
  factorId: string,
  title: string,
  label: (params: PresetParams) => string,
  unit: string,
  guide: string[],
): IndicatorPreset {
  return {
    factorId,
    title,
    components: (params) => [
      { key: 'v', label: label(params), params: {}, kind: 'line', color: '#f59e0b', width: 1.6 },
    ],
    referenceLines: [],
    bands: [],
    dynamicBands: { key: 'v', quantiles: [0.2, 0.5, 0.8] },
    volumePane: 'amount',
    guide: [
      ...guide,
      '副图柱体为每日成交额（左轴，按 K 线涨跌着色），黄线为因子值（右轴），虚线为查询区间内的 20% / 50% / 80% 分位。',
    ],
    describe(snapshot) {
      const series = snapshot.values.v ?? []
      const end = lastValidIndex(series)
      if (end < 0) return ['该指数在查询区间内无数据']
      const v = series[end] as number
      const lines = [`${title} ${v.toFixed(2)}${unit}`]
      const rank = percentRank(series, v)
      if (rank !== null) {
        const zone = rank >= 80 ? '区间高位' : rank <= 20 ? '区间低位' : '区间中部'
        lines.push(`高于查询区间内 ${rank.toFixed(0)}% 的交易日，处于${zone}`)
      }
      return lines
    },
  }
}

const AMOUNT_VOLATILITY_PRESET = makeAmountLinePreset(
  'amount_volatility',
  '成交额稳定度',
  p => `成交额稳定度(${intParam(p, 'period', 20)})`,
  '',
  [
    '成交额稳定度 = −Std(成交额, N) / Mean(成交额, N)，恒为负值：越接近 0 表示成交额越平稳，越负表示忽放忽缩。',
  ],
)

const CONSTITUENT_TURNOVER_PRESET = makeAmountLinePreset(
  'constituent_turnover',
  '成分股换手率',
  p => `成分股换手率(${intParam(p, 'window', 20)}日，${p.field === 'turnover_rate' ? '总股本' : '自由流通'})`,
  '%',
  [
    '成分股换手率 = 成分股换手率（%）按指数权重加权后的 N 日均值，反映指数整体交易拥挤度；成分数据覆盖率不足时缺失。',
  ],
)

/** 已登记专属展示的因子模板 */
const PRESETS: Record<string, IndicatorPreset> = Object.fromEntries(
  [
    MACD_PRESET,
    KDJ_PRESET,
    RSI_PRESET,
    SMA_PRESET,
    makeDonchianPreset('donchian_high'),
    makeDonchianPreset('donchian_low'),
    makeRatioPreset('volume_ratio', 'volume', '成交量'),
    makeRatioPreset('amount_ratio', 'amount', '成交额'),
    RSRS_PRESET,
    makeValuationPreset('valuation_percentile'),
    makeValuationPreset('pe_percentile'),
    makeValuationPreset('pb_percentile'),
    ERP_PRESET,
    ERP_PERCENTILE_PRESET,
    DRAWDOWN_PRESET,
    PV_RESONANCE_PRESET,
    TREND_REGIME_PRESET,
    BREADTH_PRESET,
    MA_DEVIATION_PRESET,
    ATR_PRESET,
    makeVolatilityPreset('volatility', '年化波动率', '%', '年化波动率 = 近 N 日日收益率标准差 × √252 × 100（%）。'),
    makeVolatilityPreset('return_std', '收益率标准差', '', '收益率标准差 = 近 N 日日收益率的标准差（不年化）。'),
    makeVolatilityPreset('high_low', '区间宽度', '%', '区间宽度 =（近 N 日最高收盘 − 最低收盘）/ 最低收盘 × 100（%）。'),
    PATTERN_EVENT_PRESET,
    TD_SEQUENTIAL_PRESET,
    PRICE_GAP_PRESET,
    MONTHLY_MA_PRESET,
    ...ZERO_BAR_PRESETS,
    ROUND_NUMBER_PRESET,
    DIFFUSION_PRESET,
    AMOUNT_VOLATILITY_PRESET,
    CONSTITUENT_TURNOVER_PRESET,
  ].map(preset => [preset.factorId, preset]),
)

/** 有 K 线几何标注的模板：在指数详情页 K 线上选中后显示趋势线、支撑阻挡、形态事件或缺口 */
const STRUCTURE_OVERLAY_TEMPLATES = new Set(['trendline', 'price_level', 'pattern_event', 'price_gap'])

/**
 * 判断模板是否应提供跳转到指数详情页 K 线查看标注的链接。
 *
 * @param factorId - 因子模板 ID
 * @returns 是否提供跳转
 */
export function hasStructureOverlay(factorId: string): boolean {
  return STRUCTURE_OVERLAY_TEMPLATES.has(factorId)
}

/**
 * 查询因子模板的专属展示预设。
 *
 * @param factorId - 因子模板 ID
 * @returns 预设；未登记时为 null
 */
export function getIndicatorPreset(factorId: string): IndicatorPreset | null {
  return PRESETS[factorId] ?? null
}

/**
 * 列出全部已登记专属展示的因子模板 ID（按登记顺序）。
 *
 * @returns 模板 ID 列表
 */
export function listIndicatorPresetIds(): string[] {
  return Object.keys(PRESETS)
}
