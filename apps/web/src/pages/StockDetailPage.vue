<template>
  <div class="page">
    <div v-if="loading" class="loading">加载中...</div>
    <div v-else-if="detailError" class="error-state">
      <RouterLink to="/stocks" class="back-link">← 返回个股数据列表</RouterLink>
      <p>{{ detailError }}</p>
      <button class="retry-btn" @click="init">重试</button>
    </div>
    <template v-else-if="detail">
      <div class="page-header">
        <div class="header-main">
          <RouterLink to="/stocks" class="back-link">← 返回个股数据列表</RouterLink>
          <h1 class="page-title">{{ detail.name_cn || stockCode }}</h1>
          <span class="code-badge">{{ detail.ts_code ?? stockCode }}</span>
          <span v-if="!detail.is_active" class="delist-tag">已退市 {{ detail.delist_date ?? '' }}</span>
          <RouterLink
            v-if="detail.industry_code"
            :to="`/industries/${detail.industry_code}`"
            class="meta-link"
          >{{ detail.industry_name ?? detail.industry_code }}</RouterLink>
          <span class="meta">上市 {{ detail.ipo_date ?? '—' }}</span>
          <span v-if="detail.market" class="meta">{{ detail.market }}</span>
        </div>
        <div class="stat-row">
          <div class="stat-item">
            <span class="stat-label">最新收盘（不复权）</span>
            <span class="stat-value">{{ fmt(detail.close_price) }}</span>
            <span class="stat-sub" :class="pctClass(detail.change_pct)">{{ formatPct(detail.change_pct) }}</span>
          </div>
          <div class="stat-item">
            <span class="stat-label">PE(TTM)</span>
            <span class="stat-value">{{ fmt(detail.pe_ttm) }}</span>
          </div>
          <div class="stat-item">
            <span class="stat-label">PB</span>
            <span class="stat-value">{{ fmt(detail.pb) }}</span>
          </div>
          <div class="stat-item">
            <span class="stat-label">股息率(TTM)</span>
            <span class="stat-value">{{ detail.dv_ttm == null ? '—' : `${detail.dv_ttm.toFixed(2)}%` }}</span>
          </div>
          <div class="stat-item">
            <span class="stat-label">总市值 / 流通市值</span>
            <span class="stat-value">{{ formatMv(detail.total_mv) }}</span>
            <span class="stat-sub">流通 {{ formatMv(detail.circ_mv) }}</span>
          </div>
          <div class="stat-item">
            <span class="stat-label">换手率</span>
            <span class="stat-value">{{ detail.turnover_rate == null ? '—' : `${detail.turnover_rate.toFixed(2)}%` }}</span>
          </div>
          <div class="stat-item">
            <span class="stat-label">数据截止</span>
            <span class="stat-value mono">{{ detail.bar_date ?? '—' }}</span>
            <span v-if="isStale" class="stat-sub warn">早于前一交易日 {{ previousTradingDay }}</span>
            <span v-else-if="detail.basic_date && detail.basic_date !== detail.bar_date" class="stat-sub">
              指标日期 {{ detail.basic_date }}
            </span>
          </div>
        </div>
      </div>

      <div class="chart-card">
        <div class="card-header">
          <span class="card-title">K 线图</span>
          <span v-if="rangeError" class="range-error">{{ rangeError }}</span>
          <div class="range-controls">
            <button
              v-for="mode in adjustModes"
              :key="mode.value"
              class="range-btn"
              :class="{ active: adjust === mode.value }"
              @click="setAdjust(mode.value)"
            >
              {{ mode.label }}
            </button>
            <span class="range-sep">|</span>
            <button
              v-for="preset in rangePresets"
              :key="preset.label"
              class="range-btn"
              :class="{ active: activePreset === preset.label }"
              @click="applyPreset(preset)"
            >
              {{ preset.label }}
            </button>
            <span class="range-sep">|</span>
            <input
              v-model="startDate"
              type="date"
              class="date-input"
              :min="dateRange.min_date ?? undefined"
              :max="dateRange.max_date ?? undefined"
            />
            <span class="range-tilde">~</span>
            <input
              v-model="endDate"
              type="date"
              class="date-input"
              :min="dateRange.min_date ?? undefined"
              :max="dateRange.max_date ?? undefined"
            />
            <button class="range-btn" @click="applyCustomRange">查询</button>
          </div>
        </div>
        <div v-if="barsError && bars.length > 0" class="inline-error">
          本次加载失败，仍显示上一次数据
          <button class="retry-btn" @click="loadBars()">重试</button>
        </div>
        <div v-if="barsLoading && bars.length === 0" class="chart-placeholder">加载中...</div>
        <div v-else-if="barsError && bars.length === 0" class="chart-placeholder">
          行情数据加载失败
          <button class="retry-btn" @click="loadBars()">重试</button>
        </div>
        <div v-else-if="bars.length === 0" class="chart-placeholder">
          该区间暂无日线数据（可在数据管理页对 stock_daily_close 执行补全）
        </div>
        <div v-else ref="klineEl" class="chart-container"></div>
        <div class="card-note">
          前复权以最新复权因子为基准；均线 MA5/20/60 按当前复权口径的收盘价计算，区间起点前的数据不参与计算。
        </div>
      </div>

      <div class="chart-card">
        <div class="card-header">
          <span class="card-title">估值与交易指标</span>
          <div class="range-controls">
            <button
              v-for="metric in valuationMetrics"
              :key="metric.value"
              class="range-btn"
              :class="{ active: valuationMetric === metric.value }"
              @click="valuationMetric = metric.value"
            >
              {{ metric.label }}
            </button>
          </div>
        </div>
        <div v-if="valuationLoading && valuation.length === 0" class="chart-placeholder">加载中...</div>
        <div v-else-if="valuationError" class="chart-placeholder">
          估值数据加载失败
          <button class="retry-btn" @click="loadValuation()">重试</button>
        </div>
        <div v-else-if="valuation.length === 0" class="chart-placeholder">
          该区间暂无每日指标数据（stock_daily_basic）
        </div>
        <div v-else ref="valuationEl" class="chart-container small"></div>
      </div>

      <div class="chart-card">
        <div class="card-header">
          <span class="card-title">资金流向（净流入，万元）</span>
        </div>
        <div v-if="moneyflowLoading && moneyflow.length === 0" class="chart-placeholder">加载中...</div>
        <div v-else-if="moneyflowError" class="chart-placeholder">
          资金流向加载失败
          <button class="retry-btn" @click="loadMoneyflow()">重试</button>
        </div>
        <div v-else-if="moneyflow.length === 0" class="chart-placeholder">
          该区间暂无资金流向数据（stock_moneyflow）
        </div>
        <div v-else ref="moneyflowEl" class="chart-container small"></div>
      </div>

      <div class="chart-card">
        <div class="card-header">
          <span class="card-title">数据覆盖</span>
        </div>
        <div class="quality-grid">
          <div v-for="item in detail.datasets" :key="item.dataset_key" class="quality-block">
            <div class="quality-block-title">
              <span>{{ datasetLabel(item.dataset_key) }}</span>
              <span class="health-badge" :class="healthClass(item.health?.health_status ?? 'unknown')">
                {{ healthLabel(item.health?.health_status ?? 'unknown') }}
              </span>
            </div>
            <template v-if="item.health">
              <div class="quality-row">
                <span>覆盖范围</span>
                <span class="mono">{{ rangeText(item.health.earliest_date, item.health.latest_date) }}</span>
              </div>
              <div class="quality-row">
                <span>记录数</span>
                <span class="mono">{{ item.health.record_count }}</span>
              </div>
              <div class="quality-row">
                <span>缺口 / 字段异常</span>
                <span
                  class="mono"
                  :class="item.health.missing_count + item.health.invalid_count > 0 ? 'text-warn' : 'text-ok'"
                >
                  {{ item.health.missing_count }} / {{ item.health.invalid_count }}
                </span>
              </div>
              <div class="quality-row">
                <span>最近检查</span>
                <span class="mono">{{ formatCnTime(item.health.last_checked_at) }}</span>
              </div>
            </template>
            <div v-else class="quality-sub">暂无健康快照</div>
            <RouterLink
              :to="{ path: '/data-management', query: { dataset: item.dataset_key, partition: stockCode } }"
              class="btn-mini"
            >数据维护</RouterLink>
          </div>
        </div>
        <div class="card-note">
          口径与「数据管理」页同源（data_health_snapshot 健康快照）；补齐缺口或修复异常请在数据管理页发起。
        </div>
      </div>
    </template>
  </div>
