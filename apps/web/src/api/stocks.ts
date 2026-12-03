import { apiClient } from './client'

import type {
  DailyBar,
  DateRange,
  PaginatedResponse,
  StockAdjustMode,
  StockDetail,
  StockMoneyflowPoint,
  StockValuationPoint,
} from '../types/api'

/** 个股列表摘要（元数据 + 日线质量快照） */
export interface StockSummary {
  stock_code: string
  name_cn: string
  industry_code: string | null
  industry_name: string | null
  ipo_date: string | null
  delist_date: string | null
  is_active: boolean
  data_start_date: string | null
  data_end_date: string | null
  bar_count: number | null
  missing_day_count: number | null
  quality_checked_at: string | null
}

/** 个股列表查询参数 */
export interface StockListQuery {
  offset?: number
  limit?: number
  keyword?: string
  industryCode?: string
  status?: 'active' | 'delisted'
}

/**
 * 分页查询个股元数据与质量快照。
 *
 * @param query - 分页/搜索/筛选参数
 * @returns 分页响应
 */
export async function fetchStockSummaries(
  query: StockListQuery = {},
): Promise<PaginatedResponse<StockSummary>> {
  const { data } = await apiClient.get<PaginatedResponse<StockSummary>>(
    '/market-data/stocks',
    {
      params: {
        offset: query.offset ?? 0,
        limit: query.limit ?? 20,
        keyword: query.keyword || undefined,
        industry_code: query.industryCode || undefined,
        status: query.status || undefined,
      },
    },
  )
  return data
}

/** 个股序列查询参数：同时给出起止日期时取整段区间，否则取最近 limit 条 */
export interface StockSeriesQuery {
  limit?: number
  startDate?: string
  endDate?: string
}

function seriesParams(query: StockSeriesQuery): Record<string, string | number | undefined> {
  return { limit: query.limit, start_date: query.startDate, end_date: query.endDate }
}

/** 个股详情头部（股票不在目录中时后端返回 404） */
export async function fetchStockDetail(stockCode: string): Promise<StockDetail> {
  const { data } = await apiClient.get<StockDetail>(`/market-data/stocks/${stockCode}`)
  return data
}

/**
 * 个股日线（成交量单位手，成交额单位元）。
 *
 * @param stockCode - 个股代码
 * @param query - 区间或 limit
 * @param adjust - 复权方式，前复权以最新复权因子为基准
 * @returns 日线列表（升序）
 */
export async function fetchStockDailyBars(
  stockCode: string,
  query: StockSeriesQuery,
  adjust: StockAdjustMode = 'qfq',
): Promise<DailyBar[]> {
  const { data } = await apiClient.get<DailyBar[]>(`/market-data/stocks/${stockCode}/daily-bars`, {
    params: { ...seriesParams(query), adjust },
  })
  return data
}

/** 个股每日估值与交易指标序列 */
export async function fetchStockValuation(
  stockCode: string,
  query: StockSeriesQuery,
): Promise<StockValuationPoint[]> {
  const { data } = await apiClient.get<StockValuationPoint[]>(
    `/market-data/stocks/${stockCode}/valuation`,
    { params: seriesParams(query) },
  )
  return data
}

/** 个股资金净流入序列 */
export async function fetchStockMoneyflow(
  stockCode: string,
  query: StockSeriesQuery,
): Promise<StockMoneyflowPoint[]> {
  const { data } = await apiClient.get<StockMoneyflowPoint[]>(
    `/market-data/stocks/${stockCode}/moneyflow`,
    { params: seriesParams(query) },
  )
  return data
}

/** 个股日线的日期范围 */
export async function fetchStockDateRange(stockCode: string): Promise<DateRange> {
  const { data } = await apiClient.get<DateRange>(`/market-data/stocks/${stockCode}/date-range`)
  return data
}

// 说明：个股的质量检查/补全/重拉已统一走数据管理页
// （POST /data-management/operations，dataset=stock_daily_close|stock_daily_basic|stock_moneyflow），
// 原 `/runs/stocks/{code}/quality|fill|rebuild` 触发函数已删除。
