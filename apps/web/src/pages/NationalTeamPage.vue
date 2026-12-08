<template>
  <div class="page">
    <div class="page-header">
      <div>
        <h1 class="page-title">国家队动向</h1>
        <p class="page-subtitle">
          以沪深300、上证50、中证500、中证1000、科创50、创业板、中证A500 代表 ETF 的份额申赎作为国家队资金代理；
          ETF 申购里也有保险、券商自营、套利盘与散户，结果不是确认的国家队买卖。机构持有量由半年度持有人结构锚点推算，属估算值。
        </p>
      </div>
      <div class="header-actions">
        <select v-model="bucket" class="bucket-select" aria-label="分组" @change="onBucketChange">
          <option v-for="item in bucketOptions" :key="item.key" :value="item.key">{{ item.label }}</option>
        </select>
        <div class="range-switch" role="group" aria-label="时间范围">
          <button
            v-for="option in RANGE_OPTIONS"
            :key="option.key"
            type="button"
            :class="['range-btn', { active: rangeKey === option.key }]"
            @click="setRange(option.key)"
          >{{ option.label }}</button>
        </div>
        <RouterLink to="/data-management?dataset=market_indicator" class="btn-secondary">维护数据</RouterLink>
      </div>
    </div>

    <div v-if="loading && !data" class="loading">加载中...</div>
    <div v-else-if="loadError" class="load-error">
      {{ loadError }}
      <button class="btn-secondary" @click="loadData">重试</button>
    </div>
    <div v-else-if="data && !summary" class="empty-state">
      暂无宽基 ETF 份额数据。请到<RouterLink to="/data-management?dataset=market_indicator">数据管理页</RouterLink>同步
      「日频市场指标」的宽基 ETF 资金分组，并同步「宽基 ETF 持有人结构」以启用机构持有量估算。
    </div>
    <template v-else-if="data && summary">
      <section class="section">
        <h2 class="section-title">关键读数 · {{ data.bucket_label }}</h2>
        <div class="tile-grid">
          <div class="tile">
            <div class="tile-label">最新单日净申购</div>
            <div :class="['tile-value', signClass(summary.flow_1d)]">
              {{ formatYi(summary.flow_1d, true) }}
            </div>
            <div class="tile-meta">{{ summary.latest_date }}</div>
            <div class="tile-meta">
              5 日 {{ formatYiOrDash(summary.flow_5d) }} · 20 日 {{ formatYiOrDash(summary.flow_20d) }}
            </div>
          </div>
          <div class="tile">
            <div class="tile-label">区间累计净申购</div>
            <div :class="['tile-value', signClass(summary.cumulative)]">
              {{ formatYi(summary.cumulative, true) }}
            </div>
            <div class="tile-meta">峰值 {{ formatYi(summary.cumulative_peak, true) }}（{{ summary.cumulative_peak_date }}）</div>
            <div class="tile-meta">距峰值 {{ formatYi(summary.from_peak, true) }}</div>
          </div>
          <div class="tile">
            <div class="tile-label">机构持有估算</div>
            <template v-if="summary.est_inst_latest !== null">
              <div class="tile-value">{{ formatYi(summary.est_inst_latest) }}</div>
              <div v-if="summary.est_inst_peak !== null" class="tile-meta">
                峰值 {{ formatYi(summary.est_inst_peak) }}（{{ summary.est_inst_peak_date }}）
              </div>
              <div v-if="estFromPeak" class="tile-meta">
                距峰值 {{ formatYi(estFromPeak.value, true) }}（{{ formatPct(estFromPeak.pct) }}）
              </div>
            </template>
            <div v-else class="tile-meta">区间内没有披露锚点，无法估算</div>
          </div>
          <div class="tile">
            <div class="tile-label">最近披露锚点</div>
            <template v-if="summary.latest_anchor_inst_mv !== null">
              <div class="tile-value">{{ formatYi(summary.latest_anchor_inst_mv) }}</div>
              <div class="tile-meta">报告期 {{ summary.latest_anchor_period }}</div>
              <div v-if="flowSinceAnchor !== null" class="tile-meta">
                锚点后净申购 {{ formatYi(flowSinceAnchor, true) }}
              </div>
            </template>
            <div v-else class="tile-meta">区间内无锚点</div>
            <div v-if="summary.mv_latest !== null" class="tile-meta">
              当前份额市值 {{ formatYi(summary.mv_latest) }}
            </div>
          </div>
        </div>
      </section>

      <section class="section">
        <div class="chart-card">
          <div class="card-header">
            <span class="card-title">累计净申购、机构持有估算与沪深300</span>
            <span class="card-note">底色为加 / 减仓波段（阈值 {{ formatYi(appliedThreshold) }}）</span>
          </div>
          <div ref="mainChartEl" class="chart-container main-chart"></div>
        </div>
      </section>

      <section class="section">
        <div class="chart-card">
          <div class="card-header">
            <span class="card-title">{{ data.bucket === 'total' ? '分组净申购' : `${data.bucket_label} 净申购` }}</span>
            <div class="range-switch small" role="group" aria-label="聚合粒度">
              <button
                v-for="option in GRANULARITY_OPTIONS"
                :key="option.key"
                type="button"
                :class="['range-btn', { active: granularity === option.key }]"
                @click="granularity = option.key"
              >{{ option.label }}</button>
            </div>
          </div>
          <div ref="flowChartEl" class="chart-container flow-chart"></div>
        </div>
      </section>

      <section class="section">
        <div class="section-heading">
          <h2 class="section-title">加减仓波段</h2>
          <form class="threshold-form" @submit.prevent="applyThreshold">
            <label for="wave-threshold">摆动阈值（亿元）</label>
            <input id="wave-threshold" v-model.number="thresholdInput" type="number" min="1" step="50" />
            <button type="submit" class="btn-secondary" :disabled="loading">应用</button>
          </form>
        </div>
        <p class="section-note">
          累计净申购从波段起点回撤 / 反弹超过阈值即确认一个拐点；最后一段尚未确认，标为进行中。
        </p>
        <div class="table-wrap">
          <table class="data-table">
            <thead>
              <tr>
                <th>区间</th>
                <th class="num">交易日</th>
                <th>方向</th>
                <th class="num">净申购</th>
                <th class="num">沪深300</th>
                <th v-if="data.bucket === 'total'">主要分组</th>
              </tr>
            </thead>
            <tbody>
              <tr v-for="row in waveRows" :key="row.start_date">
                <td>
                  {{ row.start_date }} → {{ row.end_date }}
                  <span v-if="row.inProgress" class="tag">进行中</span>
                </td>
                <td class="num">{{ row.days }}</td>
                <td :class="signClass(row.change)">{{ row.change >= 0 ? '加仓' : '减仓' }}</td>
                <td :class="['num', signClass(row.change)]">{{ formatYi(row.change, true) }}</td>
                <td :class="['num', signClass(row.benchmarkPct ?? 0)]">{{ formatPct(row.benchmarkPct) }}</td>
                <td v-if="data.bucket === 'total'" class="muted">{{ row.topBuckets }}</td>
              </tr>
              <tr v-if="!waveRows.length">
                <td :colspan="data.bucket === 'total' ? 6 : 5" class="muted">区间内没有观测</td>
              </tr>
            </tbody>
          </table>
        </div>
      </section>

      <section class="section">
        <h2 class="section-title">半年度披露锚点</h2>
        <p class="section-note">
          机构持有市值 = 定期报告的机构持有比例 × 期末总份额 × 期末收盘价；锚点之间按净申购与净值涨跌推算，
          区间内锚点之前的日期不做估算。
        </p>
        <div class="table-wrap">
          <table class="data-table">
            <thead>
              <tr>
                <th>报告期</th>
                <th>对齐交易日</th>
                <th class="num">机构持有市值</th>
                <th class="num">份额市值</th>
                <th class="num">机构占比</th>
              </tr>
            </thead>
            <tbody>
              <tr v-for="anchor in anchorRows" :key="anchor.period_end">
                <td>{{ anchor.period_end }}</td>
                <td>{{ anchor.trade_date }}</td>
                <td class="num">{{ formatYi(anchor.inst_mv) }}</td>
                <td class="num">{{ formatYi(anchor.mv) }}</td>
                <td class="num">{{ anchor.inst_ratio === null ? '—' : `${(anchor.inst_ratio * 100).toFixed(1)}%` }}</td>
              </tr>
              <tr v-if="!anchorRows.length">
                <td colspan="5" class="muted">
                  区间内没有锚点。请到<RouterLink to="/data-management?dataset=etf_holder_structure">数据管理页</RouterLink>同步持有人结构。
                </td>
              </tr>
            </tbody>
          </table>
        </div>
      </section>
    </template>
  </div>
