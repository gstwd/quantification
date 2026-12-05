<template>
  <section class="forecast-shell" aria-labelledby="personal-forecast-title">
    <div class="demo-strip">
      <span class="demo-mark">{{ demo ? '演示数据' : '研究记录' }}</span>
      <span>数据截止 {{ forecast.data_cutoff }} · 日、周、月、年独立判断</span>
      <span class="forecast-id">{{ forecast.forecast_id }}</span>
    </div>

    <header class="forecast-hero">
      <div class="forecast-date-block">
        <span>{{ monthDay(forecast.as_of_trade_date) }}</span>
        <small>基准收盘</small>
        <i></i>
        <span>{{ monthDay(selectedHorizon.target_end_date) }}</span>
        <small>当前周期终点</small>
      </div>
      <div class="forecast-thesis">
        <p class="forecast-kicker">个人市场预测 · {{ selectedHorizon.label }}</p>
        <h2 id="personal-forecast-title">{{ forecast.verdict_title }}</h2>
        <p>{{ forecast.verdict }}</p>
      </div>
      <div class="conviction-block">
        <span>方向概率</span>
        <strong>{{ selectedHorizon.direction_probability_pct.toFixed(0) }}<small>%</small></strong>
        <em :class="`direction-${selectedHorizon.direction}`">
          {{ directionLabel(selectedHorizon.direction) }}
        </em>
        <p>
          技术基础 {{ selectedHorizon.base_probability_pct.toFixed(0) }}% ·
          经验调整 {{ signed(selectedHorizon.experience_adjustment_pct) }}pp
        </p>
        <p v-if="selectedHorizon.reference_base_rate_pct != null" class="base-rate-line">
          历史基率 {{ selectedHorizon.reference_base_rate_pct.toFixed(0) }}%
          <span v-if="selectedHorizon.base_rate_deviation_note">
            · 偏离理由：{{ selectedHorizon.base_rate_deviation_note }}
          </span>
        </p>
      </div>
    </header>

    <nav class="horizon-board" aria-label="选择预测周期">
      <button
        v-for="horizon in forecast.horizons"
        :key="horizon.key"
        type="button"
        class="horizon-card"
        :class="{ active: horizon.key === selectedHorizonKey }"
        :aria-pressed="horizon.key === selectedHorizonKey"
        @click="selectedHorizonKey = horizon.key"
      >
        <span class="horizon-name">{{ horizon.label }}</span>
        <span class="horizon-window">{{ horizon.target_end_date }}</span>
        <strong>{{ horizon.direction_probability_pct.toFixed(0) }}%</strong>
        <em :class="`direction-${horizon.direction}`">{{ directionLabel(horizon.direction) }}</em>
        <p>{{ horizon.headline }}</p>
        <small>{{ horizon.lookback_label }}</small>
      </button>
    </nav>

    <div class="forecast-grid">
      <div class="forecast-main">
        <section class="forecast-panel">
          <div class="panel-heading">
            <div>
              <span class="section-index">A</span>
              <h3>{{ selectedHorizon.label }}判断</h3>
            </div>
            <p>
              {{ selectedHorizon.target_start_date }} 至 {{ selectedHorizon.target_end_date }}
              · {{ outcomeLabel(selectedOutcome?.result_status) }}
            </p>
          </div>
          <div class="selected-thesis">
            <div>
              <span>核心结论</span>
              <h4>{{ selectedHorizon.headline }}</h4>
              <p>{{ selectedHorizon.detail }}</p>
            </div>
            <dl>
              <div>
                <dt>主指数</dt>
                <dd>{{ selectedHorizon.primary_index_code }}</dd>
              </div>
              <div>
                <dt>经验调整</dt>
                <dd :class="selectedHorizon.conflict_flag ? 'text-warning' : ''">
                  {{ signed(selectedHorizon.experience_adjustment_pct) }}pp
                </dd>
              </div>
              <div>
                <dt>经验冲突</dt>
                <dd>{{ selectedHorizon.conflict_flag ? '存在' : '无' }}</dd>
              </div>
            </dl>
          </div>
        </section>

        <section class="forecast-panel">
          <div class="panel-heading">
            <div>
              <span class="section-index">B</span>
              <h3>互斥情景</h3>
            </div>
            <p>同一周期概率合计100%</p>
          </div>
          <div class="scenario-stack">
            <article
              v-for="scenario in selectedHorizon.scenarios"
              :key="scenario.key"
              class="scenario-row"
              :class="`scenario-${scenario.direction}`"
            >
              <div class="scenario-probability">
                <strong>{{ scenario.probability_pct.toFixed(0) }}</strong><span>%</span>
              </div>
              <div>
                <div class="scenario-title">
                  <h4>{{ scenario.label }}</h4>
                  <span>{{ directionLabel(scenario.direction) }}</span>
                </div>
                <p>{{ scenario.summary }}</p>
                <small>{{ scenario.expected_path }}</small>
              </div>
              <div class="scenario-bar">
                <span :style="{ width: `${scenario.probability_pct}%` }"></span>
              </div>
            </article>
          </div>
        </section>

        <section class="forecast-panel">
          <div class="panel-heading">
            <div>
              <span class="section-index">C</span>
              <h3>技术证据</h3>
            </div>
            <p>{{ selectedHorizon.indicators.length }} 项指标 · 与周期独立绑定</p>
          </div>
          <div class="indicator-grid">
            <article
              v-for="indicator in selectedHorizon.indicators"
              :key="indicator.key"
              class="indicator-cell"
              :class="`indicator-${indicator.stance}`"
            >
              <div class="indicator-topline">
                <span>{{ indicator.label }}</span>
                <em>{{ stanceLabel(indicator.stance) }}</em>
              </div>
              <strong>{{ indicator.display_value }}</strong>
              <p>{{ indicator.note }}</p>
              <small>{{ indicator.source }}</small>
            </article>
          </div>
        </section>

        <section class="forecast-panel">
          <div class="panel-heading">
            <div>
              <span class="section-index">D</span>
              <h3>经验快照</h3>
            </div>
            <p>{{ selectedHorizon.experience_snapshots.length }} 张全部记录 · 仅符合条件者参与</p>
          </div>
          <div class="experience-coverage">
            <div>
              <span>本期快照</span>
              <strong>{{ selectedHorizon.experience_snapshots.length }}</strong>
            </div>
            <div>
              <span>参与判断</span>
              <strong>{{ usedSnapshots.length }}</strong>
            </div>
            <div>
              <span>观察中</span>
              <strong>{{ observingSnapshots.length }}</strong>
            </div>
            <div>
              <span>晋升信号</span>
              <strong>{{ promotedSnapshots.length }}</strong>
            </div>
          </div>
          <div class="experience-list">
            <article
              v-for="experience in selectedHorizon.experience_snapshots"
              :key="experience.experience_id"
              class="experience-reference"
              :class="{ muted: !experience.used_in_prediction }"
            >
              <div class="experience-id">
                <span>{{ experience.experience_id }}</span>
                <small>v{{ experience.version }}</small>
              </div>
              <div>
                <div class="experience-title-row">
                  <h4>{{ experience.title }}</h4>
                  <span :class="`maturity-${experience.maturity}`">{{ maturityLabel(experience.maturity) }}</span>
                  <span :class="experience.triggered ? 'applicable' : 'not-applicable'">
                    {{ experience.triggered ? '触发' : '未触发' }}
                  </span>
                  <span v-for="horizon in experience.horizons" :key="horizon" class="horizon-tag">
                    {{ horizonShortLabel(horizon) }}
                  </span>
                </div>
                <p>{{ experience.note }}</p>
                <div v-if="experience.latest_promotion" class="promotion-signal">
                  <span>{{ experience.promotion_this_run ? '本轮晋升' : '历史晋升' }}</span>
                  <strong>{{ promotionLabel(experience.latest_promotion) }}</strong>
                  <small>{{ experience.latest_promotion.date }}</small>
                </div>
              </div>
              <div class="experience-weight">
                <strong>{{ experience.used_in_prediction ? signed(experience.adjustment_pct) : '—' }}</strong>
                <span>{{ experience.used_in_prediction ? 'pp 调整' : '不介入' }}</span>
              </div>
            </article>
          </div>
        </section>
      </div>

      <aside class="forecast-rail">
        <section class="rail-panel">
          <div class="rail-heading">
            <span>当前验证</span>
            <em>{{ outcomeLabel(selectedOutcome?.result_status) }}</em>
          </div>
          <div class="condition-block">
            <span>确认条件</span>
            <p>{{ selectedHorizon.confirmation }}</p>
          </div>
          <div class="condition-block invalidate">
            <span>
              推翻条件
              <small v-if="selectedHorizon.invalidation_rules?.length" class="auto-tag">
                {{ selectedHorizon.invalidation_rules.length }} 组可自动判定
              </small>
            </span>
            <ul>
              <li v-for="item in selectedHorizon.invalidations" :key="item">{{ item }}</li>
            </ul>
            <p v-if="selectedInvalidation" class="invalidation-hit">
              {{ selectedInvalidation.invalidated_on }} 第 {{ selectedInvalidation.rule_index + 1 }} 组条件成立，已推翻
            </p>
          </div>
          <div class="resolution-list">
            <span>结算规则</span>
            <code
              v-for="(rule, index) in selectedHorizon.resolution_rules"
              :key="`${rule.metric}-${rule.threshold}`"
              :class="ruleResultClass(index)"
            >
              {{ resolutionLabel(rule) }}{{ ruleResultText(index) }}
            </code>
          </div>
          <div v-if="selectedOutcome?.realized_direction" class="outcome-summary">
            实际{{ directionLabel(selectedOutcome.realized_direction) }}
            <template v-if="selectedOutcome.actual_return_pct != null">
              （期末 {{ signed(selectedOutcome.actual_return_pct) }}%）
            </template>
            · Brier {{ selectedOutcome.brier_score?.toFixed(3) ?? '—' }}
          </div>
        </section>

        <section class="rail-panel">
          <div class="rail-heading">
            <span>{{ selectedHorizon.label }}判断链</span>
            <em>{{ selectedRevisions.length }} 个节点</em>
          </div>
          <ol class="revision-list">
            <li
              v-for="revision in selectedRevisions"
              :key="revision.revision_id"
              :class="`revision-${revision.action}`"
            >
              <div>
                <span>{{ revision.trade_date.slice(5) }}</span>
                <em>{{ revisionActionLabel(revision.action) }}</em>
              </div>
              <strong>{{ revision.title }}</strong>
              <p>{{ revision.reason }}</p>
            </li>
          </ol>
        </section>

        <section class="rail-panel">
          <div class="rail-heading"><span>关键区间</span><em>研究参考</em></div>
          <article v-for="range in forecast.expected_ranges" :key="range.code" class="range-row">
            <strong>{{ range.name }}</strong>
            <span>{{ range.support.toFixed(0) }}–{{ range.resistance.toFixed(0) }}</span>
            <p>{{ range.expectation }}</p>
          </article>
        </section>

        <section class="rail-panel">
          <div class="rail-heading"><span>宽基研究排序</span><em>非交易建议</em></div>
          <article v-for="item in forecast.index_assessments" :key="item.code" class="index-rank-row">
            <span>{{ item.rank }}</span>
            <div>
              <strong>{{ item.name }}</strong>
              <small>{{ item.trend_note }}</small>
            </div>
            <em>{{ preferenceLabel(item.preference) }}</em>
          </article>
        </section>

        <section class="rail-panel alloc-panel">
          <div class="rail-heading"><span>个人研究姿态</span><em>不可执行</em></div>
          <strong>{{ forecast.allocation_view.stance_label }}</strong>
          <p>{{ forecast.allocation_view.explanation }}</p>
          <small>{{ forecast.allocation_view.risk_note }}</small>
        </section>
      </aside>
    </div>

    <ForecastScorecard :demo="demo" />

    <footer class="forecast-footnote">
      <strong>边界</strong>
      <p>
        {{ forecast.stock_research_boundary }}
        本页只展示个人研究判断，不构成投资建议、交易指令或收益承诺。
      </p>
    </footer>
  </section>
