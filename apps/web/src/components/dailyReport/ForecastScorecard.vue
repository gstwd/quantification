<template>
  <section class="scorecard" aria-labelledby="forecast-scorecard-title">
    <div class="scorecard-heading">
      <div>
        <span class="section-index">S</span>
        <h3 id="forecast-scorecard-title">预测成绩单</h3>
      </div>
      <p>
        方向按周期中性带判定（{{ bandText }}）；Brier 越小越准。经验增益只适用于四周期存量预测，情景路径预测不做经验调整。
      </p>
    </div>

    <p v-if="demo" class="scorecard-empty">演示模式不读取成绩单。</p>
    <p v-else-if="loading" class="scorecard-empty">加载成绩单...</p>
    <p v-else-if="error" class="scorecard-empty">成绩单加载失败：{{ error }}</p>
    <p v-else-if="!data || data.rows.length === 0" class="scorecard-empty">还没有已结算的预测。</p>

    <template v-else>
      <div class="scorecard-table" role="table">
        <div class="scorecard-row head" role="row">
          <span role="columnheader">周期</span>
          <span role="columnheader">已结算 / 计分</span>
          <span role="columnheader">方向命中</span>
          <span role="columnheader">规则全中</span>
          <span role="columnheader">Brier 最终</span>
          <span role="columnheader">Brier 基础</span>
          <span role="columnheader">经验增益</span>
          <span role="columnheader">Brier 基率</span>
          <span role="columnheader">推翻</span>
        </div>
        <div
          v-for="row in data.rows"
          :key="`${row.horizon_key}-${row.caliber}`"
          class="scorecard-row"
          :class="{ legacy: row.caliber !== data.current_caliber }"
          role="row"
        >
          <span role="cell">
            <strong>{{ horizonLabel(row.horizon_key) }}</strong>
            <small v-if="row.caliber !== data.current_caliber">存量口径 {{ row.caliber }}</small>
          </span>
          <span role="cell">{{ row.resolved }} / {{ row.scored }}</span>
          <span role="cell">{{ pct(row.direction_hit_rate_pct) }}</span>
          <span role="cell">{{ pct(row.rules_all_hit_rate_pct) }}</span>
          <span role="cell">{{ num(row.mean_brier) }}</span>
          <span role="cell">{{ num(row.mean_base_brier) }}</span>
          <span
            role="cell"
            :class="{
              gain: (row.experience_gain ?? 0) > 0,
              loss: (row.experience_gain ?? 0) < 0,
            }"
          >{{ signedNum(row.experience_gain) }}</span>
          <span role="cell">{{ num(row.mean_climatology_brier) }}</span>
          <span role="cell">{{ row.invalidated }}</span>
        </div>
      </div>

      <div v-if="calibrationRows.length" class="calibration">
        <span class="calibration-title">校准：预测概率 vs 实际命中率（当前口径）</span>
        <div v-for="item in calibrationRows" :key="item.key" class="calibration-row">
          <span>{{ item.label }}</span>
          <span>预测 {{ item.bucket.mean_probability_pct.toFixed(0) }}%</span>
          <span>实际 {{ item.bucket.hit_rate_pct.toFixed(0) }}%</span>
          <small>{{ item.bucket.count }} 次</small>
        </div>
      </div>

      <p v-if="thinSample" class="scorecard-note">
        每个周期计分样本不足 {{ minSample }} 次，统计只作参考。
      </p>

      <div v-if="styleRows.length" class="style-scores">
        <span class="calibration-title">
          风格对判断（口径 style_pair_v1，20 日比值中性带 {{ styleBandText }}）：两轴一致 / 背离分组看一致时是否更准
        </span>
        <div class="scorecard-table" role="table">
          <div class="scorecard-row style head" role="row">
            <span role="columnheader">风格对</span>
            <span role="columnheader">已结算 / 计分</span>
            <span role="columnheader">判断命中</span>
            <span role="columnheader">Brier</span>
            <span role="columnheader">三分类 Brier</span>
            <span role="columnheader">Brier 基率</span>
            <span role="columnheader">两轴一致命中</span>
            <span role="columnheader">两轴背离命中</span>
          </div>
          <div v-for="row in styleRows" :key="row.pair_key" class="scorecard-row style" role="row">
            <span role="cell"><strong>{{ row.label }}</strong></span>
            <span role="cell">{{ row.resolved }} / {{ row.scored }}</span>
            <span role="cell">{{ pct(row.hit_rate_pct) }}</span>
            <span role="cell">{{ num(row.mean_brier) }}</span>
            <span role="cell">{{ num(row.mean_multiclass_brier) }}</span>
            <span role="cell">{{ num(row.mean_climatology_brier) }}</span>
            <span role="cell">{{ pct(row.aligned_hit_rate_pct) }} <small>{{ row.aligned_scored }} 次</small></span>
            <span role="cell">{{ pct(row.diverged_hit_rate_pct) }} <small>{{ row.diverged_scored }} 次</small></span>
          </div>
        </div>
      </div>
    </template>
  </section>
</template>

<script setup lang="ts">
/**
 * 个人预测成绩单：按周期与结算口径展示命中率、Brier、经验增益与校准；
 * 另按风格对展示风格判断成绩，并分两轴一致 / 背离统计命中率。
 *
 * 只读 `/api/market-forecasts/scorecard`；演示模式下不请求。
 */

