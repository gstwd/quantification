<template>
  <section class="trends-shell" aria-labelledby="report-trends-title">
    <header class="trends-header">
      <div>
        <p class="trends-kicker">近期 · 只读汇总已发布日报</p>
        <h2 id="report-trends-title">跨日视图</h2>
      </div>
      <div class="window-switch" role="group" aria-label="回看窗口">
        <button
          v-for="option in windowOptions"
          :key="option"
          type="button"
          :class="{ active: days === option }"
          :aria-pressed="days === option"
          @click="days = option"
        >
          {{ option }} 日
        </button>
      </div>
    </header>

    <p v-if="demo" class="trends-state">演示模式不读取跨日视图。</p>
    <p v-else-if="loading" class="trends-state">加载跨日视图...</p>
    <p v-else-if="error" class="trends-state">跨日视图加载失败：{{ error }}</p>

    <template v-else-if="data">
      <p class="coverage">
        截至 {{ data.end_date }} 的 {{ data.window_trade_days }} 个交易日中有
        {{ data.covered_reports }} 份已发布日报；缺报的交易日不画点，并中断连续上榜。
      </p>

      <section class="trends-block">
        <div class="block-heading">
          <h3>情绪温度</h3>
          <span>0 冰点 — 100 沸点</span>
        </div>
        <div v-if="points.length >= 2" class="chart-wrap">
          <svg
            class="sentiment-chart"
            :viewBox="`0 0 ${chart.width} ${chart.height}`"
            role="img"
            :aria-label="`情绪温度走势，${points.length} 个交易日`"
            @mousemove="onHover"
            @mouseleave="hoverIndex = null"
          >
            <g class="grid">
              <line
                v-for="tick in yTicks"
                :key="tick"
                :x1="chart.left"
                :x2="chart.width - chart.right"
                :y1="yOf(tick)"
                :y2="yOf(tick)"
              />
              <text
                v-for="tick in yTicks"
                :key="`label-${tick}`"
                :x="chart.left - 6"
                :y="yOf(tick) + 3"
                text-anchor="end"
              >{{ tick }}</text>
            </g>
            <path class="area" :d="areaPath" />
            <path class="line" :d="linePath" />
            <circle
              class="end-dot"
              :cx="xOf(points.length - 1)"
              :cy="yOf(points[points.length - 1].value)"
              r="4"
            />
            <text
              class="end-label"
              :x="xOf(points.length - 1) - 8"
              :y="yOf(points[points.length - 1].value) - 8"
              text-anchor="end"
            >{{ points[points.length - 1].value.toFixed(0) }}</text>
            <text class="x-label" :x="chart.left" :y="chart.height - 4">{{ points[0].date.slice(5) }}</text>
            <text
              class="x-label"
              :x="chart.width - chart.right"
              :y="chart.height - 4"
              text-anchor="end"
            >{{ points[points.length - 1].date.slice(5) }}</text>
            <g v-if="hoverIndex != null" class="hover">
              <line
                :x1="xOf(hoverIndex)"
                :x2="xOf(hoverIndex)"
                :y1="chart.top"
                :y2="chart.height - chart.bottom"
              />
              <circle :cx="xOf(hoverIndex)" :cy="yOf(points[hoverIndex].value)" r="4" />
            </g>
          </svg>
          <div
            v-if="hoverIndex != null"
            class="chart-tooltip"
            :style="{ left: `${(xOf(hoverIndex) / chart.width) * 100}%` }"
          >
            <strong>{{ points[hoverIndex].date }}</strong>
            <span>情绪 {{ points[hoverIndex].value.toFixed(1) }}</span>
            <span v-if="points[hoverIndex].advance != null">上涨占比 {{ points[hoverIndex].advance?.toFixed(1) }}%</span>
          </div>
        </div>
        <p v-else class="trends-state">已发布日报少于 2 份，暂不画走势。</p>

        <details class="table-view">
          <summary>表格查看</summary>
          <table>
            <thead>
              <tr>
                <th>交易日</th>
                <th>情绪</th>
                <th>上涨占比</th>
                <th>成交额（亿元）</th>
                <th>涨停 / 跌停</th>
              </tr>
            </thead>
            <tbody>
              <tr v-for="row in data.daily" :key="row.trade_date">
                <td>{{ row.trade_date }}</td>
                <td>{{ row.sentiment_score?.toFixed(1) ?? '—' }}</td>
                <td>{{ row.advance_ratio_pct?.toFixed(1) ?? '—' }}%</td>
                <td>{{ row.turnover_billion?.toFixed(0) ?? '—' }}</td>
                <td>{{ row.limit_up ?? '—' }} / {{ row.limit_down ?? '—' }}</td>
              </tr>
            </tbody>
          </table>
        </details>
      </section>

      <div class="trends-grid">
        <section class="trends-block">
          <div class="block-heading">
            <h3>反复异动 · 个股</h3>
            <span>窗口内上榜 ≥2 次</span>
          </div>
          <p v-if="stockBoard.length === 0" class="trends-state">暂无反复上榜个股。</p>
          <article v-for="item in stockBoard" :key="item.code" class="board-row">
            <div>
              <strong>{{ item.name }}</strong>
              <small>{{ item.code }}</small>
            </div>
            <span>{{ item.appearances }} 次 · 最长连续 {{ item.longest_streak }} 日</span>
            <small>{{ item.last_seen.slice(5) }} {{ item.last_label }}</small>
          </article>
        </section>

        <section class="trends-block">
          <div class="block-heading">
            <h3>反复异动 · 指数</h3>
            <span>存量 v1 日报的指数异动固定为三只主题指数</span>
          </div>
          <p v-if="indexBoard.length === 0" class="trends-state">暂无反复上榜指数。</p>
          <article v-for="item in indexBoard" :key="item.code" class="board-row">
            <div>
              <strong>{{ item.name }}</strong>
              <small>{{ item.code }}</small>
            </div>
            <span>{{ item.appearances }} 次 · 最长连续 {{ item.longest_streak }} 日</span>
            <small>{{ item.last_seen.slice(5) }} {{ item.last_label }}</small>
          </article>
        </section>

        <section class="trends-block">
          <div class="block-heading">
            <h3>观察项兑现</h3>
            <span>上一日观察项按次日数据判定</span>
          </div>
          <p v-if="reviewEntries.length === 0" class="trends-state">
            还没有带回顾的 v2 日报。
          </p>
          <div v-else class="review-tiles">
            <div v-for="entry in reviewEntries" :key="entry.status" class="review-tile">
              <span>{{ entry.label }}</span>
              <strong>{{ entry.count }}</strong>
            </div>
          </div>
        </section>

        <section class="trends-block">
          <div class="block-heading">
            <h3>高频异动聚集</h3>
            <span>出现天数 · 平均只数</span>
          </div>
          <p v-if="data.cluster_frequency.length === 0" class="trends-state">
            还没有带聚集统计的 v2 日报。
          </p>
          <article v-for="item in data.cluster_frequency" :key="`${item.dimension}-${item.name}`" class="board-row">
            <div>
              <strong>{{ item.name }}</strong>
              <small>{{ item.dimension === 'industry' ? '行业' : '主题' }}</small>
            </div>
            <span>{{ item.days }} 天</span>
            <small>平均 {{ item.avg_count.toFixed(1) }} 只</small>
          </article>
        </section>
      </div>
    </template>
  </section>
