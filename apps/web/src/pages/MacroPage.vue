<template>
  <div class="page">
    <div class="page-header">
      <div>
        <h1 class="page-title">中美宏观看板</h1>
        <p class="page-subtitle">
          宏观指标按参考期作图，读数标注发布可见日；海外日频数据按 A 股可见交易日对齐（交易日取前一晚的海外收盘）。
        </p>
      </div>
      <div class="header-actions">
        <div class="range-switch" role="group" aria-label="时间范围">
          <button
            v-for="option in RANGE_OPTIONS"
            :key="option.years"
            type="button"
            :class="['range-btn', { active: years === option.years }]"
            @click="setRange(option.years)"
          >{{ option.label }}</button>
        </div>
        <RouterLink to="/data-management?dataset=macro_indicator" class="btn-secondary">维护数据</RouterLink>
      </div>
    </div>

    <div v-if="loading" class="loading">加载中...</div>
    <div v-else-if="loadError" class="load-error">
      {{ loadError }}
      <button class="btn-secondary" @click="reload">重试</button>
    </div>
    <template v-else>
      <section class="section">
        <h2 class="section-title">关键读数</h2>
        <div class="tile-grid">
          <div v-for="tile in tiles" :key="tile.key" class="tile">
            <div class="tile-label">{{ tile.label }}</div>
            <template v-if="tile.summary">
              <div class="tile-value">
                {{ formatNumber(tile.summary.latest, tile.digits) }}<span class="tile-unit">{{ tile.unit }}</span>
              </div>
              <div class="tile-meta">{{ tile.dateText }}</div>
              <div class="tile-meta">
                {{ tile.changeLabel }} {{ formatNumber(tile.summary.change, tile.digits, true) }}
                <span v-if="tile.summary.percentile !== null"> · 窗口分位 {{ tile.summary.percentile.toFixed(0) }}%</span>
              </div>
            </template>
            <div v-else class="tile-meta">暂无数据</div>
          </div>
        </div>
      </section>

      <section v-for="section in sections" :key="section.title" class="section">
        <h2 class="section-title">{{ section.title }}</h2>
        <div class="chart-grid">
          <MacroChartCard
            v-for="card in section.cards"
            :key="card.title"
            :class="{ wide: card.wide }"
            :title="card.title"
            :help="help(card.help)"
            :panels="card.panels"
            :badges="card.badges"
            :dataset="card.dataset"
            :digits="card.digits"
          />
        </div>
      </section>
    </template>
  </div>
</template>

<script setup lang="ts">
/**
 * 中美宏观看板：国内增长通胀、货币信用、资金面、中美利率与汇率、美国经济与海外风险偏好。
 * 数据只读（/market-data/macro-dashboard 一次取全部序列），派生量在前端按日期对齐现算。
 */
import { computed, onMounted, ref } from 'vue'
import { RouterLink } from 'vue-router'

import { getErrorMessage } from '../api/client'
import { fetchIndexDailyBars, fetchMacroDashboard } from '../api/market_data'
import MacroChartCard from '../components/market/MacroChartCard.vue'
import type { MacroDashboardPoint, MacroDashboardSeries } from '../types/api'
import { shiftDateCn, todayCn } from '../utils/date'
import { getIndicator } from '../utils/indicatorDescriptions'
import {
  diffSeries,
  formatNumber,
  pointsOf,
  rebase,
  summarize,
  toSeries,
  yoyOfMonthly,
  type MacroChartPanel,
  type SeriesSummary,
} from '../utils/macroSeries'

/** 分类色（已按暗色表面校验色觉障碍可分性，固定顺序使用） */
const C1 = '#3b82f6'
const C2 = '#d97706'
const C3 = '#a855f7'
const C4 = '#16a34a'
/** 参考指数（沪深300 / 创业板指）用的中性色 */
const REF = '#94a3b8'

const RANGE_OPTIONS = [
  { years: 3, label: '3 年' },
  { years: 5, label: '5 年' },
  { years: 10, label: '10 年' },
]