</template>

<script setup lang="ts">
/**
 * 国家队动向（宽基 ETF 资金代理）：累计净申购与加减仓波段、半年度锚点推算的机构持有量、分组日 / 周净申购。
 * 数据只读（/market-data/national-team/holdings），周度聚合在前端按自然周现算。
 */
import { computed, onMounted, ref, watch } from 'vue'
import { RouterLink } from 'vue-router'
import type { EChartsCoreOption } from 'echarts'

import { getErrorMessage } from '../api/client'
import { fetchNationalTeamHoldings } from '../api/market_data'
import { useChart } from '../composables/useChart'
import type { EtfFlowBucket, NationalTeamHoldings, NationalTeamSeriesPoint } from '../types/api'
import { shiftDateCn, todayCn } from '../utils/date'

type RangeKey = '1y' | '3y' | '5y' | 'all'
type Granularity = 'day' | 'week'

const RANGE_OPTIONS: { key: RangeKey; label: string; years: number | null }[] = [
  { key: '1y', label: '1 年', years: 1 },
  { key: '3y', label: '3 年', years: 3 },
  { key: '5y', label: '5 年', years: 5 },
  { key: 'all', label: '全部', years: null },
]
const GRANULARITY_OPTIONS: { key: Granularity; label: string }[] = [
  { key: 'day', label: '日' },
  { key: 'week', label: '周' },
]
/** 分组缺省波段阈值（亿元）：单个分组规模远小于合计，阈值随之缩小 */
const DEFAULT_THRESHOLDS: Record<string, number> = { total: 400, hs300: 200, a500: 100 }
const FALLBACK_THRESHOLD = 50
/** 接口返回前的分组下拉选项 */
const INITIAL_BUCKETS: EtfFlowBucket[] = [{ key: 'total', label: '宽基合计' }]