</template>

<script setup lang="ts">
/**
 * 四周期存量个人预测（market_forecast_v1）只读视图。
 *
 * 以日、周、月、年四个独立周期展示情景、指标、经验快照、结算与判断链；
 * 当前版本的情景路径预测由 ScenarioPathForecastView 展示。
 */

import { computed, ref } from 'vue'

import ForecastScorecard from './ForecastScorecard.vue'

import type {
  BroadIndexPreference,
  ForecastInvalidation,
  ExperienceMaturity,
  ExperienceMaturityEvent,
  ForecastHorizonContent,
  ForecastHorizonKey,
  ForecastIndicatorStance,
  ForecastResolutionRule,
  ForecastRevisionAction,
  PersonalForecastDirection,
  PersonalForecastOutcome,
  PersonalMarketForecast,
} from '../../types/api'

const props = withDefaults(
  defineProps<{
    forecast: PersonalMarketForecast
    outcomes?: PersonalForecastOutcome[]
    invalidations?: ForecastInvalidation[]
    demo?: boolean
  }>(),
  {
    outcomes: () => [],
    invalidations: () => [],
    demo: false,
  },
)

const selectedHorizonKey = ref<ForecastHorizonKey>('next_day')
const selectedHorizon = computed<ForecastHorizonContent>(
  () =>
    props.forecast.horizons.find(item => item.key === selectedHorizonKey.value) ??
    props.forecast.horizons[0],
)
const selectedOutcome = computed(() =>
  props.outcomes.find(item => item.horizon_key === selectedHorizon.value.key),
)
const selectedInvalidation = computed(() =>
  props.invalidations.find(item => item.horizon_key === selectedHorizon.value.key),
)
const selectedRevisions = computed(() =>
  props.forecast.revisions.filter(item => item.horizon === selectedHorizon.value.key),
)
const usedSnapshots = computed(() =>
  selectedHorizon.value.experience_snapshots.filter(item => item.used_in_prediction),
)
const observingSnapshots = computed(() =>
  selectedHorizon.value.experience_snapshots.filter(item => item.maturity === 'observing'),
)
const promotedSnapshots = computed(() =>
  selectedHorizon.value.experience_snapshots.filter(item => item.promotion_this_run),
)