const MACRO_CODES = [
  'cpi', 'ppi_yoy', 'pmi', 'ip_yoy', 'retail_yoy', 'exports_yoy', 'gdp_yoy',
  'lpr1y', 'lpr5y', 'm1_yoy', 'm2_yoy', 'sf_stock', 'sf_inc', 'new_loans',
  'us_cpi_yoy', 'us_core_cpi_yoy', 'us_nfp', 'us_unemployment',
]
const MARKET_CODES = [
  'cgb10y', 'cgb2y', 'shibor_on', 'shibor_3m', 'dr001', 'dr007',
  'us2y', 'us10y', 'us_real10y', 'us_fed_upper', 'usdcnh', 'dxy',
  'spx', 'ixic', 'hxc', 'vix',
]
/** 同比等派生量需要额外回看的自然日 */
const EXTRA_LOOKBACK_DAYS = 400

const years = ref(5)
const loading = ref(true)
const loadError = ref('')
const dashboard = ref<MacroDashboardSeries[]>([])
const hs300 = ref<MacroDashboardPoint[]>([])
const gem = ref<MacroDashboardPoint[]>([])

/** 窗口起点（YYYY-MM-DD） */
const windowStart = computed(() => shiftDateCn(todayCn(), -Math.round(years.value * 365.25)))

/** 读取指标说明 */
function help(key: string): string {
  return getIndicator('macro', key)?.description ?? ''
}

/** 截取窗口内观测 */
function inWindow(points: MacroDashboardPoint[]): MacroDashboardPoint[] {
  return points.filter(p => p.ref_date >= windowStart.value)
}

/** 取某指标窗口内观测 */
function get(code: string): MacroDashboardPoint[] {
  return inWindow(pointsOf(dashboard.value, code))
}

/** 单次日线请求覆盖的自然日（接口 limit 上限 2000 条，5 年约 1200 个交易日） */
const INDEX_CHUNK_DAYS = 1826

/** 指数日线 → 看板观测（按 5 年分段请求后合并） */
async function loadIndex(code: string, start: string): Promise<MacroDashboardPoint[]> {
  const today = todayCn()
  const ranges: [string, string][] = []
  for (let from = start; from <= today; from = shiftDateCn(from, INDEX_CHUNK_DAYS)) {
    const to = shiftDateCn(from, INDEX_CHUNK_DAYS - 1)
    ranges.push([from, to < today ? to : today])
  }
  const chunks = await Promise.all(
    ranges.map(([from, to]) => fetchIndexDailyBars(code, { startDate: from, endDate: to, limit: 2000 })),
  )
  return chunks
    .flat()
    .filter(bar => bar.close_price !== null)
    .sort((a, b) => a.trade_date.localeCompare(b.trade_date))
    .map(bar => ({ ref_date: bar.trade_date, available_date: bar.trade_date, value: bar.close_price as number }))
}

async function loadData(): Promise<void> {
  const start = shiftDateCn(windowStart.value, -EXTRA_LOOKBACK_DAYS)
  try {
    const [series, hs, cy] = await Promise.all([
      fetchMacroDashboard([...MACRO_CODES, ...MARKET_CODES], start),
      loadIndex('000300', start),
      loadIndex('399006', start),
    ])
    dashboard.value = series
    hs300.value = hs
    gem.value = cy
    loadError.value = ''
  } catch (e) {
    loadError.value = `宏观看板加载失败：${getErrorMessage(e, '网络错误')}`
  } finally {
    loading.value = false
  }
}

function reload(): void {
  loading.value = true
  void loadData()
}

function setRange(value: number): void {
  if (value === years.value) return
  years.value = value
  reload()
}

// ── 派生序列 ─────────────────────────────────────────────────
const cnUsSpread = computed(() => inWindow(diffSeries(pointsOf(dashboard.value, 'cgb10y'), pointsOf(dashboard.value, 'us10y'))))
const m1m2 = computed(() => inWindow(diffSeries(pointsOf(dashboard.value, 'm1_yoy'), pointsOf(dashboard.value, 'm2_yoy'))))
const ppiCpi = computed(() => inWindow(diffSeries(pointsOf(dashboard.value, 'ppi_yoy'), pointsOf(dashboard.value, 'cpi'))))
const sfYoy = computed(() => inWindow(yoyOfMonthly(pointsOf(dashboard.value, 'sf_stock'))))

