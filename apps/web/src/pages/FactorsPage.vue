<template>
  <div class="page">
    <div class="page-header">
      <div>
        <h1 class="page-title">因子中心</h1>
        <p class="page-subtitle">正式因子模板与个人经验研究资产</p>
      </div>
      <div class="center-tabs" role="tablist" aria-label="切换因子中心内容">
        <button
          type="button"
          role="tab"
          :aria-selected="activeTab === 'templates'"
          :class="{ active: activeTab === 'templates' }"
          @click="selectTab('templates')"
        >
          因子模板
          <span>{{ isDemoMode ? demoFactorSpecs.length : specs.length }}</span>
        </button>
        <button
          type="button"
          role="tab"
          :aria-selected="activeTab === 'experience'"
          :class="{ active: activeTab === 'experience' }"
          @click="selectTab('experience')"
        >
          经验卡
          <span>{{ isDemoMode ? demoExperienceCards.length : experiences.length }}</span>
        </button>
      </div>
    </div>

    <template v-if="activeTab === 'templates'">
    <div v-if="loading" class="empty">加载中...</div>
    <div v-else-if="loadError" class="load-error">{{ loadError }}</div>
    <div v-else-if="specs.length === 0" class="empty">暂无因子数据</div>
    <template v-else>
    <div v-if="starError" class="load-error">{{ starError }}</div>
    <section
      v-for="group in categoryGroups"
      :key="group.key"
      class="category-section"
    >
      <h2 class="category-title">
        <span class="chip" :class="`chip-${group.key}`">{{ group.label }}</span>
        <span class="category-count">{{ group.specs.length }}</span>
      </h2>
    <div class="grid">
      <div
        v-for="spec in group.specs"
        :key="spec.factor_id"
        class="factor-card"
        :class="{ inactive: !spec.is_active }"
      >
        <div class="card-top">
          <span class="factor-id" :title="spec.factor_id">{{ spec.factor_id }}</span>
          <div v-if="!isDemoMode" class="card-actions">
            <button
              type="button"
              class="star-btn"
              :class="{ starred: spec.is_starred }"
              :disabled="starringId === spec.factor_id"
              :title="spec.is_starred ? '取消星标' : '星标：指数详情 K 线图默认展示'"
              :aria-pressed="spec.is_starred === true"
              @click="toggleStar(spec)"
            >
              {{ spec.is_starred ? '★' : '☆' }}
            </button>
            <button class="edit-btn" @click="startEdit(spec)">编辑</button>
          </div>
        </div>
        <h3 class="factor-name" :title="spec.name">{{ spec.name }}</h3>
        <div class="chip-row">
          <span
            class="chip chip-domain"
            :title="spec.value_shape === 'market' ? '每个交易日只有一个值（全市场共用），多用于择时' : '每个指数各有一个值，可用于评分 / 过滤 / 排名'"
          >
            {{ spec.value_shape === 'market' ? '市场级' : '指数级' }}
          </span>
          <span v-if="isTunable(spec)" class="chip chip-tunable">可调参</span>
          <span
            v-if="getIndicatorPreset(spec.factor_id)"
            class="chip chip-tunable"
            title="详情页「时间序列」提供 K 线 + 指标副图的专属展示"
          >专属图表</span>
        </div>
        <p class="factor-desc" :title="descriptionTip(spec)">{{ spec.description }}</p>
        <p
          class="factor-params"
          :class="{ 'factor-params-empty': !isTunable(spec) }"
          :title="isTunable(spec) ? parameterSummary(spec) : undefined"
        >
          {{ isTunable(spec) ? parameterSummary(spec) : '无可调参数' }}
        </p>
        <div class="card-footer">
          <span class="version">v{{ spec.version }}</span>
          <span class="required" :title="spec.required_data.join(', ')">{{ spec.required_data.join(', ') }}</span>
          <span class="status-tag" :class="spec.is_active ? 'active' : 'disabled'">
            {{ spec.is_active ? '启用' : '禁用' }}
          </span>
        </div>
        <RouterLink
          v-if="!isDemoMode"
          :to="`/factors/${spec.factor_id}`"
          class="detail-link"
        >
          查看详情
        </RouterLink>
        <span v-else class="detail-link detail-disabled">演示数据</span>
      </div>
    </div>
    </section>
    </template>

    <!-- 编辑弹窗 -->
    <div v-if="editing" class="modal-overlay" @click.self="cancelEdit">
      <div class="modal">
        <h2 class="modal-title">编辑因子模板</h2>
        <div class="form-group">
          <label class="form-label">因子名称</label>
          <input v-model="editForm.name" class="form-input" />
        </div>
        <div class="form-group">
          <label class="form-label">描述</label>
          <textarea v-model="editForm.description" class="form-textarea" rows="3"></textarea>
        </div>
        <div class="form-group">
          <label class="form-label">类别</label>
          <select v-model="editForm.category" class="form-input">
            <option value="">未分类</option>
            <option v-for="(label, key) in FACTOR_CATEGORY_LABELS" :key="key" :value="key">{{ label }}</option>
          </select>
        </div>
        <div class="form-group">
          <label class="form-label">
            <input type="checkbox" v-model="editForm.is_active" />
            启用
          </label>
        </div>
        <div class="modal-actions">
          <button class="cancel-btn" @click="cancelEdit">取消</button>
          <button class="save-btn" :disabled="saving" @click="saveEdit">
            {{ saving ? '保存中...' : '保存' }}
          </button>
        </div>
        <div v-if="editError" class="edit-error">{{ editError }}</div>
      </div>
    </div>
    </template>

    <div v-else-if="experienceLoading" class="empty">加载经验卡...</div>
    <ExperienceCardsView
      v-else-if="experiences.length > 0"
      :experiences="experiences"
      :demo="isDemoMode"
    />
    <div v-else class="experience-not-connected">
      <strong>{{ experienceError ? '经验卡加载失败' : '暂无经验卡' }}</strong>
      <p v-if="experienceError">{{ experienceError }}</p>
      <p v-else>
        在 AI 会话中运行 <code>$market-experience-card</code> 创建或迭代个人经验卡。
      </p>
      <code v-if="!experienceError">$market-experience-card</code>
    </div>
  </div>
