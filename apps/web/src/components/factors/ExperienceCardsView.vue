<template>
  <section class="experience-library" aria-labelledby="experience-library-title">
    <div class="library-header">
      <div>
        <p class="library-kicker">个人研究资产</p>
        <h2 id="experience-library-title">从盘面直觉到可测规律</h2>
        <p class="library-intro">
          经验卡记录规则的形成过程、历史证据与反例。当前只读；生成、复盘和晋级由后续 AI 会话中的 skill 完成。
        </p>
      </div>
      <dl class="library-summary">
        <div>
          <dt>经验卡</dt>
          <dd>{{ experiences.length }}</dd>
        </div>
        <div>
          <dt>已验证</dt>
          <dd>{{ validatedCount }}</dd>
        </div>
        <div>
          <dt>观察样本</dt>
          <dd>{{ independentCaseCount }}</dd>
        </div>
      </dl>
    </div>

    <div class="library-toolbar">
      <div class="filter-groups">
        <div class="filter-tabs" role="tablist" aria-label="筛选经验卡成熟度">
          <button
            v-for="filter in filters"
            :key="filter.key"
            type="button"
            role="tab"
            :aria-selected="activeFilter === filter.key"
            :class="{ active: activeFilter === filter.key }"
            @click="activeFilter = filter.key"
          >
            {{ filter.label }}
            <span>{{ filterCount(filter.key) }}</span>
          </button>
        </div>
        <div class="horizon-filter-tabs" role="tablist" aria-label="筛选经验卡适用周期">
          <button
            v-for="filter in horizonFilters"
            :key="filter.key"
            type="button"
            role="tab"
            :aria-selected="activeHorizonFilter === filter.key"
            :class="{ active: activeHorizonFilter === filter.key }"
            @click="activeHorizonFilter = filter.key"
          >
            {{ filter.label }}
          </button>
        </div>
      </div>
      <span class="demo-label">演示数据 · 只读</span>
    </div>

    <div v-if="filteredCards.length === 0" class="experience-empty">当前筛选下没有经验卡。</div>
    <div v-else class="experience-index">
      <article
        v-for="card in filteredCards"
        :key="card.experience_id"
        class="experience-card"
        :class="`card-${card.maturity}`"
        role="button"
        tabindex="0"
        :aria-label="`查看经验卡 ${card.title}`"
        @click="openCard(card)"
        @keydown.enter="openCard(card)"
        @keydown.space.prevent="openCard(card)"
      >
        <div class="status-spine" aria-hidden="true"></div>
        <div class="card-header">
          <div class="card-identity">
            <span>{{ card.experience_id }}</span>
            <small>v{{ card.version }}</small>
          </div>
          <div class="card-status">
            <span :class="`maturity-${card.maturity}`">{{ maturityLabel(card.maturity) }}</span>
            <span :class="`applicability-${card.applicability}`">{{ applicabilityLabel(card.applicability) }}</span>
            <span v-if="latestPromotionLabel(card)" class="promotion-badge">
              {{ latestPromotionLabel(card) }}
            </span>
          </div>
        </div>

        <h3>{{ card.title }}</h3>
        <p class="raw-insight">{{ card.raw_insight }}</p>
        <p class="current-rule">{{ card.current_rule }}</p>

        <div class="evidence-strip">
          <div>
            <span>独立样本</span>
            <strong>{{ card.evidence.independent_cases }}</strong>
          </div>
          <div>
            <span>命中率</span>
            <strong>{{ card.evidence.hit_rate_pct.toFixed(1) }}%</strong>
          </div>
          <div>
            <span>相对基准</span>
            <strong :class="card.evidence.lift_pp >= 0 ? 'positive' : 'negative'">
              {{ signed(card.evidence.lift_pp) }}pp
            </strong>
          </div>
        </div>

        <div class="evidence-track" aria-hidden="true">
          <span class="baseline" :style="{ left: `${card.evidence.baseline_rate_pct}%` }"></span>
          <span class="hit" :style="{ width: `${card.evidence.hit_rate_pct}%` }"></span>
        </div>
        <div class="evidence-segments">
          <span>发现 {{ card.evidence.discovery_cases ?? 0 }}</span>
          <span>留出 {{ card.evidence.holdout_cases ?? 0 }}</span>
          <span>前瞻 {{ card.evidence.prospective_cases ?? 0 }}</span>
          <span>不可结算 {{ card.evidence.unscorable ?? 0 }}</span>
        </div>

        <div class="card-scope">
          <span v-for="item in card.scope" :key="item">{{ item }}</span>
          <span v-for="horizon in card.horizons" :key="horizon" class="horizon-chip">
            {{ horizonLabel(horizon) }}
          </span>
          <small>{{ card.horizon }}</small>
        </div>

        <footer class="card-footer">
          <div class="future-factors">
            <span>候选因子</span>
            <strong>{{ card.future_factor_candidates[0] }}</strong>
          </div>
          <span>查看研究档案</span>
        </footer>
      </article>
    </div>

    <Teleport to="body">
      <div
        v-if="selectedCard"
        class="detail-overlay"
        role="presentation"
        @click.self="selectedCard = null"
      >
        <aside
          class="detail-drawer"
          role="dialog"
          aria-modal="true"
          :aria-labelledby="`experience-${selectedCard.experience_id}`"
        >
          <header class="drawer-header">
            <div class="drawer-id">
              <span>{{ selectedCard.experience_id }}</span>
              <small>v{{ selectedCard.version }}</small>
              <em :class="`maturity-${selectedCard.maturity}`">{{ maturityLabel(selectedCard.maturity) }}</em>
            </div>
            <button type="button" class="drawer-close" aria-label="关闭经验卡详情" @click="selectedCard = null">
              关闭
            </button>
          </header>

          <div class="drawer-body">
            <div v-if="detailLoading" class="drawer-state">加载经验卡详情...</div>
            <div v-else-if="detailError" class="drawer-state drawer-state-error">{{ detailError }}</div>
            <template v-else>
            <h2 :id="`experience-${selectedCard.experience_id}`">{{ selectedCard.title }}</h2>
            <p class="drawer-raw">{{ selectedCard.raw_insight }}</p>
            <div class="drawer-horizons">
              <span>适用周期</span>
              <em v-for="horizon in selectedCard.horizons" :key="horizon">
                {{ horizonLabel(horizon) }}
              </em>
            </div>

            <section class="drawer-section">
              <div class="drawer-section-title">
                <span>01</span>
                <h3>当前量化定义</h3>
              </div>
              <p>{{ selectedCard.current_rule }}</p>
              <ul class="condition-list">
                <li v-for="condition in selectedCard.trigger_conditions" :key="condition">{{ condition }}</li>
              </ul>
              <div class="outcome-box">
                <span>结果口径</span>
                <p>{{ selectedCard.outcome_definition }}</p>
              </div>
            </section>

            <section class="drawer-section">
              <div class="drawer-section-title">
                <span>02</span>
                <h3>历史证据</h3>
              </div>
              <div class="drawer-evidence">
                <div>
                  <span>独立事件</span>
                  <strong>{{ selectedCard.evidence.independent_cases }}</strong>
                </div>
                <div>
                  <span>命中 / 部分 / 失败</span>
                  <strong>
                    {{ selectedCard.evidence.hits }} /
                    {{ selectedCard.evidence.partial_hits }} /
                    {{ selectedCard.evidence.misses }}
                  </strong>
                </div>
                <div>
                  <span>命中率 vs 基准</span>
                  <strong>
                    {{ selectedCard.evidence.hit_rate_pct.toFixed(1) }}% vs
                    {{ selectedCard.evidence.baseline_rate_pct.toFixed(1) }}%
                  </strong>
                </div>
                <div>
                  <span>发现 / 留出 / 前瞻</span>
                  <strong>
                    {{ selectedCard.evidence.discovery_cases ?? 0 }} /
                    {{ selectedCard.evidence.holdout_cases ?? 0 }} /
                    {{ selectedCard.evidence.prospective_cases ?? 0 }}
                  </strong>
                </div>
                <div>
                  <span>90% Wilson 区间</span>
                  <strong>
                    {{ (selectedCard.evidence.wilson_low_pct ?? 0).toFixed(1) }}%–
                    {{ (selectedCard.evidence.wilson_high_pct ?? 0).toFixed(1) }}%
                  </strong>
                </div>
                <div>
                  <span>不可结算</span>
                  <strong>{{ selectedCard.evidence.unscorable ?? 0 }}</strong>
                </div>
              </div>
              <p class="evidence-note">{{ selectedCard.evidence.note }}</p>
              <p class="evidence-period">评估区间：{{ selectedCard.evidence.evaluation_period }}</p>
            </section>

            <section class="drawer-section drawer-two-column">
              <div>
                <div class="drawer-section-title">
                  <span>03</span>
                  <h3>为什么可能有效</h3>
                </div>
                <p>{{ selectedCard.historical_logic }}</p>
              </div>
              <div>
                <div class="drawer-section-title">
                  <span>04</span>
                  <h3>已记录反例</h3>
                </div>
                <ul class="counterexample-list">
                  <li v-for="item in selectedCard.counterexamples" :key="item">{{ item }}</li>
                </ul>
              </div>
            </section>

            <section class="drawer-section">
              <div class="drawer-section-title">
                <span>05</span>
                <h3>未来因子映射</h3>
              </div>
              <div class="factor-mapping">
                <code v-for="item in selectedCard.future_factor_candidates" :key="item">{{ item }}</code>
              </div>
            </section>

            <section class="drawer-section">
              <div class="drawer-section-title">
                <span>06</span>
                <h3>成熟度晋升</h3>
              </div>
              <ol v-if="(selectedCard.maturity_events?.length ?? 0) > 0" class="maturity-track">
                <li v-for="event in selectedCard.maturity_events ?? []" :key="`${event.date}-${event.to_maturity}`">
                  <span>{{ event.date }}</span>
                  <strong>
                    {{ maturityLabel(event.from_maturity ?? event.from ?? 'observing') }} →
                    {{ maturityLabel(event.to_maturity ?? event.to ?? 'observing') }}
                  </strong>
                  <p>{{ event.reason }}</p>
                </li>
              </ol>
              <p v-else class="empty-maturity">尚未发生晋升，继续积累观察数据。</p>
            </section>

            <section class="drawer-section">
              <div class="drawer-section-title">
                <span>07</span>
                <h3>最近案例</h3>
              </div>
              <div v-if="(selectedCard.recent_cases?.length ?? 0) > 0" class="recent-case-list">
                <div
                  v-for="item in selectedCard.recent_cases?.slice(0, 10) ?? []"
                  :key="item.case_id"
                  class="recent-case-row"
                >
                  <span>{{ item.occurrence_date }}</span>
                  <strong>{{ horizonLabel(item.horizon_key) }}</strong>
                  <em>{{ item.outcome_status }}</em>
                  <p>{{ item.case_kind }} · 调整 {{ signed(item.adjustment_pct) }}pp</p>
                </div>
              </div>
              <p v-else class="empty-maturity">暂无案例记录。</p>
            </section>

            <section class="drawer-section">
              <div class="drawer-section-title">
                <span>08</span>
                <h3>版本轨迹</h3>
              </div>
              <ol class="version-track">
                <li v-for="version in selectedCard.versions ?? []" :key="version.version">
                  <strong>v{{ version.version }}</strong>
                  <time>{{ version.date }}</time>
                  <p>{{ version.summary }}</p>
                </li>
              </ol>
            </section>
            </template>
          </div>
        </aside>
      </div>
    </Teleport>
  </section>
