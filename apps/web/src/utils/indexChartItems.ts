/**
 * 指数详情页 K 线图的可增删展示项。
 *
 * 展示项有三类：内置成交量柱、已登记专属预设的因子（MACD、KDJ、均线、通道等，
 * 分量定义见 factorPresets.ts）、未登记预设的其他因子（单条折线）。每项可叠加在
 * K 线主图上（独立右侧纵轴）或作为独立副图垂直排列，并可覆盖模板参数。
 * 布局按紧凑文本写入 URL query（ind），例如 `volume,macd(fast=8;slow=21),rsi@o,erp`：
 * `@o` / `@p` 为叠加 / 副图（省略取该项默认），括号内只写与模板默认值不同的参数。
 */

import type { FactorParameterValue, FactorSpec } from '../types/api'
import { hasExtraAnnotation } from './chartAnnotations'
import { getIndicatorPreset, type IndicatorComponent, type IndicatorPreset, type PresetParams } from './factorPresets'
import type { IndicatorContext } from './indicatorSeries'

/** 内置成交量项的保留标识 */
export const VOLUME_ITEM_ID = 'volume'

/** 展示项放置方式：overlay=叠加 K 线主图；pane=独立副图 */
export type ItemPlacement = 'overlay' | 'pane'

/** 一个展示项 */
export interface IndexChartItem {
  /** 前端生成的唯一键（允许同一模板以不同参数重复添加） */
  uid: string
  source: 'volume' | 'preset' | 'factor'
  /** 因子模板 ID；成交量项为 VOLUME_ITEM_ID */
  factorId: string
  placement: ItemPlacement
  /** 只记录与模板默认值不同的参数 */
  params: PresetParams
}

/** 解析出的展示定义：标题、预设与分量 */
export interface ResolvedItemDef {
  title: string
  /** 预设；非预设因子使用按单条折线生成的临时预设 */
  preset: IndicatorPreset
  components: IndicatorComponent[]
  /** 查询时使用的完整参数（默认值 + 覆盖） */
  params: PresetParams
}

/** 交给图表组件的展示项视图：定义、渲染上下文与加载状态 */
export interface ChartItemView {
  item: IndexChartItem
  /** 显示名称 */
  title: string
  /** 展示定义；成交量项为 null */
  def: ResolvedItemDef | null
  /** 渲染上下文；成交量项或尚未取回数据时为 null */
  ctx: IndicatorContext | null
  loading: boolean
  error: string
  /** 是否可在叠加 / 副图间切换 */
  canToggle: boolean
  /** 是否有可调参数 */
  hasParams: boolean
}

/** 多副图布局 */
export interface PaneLayout {
  /** 主图 grid 顶部与高度（px） */
  main: { top: number; height: number }
  /** 各副图 grid 顶部与高度（px） */
  panes: { top: number; height: number }[]
  /** 容器总高度（px） */
  total: number
}

/** 非预设因子折线的配色轮换 */
const FACTOR_COLORS = ['#38bdf8', '#f472b6', '#a3e635', '#fbbf24', '#c084fc', '#2dd4bf']

let uidSeq = 0

/**
 * 生成展示项唯一键。
 *
 * @returns 唯一键
 */
export function nextItemUid(): string {
  uidSeq += 1
  return `it${uidSeq}`
}

/**
 * 读取模板参数默认值。
 *
 * @param spec - 因子模板元数据（缺失时返回空对象）
 * @returns 参数名 → 默认值
 */
export function defaultParams(spec: FactorSpec | undefined): PresetParams {
  const result: PresetParams = {}
  for (const [name, schema] of Object.entries(spec?.parameter_schema ?? {})) result[name] = schema.default
  return result
}

/**
 * 单个参数取值是否合法。
 *
 * @param spec - 因子模板元数据
 * @param name - 参数名
 * @param value - 取值
 * @returns 是否合法
 */
