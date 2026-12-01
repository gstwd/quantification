<template>
  <!--
    因子说明书：定义与口径、用法、参数说明与调整依据、图形解读、适用场景、弊端。
    内容来自后端 FactorSpec.guide（代码侧维护），折叠状态按浏览器记忆。
  -->
  <section class="guide-card">
    <button class="guide-toggle" type="button" :aria-expanded="open" @click="toggle">
      <span class="guide-title">因子说明书</span>
      <span class="guide-summary">{{ guide.summary }}</span>
      <span class="guide-caret" :class="{ open }">▾</span>
    </button>

    <div v-if="open" class="guide-body">
      <div class="guide-section">
        <h3>计算口径</h3>
        <p class="formula">{{ guide.formula }}</p>
      </div>

      <div class="guide-section">
        <h3>怎么用</h3>
        <ul>
          <li v-for="line in guide.usage" :key="line">{{ line }}</li>
        </ul>
      </div>

      <div v-if="paramRows.length > 0" class="guide-section">
        <h3>参数说明与调整依据</h3>
        <div class="param-list">
          <div v-for="row in paramRows" :key="row.key" class="param-item">
            <div class="param-meta">
              <span class="param-key">{{ row.key }}</span>
              <span class="param-value">当前 {{ row.current }}</span>
              <span class="muted">默认 {{ row.defaultValue }} · 范围 {{ row.range }}</span>
            </div>
            <div class="param-doc">
              <p>{{ row.meaning }}</p>
              <p v-if="row.tuning" class="tuning"><span class="tuning-label">调整依据</span>{{ row.tuning }}</p>
            </div>
          </div>
        </div>
      </div>

      <div class="guide-section">
        <h3>图形怎么看</h3>
        <ul>
          <li v-for="line in guide.chart_reading" :key="line">{{ line }}</li>
        </ul>
      </div>

      <div class="guide-split">
        <div class="guide-section good">
          <h3>适用场景</h3>
          <ul>
            <li v-for="line in guide.scenarios" :key="line">{{ line }}</li>
          </ul>
        </div>
        <div class="guide-section warn">
          <h3>弊端与陷阱</h3>
          <ul>
            <li v-for="line in guide.drawbacks" :key="line">{{ line }}</li>
          </ul>
        </div>
      </div>

      <p class="guide-note">说明书描述因子的计算口径与常见读法，阈值仅为阅读参考，不构成投资建议。</p>
    </div>
  </section>
</template>

<script setup lang="ts">
import { computed, ref } from 'vue'

import type { FactorGuide, FactorParameterSpec, FactorParameterValue } from '../../types/api'

const props = defineProps<{
  guide: FactorGuide
  parameterSchema: Record<string, FactorParameterSpec>
  params: Record<string, FactorParameterValue>
}>()

const STORAGE_KEY = 'factor-guide-open'

/** 读取折叠状态；存储不可用时默认展开 */
function readOpen(): boolean {
  try {
    return window.localStorage.getItem(STORAGE_KEY) !== '0'
  } catch {
    return true
  }
}

const open = ref(readOpen())

/** 切换折叠状态并记忆 */
function toggle(): void {
  open.value = !open.value
  try {
    window.localStorage.setItem(STORAGE_KEY, open.value ? '1' : '0')
  } catch {
    // 存储不可用时只在本次页面内生效
  }
}

/** 参数取值范围的展示文本 */
function rangeText(spec: FactorParameterSpec | undefined): string {
  if (!spec) return '—'
  if (spec.type === 'choice') return (spec.choices ?? []).join(' / ')
  if (spec.type === 'text') return '文本'
  const low = spec.minimum ?? '−∞'
  const high = spec.maximum ?? '+∞'
  return `${low} ~ ${high}`
}