/** 涨跌语义色（全站绿涨红跌）与图表配色 */
const RISE = '#22c55e'
const FALL = '#ef4444'
const ACCENT = '#3b82f6'
const AMBER = '#d97706'
const PURPLE = '#a855f7'
const TEAL = '#06b6d4'
const REF = '#94a3b8'
const MUTED = '#94a3b8'
const BORDER = '#334155'
/** 分组堆叠柱配色（避开涨跌绿红） */
const BUCKET_COLORS = ['#3b82f6', '#f59e0b', '#a855f7', '#06b6d4', '#ec4899', '#84cc16', '#94a3b8']

const rangeKey = ref<RangeKey>('3y')
const bucket = ref('total')
const granularity = ref<Granularity>('day')
const thresholdInput = ref(DEFAULT_THRESHOLDS.total)
const appliedThreshold = ref(DEFAULT_THRESHOLDS.total)
const loading = ref(true)
const loadError = ref('')
const data = ref<NationalTeamHoldings | null>(null)

const mainChartEl = ref<HTMLElement | null>(null)
const flowChartEl = ref<HTMLElement | null>(null)
const mainChart = useChart(mainChartEl)
const flowChart = useChart(flowChartEl)

const summary = computed(() => data.value?.summary ?? null)
const bucketOptions = computed(() => (data.value?.buckets.length ? data.value.buckets : INITIAL_BUCKETS))
const bucketLabels = computed(() => new Map(bucketOptions.value.map(item => [item.key, item.label])))
const windowStart = computed(() => {
  const years = RANGE_OPTIONS.find(option => option.key === rangeKey.value)?.years
  return years ? shiftDateCn(todayCn(), -Math.round(years * 365.25)) : undefined
})