export function isValidParam(spec: FactorSpec | undefined, name: string, value: FactorParameterValue): boolean {
  const schema = spec?.parameter_schema?.[name]
  if (!schema) return false
  if (schema.type === 'choice') return typeof value === 'string' && (schema.choices ?? []).includes(value)
  if (schema.type === 'text') return typeof value === 'string' && value.length > 0
  if (typeof value !== 'number' || !Number.isFinite(value)) return false
  if (schema.type === 'integer' && !Number.isInteger(value)) return false
  if (schema.minimum !== null && value < schema.minimum) return false
  if (schema.maximum !== null && value > schema.maximum) return false
  return true
}

/**
 * 只保留合法且与默认值不同的参数。
 *
 * @param spec - 因子模板元数据
 * @param params - 待清洗参数
 * @returns 清洗后的覆盖参数
 */
export function normalizeOverrides(spec: FactorSpec | undefined, params: PresetParams): PresetParams {
  const defaults = defaultParams(spec)
  const result: PresetParams = {}
  for (const [name, value] of Object.entries(params)) {
    if (isValidParam(spec, name, value) && defaults[name] !== value) result[name] = value
  }
  return result
}

/**
 * 为非预设因子生成单条折线的临时预设。
 *
 * @param factorId - 因子模板 ID
 * @param title - 显示名称
 * @param colorSeed - 配色序号
 * @returns 预设
 */
function factorLinePreset(factorId: string, title: string, colorSeed: number): IndicatorPreset {
  const color = FACTOR_COLORS[Math.abs(colorSeed) % FACTOR_COLORS.length]
  return {
    factorId,
    title,
    components: () => [{ key: 'value', label: title, params: {}, kind: 'line', pane: 'sub', color }],
    referenceLines: [],
    bands: [],
    guide: [],
    describe: () => [],
  }
}

/**
 * 解析展示项的标题、预设与分量（成交量项返回 null，由图表组件单独绘制）。
 *
 * @param item - 展示项
 * @param spec - 对应因子模板元数据（可缺失）
 * @param colorSeed - 非预设因子的配色序号
 * @returns 展示定义
 */
export function resolveItemDef(
  item: IndexChartItem,
  spec: FactorSpec | undefined,
  colorSeed = 0,
): ResolvedItemDef | null {
  if (item.source === 'volume') return null
  const params = { ...defaultParams(spec), ...item.params }
  const preset = item.source === 'preset'
    ? getIndicatorPreset(item.factorId)
    : factorLinePreset(item.factorId, spec?.name ?? item.factorId, colorSeed)
  if (!preset) return null
  return { title: preset.title, preset, components: preset.components(params), params }
}

/**
 * 展示项是否有可画在 K 线上的标注：主图事件、收盘价穿越、通道突破、背离、主图高亮、
 * 画在主图上的交叉 / 阈值标记，或需要额外请求的几何标注（趋势线、支撑阻挡、缺口）。
 * 这类展示项的 K 线标注可单独开关，未打开的不画，避免图面混乱。
 *
 * @param item - 展示项
 * @param def - 展示定义；成交量项为 null
 * @returns 是否有 K 线标注
 */
export function hasCandleAnnotation(item: IndexChartItem, def: ResolvedItemDef | null): boolean {
  if (!def) return false
  if (hasExtraAnnotation(item.factorId)) return true
  const preset = def.preset
  if (preset.priceCross || preset.channel || preset.divergence || preset.mainHighlight) return true
  if (def.components.some(c => c.kind === 'event')) return true
  const onMain = (key: string): boolean => {
    const component = def.components.find(c => c.key === key)
    if (!component) return false
    return item.placement === 'overlay' || component.pane === 'main'
  }
  if (preset.crossPair && onMain(preset.crossPair[0])) return true
  return (preset.thresholdEvents ?? []).some(e => onMain(e.key))
}

/**
 * 展示项是否含有可放到副图的分量（全部为主图分量的项只能叠加在 K 线上）。
 *
 * @param item - 展示项
 * @returns 是否可在叠加 / 副图间切换
 */
