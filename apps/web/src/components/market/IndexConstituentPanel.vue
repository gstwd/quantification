<template>
  <!--
    指数成分分析卡片：行业构成（按申万一级行业汇总权重）与成分对比
    （当前指数 vs 申万行业或另一个系统指数）。全部为只读查询。
  -->
  <div class="chart-card">
    <div class="card-header">
      <span class="card-title">成分分析</span>
      <button class="range-btn" :class="{ active: mode === 'exposure' }" @click="mode = 'exposure'">行业构成</button>
      <button class="range-btn" :class="{ active: mode === 'compare' }" @click="mode = 'compare'">成分对比</button>
      <div class="range-controls">
        <span class="text-muted small">日期</span>
        <input v-model="asOf" type="date" class="date-input" :max="today" />
      </div>
    </div>

    <!-- 行业构成 -->
    <div v-if="mode === 'exposure'" class="panel-body">
      <div v-if="exposureLoading && !exposure" class="placeholder">加载中...</div>
      <div v-else-if="exposureError" class="placeholder">
        {{ exposureError }}
        <br />
        <button class="retry-btn" @click="loadExposure">重试</button>
      </div>
      <div v-else-if="exposure && !exposure.index.available" class="placeholder">{{ exposure.index.message }}</div>
      <template v-else-if="exposure">
        <div class="meta-line text-muted">
          共 {{ exposure.index.member_count }} 只成分，{{ basisText(exposure.index.weight_basis) }}，
          成分日期 {{ exposure.index.effective_date ?? '—' }}；点击行业可查看成分对比
          <HelpTip :text="exposureHelp" />
        </div>
        <div class="exposure-list">
          <div
            v-for="item in exposure.items"
            :key="item.industry_code ?? 'unmapped'"
            class="exposure-row"
            :class="{ clickable: item.industry_code !== null }"
            @click="openIndustry(item)"
          >
            <span class="exposure-name">{{ item.industry_name }}</span>
            <span class="exposure-bar-wrap">
              <span class="exposure-bar" :class="{ unmapped: item.industry_code === null }" :style="{ width: barWidth(item.weight) }"></span>
            </span>
            <span class="exposure-weight">{{ pct(item.weight) }}</span>
            <span class="exposure-count text-muted">
              {{ item.member_count }} 只<template v-if="item.industry_member_count">
                / 行业 {{ item.industry_member_count }} 只（{{ pct(item.industry_coverage) }}）</template>
            </span>
          </div>
        </div>
      </template>
    </div>

    <!-- 成分对比 -->
    <div v-else class="panel-body">
      <div class="compare-controls">
        <button class="range-btn" :class="{ active: targetType === 'industry' }" @click="setTargetType('industry')">申万行业</button>
        <button class="range-btn" :class="{ active: targetType === 'index' }" @click="setTargetType('index')">系统指数</button>
        <select v-model="targetCode" class="target-select">
          <option value="" disabled>选择对比对象</option>
          <option v-for="opt in targetOptions" :key="opt.code" :value="opt.code">{{ opt.name }}（{{ opt.code }}）</option>
        </select>
        <span v-if="optionsError" class="error-text">{{ optionsError }}</span>
      </div>

      <div v-if="!targetCode" class="placeholder">请选择要对比的申万行业或系统指数</div>
      <div v-else-if="compareLoading && !compare" class="placeholder">加载中...</div>
      <div v-else-if="compareError" class="placeholder">
        {{ compareError }}
        <br />
        <button class="retry-btn" @click="loadCompare">重试</button>
      </div>
      <template v-else-if="compare">
        <div class="side-row">
          <div v-for="side in [compare.left, compare.right]" :key="side.kind + side.code" class="side-card">
            <div class="side-title">{{ side.name }} <span class="text-muted">{{ side.code }}</span></div>
            <div v-if="!side.available" class="error-text">{{ side.message }}</div>
            <div v-else class="text-muted small">
              {{ side.member_count }} 只 · {{ basisText(side.weight_basis) }}
              <template v-if="side.effective_date"> · {{ side.effective_date }}</template>
              <template v-if="side.unweighted_count"> · {{ side.unweighted_count }} 只缺市值未加权</template>
            </div>
          </div>
        </div>

        <div v-if="compare.stats" class="stat-grid">
          <div class="stat-cell">
            <span class="stat-label">交集</span>
            <span class="stat-num">{{ compare.stats.intersection_count }}</span>
            <span class="text-muted small">仅本指数 {{ compare.stats.left_only_count }} / 仅对比 {{ compare.stats.right_only_count }}</span>
          </div>
          <div class="stat-cell">
            <span class="stat-label">Jaccard <HelpTip text="交集数 ÷ 并集数，只看成分是否重合，不看权重" /></span>
            <span class="stat-num">{{ pct(compare.stats.jaccard) }}</span>
          </div>
          <div class="stat-cell">
            <span class="stat-label">本指数覆盖率 <HelpTip text="交集数 ÷ 本指数成分数；括号内为交集在本指数中的权重合计" /></span>
            <span class="stat-num">{{ pct(compare.stats.left_coverage) }}</span>
            <span class="text-muted small">权重 {{ pct(compare.stats.left_weight_in_common) }}</span>
          </div>
          <div class="stat-cell">
            <span class="stat-label">对比方覆盖率 <HelpTip text="交集数 ÷ 对比对象成分数；括号内为交集在对比对象中的权重合计" /></span>
            <span class="stat-num">{{ pct(compare.stats.right_coverage) }}</span>
            <span class="text-muted small">权重 {{ pct(compare.stats.right_weight_in_common) }}</span>
          </div>
          <div class="stat-cell">
            <span class="stat-label">权重重叠 <HelpTip text="Σ min(本指数权重, 对比权重)，两侧权重各自归一化到 100%；等于 1 − Active Share，越接近 100% 持仓越像" /></span>
            <span class="stat-num">{{ pct(compare.stats.weighted_overlap) }}</span>
          </div>
        </div>

        <div class="group-filter">
          <button
            v-for="opt in groupOptions"
            :key="opt.value"
            class="range-btn"
            :class="{ active: groupFilter === opt.value }"
            @click="groupFilter = opt.value"
          >{{ opt.label }}（{{ groupCount(opt.value) }}）</button>
        </div>

        <div class="table-wrap">
          <table class="member-table">
            <thead>
              <tr>
                <th>代码</th>
                <th>名称</th>
                <th>申万行业</th>
                <th class="num">{{ compare.left.name }}权重</th>
                <th class="num">{{ compare.right.name }}权重</th>
                <th>归属</th>
              </tr>
            </thead>
            <tbody>
              <tr v-for="row in filteredRows" :key="row.stock_code">
                <td><RouterLink :to="`/stocks/${row.stock_code}`" class="mono">{{ row.stock_code }}</RouterLink></td>
                <td>{{ row.stock_name ?? '—' }}</td>
                <td class="text-muted">{{ row.industry_name ?? '未归类' }}</td>
                <td class="num">{{ row.left_weight === null ? '—' : pct(row.left_weight, 2) }}</td>
                <td class="num">{{ row.right_weight === null ? '—' : pct(row.right_weight, 2) }}</td>
                <td><span class="group-tag" :class="row.group">{{ groupLabel(row.group) }}</span></td>
              </tr>
              <tr v-if="filteredRows.length === 0">
                <td colspan="6" class="placeholder">无成分</td>
              </tr>
            </tbody>
          </table>
        </div>
      </template>
    </div>
  </div>