/** 机构持有估算距峰值的金额与百分比 */
const estFromPeak = computed(() => {
  const s = summary.value
  if (!s || s.est_inst_latest === null || s.est_inst_peak === null || s.est_inst_peak <= 0) return null
  const value = s.est_inst_latest - s.est_inst_peak
  return { value, pct: (value / s.est_inst_peak) * 100 }
})

/** 最近锚点对齐交易日之后的累计净申购（解释估算值与锚点值的差距） */
const flowSinceAnchor = computed(() => {
  const current = data.value
  const anchor = current?.anchors[current.anchors.length - 1]
  if (!current || !anchor || !current.series.length) return null
  const base = current.series.find(point => point.trade_date === anchor.trade_date)
  if (!base) return null
  return current.series[current.series.length - 1].cumulative - base.cumulative
})

/** 波段表：最新在前，附交易日数、沪深300 涨跌与主要贡献分组 */
const waveRows = computed(() => {
  const current = data.value
  if (!current) return []
  const indexByDate = new Map(current.series.map((point, i) => [point.trade_date, i]))
  const last = current.waves.length - 1
  return current.waves
    .map((wave, i) => {
      const startIndex = indexByDate.get(wave.start_date) ?? 0
      const endIndex = indexByDate.get(wave.end_date) ?? startIndex
      const benchmarkPct =
        wave.benchmark_start && wave.benchmark_end ? (wave.benchmark_end / wave.benchmark_start - 1) * 100 : null
      const sign = wave.change >= 0 ? 1 : -1
      const topBuckets = Object.entries(wave.bucket_changes)
        .filter(([, value]) => value * sign > 0)
        .sort((a, b) => Math.abs(b[1]) - Math.abs(a[1]))
        .slice(0, 3)
        .map(([key, value]) => `${bucketLabels.value.get(key) ?? key} ${formatYi(value, true)}`)
        .join(' · ')
      return {
        ...wave,
        days: endIndex - startIndex,
        benchmarkPct,
        topBuckets: topBuckets || '—',
        inProgress: i === last,
      }
    })
    .reverse()
})

const anchorRows = computed(() => [...(data.value?.anchors ?? [])].reverse())

/** 分组净申购按日或自然周聚合；周度以周内最后一个交易日标注 */
const flowBars = computed(() => {
  const series = data.value?.series ?? []
  if (granularity.value === 'day') return series.map(point => ({ label: point.trade_date, flow: point.flow, buckets: point.bucket_flows }))
  const weeks: { key: string; label: string; flow: number; buckets: Record<string, number> }[] = []
  for (const point of series) {
    const key = weekStart(point.trade_date)
    let week = weeks[weeks.length - 1]
    if (!week || week.key !== key) {
      week = { key, label: point.trade_date, flow: 0, buckets: {} }
      weeks.push(week)
    }
    week.label = point.trade_date
    week.flow += point.flow
    for (const [name, value] of Object.entries(point.bucket_flows)) {
      week.buckets[name] = (week.buckets[name] ?? 0) + value
    }
  }
  return weeks
})

/**
 * 日期所在自然周的周一。
 *
 * @param day - YYYY-MM-DD
 * @returns 周一日期 YYYY-MM-DD
 */
function weekStart(day: string): string {
  const date = new Date(`${day}T00:00:00Z`)
  return shiftDateCn(day, -((date.getUTCDay() + 6) % 7))
}