</template>

<script setup lang="ts">
/**
 * 个股详情页。
 *
 * 展示个股元数据与最新指标、K 线（前复权/不复权）与均线、估值与交易指标历史、
 * 资金净流入以及各数据集健康快照。个股只作为研究输入展示，不给出任何交易信号；
 * 所有请求只读，缺数据时提示到数据管理页维护。
 */

import { computed, onMounted, ref, watch } from 'vue'
import { RouterLink } from 'vue-router'

import { fetchPreviousTradingDay } from '../api/market_data'
import {
  fetchStockDailyBars,
  fetchStockDateRange,
  fetchStockDetail,
  fetchStockMoneyflow,
  fetchStockValuation,
  type StockSeriesQuery,
} from '../api/stocks'
import { useChart } from '../composables/useChart'
import type {
  DailyBar,
  DateRange,
  StockAdjustMode,
  StockDetail,
  StockMoneyflowPoint,
  StockValuationPoint,
} from '../types/api'
import { formatCnTime, shiftDateCn, todayCn } from '../utils/date'
import { barTooltipLines, formatVolume } from '../utils/indicatorSeries'

const props = defineProps<{ stockCode: string }>()

type ValuationMetric = 'pe_pb' | 'mv' | 'turnover'

const detail = ref<StockDetail | null>(null)
const detailError = ref('')
const loading = ref(true)
const previousTradingDay = ref<string | null>(null)
const dateRange = ref<DateRange>({ min_date: null, max_date: null })