function monthDay(value: string): string {
  const [, month, day] = value.split('-')
  return `${month} / ${day}`
}

function directionLabel(direction: PersonalForecastDirection): string {
  return { bullish: '偏多', neutral: '中性', bearish: '偏空' }[direction]
}

function stanceLabel(stance: ForecastIndicatorStance): string {
  return { positive: '支持', negative: '反向', mixed: '约束' }[stance]
}

function maturityLabel(maturity: ExperienceMaturity): string {
  return { observing: '观察中', candidate: '候选', validated: '已验证' }[maturity]
}

function horizonShortLabel(horizon: ForecastHorizonKey): string {
  return { next_day: '日', next_week: '周', next_month: '月', next_year: '年' }[horizon]
}

function revisionActionLabel(action: ForecastRevisionAction): string {
  return { initiated: '重建', continued: '延续', adjusted: '调整', invalidated: '推翻' }[action]
}

function promotionLabel(event: ExperienceMaturityEvent): string {
  return `${maturityLabel(event.from_maturity ?? event.from ?? 'observing')} → ${maturityLabel(event.to_maturity ?? event.to ?? 'observing')}`
}

function preferenceLabel(preference: BroadIndexPreference): string {
  return { favored: '优先跟踪', neutral: '中性比较', watch: '高波动观察' }[preference]
}

