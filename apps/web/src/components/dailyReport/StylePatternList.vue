<template>
  <ul v-if="sorted.length" class="pattern-list">
    <li v-for="pattern in sorted" :key="pattern.key" class="pattern-item">
      <div class="pattern-head">
        <strong>{{ pattern.name }}</strong>
        <span class="chip">{{ TIMEFRAME_LABELS[pattern.timeframe] }}</span>
        <span class="chip">{{ CATEGORY_LABELS[pattern.category] }}</span>
        <em :class="`bias-${pattern.bias}`">{{ BIAS_LABELS[pattern.bias] }}</em>
        <span class="status" :class="`status-${pattern.status}`">{{ STATUS_LABELS[pattern.status] }}</span>
      </div>
      <p class="structure">{{ pattern.structure }}</p>
      <p class="meta">
        确认 {{ formatLevel(pattern.trigger_level) }}
        <template v-if="pattern.target_price != null">· 目标 {{ formatLevel(pattern.target_price) }}</template>
        · {{ monthDay(pattern.start_date) }} 起
      </p>
      <p class="meta">量能：{{ pattern.volume_check }}</p>
      <p class="meta">失败：{{ pattern.failure_implication }}</p>
    </li>
  </ul>
  <p v-else class="empty">{{ emptyText }}</p>
</template>

<script setup lang="ts">
/**
 * 风格对照中的紧凑形态列表：用于比值形态与两条腿的形态，按级别从大到小排列。
 */
import { computed } from 'vue'

import type { ChartPattern } from '../../types/api'

const props = withDefaults(
  defineProps<{
    patterns: ChartPattern[]
    /** 价位小数位：比值用 4 位，指数用 2 位 */
    digits?: number
    emptyText?: string
  }>(),
  { digits: 2, emptyText: '暂无成形结构' },
)

const TIMEFRAME_LABELS: Record<ChartPattern['timeframe'], string> = {
  short: '短期',
  intermediate: '中期',
  major: '大级别',
}
const CATEGORY_LABELS: Record<ChartPattern['category'], string> = {
  reversal: '反转',
  continuation: '持续',
  bilateral: '待突破',
}
const BIAS_LABELS: Record<ChartPattern['bias'], string> = {
  bullish: '看涨',
  neutral: '方向待定',
  bearish: '看跌',
}
const STATUS_LABELS: Record<ChartPattern['status'], string> = {
  forming: '形成中',
  confirmed: '已确认',
  failed: '已失败',
}

const sorted = computed(() => {
  const order = { major: 0, intermediate: 1, short: 2 }
  return [...props.patterns].sort((a, b) => order[a.timeframe] - order[b.timeframe])
})

/** 按位数格式化价位 */
function formatLevel(value: number): string {
  return value.toFixed(props.digits)
}

/** YYYY-MM-DD → M/D */
function monthDay(value: string): string {
  const [, month, day] = value.split('-')
  return `${Number(month)}/${Number(day)}`
}
</script>

<style scoped>
.pattern-list {
  display: grid;
  gap: 6px;
  margin: 4px 0 0;
  padding: 0;
  list-style: none;
}

.pattern-item {
  padding: 6px 8px;
  border: 1px solid var(--report-line-soft);
}

.pattern-head {
  display: flex;
  flex-wrap: wrap;
  align-items: baseline;
  gap: 6px;
  font-size: 11px;
}

.chip,
.status {
  padding: 0 5px;
  border: 1px solid var(--report-line);
  color: var(--report-muted);
  font-size: 10px;
}

.status-forming { color: var(--report-gold); border-color: rgba(213, 166, 74, 0.5); }
.status-confirmed { color: #22c55e; border-color: rgba(34, 197, 94, 0.5); }
.status-failed { color: #ef4444; border-color: rgba(239, 68, 68, 0.5); }

.pattern-head em {
  font-style: normal;
  font-weight: 700;
}

.bias-bullish { color: #22c55e; }
.bias-bearish { color: #ef4444; }
.bias-neutral { color: var(--report-muted); }

.structure {
  margin-top: 3px;
  color: var(--report-text);
  font-size: 11px;
}

.meta {
  color: var(--report-muted);
  font-size: 10px;
  line-height: 1.6;
}

.empty {
  color: var(--report-muted);
  font-size: 10px;
}
</style>