const bars = ref<DailyBar[]>([])
const barsLoading = ref(false)
const barsError = ref(false)
const valuation = ref<StockValuationPoint[]>([])
const valuationLoading = ref(false)
const valuationError = ref(false)
const moneyflow = ref<StockMoneyflowPoint[]>([])
const moneyflowLoading = ref(false)
const moneyflowError = ref(false)

const adjust = ref<StockAdjustMode>('qfq')
const startDate = ref('')
const endDate = ref('')
const activePreset = ref('近1年')
const rangeError = ref('')
const valuationMetric = ref<ValuationMetric>('pe_pb')

const klineEl = ref<HTMLElement | null>(null)
const valuationEl = ref<HTMLElement | null>(null)
const moneyflowEl = ref<HTMLElement | null>(null)
const klineChart = useChart(klineEl)
const valuationChart = useChart(valuationEl)
const moneyflowChart = useChart(moneyflowEl)

const adjustModes: { value: StockAdjustMode; label: string }[] = [
  { value: 'qfq', label: '前复权' },
  { value: 'none', label: '不复权' },
]

/** 快捷区间（自然日）；days 为 0 表示库内全部日线 */
const rangePresets = [
  { label: '近3月', days: 90 },
  { label: '近6月', days: 180 },
  { label: '近1年', days: 365 },
  { label: '近3年', days: 1095 },
  { label: '全部', days: 0 },
]

const valuationMetrics: { value: ValuationMetric; label: string }[] = [
  { value: 'pe_pb', label: 'PE / PB' },
  { value: 'mv', label: '市值' },
  { value: 'turnover', label: '换手率' },
]

const DATASET_LABELS: Record<string, string> = {
  stock_daily_close: '日线行情',
  stock_daily_basic: '每日指标',
  stock_moneyflow: '资金流向',
}

