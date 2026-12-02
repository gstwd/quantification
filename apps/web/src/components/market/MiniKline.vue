<template>
  <svg
    class="mini-kline"
    :width="width"
    :height="height"
    :viewBox="`0 0 ${width} ${height}`"
    role="img"
    :aria-label="ariaLabel"
  >
    <title>{{ ariaLabel }}</title>
    <g v-for="c in candles" :key="c.key" :class="c.up ? 'up' : 'down'">
      <line :x1="c.cx" :x2="c.cx" :y1="c.wickTop" :y2="c.wickBottom" />
      <rect :x="c.x" :y="c.bodyTop" :width="c.w" :height="c.bodyHeight" />
    </g>
  </svg>
</template>

<script setup lang="ts">
import { computed } from 'vue'

import type { IndexSparkBar } from '../../types/api'

const props = withDefaults(
  defineProps<{
    /** 日线数据（升序） */
    bars: IndexSparkBar[]
    width?: number
    height?: number
  }>(),
  { width: 84, height: 28 },
)

interface Candle {
  key: string
  up: boolean
  cx: number
  x: number
  w: number
  wickTop: number
  wickBottom: number
  bodyTop: number
  bodyHeight: number
}

/** 只保留有收盘价的日线；缺开高低时用收盘价补齐，退化为一字线 */
const validBars = computed(() =>
  props.bars
    .filter((b): b is IndexSparkBar & { close: number } => b.close !== null)
    .map((b) => {
      const open = b.open ?? b.close
      return {
        date: b.trade_date,
        open,
        close: b.close,
        high: b.high ?? Math.max(open, b.close),
        low: b.low ?? Math.min(open, b.close),
      }
    }),
)

const candles = computed<Candle[]>(() => {
  const bars = validBars.value
  if (bars.length === 0) return []
  const pad = 1
  const hi = Math.max(...bars.map((b) => b.high))
  const lo = Math.min(...bars.map((b) => b.low))
  const span = hi - lo || 1
  const y = (v: number) => pad + ((hi - v) / span) * (props.height - pad * 2)
  // 固定按 20 根分配槽位，数据不足时靠右对齐，保证各行蜡烛宽度一致
  const slots = Math.max(20, bars.length)
  const slotW = props.width / slots
  const bodyW = Math.max(1, slotW * 0.65)
  const offset = slots - bars.length
  return bars.map((b, i) => {
    const cx = (offset + i + 0.5) * slotW
    const top = y(Math.max(b.open, b.close))
    const bottom = y(Math.min(b.open, b.close))
    return {
      key: b.date,
      up: b.close >= b.open,
      cx,
      x: cx - bodyW / 2,
      w: bodyW,
      wickTop: y(b.high),
      wickBottom: y(b.low),
      bodyTop: top,
      bodyHeight: Math.max(0.8, bottom - top),
    }
  })
})

const ariaLabel = computed(() => {
  const bars = validBars.value
  if (bars.length === 0) return '暂无近期 K 线'
  const first = bars[0]
  const last = bars[bars.length - 1]
  const pct = ((last.close / first.open - 1) * 100).toFixed(2)
  return `近 ${bars.length} 日 K 线：${first.date} 至 ${last.date}，区间涨跌 ${pct}%`
})
</script>

<style scoped>
.mini-kline { display: block; flex-shrink: 0; overflow: visible; }
.up line { stroke: var(--rise); }
.up rect { fill: var(--rise); }
.down line { stroke: var(--fall); }
.down rect { fill: var(--fall); }
line { stroke-width: 1; shape-rendering: crispEdges; }
</style>
