<template>
  <div ref="rootEl" class="picker">
    <button class="add-btn" @click="toggleOpen">＋ 添加指标</button>
    <div v-if="open" class="panel">
      <input ref="searchEl" v-model="keyword" class="search" placeholder="搜索指标 / 因子名称或 ID" />
      <div v-if="specsError" class="panel-error">{{ specsError }}（仅可添加成交量与专属指标）</div>
      <div class="groups">
        <div v-for="group in groups" :key="group.label" class="group">
          <div class="group-label">{{ group.label }}</div>
          <button
            v-for="opt in group.options"
            :key="opt.factorId"
            class="option"
            :title="opt.description"
            @click="choose(opt)"
          >
            <span class="opt-name">{{ opt.name }}</span>
            <span class="opt-id">{{ opt.factorId }}</span>
          </button>
        </div>
        <div v-if="groups.length === 0" class="empty">没有匹配的指标</div>
      </div>
    </div>
  </div>
</template>

<script setup lang="ts">
/**
 * 指数 K 线「添加指标」下拉面板。
 *
 * 分组列出可添加的展示项：成交量、已登记专属图表的技术指标（MACD、KDJ、均线、通道等）、
 * 其余启用中的因子（按分类分组，画成单条折线）；支持按名称或 ID 搜索，选择后由父页面追加。
 * 同一模板可重复添加（例如两组不同周期的均线）。
 */

import { computed, nextTick, onMounted, onUnmounted, ref } from 'vue'

import type { FactorSpec } from '../../types/api'
import { getIndicatorPreset, listIndicatorPresetIds } from '../../utils/factorPresets'
import { VOLUME_ITEM_ID, type IndexChartItem } from '../../utils/indexChartItems'
import { factorCategoryLabel } from '../../utils/labels'

/** 一个可选项 */
interface PickerOption {
  source: IndexChartItem['source']
  factorId: string
  name: string
  description: string
}

/** 一组可选项 */
interface PickerGroup {
  label: string
  options: PickerOption[]
}

const props = defineProps<{
  /** 因子模板元数据 */
  specs: FactorSpec[]
  /** 模板元数据加载失败提示 */
  specsError: string
}>()

const emit = defineEmits<{
  add: [source: IndexChartItem['source'], factorId: string]
}>()

const rootEl = ref<HTMLElement | null>(null)
const searchEl = ref<HTMLInputElement | null>(null)
const open = ref(false)
const keyword = ref('')

/** 模板 ID → 元数据 */
const specMap = computed(() => new Map(props.specs.map(s => [s.factor_id, s])))

/** 全部可选项分组（未过滤） */
const allGroups = computed<PickerGroup[]>(() => {
  const order = (id: string): number => specMap.value.get(id)?.registry_order ?? Number.MAX_SAFE_INTEGER
  const presetIds = listIndicatorPresetIds()
    .filter(id => specMap.value.size === 0 || specMap.value.get(id)?.is_active !== false)
    .sort((a, b) => order(a) - order(b))
  const presetSet = new Set(presetIds)
  const groups: PickerGroup[] = [
    {
      label: '成交量',
      options: [{ source: 'volume', factorId: VOLUME_ITEM_ID, name: '成交量', description: '成交量柱（按涨跌着色）' }],
    },
    {
      label: '技术指标（专属图表）',
      options: presetIds.map((id) => {
        const spec = specMap.value.get(id)
        return {
          source: 'preset',
          factorId: id,
          name: getIndicatorPreset(id)?.title ?? spec?.name ?? id,
          description: spec?.description ?? '',
        }
      }),
    },
  ]
  const byCategory = new Map<string, PickerOption[]>()
  for (const spec of props.specs) {
    if (!spec.is_active || presetSet.has(spec.factor_id)) continue
    const label = spec.category ? factorCategoryLabel(spec.category) : '其他'
    const list = byCategory.get(label) ?? []
    list.push({ source: 'factor', factorId: spec.factor_id, name: spec.name, description: spec.description })
    byCategory.set(label, list)
  }
  for (const [label, options] of byCategory) groups.push({ label: `因子 · ${label}`, options })
  return groups
})

/** 按关键词过滤后的分组 */
const groups = computed<PickerGroup[]>(() => {
  const kw = keyword.value.trim().toLowerCase()
  if (!kw) return allGroups.value
  return allGroups.value
    .map(g => ({
      label: g.label,
      options: g.options.filter(o => o.name.toLowerCase().includes(kw) || o.factorId.toLowerCase().includes(kw)),
    }))
    .filter(g => g.options.length > 0)
})

/** 展开 / 收起面板 */
async function toggleOpen(): Promise<void> {
  open.value = !open.value
  if (open.value) {
    keyword.value = ''
    await nextTick()
    searchEl.value?.focus()
  }
}

/**
 * 选择一项并收起面板。
 *
 * @param opt - 可选项
 */
function choose(opt: PickerOption): void {
  emit('add', opt.source, opt.factorId)
  open.value = false
}

/**
 * 点击面板外部时收起。
 *
 * @param event - 鼠标事件
 */
function onDocumentClick(event: MouseEvent): void {
  if (open.value && rootEl.value && !rootEl.value.contains(event.target as Node)) open.value = false
}

onMounted(() => document.addEventListener('mousedown', onDocumentClick))
onUnmounted(() => document.removeEventListener('mousedown', onDocumentClick))
</script>

<style scoped>
.picker { position: relative; }
.add-btn {
  background: rgba(59, 130, 246, 0.12);
  border: 1px solid rgba(59, 130, 246, 0.45);
  color: var(--accent);
  border-radius: var(--radius-sm);
  padding: 3px 10px;
  font-size: 12px;
  cursor: pointer;
}
.add-btn:hover { background: rgba(59, 130, 246, 0.22); }
.panel {
  position: absolute;
  top: calc(100% + 6px);
  left: 0;
  z-index: 50;
  width: 320px;
  max-height: 420px;
  display: flex;
  flex-direction: column;
  background: var(--surface);
  border: 1px solid var(--border);
  border-radius: var(--radius);
  box-shadow: 0 10px 30px rgba(0, 0, 0, 0.45);
}
.search {
  margin: 10px;
  background: var(--surface-2, rgba(255, 255, 255, 0.05));
  border: 1px solid var(--border);
  border-radius: var(--radius-sm);
  color: var(--text);
  padding: 6px 10px;
  font-size: 12px;
  outline: none;
}
.search:focus { border-color: var(--accent); }
.panel-error { margin: 0 10px 6px; font-size: 11px; color: #f87171; }
.groups { overflow-y: auto; padding: 0 6px 8px; }
.group-label { padding: 6px 6px 4px; font-size: 11px; color: var(--text-muted); font-weight: 600; }
.option {
  display: flex;
  width: 100%;
  justify-content: space-between;
  gap: 8px;
  background: transparent;
  border: none;
  border-radius: var(--radius-sm);
  padding: 5px 8px;
  font-size: 12px;
  color: var(--text);
  cursor: pointer;
  text-align: left;
}
.option:hover { background: rgba(59, 130, 246, 0.12); }
.opt-id { color: var(--text-muted); font-family: var(--font-mono, ui-monospace, monospace); font-size: 11px; }
.empty { padding: 12px; font-size: 12px; color: var(--text-muted); text-align: center; }
</style>