// ── 关键读数 ─────────────────────────────────────────────────
interface Tile {
  key: string
  label: string
  unit: string
  digits: number
  changeLabel: string
  summary: SeriesSummary | null
  dateText: string
}

/** 构造读数卡片 */
function tile(key: string, label: string, points: MacroDashboardPoint[], unit: string, digits: number, monthly: boolean): Tile {
  const summary = summarize(points, monthly ? 3 : 63)
  let dateText = ''
  if (summary) {
    dateText = monthly
      ? `${summary.refDate.slice(0, 7)} · ${summary.availableDate} 起可见`
      : `截至 ${summary.refDate}`
  }
  return { key, label, unit, digits, changeLabel: monthly ? '较 3 期前' : '较 3 个月前', summary, dateText }
}

const tiles = computed<Tile[]>(() => [
  tile('spread', '中美 10Y 利差', cnUsSpread.value, '%', 2, false),
  tile('usdcnh', 'USD/CNH', get('usdcnh'), '', 4, false),
  tile('us10y', '美国 10Y', get('us10y'), '%', 2, false),
  tile('us_real10y', '美国 10Y 实际', get('us_real10y'), '%', 2, false),
  tile('dxy', '美元指数', get('dxy'), '', 2, false),
  tile('vix', 'VIX', get('vix'), '', 2, false),
  tile('dr007', 'DR007', get('dr007'), '%', 2, false),
  tile('cgb10y', '中国 10Y', get('cgb10y'), '%', 3, false),
  tile('sf_yoy', '社融存量同比', sfYoy.value, '%', 2, true),
  tile('m1m2', 'M1−M2 剪刀差', m1m2.value, 'pp', 1, true),
  tile('ppi', 'PPI 同比', get('ppi_yoy'), '%', 1, true),
  tile('pmi', '制造业 PMI', get('pmi'), '', 1, true),
  tile('us_cpi', '美国 CPI 同比', get('us_cpi_yoy'), '%', 2, true),
  tile('us_unemp', '美国失业率', get('us_unemployment'), '%', 1, true),
])

// ── 图表 ─────────────────────────────────────────────────────
interface Card {
  title: string
  help: string
  panels: MacroChartPanel[]
  badges: string[]
  dataset: string
  digits: number
  wide?: boolean
}

/** 最新读数徽标 */
function badge(label: string, points: MacroDashboardPoint[], digits: number, unit = ''): string[] {
  const last = points[points.length - 1]
  return last ? [`${label} ${last.value.toFixed(digits)}${unit}`] : []
}

const MACRO = 'macro_indicator'
const MARKET = 'market_indicator'