const AXIS_STYLE = {
  axisLine: { lineStyle: { color: '#334155' } },
  axisLabel: { color: '#94a3b8', fontSize: 11 },
}
const SPLIT_LINE = { lineStyle: { color: '#334155', type: 'dashed' } }
const TOOLTIP_STYLE = {
  backgroundColor: '#1e293b',
  borderColor: '#334155',
  textStyle: { color: '#f1f5f9', fontSize: 12 },
}

/** 最新日线早于前一交易日时提示数据未更新 */
const isStale = computed(() => {
  const barDate = detail.value?.bar_date
  return Boolean(barDate && previousTradingDay.value && barDate < previousTradingDay.value)
})

function fmt(value: number | null | undefined, digits = 2): string {
  return value == null ? '—' : value.toFixed(digits)
}

function formatPct(pct: number | null | undefined): string {
  if (pct == null) return '—'
  return (pct >= 0 ? '+' : '') + pct.toFixed(2) + '%'
}

function pctClass(pct: number | null | undefined): string {
  if (pct == null) return ''
  return pct >= 0 ? 'rise' : 'fall'
}

/** 市值（万元）格式化为亿元 */
function formatMv(value: number | null | undefined): string {
  return value == null ? '—' : `${(value / 1e4).toFixed(2)} 亿`
}

function rangeText(start: string | null, end: string | null): string {
  return start && end ? `${start} ~ ${end}` : '—'
}

function datasetLabel(key: string): string {
  return DATASET_LABELS[key] ?? key
}

/** 健康状态中文标签（与后端 health_status 取值对齐） */
function healthLabel(status: string): string {
  const labels: Record<string, string> = {
    healthy: '正常',
    warning: '需关注',
    error: '异常',
    unknown: '尚未检查',
    unsupported: '上游不支持',
  }
  return labels[status] ?? status
}

function healthClass(status: string): string {
  if (status === 'healthy') return 'health-ok'
  if (status === 'warning') return 'health-warn'
  if (status === 'error') return 'health-error'
  return 'health-unknown'
}

function errorMessage(err: unknown): string {
  const status = (err as { response?: { status?: number } })?.response?.status
  if (status === 404) return `股票 ${props.stockCode} 不在个股目录中`
  return '个股详情加载失败'
}

/** 当前区间查询参数；未设定起止日期时按最近 2000 条取数 */
function currentQuery(): StockSeriesQuery {
  if (startDate.value && endDate.value) return { startDate: startDate.value, endDate: endDate.value }
  return { limit: 2000 }
}

async function loadBars(): Promise<void> {
  barsLoading.value = true
  barsError.value = false
  try {
    bars.value = await fetchStockDailyBars(props.stockCode, currentQuery(), adjust.value)
  } catch {
    barsError.value = true
  } finally {
    barsLoading.value = false
  }
}

async function loadValuation(): Promise<void> {
  valuationLoading.value = true
  valuationError.value = false
  try {
    valuation.value = await fetchStockValuation(props.stockCode, currentQuery())
  } catch {
    valuationError.value = true
  } finally {
    valuationLoading.value = false
  }
}

async function loadMoneyflow(): Promise<void> {
  moneyflowLoading.value = true
  moneyflowError.value = false
  try {
    moneyflow.value = await fetchStockMoneyflow(props.stockCode, currentQuery())
  } catch {
    moneyflowError.value = true
  } finally {
    moneyflowLoading.value = false
  }
}

function loadSeries(): void {
  void loadBars()
  void loadValuation()
  void loadMoneyflow()
}

function setAdjust(mode: StockAdjustMode): void {
  if (adjust.value === mode) return
  adjust.value = mode
  void loadBars()
}

function applyPreset(preset: { label: string; days: number }): void {
  activePreset.value = preset.label
  rangeError.value = ''
  if (preset.days > 0) {
    // 业务日期统一按北京时间计算
    const end = todayCn()
    startDate.value = shiftDateCn(end, -preset.days)
    endDate.value = end
  } else {
    startDate.value = dateRange.value.min_date ?? ''
    endDate.value = dateRange.value.max_date ?? ''
  }
  loadSeries()
}