</template>

<script setup lang="ts">
/**
 * 因子中心经验卡页签。
 *
 * 只读展示经验卡成熟度、证据和历史版本；编辑与晋级由后续 AI skill 负责。
 */

import { computed, ref } from 'vue'

import { getErrorMessage } from '../../api/client'
import { fetchExperienceCard } from '../../api/experienceCards'
import type {
  ExperienceApplicability,
  ExperienceMaturity,
  ExperienceMaturityEvent,
  ForecastHorizonKey,
  MarketExperienceCard,
} from '../../types/api'

type ExperienceFilter = 'all' | ExperienceMaturity
type HorizonFilter = 'all' | 'short' | 'medium' | 'long'

const props = withDefaults(
  defineProps<{
    experiences: MarketExperienceCard[]
    demo?: boolean
  }>(),
  { demo: false },
)

const activeFilter = ref<ExperienceFilter>('all')
const activeHorizonFilter = ref<HorizonFilter>('all')
const selectedCard = ref<MarketExperienceCard | null>(null)
const detailLoading = ref(false)
const detailError = ref('')

const filters: Array<{ key: ExperienceFilter; label: string }> = [
  { key: 'all', label: '全部' },
  { key: 'validated', label: '已验证' },
  { key: 'candidate', label: '候选' },
  { key: 'observing', label: '观察中' },
]

