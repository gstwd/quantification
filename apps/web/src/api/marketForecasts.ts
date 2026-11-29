import axios from 'axios'

import { apiClient } from './client'
import type {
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