function outcomeLabel(status: PersonalForecastOutcome['result_status'] | undefined): string {
  if (!status) return '待结算'
  return {
    pending: '待结算',
    hit: '命中',
    partial: '部分命中',
    miss: '未命中',
    invalidated: '已推翻',
    unscorable: '不可结算',
  }[status]
}

function signed(value: number): string {
  return `${value > 0 ? '+' : ''}${value.toFixed(1)}`
}

/** 当前周期第 index 条结算规则的判定结果（仅 v2 结算有）。 */
function ruleResult(index: number): boolean | null | undefined {
  return selectedOutcome.value?.rule_results[index]?.passed
}

function ruleResultClass(index: number): string {
  const passed = ruleResult(index)
  if (passed === true) return 'rule-pass'
  if (passed === false) return 'rule-fail'
  return ''
}

function ruleResultText(index: number): string {
  const passed = ruleResult(index)
  if (passed === true) return ' ✓'
  if (passed === false) return ' ✗'
  return ''
}

function resolutionLabel(rule: ForecastResolutionRule): string {
  const operators = { gt: '>', gte: '≥', lt: '<', lte: '≤', eq: '=', neq: '≠' }
  const metric = {
    end_return_pct: '期末收益',
    max_return_pct: '最大涨幅',
    min_return_pct: '最大跌幅',
    max_drawdown_pct: '最大回撤',
    relative_return_pct: '相对收益',
  }[rule.metric]
  return `${metric} ${operators[rule.operator]} ${rule.threshold}%`
}
</script>

<style scoped>
.auto-tag {
  margin-left: 6px;
  padding: 0 4px;
  border: 1px solid var(--report-line);
  color: var(--report-muted);
  font-size: 8px;
}

.invalidation-hit {
  margin-top: 6px;
  color: #e07a6d;
  font-size: 10px;
}

.base-rate-line {
  margin-top: 4px;
  color: var(--report-muted);
  font-size: 10px;
}

.rule-pass {
  color: var(--report-gold);
}

.rule-fail {
  color: #e07a6d;
}

.outcome-summary {
  margin-top: 10px;
  color: var(--report-muted);
  font-size: 10px;
  font-variant-numeric: tabular-nums;
}

.forecast-shell {
  --forecast-ice: #7eb5ff;
  --forecast-panel: #101a2b;
  margin-top: 18px;
  border-top: 1px solid var(--report-line);
}

.demo-strip,
.conviction-block,
.horizon-card,
.forecast-panel,
.rail-panel,
.experience-coverage,
.indicator-cell {
  background: var(--forecast-panel);
}