const horizonFilters: Array<{ key: HorizonFilter; label: string }> = [
  { key: 'all', label: '全部周期' },
  { key: 'short', label: '短线' },
  { key: 'medium', label: '中线' },
  { key: 'long', label: '长线' },
]

const filteredCards = computed(() =>
  props.experiences.filter(card => {
    const maturityMatches =
      activeFilter.value === 'all' || card.maturity === activeFilter.value
    return maturityMatches && matchesHorizon(card, activeHorizonFilter.value)
  }),
)

const validatedCount = computed(
  () => props.experiences.filter(card => card.maturity === 'validated').length,
)

const independentCaseCount = computed(() =>
  props.experiences.reduce((total, card) => total + card.evidence.independent_cases, 0),
)

/**
 * 统计指定成熟度下的经验卡数量。
 *
 * @param filter - 当前筛选状态
 * @returns 经验卡数量
 */
function filterCount(filter: ExperienceFilter): number {
  return props.experiences.filter(card => {
    const maturityMatches = filter === 'all' || card.maturity === filter
    return maturityMatches && matchesHorizon(card, activeHorizonFilter.value)
  }).length
}

/**
 * 判断经验卡是否适用于当前周期筛选。
 *
 * @param card - 经验卡
 * @param filter - 周期筛选
 * @returns 是否匹配
 */