/** 参数表行：按 parameter_schema 顺序，缺少说明的参数回落到声明描述 */
const paramRows = computed(() =>
  Object.keys(props.parameterSchema).map(key => {
    const spec = props.parameterSchema[key]
    const doc = props.guide.parameters[key]
    return {
      key,
      current: String(props.params[key] ?? spec?.default ?? '—'),
      defaultValue: String(spec?.default ?? '—'),
      range: rangeText(spec),
      meaning: doc?.meaning ?? spec?.description ?? '',
      tuning: doc?.tuning ?? '',
    }
  }),
)
</script>

<style scoped>
.guide-card {
  background: var(--surface);
  border: 1px solid var(--border);
  border-radius: var(--radius);
  overflow: hidden;
}

.guide-toggle {
  width: 100%;
  display: flex;
  align-items: baseline;
  gap: 12px;
  padding: 14px 20px;
  background: transparent;
  border: none;
  color: var(--text);
  text-align: left;
  cursor: pointer;
}
.guide-toggle:hover { background: rgba(59, 130, 246, 0.05); }
.guide-title { font-size: 14px; font-weight: 600; white-space: nowrap; }
.guide-summary { flex: 1; font-size: 13px; color: var(--text-muted); line-height: 1.5; }
.guide-caret { color: var(--text-muted); transition: transform 0.15s; transform: rotate(-90deg); }
.guide-caret.open { transform: rotate(0deg); }

.guide-body {
  border-top: 1px solid var(--border);
  padding: 16px 20px 18px;
  display: flex;
  flex-direction: column;
  gap: 16px;
}

.guide-section h3 {
  font-size: 12px;
  font-weight: 600;
  color: var(--text-muted);
  letter-spacing: 0.05em;
  margin: 0 0 6px;
}
.guide-section ul { margin: 0; padding-left: 18px; display: flex; flex-direction: column; gap: 4px; }
.guide-section li, .guide-section p { font-size: 13px; line-height: 1.65; color: var(--text); }
.guide-section p { margin: 0; }
.formula {
  background: rgba(59, 130, 246, 0.06);
  border-left: 3px solid var(--accent);
  border-radius: var(--radius-sm);
  padding: 8px 12px;
}

.guide-split { display: grid; grid-template-columns: 1fr 1fr; gap: 16px; }
.guide-split .guide-section { border-radius: var(--radius-sm); padding: 10px 14px; }
.guide-split .good { background: rgba(34, 197, 94, 0.06); border: 1px solid rgba(34, 197, 94, 0.2); }
.guide-split .warn { background: rgba(245, 158, 11, 0.06); border: 1px solid rgba(245, 158, 11, 0.25); }
.good h3 { color: var(--success); }
.warn h3 { color: var(--warning); }

.param-list { display: flex; flex-direction: column; border: 1px solid var(--border); border-radius: var(--radius-sm); }
.param-item { display: grid; grid-template-columns: 180px 1fr; gap: 14px; padding: 10px 12px; }
.param-item + .param-item { border-top: 1px solid var(--border); }
.param-meta { display: flex; flex-direction: column; gap: 2px; font-family: var(--font-mono); font-size: 12px; min-width: 0; overflow-wrap: anywhere; }
.param-key { color: var(--accent); font-weight: 600; font-size: 13px; }
.param-value { color: var(--text); }
.param-doc p { margin: 0; font-size: 13px; line-height: 1.65; }
.param-doc .tuning { margin-top: 4px; color: var(--text-muted); }
.tuning-label {
  display: inline-block;
  font-size: 11px;
  color: var(--accent);
  border: 1px solid rgba(59, 130, 246, 0.35);
  border-radius: 4px;
  padding: 0 5px;
  margin-right: 6px;
}
.muted { color: var(--text-muted); }

.guide-note { margin: 0; font-size: 11px; color: var(--text-muted); }

@media (max-width: 768px) {
  .guide-toggle { flex-wrap: wrap; padding: 12px 16px; }
  .guide-body { padding: 14px 16px; }
  .guide-split { grid-template-columns: 1fr; }
  .param-item { grid-template-columns: 1fr; gap: 6px; }
}
</style>