</template>

<script setup lang="ts">
/**
 * 因子中心页面。
 *
 * 展示正式因子模板和个人经验卡；经验卡页签当前使用只读演示数据。
 * 模板元数据由代码同步到数据库，参数取值范围由 parameter_schema 声明。
 * 模板卡片可星标，星标因子作为指数详情 K 线图的默认展示项。
 */

import { computed, onMounted, reactive, ref } from 'vue'
import { RouterLink, useRoute, useRouter } from 'vue-router'

import { fetchFactorSpecs, updateFactor } from '../api/factors'
import { getErrorMessage } from '../api/client'
import { fetchExperienceCards } from '../api/experienceCards'
import ExperienceCardsView from '../components/factors/ExperienceCardsView.vue'
import {
  demoExperienceCards,
  demoFactorSpecs,
} from '../demo/personalResearchDemo'
import type { FactorSpec, MarketExperienceCard } from '../types/api'
import { getIndicatorPreset } from '../utils/factorPresets'
import { FACTOR_CATEGORY_LABELS, factorCategoryLabel } from '../utils/labels'

const route = useRoute()
const router = useRouter()
const specs = ref<FactorSpec[]>([])
const experiences = ref<MarketExperienceCard[]>([])
const loading = ref(false)
const experienceLoading = ref(false)
const activeTab = computed<'templates' | 'experience'>(() =>
  route.query.tab === 'experience' ? 'experience' : 'templates',
)
const isDemoMode = computed(() => route.query.demo === '1')

/** 编辑状态 */
const editing = ref(false)
const editingId = ref('')
const saving = ref(false)
const editError = ref('')
const editForm = reactive({
  name: '',
  description: '',
  category: '',
  is_active: true,
})

/** 列表加载失败文案（与「暂无因子数据」区分） */
const loadError = ref('')
const experienceError = ref('')

/** 描述悬停提示：附带说明书的一句话定义、首条适用场景与首条弊端 */
function descriptionTip(spec: FactorSpec): string {
  const guide = spec.guide
  if (!guide) return spec.description
  const lines = [spec.description, `定义：${guide.summary}`]
  if (guide.scenarios[0]) lines.push(`适用：${guide.scenarios[0]}`)
  if (guide.drawbacks[0]) lines.push(`注意：${guide.drawbacks[0]}`)
  return lines.join('\n')
}