import { computed, onMounted, ref } from 'vue'

import { getErrorMessage } from '../../api/client'
import { fetchForecastScorecard } from '../../api/marketForecasts'
import type {
  ForecastCalibrationBucket,
  ForecastHorizonKey,
  ForecastScorecardResponse,
} from '../../types/api'

const props = withDefaults(defineProps<{ demo?: boolean }>(), { demo: false })

const minSample = 10
const data = ref<ForecastScorecardResponse | null>(null)
const loading = ref(false)
const error = ref<string | null>(null)

const bandText = computed(() => {
  const band = data.value?.neutral_band_pct
  if (!band) return '日 ±0.4%、周 ±1%、月 ±2%、年 ±8%'
  return `日 ±${band.next_day}%、周 ±${band.next_week}%、月 ±${band.next_month}%、年 ±${band.next_year}%`
})

const calibrationRows = computed(() => {
  if (!data.value) return []
  const result: Array<{ key: string; label: string; bucket: ForecastCalibrationBucket }> = []
  for (const row of data.value.rows) {
    if (row.caliber !== data.value.current_caliber) continue
    for (const bucket of row.calibration) {
      result.push({
        key: `${row.horizon_key}-${bucket.low_pct}`,
        label: `${horizonLabel(row.horizon_key)} ${bucket.low_pct.toFixed(0)}–${bucket.high_pct.toFixed(0)}%`,
        bucket,
      })
    }
  }
  return result
})

const styleRows = computed(() => data.value?.style_rows ?? [])

const styleBandText = computed(() => {
  const band = data.value?.style_neutral_band_pct ?? {}
  const labels: Record<string, string> = { size: '规模轴', risk: '风险轴' }
  return Object.entries(band)
    .map(([key, value]) => `${labels[key] ?? key} ±${value}%`)
    .join('、')
})

const thinSample = computed(
  () => data.value?.rows.some(row => row.scored < minSample) ?? false,
)

function horizonLabel(key: ForecastHorizonKey): string {
  return { next_day: '次日', next_week: '一周', next_month: '一月', next_year: '一年' }[key]
}

function pct(value: number | null): string {
  return value == null ? '—' : `${value.toFixed(0)}%`
}

function num(value: number | null): string {
  return value == null ? '—' : value.toFixed(3)
}

function signedNum(value: number | null): string {
  if (value == null) return '—'
  return `${value > 0 ? '+' : ''}${value.toFixed(3)}`
}

onMounted(async () => {
  if (props.demo) return
  loading.value = true
  try {
    data.value = await fetchForecastScorecard()
  } catch (err: unknown) {
    error.value = getErrorMessage(err, '成绩单加载失败')
  } finally {
    loading.value = false
  }
})
</script>

<style scoped>
.scorecard {
  margin-top: 24px;
  padding: 20px 0 4px;
  border-top: 1px solid var(--report-line);
}

.scorecard-heading {
  display: flex;
  flex-wrap: wrap;
  align-items: baseline;
  justify-content: space-between;
  gap: 8px 24px;
}

.scorecard-heading > div {
  display: flex;
  align-items: baseline;
  gap: 10px;
}

.scorecard-heading h3 {
  font-family: var(--report-display);
  font-size: 18px;
}

.scorecard-heading p,
.scorecard-empty,
.scorecard-note {
  color: var(--report-muted);
  font-size: 10px;
  line-height: 1.6;
}

.section-index {
  color: var(--report-gold);
  font-size: 10px;
}

.scorecard-empty {
  margin-top: 14px;
}

.scorecard-table {
  margin-top: 14px;
  overflow-x: auto;
}

.scorecard-row {
  display: grid;
  grid-template-columns: 96px repeat(8, minmax(64px, 1fr));
  gap: 10px;
  min-width: 720px;
  padding: 9px 0;
  border-bottom: 1px solid var(--report-line-soft);
  font-size: 11px;
  font-variant-numeric: tabular-nums;
}

.scorecard-row.head {
  border-top: 1px solid var(--report-line);
  border-bottom: 1px solid var(--report-line);
  color: var(--report-muted);
  font-size: 9px;
}

.scorecard-row.legacy {
  color: var(--report-muted);
}

.scorecard-row strong {
  display: block;
  font-size: 12px;
}

.scorecard-row small {
  font-size: 8px;
}

.gain {
  color: var(--report-gold);
}

.loss {
  color: #e07a6d;
}

.calibration {
  margin-top: 16px;
}

.calibration-title {
  color: var(--report-muted);
  font-size: 9px;
}

.calibration-row {
  display: grid;
  grid-template-columns: 120px 80px 80px 1fr;
  gap: 10px;
  padding: 5px 0;
  border-bottom: 1px solid var(--report-line-soft);
  font-size: 10px;
  font-variant-numeric: tabular-nums;
}

.calibration-row small {
  color: var(--report-muted);
}

.scorecard-note {
  margin-top: 10px;
}

.style-scores {
  margin-top: 18px;
}

.scorecard-row.style {
  grid-template-columns: 96px repeat(7, minmax(64px, 1fr));
}

.scorecard-row.style small {
  color: var(--report-muted);
}
</style>