</template>

<script setup lang="ts">
import { computed, ref, watch } from 'vue'
import { RouterLink } from 'vue-router'

import { getErrorMessage } from '../../api/client'
import { fetchIndustryIndexes } from '../../api/industry'
import {
  fetchBenchmarkIndexes,
  fetchIndexConstituentCompare,
  fetchIndexIndustryExposure,
} from '../../api/market_data'
import type {
  ConstituentCompareGroup,
  ConstituentCompareResponse,
  ConstituentWeightBasis,
  IndustryExposureItem,
  IndustryExposureResponse,
} from '../../types/api'
import { todayCn } from '../../utils/date'
import HelpTip from '../HelpTip.vue'

const props = defineProps<{ indexCode: string }>()

type Mode = 'exposure' | 'compare'
type TargetType = 'industry' | 'index'
type GroupFilter = 'all' | ConstituentCompareGroup

interface TargetOption {
  code: string
  name: string
}

const today = todayCn()
const mode = ref<Mode>('exposure')
const asOf = ref(today)

const exposure = ref<IndustryExposureResponse | null>(null)
const exposureLoading = ref(false)
const exposureError = ref('')

const targetType = ref<TargetType>('industry')
const targetCode = ref('')
const industryOptions = ref<TargetOption[]>([])
const indexOptions = ref<TargetOption[]>([])
const optionsError = ref('')
const compare = ref<ConstituentCompareResponse | null>(null)
const compareLoading = ref(false)
const compareError = ref('')
const groupFilter = ref<GroupFilter>('all')

const exposureHelp =
  '按申万一级行业汇总指数成分权重：指数有完整权重时按指数权重，否则等权。' +
  '<br>行业覆盖率 = 指数在该行业的成分数 ÷ 该行业全部成分数（剔除已退市）。' +
  '<br>「未归类」是缺少申万归属数据的股票。'

const groupOptions: { value: GroupFilter; label: string }[] = [
  { value: 'all', label: '全部' },
  { value: 'both', label: '交集' },
  { value: 'left_only', label: '仅本指数' },
  { value: 'right_only', label: '仅对比对象' },
]

