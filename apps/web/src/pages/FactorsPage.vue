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
    <div v-else class="grid">
      <div
        v-for="spec in specs"
        :key="spec.factor_id"
        class="factor-card"
        :class="{ inactive: !spec.is_active }"
      >
        <div class="card-top">
          <span class="factor-id">{{ spec.factor_id }}</span>
          <div class="card-actions">
          <span class="chip" :class="`chip-${spec.category ?? 'default'}`">
              {{ spec.category ? factorCategoryLabel(spec.category) : '未分类' }}
            </span>
            <span
              class="chip chip-domain"
              :title="spec.value_shape === 'market' ? '每个交易日只有一个值（全市场共用），多用于择时' : '每个指数各有一个值，可用于评分 / 过滤 / 排名'"
            >
              {{ spec.value_shape === 'market' ? '市场级' : '指数级' }}
            </span>
            <span v-if="isTunable(spec)" class="chip chip-tunable">可调参</span>
            <button v-if="!isDemoMode" class="edit-btn" @click="startEdit(spec)">编辑</button>
          </div>
        </div>
        <h3 class="factor-name">{{ spec.name }}</h3>
        <p class="factor-desc">{{ spec.description }}</p>
        <p v-if="isTunable(spec)" class="factor-params">{{ parameterSummary(spec) }}</p>
        <div class="card-footer">
          <span class="version">v{{ spec.version }}</span>
          <span class="required">{{ spec.required_data.join(', ') }}</span>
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

/** 模板是否可覆盖参数 */
function isTunable(spec: FactorSpec): boolean {
  return Object.keys(spec.parameter_schema ?? {}).length > 0
}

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
  transition: border-color 0.15s;
}
.factor-card:hover { border-color: var(--accent); }
.factor-card.inactive { opacity: 0.55; }

.card-top { display: flex; align-items: center; justify-content: space-between; gap: 8px; flex-wrap: wrap; min-width: 0; }
.factor-id {
  font-family: var(--font-mono);
  font-size: 11px;
  color: var(--accent);
  background: rgba(59, 130, 246, 0.1);
  padding: 2px 8px;
  border-radius: 20px;
}

.card-actions { display: flex; align-items: center; gap: 8px; flex-wrap: wrap; }

.chip { font-size: 11px; padding: 2px 8px; border-radius: 20px; font-weight: 500; white-space: nowrap; }
.chip-tunable  { background: rgba(16, 185, 129, 0.15); color: #34d399; }
.factor-params {
  font-size: 11px;
  color: var(--text-muted);
  font-family: var(--font-mono);
}
.chip-volume    { background: rgba(245, 158, 11, 0.15); color: #fbbf24; }
.chip-momentum  { background: rgba(34, 197, 94, 0.12);  color: #4ade80; }
.chip-volatility{ background: rgba(239, 68, 68, 0.12);  color: #f87171; }
.chip-flow      { background: rgba(139, 92, 246, 0.15); color: #a78bfa; }
.chip-valuation { background: rgba(59, 130, 246, 0.15); color: #60a5fa; }
.chip-default   { background: var(--surface-2, rgba(255,255,255,0.05)); color: var(--text-muted); }

.edit-btn {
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

.factor-name { font-size: 16px; font-weight: 600; }
.factor-desc { font-size: 13px; color: var(--text-muted); line-height: 1.6; flex: 1; }

.card-footer { display: flex; align-items: center; gap: 12px; margin-top: auto; }
.version  { font-size: 11px; color: var(--text-muted); }
.required { font-size: 11px; color: var(--text-muted); font-family: var(--font-mono); }

.status-tag {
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