</template>

<script setup lang="ts">
/**
 * 日报跨日视图：情绪走势、反复异动榜、观察项兑现与高频异动聚集。
 *
 * 只读 `/api/daily-reports/trends`，不重算历史；演示模式下不请求。
 */

import { computed, ref, watch } from 'vue'

import { getErrorMessage } from '../../api/client'
import { fetchDailyReportTrends } from '../../api/dailyReports'
import type { DailyReportTrendsResponse, DailyReportWatchReview } from '../../types/api'

const props = withDefaults(defineProps<{ endDate?: string | null; demo?: boolean }>(), {
  endDate: null,
  demo: false,
})

const windowOptions = [20, 60, 120] as const
const days = ref<number>(60)
const data = ref<DailyReportTrendsResponse | null>(null)
const loading = ref(false)
const error = ref<string | null>(null)
const hoverIndex = ref<number | null>(null)

const chart = { width: 720, height: 200, left: 34, right: 16, top: 12, bottom: 22 }
const yTicks = [0, 50, 100]

const points = computed(() =>
  (data.value?.daily ?? [])
    .filter(row => row.sentiment_score != null)
    .map(row => ({
      date: row.trade_date,
      value: row.sentiment_score as number,
      advance: row.advance_ratio_pct,
    })),
)

function xOf(index: number): number {
  const span = chart.width - chart.left - chart.right
  return chart.left + (points.value.length <= 1 ? 0 : (span * index) / (points.value.length - 1))
}

