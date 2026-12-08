import { apiClient } from './client'
import type {
  BenchmarkIndex,
  ConstituentCompareResponse,
  DailyBar,
  DateRange,
  IndexCreatePayload,
  IndexGapOverlay,
  IndexSummary,
  IndexValuation,
  IndustryExposureResponse,
  MacroDashboardSeries,
  MacroIndicator,
  MarketIndicatorPoint,
  NationalTeamHoldings,
  TechnicalOverlay,
  TechnicalOverlayQuery,
} from '../types/api'

/** 获取所有基准指数列表 */
export async function fetchBenchmarkIndexes(): Promise<BenchmarkIndex[]> {
  const { data } = await apiClient.get<BenchmarkIndex[]>('/market-data/indexes')
  return data
}

/** 获取所有活跃指数的汇总数据（行情 + 估值快照） */
export async function fetchIndexSummaries(): Promise<IndexSummary[]> {
  const { data } = await apiClient.get<IndexSummary[]>('/market-data/indexes/summary')
  return data
}

/** 添加基准指数 */
export async function createIndex(payload: IndexCreatePayload): Promise<BenchmarkIndex> {
  const { data } = await apiClient.post<{ index: BenchmarkIndex; message: string }>('/indexes', payload)
  return data.index
}

/** 删除基准指数 */
export async function deleteIndex(indexCode: string): Promise<void> {
  await apiClient.delete(`/indexes/${indexCode}`)
}

/** 指数日线行情（支持日期范围或 limit 模式） */
export async function fetchIndexDailyBars(
  indexCode: string,
  params: { limit?: number; startDate?: string; endDate?: string } = { limit: 60 },
): Promise<DailyBar[]> {
  const { data } = await apiClient.get<DailyBar[]>(
    `/market-data/indexes/${indexCode}/daily-bars`,
    { params: { limit: params.limit, start_date: params.startDate, end_date: params.endDate } },
  )
  return data
}

/** 指数 PE/PB 估值历史（支持日期范围或 limit 模式） */
export async function fetchIndexValuation(
  indexCode: string,
  params: { limit?: number; startDate?: string; endDate?: string } = { limit: 60 },
): Promise<IndexValuation[]> {
  const { data } = await apiClient.get<IndexValuation[]>(
    `/market-data/indexes/${indexCode}/valuation`,
    { params: { limit: params.limit, start_date: params.startDate, end_date: params.endDate } },
  )
  return data
}

/** 获取指数日线数据的日期范围 */
export async function fetchIndexDateRange(indexCode: string): Promise<DateRange> {
  const { data } = await apiClient.get<DateRange>(`/market-data/indexes/${indexCode}/date-range`)
  return data
}

/**
 * 获取指数 K 线技术结构叠加（趋势线、水平区域、摆动点、形态事件）。
 *
 * 后端只用截止日及之前的行情现算，不写库；缺省截止日为最新日线。
 *
 * @param indexCode - 指数代码
 * @param query - 截止日与窗口参数
 * @returns 技术结构叠加
 */
export async function fetchIndexTechnicalOverlay(
  indexCode: string,
  query: TechnicalOverlayQuery = {},
): Promise<TechnicalOverlay> {
  const { data } = await apiClient.get<TechnicalOverlay>(
    `/market-data/indexes/${indexCode}/technical-overlay`,
    {
      params: {
        end_date: query.endDate,
        trend_window: query.trendWindow,
        level_window: query.levelWindow,
        swing_span: query.swingSpan,
        trend_tolerance_pct: query.trendTolerancePct,
        level_tolerance_pct: query.levelTolerancePct,
        break_pct: query.breakPct,
        min_touches: query.minTouches,
        event_window: query.eventWindow,
      },
    },
  )
  return data
}

/**
 * 获取指数 K 线跳空缺口叠加：区间内形成的严格缺口与回补日。
 *
 * 口径与因子模板 price_gap 一致；后端只用截止日及之前的行情现算，不写库。
 *
 * @param indexCode - 指数代码
 * @param startDate - 区间起始日
 * @param endDate - 截止日
 * @param minGapPct - 缺口幅度下限（%）
 * @returns 缺口叠加
 */