/**
 * 亿元金额展示：≥1 万亿换算为万亿，小额保留 1 位小数。
 *
 * @param value - 亿元
 * @param signed - 是否带正号
 */
function formatYi(value: number, signed = false): string {
  const sign = signed && value > 0 ? '+' : ''
  const abs = Math.abs(value)
  if (abs >= 10000) return `${sign}${(value / 10000).toFixed(2)} 万亿`
  return `${sign}${value.toFixed(abs >= 100 ? 0 : 1)} 亿`
}

function formatYiOrDash(value: number | null): string {
  return value === null ? '—' : formatYi(value, true)
}

function formatPct(value: number | null): string {
  if (value === null) return '—'
  return `${value > 0 ? '+' : ''}${value.toFixed(1)}%`
}

function signClass(value: number): string {
  if (value > 0) return 'text-rise'
  if (value < 0) return 'text-fall'
  return ''
}

/** tooltip：日期 + 每条序列的值（沪深300 为点位，其余为亿元） */
function tooltipHtml(params: unknown): string {
  const list = Array.isArray(params) ? params : [params]
  const rows: string[] = []
  let day = ''
  for (const item of list) {
    if (typeof item !== 'object' || item === null) continue
    const record = item as { seriesName?: string; value?: unknown; marker?: string; axisValueLabel?: string }
    if (!record.seriesName) continue
    const raw = Array.isArray(record.value) ? record.value : [record.axisValueLabel, record.value]
    const [x, y] = raw as [string, number | null]
    if (y === null || y === undefined || Number.isNaN(Number(y))) continue
    day = day || String(x).slice(0, 10)
    const text = record.seriesName === '沪深300' ? Number(y).toFixed(2) : formatYi(Number(y), true)
    rows.push(`${record.marker ?? ''}${record.seriesName}：${text}`)
  }
  return day ? [`<b>${day}</b>`, ...rows].join('<br/>') : ''
}

/** 主图：累计净申购（波段底色）/ 份额市值与机构持有估算（锚点）/ 沪深300，三面板共用时间轴 */
function buildMainOption(current: NationalTeamHoldings): EChartsCoreOption {
  const points: NationalTeamSeriesPoint[] = current.series
  const panelHeights = [190, 190, 120]
  const top = 44
  const gap = 36
  const grids = panelHeights.map((height, i) => ({
    left: 72,
    right: 28,
    top: top + panelHeights.slice(0, i).reduce((sum, h) => sum + h + gap, 0),
    height,
  }))
  const units = ['亿元', '亿元', '点']
  const xAxes = grids.map((_, i) => ({
    type: 'time',
    gridIndex: i,
    axisLine: { lineStyle: { color: BORDER } },
    axisLabel: { color: MUTED, fontSize: 11, show: i === grids.length - 1 },
    axisTick: { show: i === grids.length - 1 },
    splitLine: { show: false },
  }))
  const yAxes = grids.map((_, i) => ({
    type: 'value',
    gridIndex: i,
    scale: i !== 0,
    name: units[i],
    nameTextStyle: { color: MUTED, fontSize: 11, align: 'right' },
    axisLabel: { color: MUTED, fontSize: 11 },
    splitLine: { lineStyle: { color: BORDER, type: 'dashed', opacity: 0.6 } },
  }))
  const line = (name: string, axis: number, values: [string, number | null][], color: string) => ({
    name,
    type: 'line',
    xAxisIndex: axis,
    yAxisIndex: axis,
    data: values,
    symbol: 'none',
    showSymbol: false,
    connectNulls: false,
    lineStyle: { color, width: 2 },
    itemStyle: { color },
  })
  const cumulative = {
    ...line('累计净申购', 0, points.map(p => [p.trade_date, p.cumulative]), ACCENT),
    markArea: {
      silent: true,
      data: current.waves.map(wave => [
        {
          xAxis: wave.start_date,
          itemStyle: { color: wave.change >= 0 ? 'rgba(34,197,94,0.10)' : 'rgba(239,68,68,0.10)' },
        },
        { xAxis: wave.end_date },
      ]),
    },
  }
  const anchors = {
    name: '披露锚点',
    type: 'scatter',
    xAxisIndex: 1,
    yAxisIndex: 1,
    data: current.anchors.map(anchor => [anchor.trade_date, anchor.inst_mv]),
    symbolSize: 9,
    itemStyle: { color: PURPLE, borderColor: '#0f172a', borderWidth: 1 },
  }
  const axisIndexes = grids.map((_, i) => i)
  return {
    backgroundColor: 'transparent',
    animation: false,
    legend: {
      data: ['累计净申购', '份额市值', '机构持有估算', '披露锚点', '沪深300'],
      top: 4,
      textStyle: { color: MUTED, fontSize: 12 },
    },
    axisPointer: { link: [{ xAxisIndex: 'all' }] },
    tooltip: { trigger: 'axis', axisPointer: { type: 'line' }, formatter: tooltipHtml },
    grid: grids,
    xAxis: xAxes,
    yAxis: yAxes,
    dataZoom: [
      { type: 'inside', xAxisIndex: axisIndexes },
      {
        type: 'slider',
        xAxisIndex: axisIndexes,
        bottom: 8,
        height: 18,
        borderColor: BORDER,
        fillerColor: 'rgba(59,130,246,0.1)',
        textStyle: { color: MUTED, fontSize: 10 },
      },
    ],
    series: [
      cumulative,
      line('份额市值', 1, points.map(p => [p.trade_date, p.mv]), TEAL),
      line('机构持有估算', 1, points.map(p => [p.trade_date, p.est_inst]), AMBER),
      anchors,
      line('沪深300', 2, points.map(p => [p.trade_date, p.benchmark_close]), REF),
    ],
  }
}