/** 模板是否可覆盖参数 */
function isTunable(spec: FactorSpec): boolean {
  return Object.keys(spec.parameter_schema ?? {}).length > 0
}

/** 因子模板分类分组 */
interface FactorCategoryGroup {
  key: string
  label: string
  specs: FactorSpec[]
}

/** 未设置类别的模板归入的分组键 */
const UNCATEGORIZED_KEY = 'default'

/**
 * 按类别分组的因子模板。
 *
 * 分组顺序沿用 FACTOR_CATEGORY_LABELS 的声明顺序，未登记类别随后（按键名），
 * 未分类放最后；组内按代码注册表登记序号（创建顺序）排列，已从代码移除的
 * 模板（registry_order 为空）排在组尾并按 factor_id 排序。
 */
const categoryGroups = computed<FactorCategoryGroup[]>(() => {
  const buckets = new Map<string, FactorSpec[]>()
  for (const spec of specs.value) {
    const key = spec.category || UNCATEGORIZED_KEY
    const bucket = buckets.get(key)
    if (bucket) bucket.push(spec)
    else buckets.set(key, [spec])
  }
  const knownOrder = Object.keys(FACTOR_CATEGORY_LABELS)
  const rank = (key: string): number => {
    if (key === UNCATEGORIZED_KEY) return Number.MAX_SAFE_INTEGER
    const index = knownOrder.indexOf(key)
    return index === -1 ? knownOrder.length : index
  }
  const byCreation = (a: FactorSpec, b: FactorSpec): number => {
    const orderA = a.registry_order ?? Number.MAX_SAFE_INTEGER
    const orderB = b.registry_order ?? Number.MAX_SAFE_INTEGER
    return orderA !== orderB ? orderA - orderB : a.factor_id.localeCompare(b.factor_id)
  }
  return [...buckets.entries()]
    .sort(([a], [b]) => rank(a) - rank(b) || a.localeCompare(b))
    .map(([key, list]) => ({
      key,
      label: key === UNCATEGORIZED_KEY ? '未分类' : factorCategoryLabel(key),
      specs: [...list].sort(byCreation),
    }))
})

/** 可调参模板的参数摘要，如「period 2–250，默认 20」；choice 参数列出可选值 */
function parameterSummary(spec: FactorSpec): string {
  return Object.entries(spec.parameter_schema ?? {})
    .map(([key, param]) => {
      if (param.type === 'choice') {
        return `${key} ${(param.choices ?? []).join(' / ')}，默认 ${param.default}`
      }
      if (param.type === 'text') {
        return `${key} 表达式文本，默认 ${param.default}`
      }
      const range =
        param.minimum != null && param.maximum != null
          ? `${param.minimum}–${param.maximum}`
          : '不限范围'
      return `${key} ${range}，默认 ${param.default}`
    })
    .join('；')
}

/** 正在切换星标的模板 ID（防止重复点击） */
const starringId = ref('')
/** 星标切换失败文案 */
const starError = ref('')

/**
 * 切换模板星标并用接口返回值更新列表。
 *
 * @param spec - 因子模板
 */
async function toggleStar(spec: FactorSpec): Promise<void> {
  starringId.value = spec.factor_id
  starError.value = ''
  try {
    const updated = await updateFactor(spec.factor_id, { is_starred: !spec.is_starred })
    const idx = specs.value.findIndex(s => s.factor_id === spec.factor_id)
    if (idx !== -1) specs.value[idx] = updated
  } catch (e) {
    starError.value = getErrorMessage(e, '星标切换失败，请稍后重试')
  } finally {
    starringId.value = ''
  }
}

/** 进入编辑模式 */
function startEdit(spec: FactorSpec) {
  editingId.value = spec.factor_id
  editForm.name = spec.name
  editForm.description = spec.description
  editForm.category = spec.category ?? ''
  editForm.is_active = spec.is_active
  editError.value = ''
  editing.value = true
}