export async function fetchIndexGapOverlay(
  indexCode: string,
  startDate: string,
  endDate: string,
  minGapPct: number,
): Promise<IndexGapOverlay> {
  const { data } = await apiClient.get<IndexGapOverlay>(
    `/market-data/indexes/${indexCode}/gap-overlay`,
    { params: { start_date: startDate, end_date: endDate, min_gap_pct: minGapPct } },
  )
  return data
}

/** 获取前一交易日（用于指数详情页的数据新鲜度判断） */
export async function fetchPreviousTradingDay(): Promise<string | null> {
  const { data } = await apiClient.get<{ trade_date: string | null }>(
    '/market-data/previous-trading-day',
  )
  return data.trade_date
}

/**
 * 宏观看板：一次读取多条宏观 / 日频市场指标序列（只读，未同步的指标返回空序列）。
 *
 * @param codes 指标代码列表
 * @param start 起始日 YYYY-MM-DD（宏观指标按参考期过滤）
 */
export async function fetchMacroDashboard(codes: string[], start: string): Promise<MacroDashboardSeries[]> {
  const { data } = await apiClient.get<MacroDashboardSeries[]>('/market-data/macro-dashboard', {
    params: { codes: codes.join(','), start },
  })
  return data
}

/** 国家队动向查询参数 */
export interface NationalTeamQuery {
  /** 区间起点（含，YYYY-MM-DD）；缺省为数据起点 */
  start?: string
  /** 区间终点（含）；缺省为最新数据 */
  end?: string
  /** 分组：total 或 hs300 / sz50 / zz500 / zz1000 / kc50 / cyb / a500 */
  bucket?: string
  /** 波段摆动阈值（亿元，正数） */
  threshold?: number
}

/**
 * 国家队动向（宽基 ETF 资金代理）：累计净申购、加减仓波段与机构持有量估算。
 *
 * @param query 区间、分组与波段阈值
 */
export async function fetchNationalTeamHoldings(query: NationalTeamQuery = {}): Promise<NationalTeamHoldings> {
  const { data } = await apiClient.get<NationalTeamHoldings>('/market-data/national-team/holdings', {
    params: query,
  })
  return data
}

/**
 * 获取日频市场指标最近 N 条（未同步时为空数组）。
 *
 * @param indicatorCode 指标代码，如 cgb10y、margin_rzye、fut_if_basis_ann
 * @param limit 条数上限
 */
export async function fetchMarketIndicator(indicatorCode: string, limit = 250): Promise<MarketIndicatorPoint[]> {
  const { data } = await apiClient.get<MarketIndicatorPoint[]>(
    `/market-data/market-indicators/${indicatorCode}`,
    { params: { limit } },
  )
  return data
}

/** 宏观指标最近 N 期（代码见后端 MACRO_INDICATORS） */
export async function fetchMacroIndicator(
  indicatorCode: string,
  limit = 60,
): Promise<MacroIndicator[]> {
  const { data } = await apiClient.get<MacroIndicator[]>(
    `/market-data/macro/${indicatorCode}`,
    { params: { limit } },
  )
  return data
}

/** 指数与申万行业或另一指数的成分对比（只读） */
export async function fetchIndexConstituentCompare(
  indexCode: string,
  params: { targetType: 'industry' | 'index'; targetCode: string; asOf?: string },
): Promise<ConstituentCompareResponse> {
  const { data } = await apiClient.get<ConstituentCompareResponse>(
    `/market-data/indexes/${indexCode}/constituent-compare`,
    { params: { target_type: params.targetType, target_code: params.targetCode, as_of: params.asOf } },
  )
  return data
}

/** 指数成分按申万一级行业汇总的构成（只读） */
export async function fetchIndexIndustryExposure(
  indexCode: string,
  asOf?: string,
): Promise<IndustryExposureResponse> {
  const { data } = await apiClient.get<IndustryExposureResponse>(
    `/market-data/indexes/${indexCode}/industry-exposure`,
    { params: { as_of: asOf } },
  )
  return data
}
