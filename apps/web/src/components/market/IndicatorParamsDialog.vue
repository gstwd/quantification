<template>
  <div class="modal-overlay" @click.self="emit('close')">
    <div class="modal">
      <div class="modal-header">
        <h2 class="modal-title">{{ title }} 参数</h2>
        <button class="modal-close" @click="emit('close')">&times;</button>
      </div>
      <form class="modal-body" @submit.prevent="save">
        <div v-if="fields.length === 0" class="form-hint">该指标没有可调参数。</div>
        <div v-for="field in fields" :key="field.name" class="form-group">
          <label class="form-label" :for="`param-${field.name}`">
            {{ field.name }}
            <span class="form-desc">{{ field.schema.description }}</span>
          </label>
          <select
            v-if="field.schema.type === 'choice'"
            :id="`param-${field.name}`"
            v-model="draft[field.name]"
            class="form-input"
          >
            <option v-for="choice in field.schema.choices ?? []" :key="choice" :value="choice">{{ choice }}</option>
          </select>
          <input
            v-else
            :id="`param-${field.name}`"
            v-model="draft[field.name]"
            class="form-input"
            :type="field.schema.type === 'text' ? 'text' : 'number'"
            :step="field.schema.type === 'integer' ? 1 : 'any'"
            :min="field.schema.minimum ?? undefined"
            :max="field.schema.maximum ?? undefined"
          />
          <span class="form-hint">
            默认 {{ field.schema.default }}
            <template v-if="rangeText(field.schema)">，{{ rangeText(field.schema) }}</template>
          </span>
          <span v-if="errors[field.name]" class="form-error">{{ errors[field.name] }}</span>
        </div>
        <div class="modal-footer">
          <button type="button" class="btn-cancel" @click="resetDefaults">恢复默认</button>
          <button type="button" class="btn-cancel" @click="emit('close')">取消</button>
          <button type="submit" class="btn-submit">确定</button>
        </div>
      </form>
    </div>
  </div>
</template>

<script setup lang="ts">
/**
 * 指数 K 线展示项的参数弹层。
 *
 * 按因子模板的 parameter_schema 生成表单：integer / number 为数字输入并校验上下界，
 * choice 为下拉，text 为文本；被预设所有分量固定覆盖的参数（如 MACD 的 output）不显示。
 * 确认后只回传与模板默认值不同的参数，由父页面重新查询该展示项。
 */

import { computed, ref } from 'vue'

import type { FactorParameterSpec, FactorParameterValue, FactorSpec } from '../../types/api'
import type { PresetParams } from '../../utils/factorPresets'
import { defaultParams, normalizeOverrides } from '../../utils/indexChartItems'

const props = defineProps<{
  /** 弹层标题（展示项名称） */
  title: string
  /** 因子模板元数据 */
  spec: FactorSpec | undefined
  /** 当前覆盖参数 */
  params: PresetParams
  /** 不在表单中显示的参数 */
  locked: Set<string>
}>()

const emit = defineEmits<{
  save: [params: PresetParams]
  close: []
}>()

/** 表单字段 */
const fields = computed(() =>
  Object.entries(props.spec?.parameter_schema ?? {})
    .filter(([name]) => !props.locked.has(name))
    .map(([name, schema]) => ({ name, schema })),
)

/** 表单草稿（输入框统一按文本编辑） */
const draft = ref<Record<string, string | number>>(initialDraft())
/** 字段校验错误 */
const errors = ref<Record<string, string>>({})

/**
 * 以「默认值 + 当前覆盖」初始化草稿。
 *
 * @returns 草稿
 */
function initialDraft(): Record<string, string> {
  const merged = { ...defaultParams(props.spec), ...props.params }
  return Object.fromEntries(Object.entries(merged).map(([k, v]) => [k, String(v)]))
}

/**
 * 参数取值范围文本。
 *
 * @param schema - 参数声明
 * @returns 文本；无上下界时为空
 */