const sections = computed<{ title: string; cards: Card[] }[]>(() => [
  {
    title: '国内增长与通胀',
    cards: [
      {
        title: 'CPI / PPI 同比', help: 'ppi_yoy', dataset: MACRO, digits: 1,
        badges: [...badge('CPI', get('cpi'), 1, '%'), ...badge('PPI', get('ppi_yoy'), 1, '%')],
        panels: [
          { unit: '%', markLines: [{ value: 0, label: '0' }], series: [
            { name: 'CPI 同比', data: toSeries(get('cpi')), color: C1, step: true },
            { name: 'PPI 同比', data: toSeries(get('ppi_yoy')), color: C2, step: true },
          ] },
          { unit: 'pp', markLines: [{ value: 0, label: '0' }], series: [
            { name: 'PPI − CPI', data: toSeries(ppiCpi.value), color: C3, step: true },
          ] },
        ],
      },
      {
        title: '制造业 PMI', help: 'pmi', dataset: MACRO, digits: 1,
        badges: badge('PMI', get('pmi'), 1),
        panels: [{ unit: '点', markLines: [{ value: 50, label: '荣枯线 50' }], series: [
          { name: 'PMI', data: toSeries(get('pmi')), color: C1, step: true },
        ] }],
      },
      {
        title: '工业增加值 / 社零 / 出口同比', help: 'activity', dataset: MACRO, digits: 1,
        badges: badge('出口', get('exports_yoy'), 1, '%'),
        panels: [{ unit: '%', markLines: [{ value: 0, label: '0' }], series: [
          { name: '工业增加值', data: toSeries(get('ip_yoy')), color: C1 },
          { name: '社零', data: toSeries(get('retail_yoy')), color: C2 },
          { name: '出口（美元计）', data: toSeries(get('exports_yoy')), color: C3 },
        ] }],
      },
      {
        title: 'GDP 累计同比', help: 'gdp_yoy', dataset: MACRO, digits: 1,
        badges: badge('GDP', get('gdp_yoy'), 1, '%'),
        panels: [{ unit: '%', series: [
          { name: 'GDP 累计同比', data: toSeries(get('gdp_yoy')), color: C1, step: true },
        ] }],
      },
    ],
  },
  {
    title: '货币与信用',
    cards: [
      {
        title: 'M1 / M2 同比与剪刀差', help: 'm1_m2', dataset: MACRO, digits: 1,
        badges: badge('剪刀差', m1m2.value, 1, 'pp'),
        panels: [
          { unit: '%', series: [
            { name: 'M1 同比', data: toSeries(get('m1_yoy')), color: C1, step: true },
            { name: 'M2 同比', data: toSeries(get('m2_yoy')), color: C2, step: true },
          ] },
          { unit: 'pp', markLines: [{ value: 0, label: '0' }], series: [
            { name: 'M1 − M2', data: toSeries(m1m2.value), color: C3, step: true },
          ] },
        ],
      },
      {
        title: '社融存量同比 vs 沪深300', help: 'sf_vs_index', dataset: MACRO, digits: 2,
        badges: badge('社融同比', sfYoy.value, 2, '%'),
        panels: [
          { unit: '%', series: [{ name: '社融存量同比', data: toSeries(sfYoy.value), color: C1, step: true }] },
          { unit: '点', series: [{ name: '沪深300', data: toSeries(inWindow(hs300.value)), color: REF }] },
        ],
      },
      {
        title: '社融增量 / 新增人民币贷款', help: 'credit_flow', dataset: MACRO, digits: 0,
        badges: [],
        panels: [{ unit: '亿元', series: [
          { name: '社融增量', data: toSeries(get('sf_inc')), color: C1, type: 'bar' },
          { name: '新增人民币贷款', data: toSeries(get('new_loans')), color: C2, type: 'bar' },
        ] }],
      },
      {
        title: 'LPR 贷款市场报价利率', help: 'lpr1y', dataset: MACRO, digits: 2,
        badges: [...badge('1Y', get('lpr1y'), 2, '%'), ...badge('5Y', get('lpr5y'), 2, '%')],
        panels: [{ unit: '%', series: [
          { name: '1 年期 LPR', data: toSeries(get('lpr1y')), color: C1, step: true },
          { name: '5 年期 LPR', data: toSeries(get('lpr5y')), color: C2, step: true },
        ] }],
      },
    ],
  },
  {
    title: '资金面与国债',
    cards: [
      {
        title: '短端资金利率', help: 'money_market', dataset: MARKET, digits: 3,
        badges: badge('DR007', get('dr007'), 2, '%'),
        panels: [{ unit: '%', series: [
          { name: 'DR001', data: toSeries(get('dr001')), color: C1 },
          { name: 'DR007', data: toSeries(get('dr007')), color: C2 },
          { name: 'SHIBOR 隔夜', data: toSeries(get('shibor_on')), color: C3 },
          { name: 'SHIBOR 3M', data: toSeries(get('shibor_3m')), color: C4 },
        ] }],
      },
      {
        title: '中国国债收益率', help: 'cgb10y', dataset: MARKET, digits: 3,
        badges: [...badge('2Y', get('cgb2y'), 3, '%'), ...badge('10Y', get('cgb10y'), 3, '%')],
        panels: [{ unit: '%', series: [
          { name: '2 年期', data: toSeries(get('cgb2y')), color: C1 },
          { name: '10 年期', data: toSeries(get('cgb10y')), color: C2 },
        ] }],
      },
    ],
  },
  {
    title: '中美利率与汇率',
    cards: [
      {
        title: '中美利差、离岸人民币与沪深300', help: 'cn_us_spread', dataset: MARKET, digits: 3, wide: true,
        badges: [...badge('利差', cnUsSpread.value, 2, '%'), ...badge('USD/CNH', get('usdcnh'), 4)],
        panels: [
          { unit: '%', series: [
            { name: '中国 10Y', data: toSeries(get('cgb10y')), color: C1 },
            { name: '美国 10Y', data: toSeries(get('us10y')), color: C2 },
          ] },
          { unit: '%', markLines: [{ value: 0, label: '0' }], series: [
            { name: '中美利差（中 − 美）', data: toSeries(cnUsSpread.value), color: C3 },
          ] },
          { unit: '元', series: [{ name: 'USD/CNH', data: toSeries(get('usdcnh')), color: C4 }] },
          { unit: '点', series: [{ name: '沪深300', data: toSeries(inWindow(hs300.value)), color: REF }] },
        ],
      },
      {
        title: '美债收益率与政策利率', help: 'us_rates', dataset: MARKET, digits: 2,
        badges: badge('联邦基金上限', get('us_fed_upper'), 2, '%'),
        panels: [{ unit: '%', series: [
          { name: '联邦基金目标上限', data: toSeries(get('us_fed_upper')), color: C1, step: true },
          { name: '美国 2Y', data: toSeries(get('us2y')), color: C2 },
          { name: '美国 10Y', data: toSeries(get('us10y')), color: C3 },
          { name: '美国 10Y 实际', data: toSeries(get('us_real10y')), color: C4 },
        ] }],
      },
      {
        title: '美国实际利率 vs 创业板指', help: 'real_vs_gem', dataset: MARKET, digits: 2,
        badges: badge('10Y 实际', get('us_real10y'), 2, '%'),
        panels: [
          { unit: '%', series: [{ name: '美国 10Y 实际收益率', data: toSeries(get('us_real10y')), color: C1 }] },
          { unit: '点', series: [{ name: '创业板指', data: toSeries(inWindow(gem.value)), color: REF }] },
        ],
      },
      {
        title: '美元指数', help: 'dxy', dataset: MARKET, digits: 2,
        badges: badge('DXY', get('dxy'), 2),
        panels: [{ unit: '点', series: [{ name: '美元指数', data: toSeries(get('dxy')), color: C1 }] }],
      },
    ],
  },
  {
    title: '美国经济',
    cards: [
      {
        title: '美国 CPI / 核心 CPI 同比', help: 'us_inflation', dataset: MACRO, digits: 2,
        badges: [...badge('CPI', get('us_cpi_yoy'), 1, '%'), ...badge('核心', get('us_core_cpi_yoy'), 1, '%')],
        panels: [{ unit: '%', markLines: [{ value: 2, label: '2% 目标' }], series: [
          { name: 'CPI 同比', data: toSeries(get('us_cpi_yoy')), color: C1, step: true },
          { name: '核心 CPI 同比', data: toSeries(get('us_core_cpi_yoy')), color: C2, step: true },
        ] }],
      },
      {
        title: '美国非农就业月变动', help: 'us_nfp', dataset: MACRO, digits: 1,
        badges: badge('非农', get('us_nfp'), 1, ' 万人'),
        panels: [{ unit: '万人', markLines: [{ value: 0, label: '0' }], series: [
          { name: '非农就业月变动', data: toSeries(get('us_nfp')), color: C1, type: 'bar' },
        ] }],
      },
      {
        title: '美国失业率', help: 'us_unemployment', dataset: MACRO, digits: 1,
        badges: badge('失业率', get('us_unemployment'), 1, '%'),
        panels: [{ unit: '%', series: [
          { name: '失业率', data: toSeries(get('us_unemployment')), color: C1, step: true },
        ] }],
      },
    ],
  },
  {
    title: '海外风险偏好',
    cards: [
      {
        title: '美股与中概（窗口起点 = 100）', help: 'us_equity', dataset: MARKET, digits: 1,
        badges: [],
        panels: [{ unit: '定基', markLines: [{ value: 100, label: '100' }], series: [
          { name: '标普 500', data: toSeries(rebase(get('spx'))), color: C1 },
          { name: '纳斯达克综合', data: toSeries(rebase(get('ixic'))), color: C2 },
          { name: '中国金龙', data: toSeries(rebase(get('hxc'))), color: C3 },
        ] }],
      },
      {
        title: 'VIX 波动率指数', help: 'vix', dataset: MARKET, digits: 2,
        badges: badge('VIX', get('vix'), 2),
        panels: [{ unit: '点', markLines: [{ value: 20, label: '20' }, { value: 30, label: '30' }], series: [
          { name: 'VIX', data: toSeries(get('vix')), color: C1 },
        ] }],
      },
    ],
  },
])

