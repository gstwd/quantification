import axios from 'axios'

import { apiClient } from './client'
import type {
  ForecastHorizonKey,
  ForecastPathHistoryResponse,
  ForecastScorecardResponse,
  PersonalMarketForecastDetail,
  PersonalMarketForecastListResponse,
} from '../types/api'

/**
 * 获取个人市场预测列表。
 *
 * @param limit - 最大返回条数
 * @returns 预测摘要列表
 */
export async function fetchMarketForecasts(
  limit = 30,
): Promise<PersonalMarketForecastListResponse> {
  const { data } = await apiClient.get<PersonalMarketForecastListResponse>(
    '/market-forecasts',
    { params: { limit } },
  )
  return data
}

/**
 * 获取指定交易日预测详情；不存在时返回 null。
 *
 * @param asOfTradeDate - YYYY-MM-DD 交易日
 * @param revision - 可选修订号
 * @returns 预测详情或 null
 */
export async function fetchOptionalMarketForecast(
  asOfTradeDate: string,
  revision?: number,
): Promise<PersonalMarketForecastDetail | null> {
  try {
    const { data } = await apiClient.get<PersonalMarketForecastDetail>(
      `/market-forecasts/${asOfTradeDate}`,
      {
        params: revision == null ? undefined : { revision },
        toast: false,
      },
    )
    return data
  } catch (error) {
    if (axios.isAxiosError(error) && error.response?.status === 404) return null
    throw error
  }
}

/**
 * 获取个人预测成绩单（按周期与结算口径汇总）。
 *
 * @param horizon - 可选，只看某个周期
 * @returns 成绩单
 */
export async function fetchForecastScorecard(
  horizon?: ForecastHorizonKey,
): Promise<ForecastScorecardResponse> {
  const { data } = await apiClient.get<ForecastScorecardResponse>('/market-forecasts/scorecard', {
    params: horizon ? { horizon } : undefined,
  })
  return data
}

/**
 * 获取截至指定日期最近若干版情景路径预测的路径与概率（基准日升序）。
 *
 * @param asOfTradeDate - YYYY-MM-DD 交易日
 * @param limit - 最多返回版本数
 * @returns 历史路径与概率
 */
export async function fetchForecastPathHistory(
  asOfTradeDate: string,
  limit = 10,
): Promise<ForecastPathHistoryResponse> {
  const { data } = await apiClient.get<ForecastPathHistoryResponse>(
    `/market-forecasts/${asOfTradeDate}/path-history`,
    { params: { limit } },
  )
  return data
}