.demo-strip {
  display: flex;
  align-items: center;
  gap: 12px;
  min-height: 38px;
  padding: 8px 12px;
  border: 1px solid rgba(126, 181, 255, 0.28);
  border-top: 0;
  color: var(--report-muted);
  font-size: 10px;
}

.demo-mark {
  padding: 2px 7px;
  border: 1px solid var(--forecast-ice);
  color: var(--forecast-ice);
  font-weight: 700;
}

.forecast-id {
  margin-left: auto;
  font-family: var(--font-mono);
}

.forecast-hero {
  display: grid;
  grid-template-columns: 122px minmax(0, 1fr) 190px;
  gap: 30px;
  padding: 34px 0 32px;
  border-bottom: 1px solid var(--report-line);
}

.forecast-date-block {
  display: grid;
  align-content: start;
  padding-right: 24px;
  border-right: 1px solid var(--report-line);
}

.forecast-date-block span {
  font-family: var(--report-display);
  font-size: 26px;
  font-weight: 700;
}

.forecast-date-block small {
  margin-top: 2px;
  color: var(--report-muted);
  font-size: 9px;
}

.forecast-date-block i {
  width: 1px;
  height: 24px;
  margin: 12px 0 12px 11px;
  background: var(--report-gold);
}

.forecast-kicker {
  margin-bottom: 9px;
  color: var(--forecast-ice);
  font-size: 10px;
  font-weight: 700;
  letter-spacing: 0.1em;
}

.forecast-thesis h2 {
  max-width: 780px;
  font-family: var(--report-display);
  font-size: clamp(28px, 3vw, 43px);
  line-height: 1.32;
}

.forecast-thesis > p:last-child {
  max-width: 760px;
  margin-top: 16px;
  color: #b9c2ce;
  font-family: var(--report-display);
  font-size: 15px;
  line-height: 1.85;
}

.conviction-block {
  align-self: stretch;
  padding: 20px;
  border: 1px solid rgba(126, 181, 255, 0.32);
}

.conviction-block > span {
  color: var(--report-muted);
  font-size: 9px;
}

.conviction-block strong {
  display: block;
  margin-top: 9px;
  color: var(--forecast-ice);
  font-family: var(--font-mono);
  font-size: 48px;
  line-height: 1;
}

.conviction-block strong small {
  font-size: 16px;
}

.conviction-block em {
  display: inline-block;
  margin-top: 12px;
  padding: 2px 8px;
  border: 1px solid currentColor;
  font-size: 10px;
  font-style: normal;
}

.conviction-block p {
  margin-top: 15px;
  color: var(--report-muted);
  font-size: 9px;
  line-height: 1.6;
}

.direction-bullish {
  color: var(--rise);
}

.direction-bearish {
  color: var(--fall);
}

.direction-neutral {
  color: var(--report-gold);
}

.horizon-board {
  display: grid;
  grid-template-columns: repeat(4, minmax(0, 1fr));
  margin: 30px 0 0;
  border-top: 1px solid var(--report-line);
  border-left: 1px solid var(--report-line);
}

.horizon-card {
  display: grid;
  grid-template-columns: 1fr auto;
  gap: 5px 12px;
  min-height: 180px;
  padding: 16px;
  border: 0;
  border-right: 1px solid var(--report-line);
  border-bottom: 1px solid var(--report-line);
  color: var(--report-text);
  text-align: left;
}

.horizon-card:hover,
.horizon-card:focus-visible,
.horizon-card.active {
  border-color: var(--report-gold);
  outline: none;
}

.horizon-card.active {
  background: rgba(213, 166, 74, 0.07);
}

.horizon-name {
  font-weight: 700;
}

.horizon-window,
.horizon-card small {
  color: var(--report-muted);
  font-family: var(--font-mono);
  font-size: 8px;
}

.horizon-card > strong {
  margin-top: 12px;
  color: var(--forecast-ice);
  font-family: var(--font-mono);
  font-size: 28px;
}

.horizon-card > em {
  grid-column: 2;
  align-self: center;
  justify-self: end;
  padding: 1px 6px;
  border: 1px solid currentColor;
  font-size: 8px;
  font-style: normal;
}

.horizon-card > p {
  grid-column: 1 / -1;
  font-family: var(--report-display);
  font-size: 15px;
  line-height: 1.45;
}

.horizon-card > small {
  grid-column: 1 / -1;
}

.forecast-grid {
  display: grid;
  grid-template-columns: minmax(0, 1fr) 286px;
  gap: 42px;
  padding-top: 34px;
}

.forecast-main {
  min-width: 0;
}

.forecast-panel {
  padding-bottom: 30px;
  border-bottom: 1px solid var(--report-line);
}