/** 取消编辑 */
function cancelEdit() {
  editing.value = false
  editingId.value = ''
  editError.value = ''
}

/**
 * 切换因子中心页签并同步 URL。
 *
 * @param tab - 因子模板或经验卡
 */
function selectTab(tab: 'templates' | 'experience'): void {
  cancelEdit()
  void router.replace({ query: { ...route.query, tab } })
}

/** 保存编辑 */
async function saveEdit() {
  saving.value = true
  editError.value = ''
  try {
    const updated = await updateFactor(editingId.value, {
      name: editForm.name,
      description: editForm.description,
      category: editForm.category || undefined,
      is_active: editForm.is_active,
    })
    // 更新列表中的对应项
    const idx = specs.value.findIndex(s => s.factor_id === editingId.value)
    if (idx !== -1) {
      specs.value[idx] = updated
    }
    cancelEdit()
  } catch (e) {
    editError.value = getErrorMessage(e, '保存失败，请稍后重试')
  } finally {
    saving.value = false
  }
}

onMounted(async () => {
  if (isDemoMode.value) {
    specs.value = demoFactorSpecs
    experiences.value = demoExperienceCards
    return
  }
  loading.value = true
  loadError.value = ''
  experienceLoading.value = true
  experienceError.value = ''
  try {
    specs.value = await fetchFactorSpecs()
  } catch (e) {
    specs.value = []
    loadError.value = `因子列表加载失败：${getErrorMessage(e, '网络错误')}`
  } finally {
    loading.value = false
  }
  try {
    experiences.value = await fetchExperienceCards()
  } catch (error) {
    experiences.value = []
    experienceError.value = `经验卡加载失败：${getErrorMessage(error, '网络错误')}`
  } finally {
    experienceLoading.value = false
  }
})
</script>

<style scoped>
.page { display: flex; flex-direction: column; gap: 20px; }

.page-header { display: flex; align-items: flex-end; justify-content: space-between; gap: 24px; }
.page-title { font-size: 22px; font-weight: 700; }
.page-subtitle { margin-top: 4px; color: var(--text-muted); font-size: 11px; }

.center-tabs {
  display: flex;
  border: 1px solid var(--border);
}

.center-tabs button {
  display: inline-flex;
  align-items: baseline;
  gap: 8px;
  min-width: 118px;
  padding: 8px 12px;
  border: 0;
  background: transparent;
  color: var(--text-muted);
  font-size: 12px;
}

.center-tabs button + button {
  border-left: 1px solid var(--border);
}

.center-tabs button span {
  color: #64748b;
  font-family: var(--font-mono);
  font-size: 9px;
}

.center-tabs button:hover,
.center-tabs button:focus-visible,
.center-tabs button.active {
  color: var(--text);
  outline: none;
}

.center-tabs button.active {
  background: rgba(59, 130, 246, 0.1);
  color: #93c5fd;
}

.center-tabs button.active span {
  color: #93c5fd;
}

.empty { padding: 60px; text-align: center; color: var(--text-muted); }

.category-section { display: flex; flex-direction: column; gap: 12px; }
.category-title { display: flex; align-items: center; gap: 8px; font-size: 13px; font-weight: 600; }
.category-title .chip { font-size: 12px; padding: 3px 10px; }
.category-count { color: var(--text-muted); font-family: var(--font-mono); font-size: 11px; font-weight: 400; }

.grid { display: grid; grid-template-columns: repeat(auto-fill, minmax(320px, 1fr)); gap: 16px; }
.load-error { padding: 14px 16px; border-radius: var(--radius-sm); background: rgba(239,68,68,0.1); border: 1px solid rgba(239,68,68,0.3); color: var(--danger); font-size: 13px; }

.factor-card {
  background: var(--surface);
  border: 1px solid var(--border);
  border-radius: var(--radius);
  padding: 20px;
  display: flex;
  flex-direction: column;
  gap: 10px;
  min-width: 0;
  transition: border-color 0.15s;
}
.factor-card:hover { border-color: var(--accent); }
.factor-card.inactive { opacity: 0.55; }