function yOf(value: number): number {
  const span = chart.height - chart.top - chart.bottom
  return chart.top + span * (1 - value / 100)
}

const linePath = computed(() =>
  points.value.map((point, index) => `${index ? 'L' : 'M'}${xOf(index)},${yOf(point.value)}`).join(''),
)

const areaPath = computed(() => {
  if (points.value.length < 2) return ''
  const baseline = yOf(0)
  return `${linePath.value}L${xOf(points.value.length - 1)},${baseline}L${xOf(0)},${baseline}Z`
})

/** 鼠标位置吸附到最近的交易日。 */
function onHover(event: MouseEvent): void {
  const target = event.currentTarget as SVGSVGElement
  const rect = target.getBoundingClientRect()
  const x = ((event.clientX - rect.left) / rect.width) * chart.width
  const span = chart.width - chart.left - chart.right
  const ratio = (x - chart.left) / span
  const index = Math.round(ratio * (points.value.length - 1))
  hoverIndex.value = Math.max(0, Math.min(points.value.length - 1, index))
}

const stockBoard = computed(() =>
  (data.value?.recurring_anomalies ?? []).filter(item => item.asset_type === 'stock'),
)
const indexBoard = computed(() =>
  (data.value?.recurring_anomalies ?? []).filter(item => item.asset_type === 'index'),
)

const reviewLabels: Record<DailyReportWatchReview['status'], string> = {
  confirmed: '已确认',
  invalidated: '已反证',
  both: '同时成立',
  pending: '均未触发',
  unscorable: '数据缺失',
  manual: '文字条件',
}

const reviewEntries = computed(() =>
  (Object.keys(reviewLabels) as DailyReportWatchReview['status'][])
    .map(status => ({
      status,
      label: reviewLabels[status],
      count: data.value?.watch_review_counts[status] ?? 0,
    }))
    .filter(entry => entry.count > 0),
)

async function load(): Promise<void> {
  if (props.demo) return
  loading.value = true
  error.value = null
  try {
    data.value = await fetchDailyReportTrends(props.endDate ?? undefined, days.value)
  } catch (err: unknown) {
    error.value = getErrorMessage(err, '跨日视图加载失败')
  } finally {
    loading.value = false
  }
}

watch([() => props.endDate, days], () => void load(), { immediate: true })
</script>

<style scoped>
.trends-shell {
  padding: 8px 0 40px;
}

.trends-header {
  display: flex;
  flex-wrap: wrap;
  align-items: flex-end;
  justify-content: space-between;
  gap: 12px;
  padding-bottom: 14px;
  border-bottom: 1px solid var(--report-line);
}

.trends-kicker {
  color: var(--report-muted);
  font-size: 10px;
}

.trends-header h2 {
  margin-top: 4px;
  font-family: var(--report-display);
  font-size: 24px;
}

.window-switch {
  display: flex;
  border: 1px solid var(--report-line);
}