export function canTogglePlacement(item: IndexChartItem): boolean {
  if (item.source !== 'preset') return true
  const preset = getIndicatorPreset(item.factorId)
  if (!preset) return false
  return preset.components({}).some(c => c.kind !== 'event' && (c.pane ?? 'sub') === 'sub')
}

/**
 * 新增展示项时的默认放置：有副图分量放副图，否则叠加。
 *
 * @param source - 展示项类型
 * @param factorId - 因子模板 ID
 * @returns 放置方式
 */
export function defaultPlacement(source: IndexChartItem['source'], factorId: string): ItemPlacement {
  return canTogglePlacement({ uid: '', source, factorId, placement: 'pane', params: {} }) ? 'pane' : 'overlay'
}

/**
 * 每个分量都固定覆盖的选择型参数（如 MACD / KDJ 的 output），在参数表单中隐藏。
 * 数值型参数（如均线 period）即使被分量覆盖也保留，预设会据此调整当前周期线。
 *
 * @param item - 展示项
 * @param spec - 对应因子模板元数据
 * @returns 参数名集合
 */
export function lockedParamNames(item: IndexChartItem, spec: FactorSpec | undefined): Set<string> {
  const preset = item.source === 'preset' ? getIndicatorPreset(item.factorId) : null
  if (!preset) return new Set()
  const fetched = preset.components({}).filter(c => !c.compute && !c.factorId)
  if (fetched.length === 0) return new Set()
  const names = Object.keys(fetched[0].params)
  return new Set(names.filter(
    name => spec?.parameter_schema?.[name]?.type === 'choice' && fetched.every(c => name in c.params),
  ))
}

/**
 * 编码参数值：数值原样，字符串做 URI 转义以免与分隔符冲突。
 *
 * @param value - 参数值
 * @returns 文本
 */
function encodeParamValue(value: FactorParameterValue): string {
  if (typeof value === 'number') return String(value)
  // encodeURIComponent 不转义括号，括号是参数段的定界符，需额外转义
  return `'${encodeURIComponent(String(value)).replace(/\(/g, '%28').replace(/\)/g, '%29')}`
}

/**
 * 把展示项列表编码为 URL query 文本。
 *
 * @param items - 展示项列表
 * @returns 编码文本；无展示项时为 `none`
 */
export function encodeItems(items: IndexChartItem[]): string {
  if (items.length === 0) return 'none'
  return items.map((item) => {
    const entries = Object.entries(item.params)
    const params = entries.length > 0 ? `(${entries.map(([k, v]) => `${k}=${encodeParamValue(v)}`).join(';')})` : ''
    const placement = item.placement === defaultPlacement(item.source, item.factorId)
      ? ''
      : `@${item.placement === 'overlay' ? 'o' : 'p'}`
    return `${item.factorId}${params}${placement}`
  }).join(',')
}

/** 单个展示项的编码格式：id(参数)@放置 */
const ITEM_PATTERN = /^([A-Za-z0-9_.-]+)(?:\(([^)]*)\))?(?:@([op]))?$/

/**
 * 从 URL query 文本解码展示项；未知因子、非法参数与重复格式错误的片段直接丢弃。
 *
 * @param raw - query 取值
 * @param specs - 因子模板元数据（按 ID 索引；加载失败时为空，只接受成交量与预设）
 * @returns 展示项列表；raw 不是字符串时返回 null，表示使用默认布局
 */