/** 分组净申购柱图：合计视图按分组堆叠并叠加合计点，单分组视图按正负着色 */
function buildFlowOption(current: NationalTeamHoldings): EChartsCoreOption {
  const bars = flowBars.value
  const labels = bars.map(bar => bar.label)
  const visible = granularity.value === 'day' ? 120 : 60
  const startPct = bars.length > visible ? (1 - visible / bars.length) * 100 : 0
  const bucketKeys = current.bucket === 'total' ? current.buckets.filter(b => b.key !== 'total') : []
  const series: Record<string, unknown>[] = bucketKeys.length
    ? [
        ...bucketKeys.map((item, i) => ({
          name: item.label,
          type: 'bar',
          stack: 'flow',
          data: bars.map(bar => bar.buckets[item.key] ?? 0),
          itemStyle: { color: BUCKET_COLORS[i % BUCKET_COLORS.length] },
          barMaxWidth: 14,
        })),
        {
          name: '合计',
          type: 'line',
          data: bars.map(bar => bar.flow),
          symbol: 'circle',
          symbolSize: 4,
          lineStyle: { opacity: 0 },
          itemStyle: { color: '#f1f5f9' },
          z: 5,
        },
      ]
    : [
        {
          name: current.bucket_label,
          type: 'bar',
          data: bars.map(bar => ({ value: bar.flow, itemStyle: { color: bar.flow >= 0 ? RISE : FALL } })),
          barMaxWidth: 14,
        },
      ]
  return {
    backgroundColor: 'transparent',
    animation: false,
    legend: bucketKeys.length
      ? { top: 4, textStyle: { color: MUTED, fontSize: 12 } }
      : undefined,
    tooltip: {
      trigger: 'axis',
      axisPointer: { type: 'shadow' },
      formatter: (params: unknown) => {
        const list = (Array.isArray(params) ? params : [params]) as {
          seriesName?: string
          value?: number | { value: number }
          marker?: string
          axisValueLabel?: string
        }[]
        const day = list[0]?.axisValueLabel ?? ''
        const rows = list
          .map(item => {
            const value = typeof item.value === 'object' && item.value !== null ? item.value.value : item.value
            return typeof value === 'number' ? `${item.marker ?? ''}${item.seriesName}：${formatYi(value, true)}` : ''
          })
          .filter(Boolean)
        const title = granularity.value === 'week' ? `${day} 所在周` : day
        return [`<b>${title}</b>`, ...rows].join('<br/>')
      },
    },
    grid: { left: 72, right: 28, top: bucketKeys.length ? 64 : 36, bottom: 64 },
    xAxis: {
      type: 'category',
      data: labels,
      axisLine: { lineStyle: { color: BORDER } },
      axisLabel: { color: MUTED, fontSize: 11 },
    },
    yAxis: {
      type: 'value',
      name: '亿元',
      nameTextStyle: { color: MUTED, fontSize: 11, align: 'right' },
      axisLabel: { color: MUTED, fontSize: 11 },
      splitLine: { lineStyle: { color: BORDER, type: 'dashed', opacity: 0.6 } },
    },
    dataZoom: [
      { type: 'inside', start: startPct, end: 100 },
      {
        type: 'slider',
        start: startPct,
        end: 100,
        bottom: 8,
        height: 18,
        borderColor: BORDER,
        fillerColor: 'rgba(59,130,246,0.1)',
        textStyle: { color: MUTED, fontSize: 10 },
      },
    ],
    series,
  }
}