function matchesHorizon(card: MarketExperienceCard, filter: HorizonFilter): boolean {
  if (filter === 'all') return true
  return card.horizons.some(horizon => horizonBucket(horizon) === filter)
}

/**
 * 将具体预测周期归入短线、中线或长线。
 *
 * @param horizon - 预测周期
 * @returns 分类
 */
function horizonBucket(horizon: ForecastHorizonKey): Exclude<HorizonFilter, 'all'> {
  if (horizon === 'next_day' || horizon === 'next_week') return 'short'
  if (horizon === 'next_month') return 'medium'
  return 'long'
}

/**
 * 映射预测周期中文标签。
 *
 * @param horizon - 预测周期
 * @returns 中文标签
 */
function horizonLabel(horizon: ForecastHorizonKey): string {
  const labels: Record<ForecastHorizonKey, string> = {
    next_day: '日',
    next_week: '周',
    next_month: '月',
    next_year: '年',
  }
  return labels[horizon]
}

/**
 * 获取经验卡最近一次成熟度变化。
 *
 * @param card - 经验卡
 * @returns 最近晋升事件；从未晋升时返回 null
 */
function latestMaturityEvent(card: MarketExperienceCard): ExperienceMaturityEvent | null {
  if (!card.maturity_events?.length) return null
  const sorted = [...card.maturity_events].sort((left, right) =>
    left.date.localeCompare(right.date),
  )
  return sorted[sorted.length - 1] ?? null
}

/**
 * 映射成熟度晋升标签。
 *
 * @param event - 晋升事件
 * @returns 中文标签
 */
function promotionLabel(event: ExperienceMaturityEvent): string {
  return `${maturityLabel(event.from_maturity ?? event.from ?? 'observing')}→${maturityLabel(event.to_maturity ?? event.to ?? 'observing')}`
}

/**
 * 获取经验卡最近晋升的中文标签。
 *
 * @param card - 经验卡
 * @returns 晋升标签；没有晋升时为空白
 */
function latestPromotionLabel(card: MarketExperienceCard): string {
  const event = latestMaturityEvent(card)
  return event ? promotionLabel(event) : ''
}

/**
 * 打开经验卡详情；真实模式下按需读取版本、晋升和案例。
 *
 * @param card - 列表中的经验卡
 */
async function openCard(card: MarketExperienceCard): Promise<void> {
  selectedCard.value = card
  detailError.value = ''
  if (props.demo) return
  detailLoading.value = true
  try {
    const detail = await fetchExperienceCard(card.experience_id)
    if (selectedCard.value?.experience_id === card.experience_id) {
      selectedCard.value = detail
    }
  } catch (error) {
    detailError.value = getErrorMessage(error, '经验卡详情加载失败')
  } finally {
    detailLoading.value = false
  }
}

/**
 * 映射成熟度中文标签。
 *
 * @param maturity - 成熟度状态
 * @returns 中文标签
 */
function maturityLabel(maturity: ExperienceMaturity): string {
  const labels: Record<ExperienceMaturity, string> = {
    observing: '观察中',
    candidate: '候选规则',
    validated: '已验证',
  }
  return labels[maturity]
}

/**
 * 映射当前适用状态。
 *
 * @param applicability - 适用状态
 * @returns 中文标签
 */
function applicabilityLabel(applicability: ExperienceApplicability): string {
  const labels: Record<ExperienceApplicability, string> = {
    active: '当前适用',
    watch: '重点观察',
    inactive: '当前不触发',
  }
  return labels[applicability]
}

/**
 * 格式化带正负号的百分点。
 *
 * @param value - 百分点数值
 * @returns 带符号文本
 */
function signed(value: number): string {
  return `${value > 0 ? '+' : ''}${value.toFixed(1)}`
}
</script>

<style scoped>
.experience-library {
  --experience-green: #35c58b;
  --experience-gold: #d5a64a;
  --experience-blue: #72a7ff;
  --experience-panel: #172235;
  display: flex;
  flex-direction: column;
  gap: 20px;
}