function applyCustomRange(): void {
  rangeError.value = ''
  if (startDate.value && endDate.value && startDate.value > endDate.value) {
    rangeError.value = '起始日期不能晚于结束日期'
    return
  }
  activePreset.value = ''
  loadSeries()
}

/** 简单移动平均；窗口内任一收盘缺失时该点留空 */
function movingAverage(values: (number | null)[], window: number): (number | string)[] {
  return values.map((_, idx) => {
    if (idx + 1 < window) return '-'
    const slice = values.slice(idx + 1 - window, idx + 1)
    if (slice.some((v) => v == null)) return '-'
    const sum = (slice as number[]).reduce((acc, v) => acc + v, 0)
    return Number((sum / window).toFixed(3))
  })
}

async function renderKline(): Promise<void> {
  if (!klineEl.value || bars.value.length === 0) return
  const data = bars.value
  const dates = data.map((b) => b.trade_date)
  const closes = data.map((b) => b.close_price)
  // OHLC 任一缺失时该日留空（'-'），不能按 0 绘制
  const candles = data.map((b) =>
    b.open_price == null || b.close_price == null || b.low_price == null || b.high_price == null
      ? ['-', '-', '-', '-']
      : [b.open_price, b.close_price, b.low_price, b.high_price],
  )
  const volumes = data.map((b) => ({
    value: b.volume ?? '-',
    itemStyle: {
      color:
        b.close_price != null && b.open_price != null && b.close_price < b.open_price
          ? 'rgba(239,68,68,0.45)'
          : 'rgba(34,197,94,0.45)',
    },
  }))
  const maSeries = [
    { name: 'MA5', window: 5, color: '#f59e0b' },
    { name: 'MA20', window: 20, color: '#3b82f6' },
    { name: 'MA60', window: 60, color: '#a855f7' },
  ].map((ma) => ({
    name: ma.name,
    type: 'line',
    xAxisIndex: 0,
    yAxisIndex: 0,
    data: movingAverage(closes, ma.window),
    showSymbol: false,
    lineStyle: { width: 1, color: ma.color },
    itemStyle: { color: ma.color },
  }))
  await klineChart.render(
    {
      backgroundColor: 'transparent',
      tooltip: {
        trigger: 'axis',
        axisPointer: { type: 'cross' },
        ...TOOLTIP_STYLE,
        formatter: (params: unknown) => {
          const list = params as { dataIndex: number; seriesName: string; value: unknown }[]
          if (!list.length) return ''
          const bar = data[list[0].dataIndex]
          const maLines = list
            .filter((p) => p.seriesName.startsWith('MA') && typeof p.value === 'number')
            .map((p) => `${p.seriesName}: ${(p.value as number).toFixed(2)}`)
          const volumeLine = `成交量 ${formatVolume(bar.volume)} 手`
          return [bar.trade_date, ...barTooltipLines(bar), volumeLine, ...maLines].join('<br/>')
        },
      },
      legend: { data: ['K线', 'MA5', 'MA20', 'MA60', '成交量'], textStyle: { color: '#94a3b8' }, top: 4 },
      grid: [
        { left: 60, right: 20, top: 40, bottom: 140 },
        { left: 60, right: 20, top: '74%', bottom: 60 },
      ],
      xAxis: [
        { type: 'category', data: dates, ...AXIS_STYLE, gridIndex: 0 },
        { type: 'category', data: dates, ...AXIS_STYLE, axisLabel: { show: false }, gridIndex: 1 },
      ],
      yAxis: [
        { scale: true, splitLine: SPLIT_LINE, axisLabel: AXIS_STYLE.axisLabel, gridIndex: 0 },
        { scale: true, splitNumber: 3, splitLine: { show: false }, axisLabel: { show: false }, gridIndex: 1 },
      ],
      dataZoom: [
        { type: 'inside', xAxisIndex: [0, 1], start: 0, end: 100 },
        {
          type: 'slider',
          xAxisIndex: [0, 1],
          bottom: 10,
          height: 30,
          borderColor: '#334155',
          fillerColor: 'rgba(59,130,246,0.1)',
          handleStyle: { color: '#3b82f6' },
          textStyle: { color: '#94a3b8' },
        },
      ],
      series: [
        {
          name: 'K线',
          type: 'candlestick',
          xAxisIndex: 0,
          yAxisIndex: 0,
          data: candles,
          itemStyle: { color: '#22c55e', color0: '#ef4444', borderColor: '#22c55e', borderColor0: '#ef4444' },
        },
        ...maSeries,
        { name: '成交量', type: 'bar', xAxisIndex: 1, yAxisIndex: 1, data: volumes },
      ],
    },
    { notMerge: true },
  )
}