const targetOptions = computed<TargetOption[]>(() =>
  targetType.value === 'industry' ? industryOptions.value : indexOptions.value,
)

const filteredRows = computed(() => {
  const rows = compare.value?.rows ?? []
  return groupFilter.value === 'all' ? rows : rows.filter((row) => row.group === groupFilter.value)
})

const maxExposureWeight = computed(() =>
  Math.max(0, ...(exposure.value?.items ?? []).map((item) => item.weight)),
)

/** 百分比格式化，空值显示破折号 */
function pct(value: number | null | undefined, digits = 1): string {
  if (value === null || value === undefined) return '—'
  return `${(value * 100).toFixed(digits)}%`
}

/** 行业构成横条宽度（相对最大权重） */
function barWidth(weight: number): string {
  if (maxExposureWeight.value <= 0) return '0%'
  return `${(weight / maxExposureWeight.value) * 100}%`
}

/** 权重口径文案 */
function basisText(basis: ConstituentWeightBasis): string {
  if (basis === 'index_weight') return '指数权重'
  if (basis === 'circ_mv') return '流通市值加权'
  return '等权'
}

/** 分组文案 */
function groupLabel(group: ConstituentCompareGroup): string {
  if (group === 'both') return '交集'
  if (group === 'left_only') return '仅本指数'
  return '仅对比对象'
}

/** 分组计数 */
function groupCount(value: GroupFilter): number {
  const rows = compare.value?.rows ?? []
  return value === 'all' ? rows.length : rows.filter((row) => row.group === value).length
}

async function loadExposure(): Promise<void> {
  exposureLoading.value = true
  exposureError.value = ''
  try {
    exposure.value = await fetchIndexIndustryExposure(props.indexCode, asOf.value || undefined)
  } catch (error: unknown) {
    exposureError.value = `行业构成加载失败：${getErrorMessage(error, '未知错误')}`
  } finally {
    exposureLoading.value = false
  }
}

async function loadOptions(): Promise<void> {
  if (industryOptions.value.length > 0 && indexOptions.value.length > 0) return
  optionsError.value = ''
  try {
    const [industries, indexes] = await Promise.all([fetchIndustryIndexes(), fetchBenchmarkIndexes()])
    industryOptions.value = industries.map((item) => ({ code: item.industry_code, name: item.name_cn }))
    indexOptions.value = indexes
      .filter((item) => item.index_code !== props.indexCode)
      .map((item) => ({ code: item.index_code, name: item.index_name }))
  } catch (error: unknown) {
    optionsError.value = `对比对象列表加载失败：${getErrorMessage(error, '未知错误')}`
  }
}

async function loadCompare(): Promise<void> {
  if (!targetCode.value) return
  compareLoading.value = true
  compareError.value = ''
  try {
    compare.value = await fetchIndexConstituentCompare(props.indexCode, {
      targetType: targetType.value,
      targetCode: targetCode.value,
      asOf: asOf.value || undefined,
    })
  } catch (error: unknown) {
    compareError.value = `成分对比加载失败：${getErrorMessage(error, '未知错误')}`
  } finally {
    compareLoading.value = false
  }
}

function setTargetType(value: TargetType): void {
  if (targetType.value === value) return
  targetType.value = value
  targetCode.value = ''
  compare.value = null
}

/** 从行业构成跳到该行业的成分对比 */
function openIndustry(item: IndustryExposureItem): void {
  if (item.industry_code === null) return
  targetType.value = 'industry'
  targetCode.value = item.industry_code
  mode.value = 'compare'
}

watch(
  () => props.indexCode,
  () => {
    exposure.value = null
    compare.value = null
    indexOptions.value = []
    if (targetType.value === 'index') targetCode.value = ''
    void loadExposure()
    if (mode.value === 'compare') {
      void loadOptions()
      void loadCompare()
    }
  },
  { immediate: true },
)

watch(asOf, () => {
  void loadExposure()
  void loadCompare()
})

watch(mode, (value) => {
  if (value === 'compare') void loadOptions()
})

watch([targetType, targetCode], () => {
  groupFilter.value = 'all'
  void loadCompare()
})
</script>