export function decodeItems(raw: unknown, specs: Map<string, FactorSpec>): IndexChartItem[] | null {
  if (typeof raw !== 'string') return null
  if (raw === 'none' || raw === '') return []
  const items: IndexChartItem[] = []
  for (const token of raw.split(',')) {
    const match = ITEM_PATTERN.exec(token.trim())
    if (!match) continue
    const [, factorId, paramText, placementFlag] = match
    let source: IndexChartItem['source']
    if (factorId === VOLUME_ITEM_ID) source = 'volume'
    else if (getIndicatorPreset(factorId)) source = 'preset'
    else if (specs.has(factorId)) source = 'factor'
    else continue
    const spec = specs.get(factorId)
    const parsed: PresetParams = {}
    for (const pair of (paramText ?? '').split(';')) {
      const eq = pair.indexOf('=')
      if (eq <= 0) continue
      const valueText = pair.slice(eq + 1)
      let value: FactorParameterValue
      try {
        value = valueText.startsWith("'") ? decodeURIComponent(valueText.slice(1)) : Number(valueText)
      } catch {
        continue
      }
      parsed[pair.slice(0, eq)] = value
    }
    const item: IndexChartItem = {
      uid: nextItemUid(),
      source,
      factorId,
      placement: defaultPlacement(source, factorId),
      params: normalizeOverrides(spec, parsed),
    }
    if (placementFlag && canTogglePlacement(item)) item.placement = placementFlag === 'o' ? 'overlay' : 'pane'
    items.push(item)
  }
  return items
}

/**
 * 指数详情页默认布局：成交量副图，再按注册表登记顺序追加因子中心星标的启用因子
 * （已登记专属预设的走预设，其余为单条折线），均取模板默认参数与默认放置。
 *
 * @param specs - 因子模板元数据（加载失败时为空，只返回成交量）
 * @returns 展示项列表
 */
export function defaultItems(specs: FactorSpec[] = []): IndexChartItem[] {
  const items: IndexChartItem[] = [
    { uid: nextItemUid(), source: 'volume', factorId: VOLUME_ITEM_ID, placement: 'pane', params: {} },
  ]
  const starred = specs
    .filter(s => s.is_starred && s.is_active)
    .sort((a, b) => (a.registry_order ?? Number.MAX_SAFE_INTEGER) - (b.registry_order ?? Number.MAX_SAFE_INTEGER)
      || a.factor_id.localeCompare(b.factor_id))
  for (const spec of starred) {
    const source: IndexChartItem['source'] = getIndicatorPreset(spec.factor_id) ? 'preset' : 'factor'
    items.push({
      uid: nextItemUid(),
      source,
      factorId: spec.factor_id,
      placement: defaultPlacement(source, spec.factor_id),
      params: {},
    })
  }
  return items
}

/**
 * 总览页大盘 K 线的默认布局：主图多均线，副图成交量、MACD、KDJ。
 *
 * @returns 展示项列表
 */
export function dashboardDefaultItems(): IndexChartItem[] {
  return [
    { uid: nextItemUid(), source: 'preset', factorId: 'sma', placement: 'overlay', params: {} },
    { uid: nextItemUid(), source: 'volume', factorId: VOLUME_ITEM_ID, placement: 'pane', params: {} },
    { uid: nextItemUid(), source: 'preset', factorId: 'macd', placement: 'pane', params: {} },
    { uid: nextItemUid(), source: 'preset', factorId: 'kdj', placement: 'pane', params: {} },
  ]
}

/** 图例区高度 */
const LEGEND_H = 36
/** 主图高度（桌面宽度下绘图区宽高比约 2.5～3:1，接近常见行情软件主图比例） */
const MAIN_H = 500
/** 副图高度 */
const PANE_H = 110
/** 相邻 grid 间距（留给副图表头） */
const PANE_GAP = 30
/** 底部日期标签与缩放滑块 */
const BOTTOM_H = 72

/**
 * 按副图数量计算像素布局。
 *
 * @param paneCount - 副图数量
 * @returns 布局
 */
export function paneLayout(paneCount: number): PaneLayout {
  const main = { top: LEGEND_H, height: MAIN_H }
  const panes: { top: number; height: number }[] = []
  let cursor = main.top + main.height
  for (let i = 0; i < paneCount; i += 1) {
    cursor += PANE_GAP
    panes.push({ top: cursor, height: PANE_H })
    cursor += PANE_H
  }
  return { main, panes, total: cursor + BOTTOM_H }
}