onMounted(loadData)
</script>

<style scoped>
.page { display: flex; flex-direction: column; gap: 24px; }
.page-header { display: flex; align-items: flex-start; justify-content: space-between; gap: 16px; }
.page-title { font-size: 22px; font-weight: 700; }
.page-subtitle { margin-top: 4px; font-size: 13px; color: var(--text-muted); }
.header-actions { display: flex; align-items: center; gap: 12px; flex-shrink: 0; }
.range-switch { display: flex; border: 1px solid var(--border); border-radius: var(--radius-sm); overflow: hidden; }
.range-btn {
  background: var(--surface); color: var(--text-muted); border: none;
  padding: 7px 12px; font-size: 13px; cursor: pointer;
}
.range-btn + .range-btn { border-left: 1px solid var(--border); }
.range-btn.active { background: var(--surface-2); color: var(--text); font-weight: 600; }
.load-error {
  display: flex; align-items: center; gap: 12px;
  padding: 14px 16px; border-radius: var(--radius-sm);
  background: rgba(239,68,68,0.1); border: 1px solid rgba(239,68,68,0.3); color: var(--danger); font-size: 13px;
}
.btn-secondary {
  background: var(--surface); color: var(--text);
  border: 1px solid var(--border); border-radius: var(--radius-sm);
  padding: 8px 14px; font-size: 13px; font-weight: 500; cursor: pointer;
  transition: background 0.15s, border-color 0.15s;
}
.btn-secondary:hover { background: var(--surface-2); border-color: var(--accent); }
.loading { padding: 60px; text-align: center; color: var(--text-muted); }

.section { display: flex; flex-direction: column; gap: 12px; }
.section-title { font-size: 16px; font-weight: 600; }
.tile-grid { display: grid; grid-template-columns: repeat(auto-fill, minmax(190px, 1fr)); gap: 12px; }
.tile {
  background: var(--surface); border: 1px solid var(--border); border-radius: var(--radius);
  padding: 12px 14px; display: flex; flex-direction: column; gap: 4px;
}
.tile-label { font-size: 12px; color: var(--text-muted); }
.tile-value { font-size: 22px; font-weight: 700; font-variant-numeric: tabular-nums; }
.tile-unit { font-size: 13px; font-weight: 500; color: var(--text-muted); margin-left: 3px; }
.tile-meta { font-size: 12px; color: var(--text-muted); font-variant-numeric: tabular-nums; }
.chart-grid { display: grid; grid-template-columns: repeat(2, minmax(0, 1fr)); gap: 16px; }
.chart-grid .wide { grid-column: 1 / -1; }
@media (max-width: 1100px) {
  .chart-grid { grid-template-columns: minmax(0, 1fr); }
}
</style>