.forecast-panel + .forecast-panel {
  margin-top: 32px;
}

.panel-heading {
  display: flex;
  align-items: end;
  justify-content: space-between;
  gap: 20px;
  margin-bottom: 16px;
}

.panel-heading > div {
  display: flex;
  align-items: baseline;
  gap: 10px;
}

.section-index {
  color: var(--report-gold);
  font-family: var(--font-mono);
  font-size: 10px;
}

.panel-heading h3 {
  font-family: var(--report-display);
  font-size: 20px;
}

.panel-heading > p {
  color: var(--report-muted);
  font-size: 9px;
  text-align: right;
}

.selected-thesis {
  display: grid;
  grid-template-columns: minmax(0, 1fr) 190px;
  gap: 28px;
  padding-top: 18px;
  border-top: 1px solid var(--report-line);
}

.selected-thesis > div > span,
.condition-block > span,
.resolution-list > span {
  color: var(--forecast-ice);
  font-size: 8px;
}

.selected-thesis h4 {
  margin-top: 7px;
  font-family: var(--report-display);
  font-size: 22px;
  line-height: 1.45;
}

.selected-thesis > div > p {
  margin-top: 10px;
  color: #b8c1cd;
  font-family: var(--report-display);
  font-size: 14px;
  line-height: 1.8;
}

.selected-thesis dl {
  border-left: 1px solid var(--report-line);
}

.selected-thesis dl > div {
  display: flex;
  justify-content: space-between;
  gap: 10px;
  padding: 8px 0 8px 18px;
  border-bottom: 1px solid var(--report-line-soft);
}

.selected-thesis dt {
  color: var(--report-muted);
  font-size: 8px;
}

.selected-thesis dd {
  font-family: var(--font-mono);
  font-size: 10px;
}

.text-warning {
  color: var(--report-gold);
}

.scenario-stack {
  border-top: 1px solid var(--report-line);
}

.scenario-row {
  position: relative;
  display: grid;
  grid-template-columns: 72px minmax(0, 1fr);
  gap: 22px;
  padding: 20px 0;
  border-bottom: 1px solid var(--report-line-soft);
}

.scenario-probability strong {
  font-family: var(--font-mono);
  font-size: 32px;
}

.scenario-probability span {
  color: var(--report-muted);
  font-size: 9px;
}

.scenario-title {
  display: flex;
  align-items: center;
  gap: 8px;
}

.scenario-title h4 {
  font-family: var(--report-display);
  font-size: 16px;
}

.scenario-title > span {
  padding: 1px 6px;
  border: 1px solid var(--report-line);
  font-size: 8px;
}

.scenario-row > div:nth-child(2) > p {
  margin-top: 7px;
  color: #c1c8d3;
  font-size: 10px;
  line-height: 1.6;
}

.scenario-row > div:nth-child(2) > small {
  display: block;
  margin-top: 6px;
  color: var(--report-muted);
  font-size: 9px;
  line-height: 1.55;
}

.scenario-bar {
  position: absolute;
  right: 0;
  bottom: 0;
  left: 94px;
  height: 2px;
  background: var(--report-line-soft);
}

.scenario-bar span {
  display: block;
  height: 100%;
  background: var(--rise);
}

.scenario-bearish .scenario-bar span {
  background: var(--fall);
}

.indicator-grid {
  display: grid;
  grid-template-columns: repeat(3, minmax(0, 1fr));
  border-top: 1px solid var(--report-line);
  border-left: 1px solid var(--report-line);
}

.indicator-cell {
  min-height: 132px;
  padding: 15px;
  border-right: 1px solid var(--report-line);
  border-bottom: 1px solid var(--report-line);
}

.indicator-topline {
  display: flex;
  justify-content: space-between;
  gap: 8px;
  color: var(--report-muted);
  font-size: 8px;
}

.indicator-topline em {
  color: currentColor;
  font-style: normal;
}

.indicator-positive .indicator-topline em {
  color: var(--rise);
}

.indicator-negative .indicator-topline em {
  color: var(--fall);
}

.indicator-mixed .indicator-topline em {
  color: var(--report-gold);
}

.indicator-cell > strong {
  display: block;
  margin-top: 12px;
  font-family: var(--font-mono);
  font-size: 19px;
}

.indicator-cell > p {
  margin-top: 8px;
  color: #aeb8c6;
  font-size: 9px;
  line-height: 1.55;
}

.indicator-cell > small {
  display: block;
  margin-top: 7px;
  color: #6f7c8f;
  font-size: 8px;
}