/** 估值图的序列定义：PE/PB 双轴，市值折算为亿元，换手率单位 % */
function valuationSeries(): { names: string[]; series: Record<string, unknown>[]; dualAxis: boolean } {
  const rows = valuation.value
  const line = (name: string, values: (number | null)[], yAxisIndex = 0) => ({
    name,
    type: 'line',
    yAxisIndex,
    showSymbol: false,
    connectNulls: false,
    data: values.map((v) => (v == null ? '-' : v)),
  })
  if (valuationMetric.value === 'mv') {
    const toYi = (v: number | null) => (v == null ? null : Number((v / 1e4).toFixed(2)))
    return {
      names: ['总市值(亿)', '流通市值(亿)'],
      series: [
        line('总市值(亿)', rows.map((r) => toYi(r.total_mv))),
        line('流通市值(亿)', rows.map((r) => toYi(r.circ_mv))),
      ],
      dualAxis: false,
    }
  }
  if (valuationMetric.value === 'turnover') {
    return {
      names: ['换手率(%)'],
      series: [line('换手率(%)', rows.map((r) => r.turnover_rate))],
      dualAxis: false,
    }
  }
  return {
    names: ['PE(TTM)', 'PB'],
    series: [line('PE(TTM)', rows.map((r) => r.pe_ttm)), line('PB', rows.map((r) => r.pb), 1)],
    dualAxis: true,
  }
}

async function renderValuation(): Promise<void> {
  if (!valuationEl.value || valuation.value.length === 0) return
  const { names, series, dualAxis } = valuationSeries()
  const yAxis: Record<string, unknown>[] = [{ scale: true, splitLine: SPLIT_LINE, axisLabel: AXIS_STYLE.axisLabel }]
  if (dualAxis) yAxis.push({ scale: true, splitLine: { show: false }, axisLabel: AXIS_STYLE.axisLabel })
  await valuationChart.render(
    {
      backgroundColor: 'transparent',
      tooltip: { trigger: 'axis', ...TOOLTIP_STYLE },
      legend: { data: names, textStyle: { color: '#94a3b8' }, top: 4 },
      grid: { left: 60, right: dualAxis ? 60 : 20, top: 40, bottom: 60 },
      xAxis: { type: 'category', data: valuation.value.map((r) => r.trade_date), ...AXIS_STYLE },
      yAxis,
      dataZoom: [{ type: 'inside' }, { type: 'slider', bottom: 8, height: 22, textStyle: { color: '#94a3b8' } }],
      series,
    },
    { notMerge: true },
  )
}