async function loadData(): Promise<void> {
  loading.value = true
  loadError.value = ''
  try {
    data.value = await fetchNationalTeamHoldings({
      start: windowStart.value,
      bucket: bucket.value,
      threshold: appliedThreshold.value,
    })
  } catch (error) {
    loadError.value = `国家队动向加载失败：${getErrorMessage(error, '网络错误')}`
  } finally {
    loading.value = false
  }
}

function setRange(key: RangeKey): void {
  if (rangeKey.value === key) return
  rangeKey.value = key
  void loadData()
}

function onBucketChange(): void {
  const threshold = DEFAULT_THRESHOLDS[bucket.value] ?? FALLBACK_THRESHOLD
  thresholdInput.value = threshold
  appliedThreshold.value = threshold
  void loadData()
}

function applyThreshold(): void {
  const value = Number(thresholdInput.value)
  if (!Number.isFinite(value) || value <= 0) {
    thresholdInput.value = appliedThreshold.value
    return
  }
  appliedThreshold.value = value
  void loadData()
}

watch(
  [data, mainChartEl],
  () => {
    if (data.value?.summary && mainChartEl.value) void mainChart.render(buildMainOption(data.value))
  },
  { flush: 'post' },
)
watch(
  [data, flowBars, flowChartEl],
  () => {
    if (data.value?.summary && flowChartEl.value) void flowChart.render(buildFlowOption(data.value))
  },
  { flush: 'post' },
)

onMounted(loadData)
</script>