.library-header {
  display: grid;
  grid-template-columns: minmax(0, 1fr) auto;
  gap: 32px;
  align-items: end;
  padding: 28px 30px 25px;
  border: 1px solid var(--border);
  background:
    linear-gradient(120deg, rgba(59, 130, 246, 0.08), transparent 44%),
    var(--surface);
}

.library-kicker {
  margin-bottom: 8px;
  color: var(--experience-blue);
  font-size: 10px;
  font-weight: 700;
  letter-spacing: 0.1em;
}

.library-header h2 {
  font-family: "Source Han Serif SC", "Noto Serif CJK SC", "Songti SC", Georgia, serif;
  font-size: clamp(25px, 3vw, 36px);
  line-height: 1.28;
}

.library-intro {
  max-width: 720px;
  margin-top: 11px;
  color: var(--text-muted);
  font-size: 12px;
  line-height: 1.72;
}

.library-summary {
  display: grid;
  grid-template-columns: repeat(3, minmax(82px, 1fr));
  min-width: 300px;
  border: 1px solid var(--border);
}

.library-summary div {
  padding: 13px 15px;
}

.library-summary div + div {
  border-left: 1px solid var(--border);
}

.library-summary dt {
  color: var(--text-muted);
  font-size: 9px;
}

.library-summary dd {
  margin-top: 5px;
  color: var(--text);
  font-family: var(--font-mono);
  font-size: 22px;
  line-height: 1;
}

.library-toolbar {
  display: flex;
  align-items: center;
  justify-content: space-between;
  gap: 16px;
}

.filter-groups {
  display: flex;
  flex-wrap: wrap;
  align-items: center;
  gap: 12px;
}

.filter-tabs {
  display: flex;
  flex-wrap: wrap;
  gap: 4px;
}

.horizon-filter-tabs {
  display: flex;
  flex-wrap: wrap;
  gap: 4px;
  padding-left: 12px;
  border-left: 1px solid var(--border);
}

.filter-tabs button,
.horizon-filter-tabs button {
  display: inline-flex;
  align-items: center;
  gap: 8px;
  padding: 7px 11px;
  border: 1px solid var(--border);
  background: transparent;
  color: var(--text-muted);
  font-size: 11px;
}

.filter-tabs button span {
  color: #65748b;
  font-family: var(--font-mono);
  font-size: 9px;
}

.filter-tabs button:hover,
.filter-tabs button:focus-visible,
.filter-tabs button.active,
.horizon-filter-tabs button:hover,
.horizon-filter-tabs button:focus-visible,
.horizon-filter-tabs button.active {
  border-color: var(--experience-blue);
  color: var(--text);
  outline: none;
}

.filter-tabs button.active,
.horizon-filter-tabs button.active {
  background: rgba(114, 167, 255, 0.08);
}

.demo-label {
  color: var(--experience-gold);
  font-size: 9px;
}

.experience-index {
  display: grid;
  grid-template-columns: repeat(2, minmax(0, 1fr));
  gap: 14px;
}

.experience-empty {
  padding: 60px;
  border: 1px solid var(--border);
  color: var(--text-muted);
  text-align: center;
}

.experience-card {
  position: relative;
  display: flex;
  min-height: 365px;
  flex-direction: column;
  padding: 19px 20px 16px 24px;
  border: 1px solid var(--border);
  background: var(--surface);
  cursor: pointer;
  outline: none;
}

.experience-card:hover,
.experience-card:focus-visible {
  border-color: rgba(114, 167, 255, 0.65);
}

.status-spine {
  position: absolute;
  top: -1px;
  bottom: -1px;
  left: -1px;
  width: 4px;
}

.card-validated .status-spine {
  background: var(--experience-green);
}

.card-candidate .status-spine {
  background: var(--experience-gold);
}

.card-observing .status-spine {
  background: var(--experience-blue);
}

.card-header {
  display: flex;
  align-items: center;
  justify-content: space-between;
  gap: 12px;
}

.card-identity {
  display: flex;
  align-items: baseline;
  gap: 6px;
}

.card-identity > span,
.card-identity > small {
  font-family: var(--font-mono);
}

.card-identity > span {
  color: var(--experience-blue);
  font-size: 9px;
}

.card-identity > small {
  color: var(--text-muted);
  font-size: 8px;
}

.card-status {
  display: flex;
  flex-wrap: wrap;
  justify-content: flex-end;
  gap: 5px;
}

.card-status > span {
  padding: 1px 6px;
  border: 1px solid var(--border);
  font-size: 8px;
}

