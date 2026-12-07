<template>
  <section class="scorecard" aria-labelledby="forecast-scorecard-title">
    <div class="scorecard-heading">
      <div>
        <span class="section-index">S</span>
        <h3 id="forecast-scorecard-title">预测成绩单</h3>
      </div>
      <p>
        方向按 20 日期末收益判定（±{{ bandText }} 内为中性）；Brier 越小越准。
      </p>
    </div>

    <p v-if="demo" class="scorecard-empty">演示模式不读取成绩单。</p>
    <p v-else-if="loading" class="scorecard-empty">加载成绩单...</p>
    <p v-else-if="error" class="scorecard-empty">成绩单加载失败：{{ error }}</p>
    <p v-else-if="!data || data.rows.length === 0" class="scorecard-empty">还没有已结算的预测。</p>

    <template v-else>
      <div class="scorecard-table" role="table">
        <div class="scorecard-row head" role="row">
          <span role="columnheader">口径</span>
          <span role="columnheader">已结算 / 计分</span>
          <span role="columnheader">方向命中</span>
          <span role="columnheader">规则全中</span>
          <span role="columnheader">Brier</span>
          <span role="columnheader">三分类 Brier</span>
          <span role="columnheader">Brier 基率</span>
          <span role="columnheader">推翻</span>
        </div>
        <template v-for="row in data.rows" :key="row.caliber">
          <div class="scorecard-row" role="row">
            <span role="cell"><strong>{{ row.caliber }}</strong></span>
            <span role="cell">{{ row.resolved }} / {{ row.scored }}</span>
            <span role="cell">{{ pct(row.direction_hit_rate_pct) }}</span>
            <span role="cell">{{ pct(row.rules_all_hit_rate_pct) }}</span>
            <span role="cell">{{ num(row.mean_brier) }}</span>
            <span role="cell">{{ num(row.mean_multiclass_brier) }}</span>
            <span role="cell">{{ num(row.mean_climatology_brier) }}</span>
            <span role="cell">{{ row.invalidated }}</span>
          </div>
          <div class="scorecard-row independent" role="row">
            <span role="cell">独立样本</span>
            <span role="cell">— / {{ row.independent_scored }}</span>
            <span role="cell">{{ pct(row.independent_hit_rate_pct) }}</span>
            <span role="cell">—</span>
            <span role="cell">{{ num(row.independent_mean_brier) }}</span>
            <span role="cell">{{ num(row.independent_mean_multiclass_brier) }}</span>
            <span role="cell">{{ num(row.independent_mean_climatology_brier) }}</span>
            <span role="cell">—</span>
          </div>
        </template>
      </div>

      <p class="scorecard-note">
        每日一版预测的 20 日窗口大量重叠，全部样本高度自相关；“独立样本”只取窗口互不重叠的预测
        （从最早一期起依次选取），条数即有效样本数，判断是否跑赢基率以它为准。校准分档使用全部样本。
      </p>

      <div v-if="calibrationRows.length" class="calibration">
        <span class="calibration-title">校准：预测概率 vs 实际命中率</span>
        <div v-for="item in calibrationRows" :key="item.key" class="calibration-row">
          <span>{{ item.label }}</span>
          <span>预测 {{ item.bucket.mean_probability_pct.toFixed(0) }}%</span>
          <span>实际 {{ item.bucket.hit_rate_pct.toFixed(0) }}%</span>
          <small>{{ item.bucket.count }} 次</small>
        </div>
      </div>

      <p v-if="thinSample" class="scorecard-note">
        独立样本不足 {{ minSample }} 个，统计只作参考。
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
          <template v-for="row in styleRows" :key="row.pair_key">
            <div class="scorecard-row style" role="row">
              <span role="cell"><strong>{{ row.label }}</strong></span>
              <span role="cell">{{ row.resolved }} / {{ row.scored }}</span>
              <span role="cell">{{ pct(row.hit_rate_pct) }}</span>
              <span role="cell">{{ num(row.mean_brier) }}</span>
              <span role="cell">{{ num(row.mean_multiclass_brier) }}</span>
              <span role="cell">{{ num(row.mean_climatology_brier) }}</span>
              <span role="cell">{{ pct(row.aligned_hit_rate_pct) }} <small>{{ row.aligned_scored }} 次</small></span>
              <span role="cell">{{ pct(row.diverged_hit_rate_pct) }} <small>{{ row.diverged_scored }} 次</small></span>
            </div>
            <div class="scorecard-row style independent" role="row">
              <span role="cell">独立样本</span>
              <span role="cell">— / {{ row.independent_scored }}</span>
              <span role="cell">{{ pct(row.independent_hit_rate_pct) }}</span>
              <span role="cell">{{ num(row.independent_mean_brier) }}</span>
              <span role="cell">—</span>
              <span role="cell">{{ num(row.independent_mean_climatology_brier) }}</span>
              <span role="cell">—</span>
              <span role="cell">—</span>
            </div>
          </template>
        </div>
      </div>
    </template>
  </section>
</template>

<script setup lang="ts">
/**
 * 个人预测成绩单：按结算口径展示命中率、Brier 与校准；
 * 另按风格对展示风格判断成绩，并分两轴一致 / 背离统计命中率。
 * 每个口径与风格对下方附窗口互不重叠的独立样本行，显著性以独立样本为准。
 *
 * 只读 `/api/market-forecasts/scorecard`；演示模式下不请求。
 */

import { computed, onMounted, ref } from 'vue'

import { getErrorMessage } from '../../api/client'
import { fetchForecastScorecard } from '../../api/marketForecasts'
import type { ForecastCalibrationBucket, ForecastScorecardResponse } from '../../types/api'

const props = withDefaults(defineProps<{ demo?: boolean }>(), { demo: false })

const minSample = 10
const data = ref<ForecastScorecardResponse | null>(null)
const loading = ref(false)
const error = ref<string | null>(null)

const bandText = computed(() => `${data.value?.neutral_band_pct ?? 2}%`)

const calibrationRows = computed(() => {
  if (!data.value) return []
  const result: Array<{ key: string; label: string; bucket: ForecastCalibrationBucket }> = []
  for (const row of data.value.rows) {
    for (const bucket of row.calibration) {
      result.push({
        key: `${row.caliber}-${bucket.low_pct}`,
        label: `${bucket.low_pct.toFixed(0)}–${bucket.high_pct.toFixed(0)}%`,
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

/** 样本是否偏少：按窗口互不重叠的独立样本计，重叠样本不增加信息量。 */
const thinSample = computed(
  () => data.value?.rows.some(row => row.independent_scored < minSample) ?? false,
)

function pct(value: number | null): string {
  return value == null ? '—' : `${value.toFixed(0)}%`
}

function num(value: number | null): string {
  return value == null ? '—' : value.toFixed(3)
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
  grid-template-columns: 96px repeat(7, minmax(64px, 1fr));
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

.scorecard-row.independent {
  color: var(--report-muted);
}

.scorecard-row.independent > span:first-child {
  padding-left: 10px;
}

.scorecard-row strong {
  display: block;
  font-size: 12px;
}

.scorecard-row small {
  font-size: 8px;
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