<style scoped>
.page { display: flex; flex-direction: column; gap: 24px; }
.page-header { display: flex; align-items: flex-start; justify-content: space-between; gap: 16px; }
.page-title { font-size: 22px; font-weight: 700; }
.page-subtitle { margin-top: 4px; font-size: 13px; color: var(--text-muted); max-width: 860px; line-height: 1.6; }
.header-actions { display: flex; align-items: center; gap: 12px; flex-shrink: 0; }
.bucket-select {
  background: var(--surface); color: var(--text);
  border: 1px solid var(--border); border-radius: var(--radius-sm);
  padding: 7px 10px; font-size: 13px;
}
.range-switch { display: flex; border: 1px solid var(--border); border-radius: var(--radius-sm); overflow: hidden; }
.range-btn {
  background: var(--surface); color: var(--text-muted); border: none;
  padding: 7px 12px; font-size: 13px; cursor: pointer;
}
.range-switch.small .range-btn { padding: 4px 10px; font-size: 12px; }
.range-btn + .range-btn { border-left: 1px solid var(--border); }
.range-btn.active { background: var(--surface-2); color: var(--text); font-weight: 600; }
.load-error {
  display: flex; align-items: center; gap: 12px;
  padding: 14px 16px; border-radius: var(--radius-sm);
  background: rgba(239,68,68,0.1); border: 1px solid rgba(239,68,68,0.3); color: var(--danger); font-size: 13px;
}
.empty-state {
  padding: 40px; text-align: center; color: var(--text-muted); font-size: 13px;
  background: var(--surface); border: 1px solid var(--border); border-radius: var(--radius);
}
.btn-secondary {
  background: var(--surface); color: var(--text);
  border: 1px solid var(--border); border-radius: var(--radius-sm);
  padding: 8px 14px; font-size: 13px; font-weight: 500; cursor: pointer;
  transition: background 0.15s, border-color 0.15s;
}
.btn-secondary:hover { background: var(--surface-2); border-color: var(--accent); }
.btn-secondary:disabled { opacity: 0.6; cursor: default; }
.loading { padding: 60px; text-align: center; color: var(--text-muted); }

.section { display: flex; flex-direction: column; gap: 12px; }
.section-title { font-size: 16px; font-weight: 600; }
.section-heading { display: flex; align-items: center; justify-content: space-between; gap: 16px; flex-wrap: wrap; }
.section-note { font-size: 12px; color: var(--text-muted); line-height: 1.6; }
.tile-grid { display: grid; grid-template-columns: repeat(auto-fill, minmax(220px, 1fr)); gap: 12px; }
.tile {
  background: var(--surface); border: 1px solid var(--border); border-radius: var(--radius);
  padding: 12px 14px; display: flex; flex-direction: column; gap: 4px;
}
.tile-label { font-size: 12px; color: var(--text-muted); }
.tile-value { font-size: 22px; font-weight: 700; font-variant-numeric: tabular-nums; }
.tile-meta { font-size: 12px; color: var(--text-muted); font-variant-numeric: tabular-nums; }

.chart-card { background: var(--surface); border: 1px solid var(--border); border-radius: var(--radius); overflow: hidden; }
.card-header {
  display: flex; align-items: center; gap: 10px;
  padding: 12px 18px; border-bottom: 1px solid var(--border);
}
.card-title { font-size: 14px; font-weight: 600; }
.card-note { margin-left: auto; font-size: 12px; color: var(--text-muted); }
.card-header .range-switch { margin-left: auto; }
.chart-container { width: 100%; padding: 8px; }
.main-chart { height: 680px; }
.flow-chart { height: 360px; }

.threshold-form { display: flex; align-items: center; gap: 8px; font-size: 13px; color: var(--text-muted); }
.threshold-form input {
  width: 96px; background: var(--surface); color: var(--text);
  border: 1px solid var(--border); border-radius: var(--radius-sm); padding: 6px 8px; font-size: 13px;
}
.table-wrap { overflow-x: auto; background: var(--surface); border: 1px solid var(--border); border-radius: var(--radius); }
.data-table { width: 100%; border-collapse: collapse; font-size: 13px; font-variant-numeric: tabular-nums; }
.data-table th, .data-table td { padding: 9px 14px; border-bottom: 1px solid var(--border); text-align: left; white-space: nowrap; }
.data-table th { font-size: 12px; font-weight: 500; color: var(--text-muted); background: var(--surface-2); }
.data-table tr:last-child td { border-bottom: none; }
.data-table .num { text-align: right; }
.muted { color: var(--text-muted); }
.tag {
  margin-left: 6px; padding: 1px 6px; border-radius: 10px;
  font-size: 11px; color: var(--accent); background: rgba(59,130,246,0.12);
}
.text-rise { color: var(--rise); }
.text-fall { color: var(--fall); }
@media (max-width: 900px) {
  .page-header { flex-direction: column; }
  .header-actions { flex-wrap: wrap; }
}
</style>