.maturity-validated {
  border-color: rgba(53, 197, 139, 0.45) !important;
  color: var(--experience-green);
}

.maturity-candidate {
  border-color: rgba(213, 166, 74, 0.45) !important;
  color: var(--experience-gold);
}

.maturity-observing {
  border-color: rgba(114, 167, 255, 0.45) !important;
  color: var(--experience-blue);
}

.applicability-active {
  color: var(--experience-green);
}

.applicability-watch {
  color: var(--experience-gold);
}

.applicability-inactive {
  color: var(--text-muted);
}

.promotion-badge {
  border-color: rgba(213, 166, 74, 0.45) !important;
  color: var(--experience-gold);
}

.experience-card h3 {
  margin-top: 19px;
  font-family: "Source Han Serif SC", "Noto Serif CJK SC", "Songti SC", Georgia, serif;
  font-size: 20px;
  line-height: 1.4;
}

.raw-insight {
  margin-top: 9px;
  color: var(--text);
  font-size: 12px;
  line-height: 1.65;
}

.current-rule {
  display: -webkit-box;
  overflow: hidden;
  margin-top: 9px;
  color: var(--text-muted);
  font-size: 10px;
  line-height: 1.65;
  -webkit-box-orient: vertical;
  -webkit-line-clamp: 2;
}

.evidence-strip {
  display: grid;
  grid-template-columns: repeat(3, minmax(0, 1fr));
  margin-top: 18px;
  border-top: 1px solid var(--border);
  border-bottom: 1px solid var(--border);
}

.evidence-strip > div {
  padding: 10px 10px 9px 0;
}

.evidence-strip > div + div {
  padding-left: 12px;
  border-left: 1px solid var(--border);
}

.evidence-strip span,
.evidence-strip strong {
  display: block;
}

.evidence-strip span {
  color: var(--text-muted);
  font-size: 8px;
}

.evidence-strip strong {
  margin-top: 4px;
  color: var(--text);
  font-family: var(--font-mono);
  font-size: 15px;
  font-weight: 500;
}

.evidence-strip strong.positive {
  color: var(--experience-green);
}

.evidence-strip strong.negative {
  color: var(--danger);
}

.evidence-track {
  position: relative;
  height: 3px;
  margin-top: 12px;
  background: rgba(148, 163, 184, 0.15);
}

.evidence-track .hit {
  position: absolute;
  top: 0;
  bottom: 0;
  left: 0;
  background: var(--experience-green);
}

.evidence-track .baseline {
  position: absolute;
  z-index: 1;
  top: -3px;
  width: 1px;
  height: 9px;
  background: var(--text-muted);
}

.evidence-segments {
  display: flex;
  flex-wrap: wrap;
  gap: 5px 12px;
  margin-top: 10px;
  color: var(--text-muted);
  font-family: var(--font-mono);
  font-size: 8px;
}

.card-scope {
  display: flex;
  flex-wrap: wrap;
  gap: 5px;
  margin-top: 14px;
}

.card-scope span,
.card-scope small {
  padding: 1px 6px;
  border: 1px solid var(--border);
  color: var(--text-muted);
  font-size: 8px;
}

.card-scope small {
  margin-left: auto;
  border-color: transparent;
}

.card-scope .horizon-chip {
  border-color: rgba(114, 167, 255, 0.28);
  color: #9fc2ff;
  font-family: var(--font-mono);
}

.card-footer {
  display: flex;
  align-items: end;
  justify-content: space-between;
  gap: 16px;
  margin-top: auto;
  padding-top: 16px;
}

.future-factors span,
.future-factors strong {
  display: block;
}

.future-factors span {
  color: var(--text-muted);
  font-size: 8px;
}

.future-factors strong {
  margin-top: 3px;
  color: var(--experience-blue);
  font-family: var(--font-mono);
  font-size: 9px;
  font-weight: 500;
}

.card-footer > span {
  color: var(--text-muted);
  font-size: 9px;
}

.detail-overlay {
  position: fixed;
  z-index: 200;
  inset: 0;
  display: flex;
  justify-content: flex-end;
  background: rgba(3, 8, 18, 0.74);
  backdrop-filter: blur(5px);
}

.detail-drawer {
  width: min(720px, 92vw);
  height: 100%;
  overflow-y: auto;
  border-left: 1px solid var(--border);
  background: #111b2d;
  box-shadow: -20px 0 70px rgba(0, 0, 0, 0.4);
}

.drawer-header {
  position: sticky;
  z-index: 2;
  top: 0;
  display: flex;
  align-items: center;
  justify-content: space-between;
  gap: 16px;
  padding: 15px 24px;
  border-bottom: 1px solid var(--border);
  background: rgba(17, 27, 45, 0.96);
  backdrop-filter: blur(10px);
}