async function renderMoneyflow(): Promise<void> {
  if (!moneyflowEl.value || moneyflow.value.length === 0) return
  const rows = moneyflow.value
  const bar = (name: string, values: (number | null)[], color: string) => ({
    name,
    type: 'bar',
    stack: 'net',
    itemStyle: { color },
    data: values.map((v) => (v == null ? '-' : Number(v.toFixed(2)))),
  })
  await moneyflowChart.render(
    {
      backgroundColor: 'transparent',
      tooltip: { trigger: 'axis', ...TOOLTIP_STYLE },
      legend: {
        data: ['小单', '中单', '大单', '特大单', '合计净流入'],
        textStyle: { color: '#94a3b8' },
        top: 4,
      },
      grid: { left: 70, right: 20, top: 40, bottom: 60 },
      xAxis: { type: 'category', data: rows.map((r) => r.trade_date), ...AXIS_STYLE },
      yAxis: { scale: true, splitLine: SPLIT_LINE, axisLabel: AXIS_STYLE.axisLabel },
      dataZoom: [{ type: 'inside' }, { type: 'slider', bottom: 8, height: 22, textStyle: { color: '#94a3b8' } }],
      series: [
        bar('小单', rows.map((r) => r.net_sm_amount), '#94a3b8'),
        bar('中单', rows.map((r) => r.net_md_amount), '#60a5fa'),
        bar('大单', rows.map((r) => r.net_lg_amount), '#f59e0b'),
        bar('特大单', rows.map((r) => r.net_elg_amount), '#f43f5e'),
        {
          name: '合计净流入',
          type: 'line',
          showSymbol: false,
          lineStyle: { width: 1.5, color: '#e2e8f0' },
          itemStyle: { color: '#e2e8f0' },
          data: rows.map((r) => (r.net_mf_amount == null ? '-' : r.net_mf_amount)),
        },
      ],
    },
    { notMerge: true },
  )
}

watch([bars, klineEl], () => {
  if (!barsLoading.value) void renderKline()
}, { flush: 'post' })
watch([valuation, valuationEl, valuationMetric], () => {
  if (!valuationLoading.value) void renderValuation()
}, { flush: 'post' })
watch([moneyflow, moneyflowEl], () => {
  if (!moneyflowLoading.value) void renderMoneyflow()
}, { flush: 'post' })

async function init(): Promise<void> {
  loading.value = true
  detailError.value = ''
  try {
    const [stock, range] = await Promise.all([
      fetchStockDetail(props.stockCode),
      fetchStockDateRange(props.stockCode),
    ])
    detail.value = stock
    dateRange.value = range
  } catch (err) {
    detailError.value = errorMessage(err)
    loading.value = false
    return
  }
  // 新鲜度只是提示，失败时不影响页面
  fetchPreviousTradingDay()
    .then((day) => { previousTradingDay.value = day })
    .catch(() => { previousTradingDay.value = null })
  loading.value = false
  const preset = rangePresets.find((p) => p.label === activePreset.value) ?? rangePresets[2]
  applyPreset(preset)
}

watch(() => props.stockCode, () => void init())
onMounted(() => void init())
</script>