function rangeText(schema: FactorParameterSpec): string {
  if (schema.type === 'choice' || schema.type === 'text') return ''
  if (schema.minimum !== null && schema.maximum !== null) return `范围 ${schema.minimum} ~ ${schema.maximum}`
  if (schema.minimum !== null) return `不小于 ${schema.minimum}`
  if (schema.maximum !== null) return `不大于 ${schema.maximum}`
  return ''
}

/** 草稿恢复为模板默认值 */
function resetDefaults(): void {
  draft.value = Object.fromEntries(Object.entries(defaultParams(props.spec)).map(([k, v]) => [k, String(v)]))
  errors.value = {}
}

/** 校验并回传覆盖参数 */
function save(): void {
  const nextErrors: Record<string, string> = {}
  const parsed: PresetParams = {}
  for (const { name, schema } of fields.value) {
    // 数字输入框的 v-model 会回写 number，统一转成文本再解析
    const text = String(draft.value[name] ?? '').trim()
    let value: FactorParameterValue = text
    if (schema.type === 'integer' || schema.type === 'number') {
      value = Number(text)
      if (text === '' || !Number.isFinite(value)) {
        nextErrors[name] = '请输入数值'
        continue
      }
      if (schema.type === 'integer' && !Number.isInteger(value)) {
        nextErrors[name] = '请输入整数'
        continue
      }
      if ((schema.minimum !== null && value < schema.minimum) || (schema.maximum !== null && value > schema.maximum)) {
        nextErrors[name] = rangeText(schema)
        continue
      }
    } else if (text === '') {
      nextErrors[name] = '不能为空'
      continue
    }
    parsed[name] = value
  }
  errors.value = nextErrors
  if (Object.keys(nextErrors).length > 0) return
  emit('save', normalizeOverrides(props.spec, parsed))
}
</script>

<style scoped>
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
  width: 420px;
  max-width: 90vw;
  max-height: 85vh;
  overflow-y: auto;
}
.modal-header {
  display: flex;
  align-items: center;
  justify-content: space-between;
  padding: 18px 20px 14px;
  border-bottom: 1px solid var(--border);
}
.modal-title { font-size: 16px; font-weight: 700; }
.modal-close {
  background: none;
  border: none;
  color: var(--text-muted);
  font-size: 16px;
  cursor: pointer;
  padding: 2px 6px;
}
.modal-close:hover { color: var(--text); }
.modal-body { padding: 20px; display: flex; flex-direction: column; gap: 14px; }
.form-group { display: flex; flex-direction: column; gap: 6px; }
.form-label {
  font-size: 12px;
  font-weight: 600;
  color: var(--text);
  font-family: var(--font-mono, ui-monospace, monospace);
}
.form-desc { margin-left: 6px; font-weight: 400; color: var(--text-muted); font-family: inherit; }
.form-input {
  background: var(--surface-2, rgba(255, 255, 255, 0.05));
  border: 1px solid var(--border);
  border-radius: var(--radius-sm);
  color: var(--text);
  padding: 8px 12px;
  font-size: 14px;
  outline: none;
  color-scheme: dark;
}
.form-input:focus { border-color: var(--accent); }
.form-hint { font-size: 12px; color: var(--text-muted); }
.form-error { font-size: 12px; color: #f87171; }
.modal-footer { display: flex; justify-content: flex-end; gap: 10px; padding-top: 4px; }
.btn-cancel {
  background: transparent;
  border: 1px solid var(--border);
  color: var(--text-muted);
  border-radius: var(--radius-sm);
  padding: 8px 16px;
  font-size: 13px;
  cursor: pointer;
}
.btn-cancel:hover { color: var(--text); }
.btn-submit {
  background: var(--accent);
  color: #fff;
  border: none;
  border-radius: var(--radius-sm);
  padding: 8px 20px;
  font-size: 13px;
  font-weight: 600;
  cursor: pointer;
}
.btn-submit:hover { opacity: 0.85; }
</style>