.drawer-id {
  display: flex;
  align-items: center;
  gap: 8px;
}

.drawer-id span,
.drawer-id small {
  font-family: var(--font-mono);
}

.drawer-id span {
  color: var(--experience-blue);
  font-size: 10px;
}

.drawer-id small {
  color: var(--text-muted);
  font-size: 9px;
}

.drawer-id em {
  padding: 1px 6px;
  border: 1px solid var(--border);
  font-size: 8px;
  font-style: normal;
}

.drawer-close {
  padding: 5px 11px;
  border: 1px solid var(--border);
  background: transparent;
  color: var(--text-muted);
  font-size: 10px;
}

.drawer-close:hover,
.drawer-close:focus-visible {
  border-color: var(--experience-blue);
  color: var(--text);
  outline: none;
}

.drawer-body {
  padding: 30px 32px 48px;
}

.drawer-state {
  padding: 80px 20px;
  color: var(--text-muted);
  font-size: 11px;
  text-align: center;
}

.drawer-state-error {
  color: var(--danger);
}

.drawer-body > h2 {
  font-family: "Source Han Serif SC", "Noto Serif CJK SC", "Songti SC", Georgia, serif;
  font-size: 30px;
  line-height: 1.36;
}

.drawer-raw {
  margin-top: 12px;
  padding-left: 16px;
  border-left: 2px solid var(--experience-gold);
  color: #c4ccd8;
  font-size: 12px;
  line-height: 1.75;
}

.drawer-horizons {
  display: flex;
  flex-wrap: wrap;
  align-items: center;
  gap: 6px;
  margin-top: 15px;
}

.drawer-horizons > span {
  margin-right: 3px;
  color: var(--text-muted);
  font-size: 9px;
}

.drawer-horizons em {
  padding: 2px 7px;
  border: 1px solid rgba(114, 167, 255, 0.3);
  color: #9fc2ff;
  font-family: var(--font-mono);
  font-size: 9px;
  font-style: normal;
}

.drawer-section {
  margin-top: 30px;
  padding-top: 27px;
  border-top: 1px solid var(--border);
}

.drawer-section-title {
  display: flex;
  align-items: baseline;
  gap: 9px;
  margin-bottom: 13px;
}

.drawer-section-title > span {
  color: var(--experience-gold);
  font-family: var(--font-mono);
  font-size: 9px;
}

.drawer-section-title h3 {
  font-size: 14px;
}

.drawer-section > p,
.drawer-two-column > div > p {
  color: #bac4d2;
  font-size: 11px;
  line-height: 1.75;
}

.condition-list,
.counterexample-list {
  display: grid;
  gap: 8px;
  margin-top: 14px;
  list-style: none;
}

.condition-list li,
.counterexample-list li {
  position: relative;
  padding-left: 16px;
  color: #aab5c4;
  font-size: 10px;
  line-height: 1.65;
}

.condition-list li::before,
.counterexample-list li::before {
  position: absolute;
  top: 7px;
  left: 0;
  width: 6px;
  height: 1px;
  background: var(--experience-blue);
  content: "";
}

.counterexample-list li::before {
  background: var(--danger);
}

.outcome-box {
  margin-top: 16px;
  padding: 13px 15px;
  border: 1px solid var(--border);
  background: rgba(114, 167, 255, 0.04);
}

.outcome-box span {
  color: var(--experience-blue);
  font-size: 9px;
}

.outcome-box p {
  margin-top: 6px;
  color: #c1cad6;
  font-size: 10px;
  line-height: 1.7;
}

.drawer-evidence {
  display: grid;
  grid-template-columns: repeat(3, minmax(0, 1fr));
  border-top: 1px solid var(--border);
  border-left: 1px solid var(--border);
}

.drawer-evidence > div {
  padding: 13px;
  border-right: 1px solid var(--border);
  border-bottom: 1px solid var(--border);
}

.drawer-evidence span,
.drawer-evidence strong {
  display: block;
}

.drawer-evidence span {
  color: var(--text-muted);
  font-size: 8px;
}

.drawer-evidence strong {
  margin-top: 6px;
  color: var(--text);
  font-family: var(--font-mono);
  font-size: 14px;
}

.evidence-note,
.evidence-period {
  margin-top: 11px;
}

.evidence-period {
  color: #6f7d90 !important;
  font-family: var(--font-mono);
  font-size: 9px !important;
}

.drawer-two-column {
  display: grid;
  grid-template-columns: repeat(2, minmax(0, 1fr));
  gap: 28px;
}