.experience-coverage {
  display: grid;
  grid-template-columns: repeat(4, minmax(0, 1fr));
  border-top: 1px solid var(--report-line);
  border-left: 1px solid var(--report-line);
}

.experience-coverage > div {
  padding: 12px;
  border-right: 1px solid var(--report-line);
  border-bottom: 1px solid var(--report-line);
}

.experience-coverage span,
.experience-coverage strong {
  display: block;
}

.experience-coverage span {
  color: var(--report-muted);
  font-size: 8px;
}

.experience-coverage strong {
  margin-top: 5px;
  color: var(--forecast-ice);
  font-family: var(--font-mono);
  font-size: 18px;
}

.experience-list {
  border-top: 1px solid var(--report-line);
}

.experience-reference {
  display: grid;
  grid-template-columns: 92px minmax(0, 1fr) 68px;
  gap: 16px;
  padding: 17px 0;
  border-bottom: 1px solid var(--report-line-soft);
}

.experience-reference.muted {
  opacity: 0.58;
}

.experience-id span,
.experience-id small {
  display: block;
  font-family: var(--font-mono);
}

.experience-id span {
  color: var(--forecast-ice);
  font-size: 9px;
}

.experience-id small {
  margin-top: 3px;
  color: var(--report-muted);
  font-size: 8px;
}

.experience-title-row {
  display: flex;
  flex-wrap: wrap;
  align-items: center;
  gap: 6px;
}

.experience-title-row h4 {
  font-family: var(--report-display);
  font-size: 14px;
}

.experience-title-row > span {
  padding: 1px 6px;
  border: 1px solid var(--report-line);
  font-size: 8px;
}

.maturity-validated,
.applicable {
  color: var(--rise);
}

.maturity-candidate {
  color: var(--report-gold);
}

.maturity-observing {
  color: var(--forecast-ice);
}

.not-applicable {
  color: var(--report-muted);
}

.horizon-tag {
  color: #8ebcff !important;
  font-family: var(--font-mono);
}

.experience-reference > div:nth-child(2) > p {
  margin-top: 7px;
  color: #aeb8c6;
  font-size: 9px;
  line-height: 1.6;
}

.promotion-signal {
  display: flex;
  flex-wrap: wrap;
  gap: 7px;
  margin-top: 7px;
  padding: 5px 7px;
  border-left: 2px solid var(--report-gold);
  background: rgba(213, 166, 74, 0.045);
  font-size: 8px;
}

.promotion-signal > span {
  color: var(--report-gold);
}

.promotion-signal > strong {
  color: #d9c28e;
}

.promotion-signal > small {
  margin-left: auto;
  color: var(--report-muted);
  font-family: var(--font-mono);
}

.experience-weight {
  text-align: right;
}

.experience-weight strong,
.experience-weight span {
  display: block;
}

.experience-weight strong {
  font-family: var(--font-mono);
  font-size: 17px;
}

.experience-weight span {
  color: var(--report-muted);
  font-size: 8px;
}

.forecast-rail {
  min-width: 0;
  border-left: 1px solid var(--report-line);
}

.rail-panel {
  padding: 0 0 23px 26px;
}

.rail-panel + .rail-panel {
  margin-top: 23px;
  padding-top: 23px;
  border-top: 1px solid var(--report-line);
}

.rail-heading {
  display: flex;
  justify-content: space-between;
  gap: 8px;
}

.rail-heading span {
  font-family: var(--report-display);
  font-size: 14px;
  font-weight: 700;
}

.rail-heading em {
  color: var(--report-muted);
  font-size: 8px;
  font-style: normal;
}

.condition-block,
.resolution-list {
  margin-top: 14px;
}

.condition-block p,
.condition-block li {
  margin-top: 6px;
  color: #b8c1cd;
  font-size: 9px;
  line-height: 1.6;
}

.condition-block ul {
  margin-top: 6px;
  padding-left: 14px;
}

.condition-block.invalidate > span {
  color: var(--fall);
}

.resolution-list {
  display: grid;
  gap: 6px;
}

.resolution-list code {
  color: #9fc2ff;
  font-family: var(--font-mono);
  font-size: 8px;
}

.revision-list {
  display: grid;
  gap: 12px;
  margin-top: 14px;
  list-style: none;
}

.revision-list li {
  padding-left: 12px;
  border-left: 1px solid var(--report-line);
}

.revision-list li > div {
  display: flex;
  gap: 8px;
  color: var(--report-muted);
  font-family: var(--font-mono);
  font-size: 8px;
}

.revision-list li > div em {
  color: var(--forecast-ice);
  font-style: normal;
}

.revision-invalidated > div em {
  color: var(--fall) !important;
}