<style scoped>
.chart-card {
  background: var(--surface);
  border: 1px solid var(--border);
  border-radius: var(--radius);
  overflow: hidden;
}
.card-header {
  display: flex;
  align-items: center;
  gap: 10px;
  padding: 14px 20px;
  border-bottom: 1px solid var(--border);
  flex-wrap: wrap;
}
.card-title { font-size: 14px; font-weight: 600; }
.range-controls { display: flex; align-items: center; gap: 6px; margin-left: auto; }
.range-btn {
  background: transparent;
  border: 1px solid var(--border);
  color: var(--text-muted);
  border-radius: var(--radius-sm);
  padding: 4px 10px;
  font-size: 12px;
  cursor: pointer;
  transition: all 0.15s;
}
.range-btn:hover { color: var(--text); border-color: var(--accent); }
.range-btn.active { background: rgba(59, 130, 246, 0.15); color: var(--accent); border-color: var(--accent); }
.date-input,
.target-select {
  background: var(--surface-2, rgba(255, 255, 255, 0.05));
  border: 1px solid var(--border);
  border-radius: var(--radius-sm);
  color: var(--text);
  padding: 3px 8px;
  font-size: 12px;
  outline: none;
  color-scheme: dark;
}
.date-input { width: 130px; }
.target-select { min-width: 200px; max-width: 100%; }
.date-input:focus,
.target-select:focus { border-color: var(--accent); }
.text-muted { color: var(--text-muted); }
.small { font-size: 12px; }
.mono { font-family: var(--font-mono); }
.error-text { color: var(--fall); font-size: 12px; }
.retry-btn {
  margin-top: 8px;
  background: transparent;
  border: 1px solid var(--border);
  color: var(--text);
  border-radius: var(--radius-sm);
  padding: 3px 10px;
  font-size: 12px;
  cursor: pointer;
}

.panel-body { padding: 14px 20px 18px; display: flex; flex-direction: column; gap: 12px; }
.placeholder { padding: 40px 0; text-align: center; color: var(--text-muted); font-size: 13px; }
.meta-line { font-size: 12px; display: flex; align-items: center; gap: 4px; flex-wrap: wrap; }

.exposure-list { display: flex; flex-direction: column; gap: 4px; }
.exposure-row {
  display: grid;
  grid-template-columns: 88px minmax(80px, 1fr) 56px minmax(0, 200px);
  align-items: center;
  gap: 10px;
  padding: 3px 6px;
  border-radius: var(--radius-sm);
  font-size: 12px;
}
.exposure-row.clickable { cursor: pointer; }
.exposure-row.clickable:hover { background: rgba(59, 130, 246, 0.08); }
.exposure-name { white-space: nowrap; overflow: hidden; text-overflow: ellipsis; }
.exposure-bar-wrap { height: 10px; background: rgba(255, 255, 255, 0.04); border-radius: 2px; overflow: hidden; }
.exposure-bar { display: block; height: 100%; background: var(--accent); border-radius: 2px; }
.exposure-bar.unmapped { background: var(--text-muted); opacity: 0.5; }
.exposure-weight { text-align: right; font-family: var(--font-mono); }
.exposure-count { white-space: nowrap; overflow: hidden; text-overflow: ellipsis; }

.compare-controls { display: flex; align-items: center; gap: 6px; flex-wrap: wrap; }
.side-row { display: grid; grid-template-columns: repeat(auto-fit, minmax(220px, 1fr)); gap: 10px; }
.side-card { border: 1px solid var(--border); border-radius: var(--radius-sm); padding: 8px 12px; }
.side-title { font-size: 13px; font-weight: 600; margin-bottom: 2px; }

.stat-grid { display: grid; grid-template-columns: repeat(auto-fit, minmax(150px, 1fr)); gap: 10px; }
.stat-cell {
  display: flex;
  flex-direction: column;
  gap: 2px;
  border: 1px solid var(--border);
  border-radius: var(--radius-sm);
  padding: 8px 12px;
}
.stat-label { font-size: 11px; color: var(--text-muted); display: flex; align-items: center; gap: 4px; }
.stat-num { font-size: 18px; font-weight: 600; font-family: var(--font-mono); }

.group-filter { display: flex; gap: 6px; flex-wrap: wrap; }
.table-wrap { max-height: 420px; overflow: auto; border: 1px solid var(--border); border-radius: var(--radius-sm); }
.member-table { width: 100%; border-collapse: collapse; font-size: 12px; }
.member-table th,
.member-table td { padding: 6px 10px; border-bottom: 1px solid var(--border); text-align: left; white-space: nowrap; }
.member-table th { position: sticky; top: 0; background: var(--surface); color: var(--text-muted); font-weight: 500; }
.member-table .num { text-align: right; font-family: var(--font-mono); }
.group-tag { padding: 1px 6px; border-radius: 3px; font-size: 11px; }
.group-tag.both { background: rgba(59, 130, 246, 0.15); color: var(--accent); }
.group-tag.left_only { background: rgba(255, 255, 255, 0.06); color: var(--text-muted); }
.group-tag.right_only { background: rgba(245, 158, 11, 0.12); color: #f59e0b; }

@media (max-width: 640px) {
  .card-header,
  .panel-body { padding-left: 16px; padding-right: 16px; }
  .exposure-row { grid-template-columns: 72px minmax(60px, 1fr) 52px; }
  .exposure-count { display: none; }
}
</style>