<style scoped>
.page {
  display: flex;
  flex-direction: column;
  gap: 18px;
}
.page-header {
  display: flex;
  flex-direction: column;
  gap: 12px;
}
.header-main {
  display: flex;
  align-items: center;
  gap: 10px;
  flex-wrap: wrap;
}
.back-link {
  color: var(--text-muted);
  font-size: 13px;
  text-decoration: none;
}
.back-link:hover,
.meta-link:hover {
  color: var(--accent);
}
.page-title {
  font-size: 22px;
  font-weight: 700;
}
.code-badge {
  font-size: 12px;
  background: rgba(59, 130, 246, 0.15);
  color: var(--accent);
  padding: 3px 10px;
  border-radius: 20px;
  font-family: var(--font-mono);
}
.delist-tag {
  font-size: 12px;
  background: rgba(248, 113, 113, 0.12);
  color: #f87171;
  padding: 2px 8px;
  border-radius: 20px;
}
.meta,
.meta-link {
  font-size: 13px;
  color: var(--text-muted);
  text-decoration: none;
}
.stat-row {
  display: flex;
  gap: 34px;
  flex-wrap: wrap;
}
.stat-item {
  display: flex;
  flex-direction: column;
  gap: 4px;
}
.stat-label {
  font-size: 12px;
  color: var(--text-muted);
}
.stat-value {
  font-size: 20px;
  font-weight: 700;
  font-family: var(--font-mono);
}
.stat-sub {
  font-size: 12px;
  color: var(--text-muted);
}
.stat-sub.rise {
  color: var(--success, #22c55e);
}
.stat-sub.fall {
  color: var(--danger, #ef4444);
}
.stat-sub.warn {
  color: #fbbf24;
}
.chart-card {
  background: var(--surface);
  border: 1px solid var(--border);
  border-radius: var(--radius);
  padding: 16px;
}
.card-header {
  display: flex;
  align-items: center;
  justify-content: space-between;
  margin-bottom: 12px;
  flex-wrap: wrap;
  gap: 8px;
}
.card-title {
  font-weight: 600;
  font-size: 15px;
}
.card-note {
  margin-top: 10px;
  font-size: 12px;
  color: var(--text-muted);
  line-height: 1.6;
}
.range-controls {
  display: flex;
  align-items: center;
  gap: 4px;
  flex-wrap: wrap;
}
.range-btn {
  background: transparent;
  color: var(--text-muted);
  border: 1px solid transparent;
  padding: 4px 9px;
  font-size: 12px;
  cursor: pointer;
  border-radius: 4px;
}
.range-btn.active {
  background: rgba(59, 130, 246, 0.15);
  color: var(--accent);
}
.range-sep {
  color: var(--border);
  margin: 0 4px;
}
.date-input {
  background: var(--surface-2, rgba(255, 255, 255, 0.05));
  border: 1px solid var(--border);
  color: var(--text);
  border-radius: 4px;
  padding: 3px 6px;
  font-size: 12px;
}
.range-error {
  color: var(--danger, #ef4444);
  font-size: 12px;
}
.chart-placeholder {
  padding: 70px 0;
  text-align: center;
  color: var(--text-muted);
  font-size: 13px;
}
.chart-container {
  height: 560px;
  width: 100%;
}
.chart-container.small {
  height: 340px;
}
.inline-error {
  color: var(--danger, #ef4444);
  font-size: 12px;
  margin-bottom: 8px;
}
.retry-btn {
  margin-left: 10px;
  border: 1px solid var(--border);
  background: transparent;
  color: var(--accent);
  border-radius: 4px;
  padding: 2px 10px;
  cursor: pointer;
}
.quality-grid {
  display: grid;
  grid-template-columns: repeat(auto-fit, minmax(260px, 1fr));
  gap: 14px;
}
.quality-block {
  border: 1px solid var(--border);
  border-radius: var(--radius-sm);
  padding: 10px 12px;
  display: flex;
  flex-direction: column;
  gap: 2px;
}
.quality-block-title {
  display: flex;
  align-items: center;
  justify-content: space-between;
  gap: 8px;
  font-size: 12px;
  color: var(--text-muted);
  margin-bottom: 6px;
}
.health-badge {
  font-size: 11px;
  padding: 1px 8px;
  border-radius: 20px;
  white-space: nowrap;
}
.health-ok { background: rgba(74, 222, 128, 0.12); color: #4ade80; }
.health-warn { background: rgba(251, 191, 36, 0.12); color: #fbbf24; }
.health-error { background: rgba(248, 113, 113, 0.12); color: #f87171; }
.health-unknown { background: rgba(148, 163, 184, 0.12); color: var(--text-muted); }
.quality-row {
  display: flex;
  justify-content: space-between;
  padding: 3px 0;
  font-size: 13px;
}
.quality-sub {
  font-size: 12px;
  color: var(--text-muted);
  padding: 6px 0;
}
.btn-mini {
  align-self: flex-start;
  margin-top: 8px;
  font-size: 12px;
  color: var(--accent);
  border: 1px solid var(--border);
  border-radius: 4px;
  padding: 2px 10px;
  text-decoration: none;
}
.mono {
  font-family: var(--font-mono);
}
.text-warn {
  color: #fbbf24;
}
.text-ok {
  color: var(--success, #22c55e);
}
.loading {
  padding: 80px;
  text-align: center;
  color: var(--text-muted);
}
.error-state {
  padding: 60px 0;
  display: flex;
  flex-direction: column;
  align-items: center;
  gap: 12px;
  color: var(--danger, #ef4444);
}
</style>