.factor-mapping {
  display: flex;
  flex-wrap: wrap;
  gap: 7px;
}

.factor-mapping code {
  padding: 4px 8px;
  border: 1px solid rgba(114, 167, 255, 0.25);
  background: rgba(114, 167, 255, 0.06);
  color: #9fc2ff;
  font-family: var(--font-mono);
  font-size: 9px;
}

.maturity-track {
  display: grid;
  gap: 10px;
  list-style: none;
}

.maturity-track li {
  display: grid;
  grid-template-columns: 92px 150px minmax(0, 1fr);
  gap: 12px;
  align-items: baseline;
  padding: 10px 0;
  border-bottom: 1px solid var(--border);
}

.maturity-track li > span {
  color: var(--text-muted);
  font-family: var(--font-mono);
  font-size: 9px;
}

.maturity-track li > strong {
  color: var(--experience-gold);
  font-size: 10px;
}

.maturity-track li > p {
  color: #aab5c4;
  font-size: 10px;
  line-height: 1.6;
}

.empty-maturity {
  color: var(--text-muted);
  font-size: 10px;
}

.recent-case-list {
  border-top: 1px solid var(--border);
}

.recent-case-row {
  display: grid;
  grid-template-columns: 92px 42px 70px minmax(0, 1fr);
  gap: 10px;
  align-items: baseline;
  padding: 9px 0;
  border-bottom: 1px solid var(--border);
  font-size: 9px;
}

.recent-case-row > span {
  color: var(--text-muted);
  font-family: var(--font-mono);
}

.recent-case-row > strong {
  color: var(--experience-blue);
}

.recent-case-row > em {
  color: var(--experience-gold);
  font-style: normal;
}

.recent-case-row > p {
  color: var(--text-muted);
  text-align: right;
}

.version-track {
  position: relative;
  display: grid;
  gap: 16px;
  margin-left: 5px;
  padding-left: 20px;
  list-style: none;
}

.version-track::before {
  position: absolute;
  top: 5px;
  bottom: 5px;
  left: 3px;
  width: 1px;
  background: var(--border);
  content: "";
}

.version-track li {
  position: relative;
  display: grid;
  grid-template-columns: 48px 92px minmax(0, 1fr);
  gap: 10px;
  align-items: baseline;
}

.version-track li::before {
  position: absolute;
  top: 6px;
  left: -20px;
  width: 7px;
  height: 7px;
  border: 1px solid var(--experience-blue);
  background: #111b2d;
  content: "";
  transform: rotate(45deg);
}

.version-track strong {
  color: var(--experience-blue);
  font-family: var(--font-mono);
  font-size: 10px;
}

.version-track time {
  color: var(--text-muted);
  font-family: var(--font-mono);
  font-size: 9px;
}

.version-track p {
  color: #aab5c4;
  font-size: 10px;
  line-height: 1.6;
}

@media (max-width: 1080px) {
  .library-header {
    grid-template-columns: 1fr;
  }

  .library-summary {
    min-width: 0;
  }

  .experience-index {
    grid-template-columns: 1fr;
  }
}

@media (max-width: 680px) {
  .library-header {
    padding: 22px 19px;
  }

  .library-toolbar {
    align-items: flex-start;
    flex-direction: column;
  }

  .filter-groups {
    width: 100%;
    align-items: flex-start;
    flex-direction: column;
  }

  .horizon-filter-tabs {
    width: 100%;
    padding-top: 8px;
    padding-left: 0;
    border-top: 1px solid var(--border);
    border-left: 0;
  }

  .experience-card {
    min-height: 0;
  }

  .evidence-strip {
    grid-template-columns: 1fr;
  }

  .evidence-strip > div + div {
    padding-left: 0;
    border-top: 1px solid var(--border);
    border-left: 0;
  }

  .drawer-body {
    padding: 24px 19px 42px;
  }

  .drawer-body > h2 {
    font-size: 24px;
  }

  .drawer-evidence,
  .drawer-two-column {
    grid-template-columns: 1fr;
  }

  .maturity-track li {
    grid-template-columns: 1fr;
    gap: 4px;
  }

  .recent-case-row {
    grid-template-columns: 1fr auto;
  }

  .recent-case-row > p {
    grid-column: 1 / -1;
    text-align: left;
  }

  .version-track li {
    grid-template-columns: 42px minmax(0, 1fr);
  }

  .version-track p {
    grid-column: 1 / -1;
  }
}

@media (prefers-reduced-motion: reduce) {
  .experience-card,
  .drawer-close {
    transition: none;
  }
}
</style>