/* 每个区块固定行数并截断，保证卡片高度不随内容长度变化 */
.card-top { display: flex; align-items: center; justify-content: space-between; gap: 8px; min-width: 0; height: 22px; }
.factor-id {
  min-width: 0;
  overflow: hidden;
  text-overflow: ellipsis;
  white-space: nowrap;
  font-family: var(--font-mono);
  font-size: 11px;
  color: var(--accent);
  background: rgba(59, 130, 246, 0.1);
  padding: 2px 8px;
  border-radius: 20px;
}

.chip-row { display: flex; align-items: center; gap: 8px; flex-wrap: nowrap; overflow: hidden; height: 20px; }

.chip { flex-shrink: 0; font-size: 11px; padding: 2px 8px; border-radius: 20px; font-weight: 500; white-space: nowrap; }
.chip-tunable  { background: rgba(16, 185, 129, 0.15); color: #34d399; }
.factor-params {
  height: 17px;
  line-height: 17px;
  overflow: hidden;
  text-overflow: ellipsis;
  white-space: nowrap;
  font-size: 11px;
  color: var(--text-muted);
  font-family: var(--font-mono);
}
.factor-params-empty { opacity: 0.5; font-family: inherit; }
.chip-volume    { background: rgba(245, 158, 11, 0.15); color: #fbbf24; }
.chip-momentum  { background: rgba(34, 197, 94, 0.12);  color: #4ade80; }
.chip-volatility{ background: rgba(239, 68, 68, 0.12);  color: #f87171; }
.chip-flow      { background: rgba(139, 92, 246, 0.15); color: #a78bfa; }
.chip-valuation { background: rgba(59, 130, 246, 0.15); color: #60a5fa; }
.chip-technical { background: rgba(14, 165, 233, 0.15); color: #38bdf8; }
.chip-macro     { background: rgba(236, 72, 153, 0.14); color: #f472b6; }
.chip-market    { background: rgba(20, 184, 166, 0.15); color: #2dd4bf; }
.chip-constituent { background: rgba(249, 115, 22, 0.15); color: #fb923c; }
.chip-derived   { background: rgba(148, 163, 184, 0.15); color: #cbd5e1; }
.chip-price     { background: rgba(234, 179, 8, 0.14);  color: #facc15; }
.chip-relative_strength { background: rgba(99, 102, 241, 0.16); color: #818cf8; }
.chip-breadth   { background: rgba(132, 204, 22, 0.14); color: #a3e635; }
.chip-default   { background: var(--surface-2, rgba(255,255,255,0.05)); color: var(--text-muted); }

.edit-btn {
  flex-shrink: 0;
  background: transparent;
  border: 1px solid var(--border);
  color: var(--text-muted);
  border-radius: var(--radius-sm);
  padding: 2px 10px;
  font-size: 11px;
  cursor: pointer;
  transition: all 0.15s;
}
.edit-btn:hover { color: var(--accent); border-color: var(--accent); }
.card-actions { display: flex; align-items: center; gap: 6px; flex-shrink: 0; }
.star-btn {
  background: transparent;
  border: 1px solid var(--border);
  color: var(--text-muted);
  border-radius: var(--radius-sm);
  padding: 0 7px;
  font-size: 13px;
  line-height: 20px;
  cursor: pointer;
  transition: all 0.15s;
}
.star-btn:hover:not(:disabled) { color: #f59e0b; border-color: #f59e0b; }
.star-btn.starred { color: #f59e0b; border-color: rgba(245, 158, 11, 0.3); }
.star-btn:disabled { opacity: 0.5; cursor: wait; }

.factor-name {
  overflow: hidden;
  text-overflow: ellipsis;
  white-space: nowrap;
  font-size: 16px;
  font-weight: 600;
  line-height: 24px;
}
.factor-desc {
  display: -webkit-box;
  -webkit-box-orient: vertical;
  -webkit-line-clamp: 3;
  line-clamp: 3;
  overflow: hidden;
  /* 3 行 × 13px × 1.6 */
  height: calc(13px * 1.6 * 3);
  font-size: 13px;
  color: var(--text-muted);
  line-height: 1.6;
}

.card-footer { display: flex; align-items: center; gap: 12px; min-width: 0; height: 18px; }
.version  { flex-shrink: 0; font-size: 11px; color: var(--text-muted); }
.required {
  flex: 1;
  min-width: 0;
  overflow: hidden;
  text-overflow: ellipsis;
  white-space: nowrap;
  font-size: 11px;
  color: var(--text-muted);
  font-family: var(--font-mono);
}

.status-tag {
  flex-shrink: 0;
  font-size: 10px;
  padding: 1px 8px;
  border-radius: 20px;
  font-weight: 600;
}
.status-tag.active  { background: rgba(34, 197, 94, 0.12); color: #4ade80; }
.status-tag.disabled { background: rgba(239, 68, 68, 0.12); color: #f87171; }

.detail-link {
  display: block;
  text-align: center;
  font-size: 12px;
  color: var(--accent);
  text-decoration: none;
  padding: 6px;
  border: 1px solid rgba(59, 130, 246, 0.2);
  border-radius: var(--radius-sm);
  transition: background 0.15s;
}
.detail-link:hover { background: rgba(59, 130, 246, 0.08); }
.detail-disabled {
  border-color: var(--border);
  color: var(--text-muted);
  cursor: default;
}
.detail-disabled:hover { background: transparent; }

.experience-not-connected {
  padding: 58px 32px;
  border: 1px solid var(--border);
  background: var(--surface);
  color: var(--text-muted);
  text-align: center;
}
.experience-not-connected strong {
  color: var(--text);
  font-size: 17px;
}
.experience-not-connected p {
  margin-top: 9px;
  font-size: 12px;
}
.experience-not-connected code {
  display: inline-block;
  margin-top: 16px;
  padding: 5px 9px;
  border: 1px solid var(--border);
  color: #93c5fd;
  font-family: var(--font-mono);
  font-size: 10px;
}

/* 编辑弹窗 */
.modal-overlay {
  position: fixed;
  inset: 0;
  background: rgba(0, 0, 0, 0.6);
  display: flex;
  align-items: center;
  justify-content: center;
  z-index: 100;
}
.modal {
  background: var(--surface);
  border: 1px solid var(--border);
  border-radius: var(--radius);
  padding: 24px;
  width: 420px;
  display: flex;
  flex-direction: column;
  gap: 16px;
}
.modal-title { font-size: 16px; font-weight: 600; }

.form-group { display: flex; flex-direction: column; gap: 4px; }
.form-label { font-size: 12px; color: var(--text-muted); display: flex; align-items: center; gap: 6px; }
.form-input {
  background: var(--surface-2, rgba(255,255,255,0.05));
  border: 1px solid var(--border);
  border-radius: var(--radius-sm);
  color: var(--text);
  padding: 6px 10px;
  font-size: 13px;
  outline: none;
}
.form-input:focus { border-color: var(--accent); }
.form-textarea {
  background: var(--surface-2, rgba(255,255,255,0.05));
  border: 1px solid var(--border);
  border-radius: var(--radius-sm);
  color: var(--text);
  padding: 6px 10px;
  font-size: 13px;
  outline: none;
  resize: vertical;
}
.form-textarea:focus { border-color: var(--accent); }

.modal-actions { display: flex; justify-content: flex-end; gap: 8px; }
.cancel-btn {
  background: transparent;
  border: 1px solid var(--border);
  color: var(--text-muted);
  border-radius: var(--radius-sm);
  padding: 6px 16px;
  font-size: 13px;
  cursor: pointer;
}
.save-btn {
  background: rgba(59, 130, 246, 0.15);
  border: 1px solid rgba(59, 130, 246, 0.3);
  color: var(--accent);
  border-radius: var(--radius-sm);
  padding: 6px 16px;
  font-size: 13px;
  cursor: pointer;
  transition: background 0.15s;
}
.save-btn:hover:not(:disabled) { background: rgba(59, 130, 246, 0.25); }
.save-btn:disabled { opacity: 0.5; cursor: not-allowed; }

.edit-error { font-size: 12px; color: #f87171; text-align: right; }

@media (max-width: 760px) {
  .page-header {
    align-items: stretch;
    flex-direction: column;
    gap: 14px;
  }

  .center-tabs {
    width: 100%;
  }

  .center-tabs button {
    min-width: 0;
    flex: 1 1 0;
    justify-content: center;
  }
}
</style>
