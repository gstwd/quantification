/**
 * K 线指标标注的开关状态：每个展示项的 K 线标注可单独打开或关闭，可同时打开多个。
 *
 * 打开标注的展示项，其事件标记等由图表组件按预设直接绘制；趋势线、支撑阻挡、缺口等需要额外
 * 几何数据的模板，在打开、参数或显示区间变化时按需请求（见 utils/chartAnnotations.ts），
 * 失败只提示，不影响 K 线与其他指标。展示项被删除时自动移出。
 */

import { computed, ref, watch, type Ref } from 'vue'

import { getErrorMessage } from '../api/client'
import type { DailyBar, FactorSpec } from '../types/api'
import {
  emptyParts,
  hasExtraAnnotation,
  loadExtraAnnotation,
  type MainOverlayParts,
} from '../utils/chartAnnotations'
import { hasCandleAnnotation, resolveItemDef, type IndexChartItem } from '../utils/indexChartItems'

/** useAnnotationFocus 的输入 */
interface AnnotationFocusOptions {
  /** 当前指数代码 */
  indexCode: () => string
  /** 当前显示的日线（升序） */
  bars: Ref<DailyBar[]>
  /** 展示项列表 */
  items: Ref<IndexChartItem[]>
  /** 模板 ID → 元数据 */
  specMap: Ref<Map<string, FactorSpec>>
}

/** 单个展示项额外标注的加载结果 */
interface ExtraState {
  /** 请求键，参数或区间变化时改变 */
  key: string
  parts: MainOverlayParts | null
  loading: boolean
  error: string
}

/**
 * 管理打开 K 线标注的展示项与其额外几何标注。
 *
 * @param options - 指数、日线、展示项与模板元数据
 * @returns 打开标注的展示项、合并后的额外标注、加载状态与操作函数
 */
export function useAnnotationFocus(options: AnnotationFocusOptions) {
  const { indexCode, bars, items, specMap } = options
  /** 打开 K 线标注的展示项键 */
  const focusUids = ref<string[]>([])
  /** 展示项键 → 额外标注加载结果 */
  const extras = ref<Record<string, ExtraState>>({})
  /** 重试计数：并入请求键，参数不变时也能重新请求 */
  const retrySeq = ref(0)

  /**
   * 展示项额外标注的请求键：模板、完整参数与显示区间；无需额外标注时为空。
   *
   * @param item - 展示项
   * @returns 请求键
   */
  function requestKey(item: IndexChartItem): string {
    const first = bars.value[0]
    const last = bars.value[bars.value.length - 1]
    if (!first || !last || !hasExtraAnnotation(item.factorId)) return ''
    const def = resolveItemDef(item, specMap.value.get(item.factorId))
    if (!def) return ''
    const params = Object.entries(def.params).sort(([a], [b]) => a.localeCompare(b))
    return JSON.stringify([
      indexCode(), item.factorId, params, first.trade_date, last.trade_date, retrySeq.value,
    ])
  }

  /** 当前需要额外标注的展示项及其请求键 */
  const wanted = computed(() => {
    const result: { item: IndexChartItem; key: string }[] = []
    for (const uid of focusUids.value) {
      const item = items.value.find(i => i.uid === uid)
      if (!item) continue
      const key = requestKey(item)
      if (key) result.push({ item, key })
    }
    return result
  })

  /**
   * 请求单个展示项的额外标注；过期（键已变化或已关闭）的响应丢弃。
   *
   * @param item - 展示项
   * @param key - 请求键
   */
  async function load(item: IndexChartItem, key: string): Promise<void> {
    const def = resolveItemDef(item, specMap.value.get(item.factorId))
    if (!def) return
    extras.value = { ...extras.value, [item.uid]: { key, parts: null, loading: true, error: '' } }
    let next: ExtraState
    try {
      const parts = await loadExtraAnnotation(
        item.factorId,
        def.params,
        indexCode(),
        bars.value.map(b => b.trade_date),
      )
      next = { key, parts, loading: false, error: '' }
    } catch (error) {
      next = { key, parts: null, loading: false, error: getErrorMessage(error, 'K 线标注加载失败') }
    }
    if (extras.value[item.uid]?.key !== key) return
    extras.value = { ...extras.value, [item.uid]: next }
  }

  watch(wanted, (list) => {
    const keep: Record<string, ExtraState> = {}
    for (const { item, key } of list) {
      const prev = extras.value[item.uid]
      if (prev && prev.key === key) keep[item.uid] = prev
    }
    extras.value = keep
    for (const { item, key } of list) {
      if (!keep[item.uid]) void load(item, key)
    }
  })

  // 展示项被删除时移出
  watch(items, (list) => {
    const alive = new Set(list.map(i => i.uid))
    if (focusUids.value.some(uid => !alive.has(uid))) {
      focusUids.value = focusUids.value.filter(uid => alive.has(uid))
    }
  })

  /** 全部打开标注展示项的额外标注合并为一份叠加片段 */
  const focusExtras = computed<MainOverlayParts>(() => {
    const merged = emptyParts()
    for (const state of Object.values(extras.value)) {
      const parts = state.parts
      if (!parts) continue
      merged.lines.push(...parts.lines)
      merged.zones.push(...parts.zones)
      merged.events.push(...parts.events)
      merged.series.push(...parts.series)
      merged.legend.push(...parts.legend.filter(name => !merged.legend.includes(name)))
    }
    return merged
  })

  /** 是否有额外标注正在加载 */
  const focusLoading = computed(() => Object.values(extras.value).some(s => s.loading))
  /** 第一条额外标注的加载错误 */
  const focusError = computed(() => Object.values(extras.value).find(s => s.error)?.error ?? '')

  /**
   * 切换展示项的 K 线标注开关。
   *
   * @param uid - 展示项键
   */
  function toggleFocus(uid: string): void {
    focusUids.value = focusUids.value.includes(uid)
      ? focusUids.value.filter(u => u !== uid)
      : [...focusUids.value, uid]
  }

  /**
   * 打开一组展示项中有 K 线标注者的标注（新增展示项、星标默认项使用）。
   *
   * @param list - 展示项
   */
  function focusAnnotatable(list: IndexChartItem[]): void {
    const add = list
      .filter(item => hasCandleAnnotation(item, resolveItemDef(item, specMap.value.get(item.factorId))))
      .map(item => item.uid)
      .filter(uid => !focusUids.value.includes(uid))
    if (add.length > 0) focusUids.value = [...focusUids.value, ...add]
  }

  /** 重试失败的额外标注请求 */
  function retryFocus(): void {
    retrySeq.value += 1
  }

  return { focusUids, focusExtras, focusLoading, focusError, toggleFocus, focusAnnotatable, retryFocus }
}