.revision-adjusted > div em {
  color: var(--report-gold) !important;
}

.revision-list strong {
  display: block;
  margin-top: 5px;
  font-family: var(--report-display);
  font-size: 11px;
}

.revision-list p {
  margin-top: 4px;
  color: var(--report-muted);
  font-size: 8px;
  line-height: 1.55;
}

.range-row,
.index-rank-row {
  padding: 12px 0;
  border-bottom: 1px solid var(--report-line-soft);
}

.range-row strong,
.range-row span {
  display: inline-block;
}

.range-row span {
  float: right;
  color: var(--report-muted);
  font-family: var(--font-mono);
  font-size: 9px;
}

.range-row p,
.index-rank-row small {
  display: block;
  margin-top: 5px;
  color: var(--report-muted);
  font-size: 8px;
  line-height: 1.55;
}

.index-rank-row {
  display: grid;
  grid-template-columns: 18px minmax(0, 1fr) auto;
  gap: 8px;
}

.index-rank-row > span {
  color: var(--report-gold);
  font-family: var(--font-mono);
  font-size: 9px;
}

.index-rank-row strong {
  display: block;
  font-size: 10px;
}

.index-rank-row > em {
  color: var(--report-muted);
  font-size: 8px;
  font-style: normal;
}

.alloc-panel > strong {
  display: block;
  margin-top: 13px;
  color: var(--rise);
  font-family: var(--report-display);
  font-size: 22px;
}

.alloc-panel > p,
.alloc-panel > small {
  display: block;
  margin-top: 9px;
  color: #aeb8c6;
  font-size: 9px;
  line-height: 1.6;
}

.alloc-panel > small {
  color: var(--report-muted);
}

.forecast-footnote {
  display: grid;
  grid-template-columns: 50px minmax(0, 1fr);
  gap: 14px;
  margin-top: 34px;
  padding: 14px 0 2px;
  border-top: 1px solid var(--report-line);
  color: var(--report-muted);
  font-size: 9px;
  line-height: 1.65;
}

.forecast-footnote strong {
  color: var(--report-gold);
}

@media (max-width: 1120px) {
  .forecast-hero {
    grid-template-columns: 108px minmax(0, 1fr) 168px;
    gap: 22px;
  }

  .forecast-grid {
    grid-template-columns: minmax(0, 1fr) 246px;
    gap: 30px;
  }

  .horizon-board {
    grid-template-columns: repeat(2, minmax(0, 1fr));
  }

  .indicator-grid {
    grid-template-columns: repeat(2, minmax(0, 1fr));
  }
}

@media (max-width: 820px) {
  .forecast-hero {
    grid-template-columns: 1fr;
  }

  .forecast-date-block {
    grid-template-columns: auto auto 1px auto auto;
    align-items: center;
    gap: 8px;
    padding-bottom: 15px;
    border-right: 0;
    border-bottom: 1px solid var(--report-line);
  }

  .forecast-date-block span {
    font-size: 20px;
  }

  .forecast-date-block i {
    height: 22px;
    margin: 0 6px;
  }

  .forecast-grid {
    grid-template-columns: 1fr;
  }

  .forecast-rail {
    border-top: 1px solid var(--report-line);
    border-left: 0;
  }

  .rail-panel {
    padding: 23px 0;
  }

  .rail-panel + .rail-panel {
    margin-top: 0;
  }
}

@media (max-width: 560px) {
  .demo-strip {
    align-items: flex-start;
    flex-wrap: wrap;
  }

  .forecast-id {
    width: 100%;
    margin-left: 0;
  }

  .forecast-thesis h2 {
    font-size: 29px;
  }

  .horizon-board,
  .indicator-grid,
  .experience-coverage {
    grid-template-columns: 1fr;
  }

  .panel-heading {
    align-items: flex-start;
    flex-direction: column;
    gap: 7px;
  }

  .panel-heading > p {
    text-align: left;
  }

  .selected-thesis {
    grid-template-columns: 1fr;
  }

  .selected-thesis dl {
    border-top: 1px solid var(--report-line);
    border-left: 0;
  }

  .selected-thesis dl > div {
    padding-left: 0;
  }

  .scenario-row {
    grid-template-columns: 54px minmax(0, 1fr);
    gap: 14px;
  }

  .scenario-probability strong {
    font-size: 27px;
  }

  .scenario-bar {
    left: 68px;
  }

  .experience-reference {
    grid-template-columns: 1fr 56px;
  }

  .experience-id {
    grid-column: 1 / -1;
  }
}

@media (prefers-reduced-motion: reduce) {
  .horizon-card {
    transition: none;
  }
}
</style>