.window-switch button {
  padding: 6px 12px;
  border: 0;
  background: transparent;
  color: var(--report-muted);
  font-size: 11px;
  cursor: pointer;
}

.window-switch button + button {
  border-left: 1px solid var(--report-line);
}

.window-switch button.active,
.window-switch button:hover,
.window-switch button:focus-visible {
  color: var(--report-gold);
}

.coverage,
.trends-state {
  margin-top: 12px;
  color: var(--report-muted);
  font-size: 10px;
  line-height: 1.6;
}

.trends-block {
  margin-top: 22px;
}

.block-heading {
  display: flex;
  flex-wrap: wrap;
  align-items: baseline;
  justify-content: space-between;
  gap: 6px 16px;
  padding-bottom: 8px;
  border-bottom: 1px solid var(--report-line);
}

.block-heading h3 {
  font-size: 14px;
}

.block-heading span {
  color: var(--report-muted);
  font-size: 9px;
}

.chart-wrap {
  position: relative;
  margin-top: 10px;
}

.sentiment-chart {
  display: block;
  width: 100%;
  height: auto;
  overflow: visible;
}

.grid line {
  stroke: var(--report-line);
  stroke-width: 1;
}

.grid text,
.x-label {
  fill: var(--report-muted);
  font-size: 9px;
}

.line {
  fill: none;
  stroke: var(--report-gold);
  stroke-width: 2;
  stroke-linejoin: round;
  stroke-linecap: round;
}

.area {
  fill: var(--report-gold);
  opacity: 0.1;
}

.end-dot,
.hover circle {
  fill: var(--report-gold);
  stroke: var(--report-bg);
  stroke-width: 2;
}

.end-label {
  fill: var(--report-muted);
  font-size: 10px;
}

.hover line {
  stroke: var(--report-muted);
  stroke-width: 1;
}

.chart-tooltip {
  position: absolute;
  top: 0;
  display: grid;
  gap: 2px;
  padding: 6px 8px;
  border: 1px solid var(--report-line);
  background: var(--report-bg);
  font-size: 10px;
  pointer-events: none;
  transform: translateX(-50%);
  white-space: nowrap;
}

.chart-tooltip span {
  color: var(--report-muted);
}

.table-view {
  margin-top: 8px;
  font-size: 10px;
}

.table-view summary {
  color: var(--report-muted);
  cursor: pointer;
}

.table-view table {
  width: 100%;
  margin-top: 6px;
  border-collapse: collapse;
  font-variant-numeric: tabular-nums;
}

.table-view th,
.table-view td {
  padding: 4px 6px;
  border-bottom: 1px solid var(--report-line-soft);
  text-align: left;
}

.table-view th {
  color: var(--report-muted);
  font-weight: 400;
}

.trends-grid {
  display: grid;
  grid-template-columns: repeat(2, minmax(0, 1fr));
  gap: 0 32px;
}

.board-row {
  display: grid;
  grid-template-columns: minmax(0, 1fr) auto;
  gap: 2px 12px;
  padding: 9px 0;
  border-bottom: 1px solid var(--report-line-soft);
  font-size: 10px;
  font-variant-numeric: tabular-nums;
}

.board-row strong {
  font-size: 12px;
}

.board-row div small {
  margin-left: 6px;
}

.board-row small {
  color: var(--report-muted);
  font-size: 9px;
}

.board-row > small {
  grid-column: 1 / -1;
}

.review-tiles {
  display: grid;
  grid-template-columns: repeat(auto-fill, minmax(90px, 1fr));
  gap: 10px;
  margin-top: 10px;
}

.review-tile {
  display: grid;
  gap: 4px;
  padding: 10px;
  border: 1px solid var(--report-line-soft);
}

.review-tile span {
  color: var(--report-muted);
  font-size: 9px;
}

.review-tile strong {
  font-size: 18px;
  font-variant-numeric: tabular-nums;
}

@media (max-width: 820px) {
  .trends-grid {
    grid-template-columns: 1fr;
  }
}
</style>
