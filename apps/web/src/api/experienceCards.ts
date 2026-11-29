import { apiClient } from './client'
import type {
  ForecastHorizonKey,
  MarketExperienceCard,
  MarketExperienceCardListResponse,
} from '../types/api'

/**
 * 获取经验卡列表。
 *
 * @param maturity - 可选成熟度筛选
 * @param horizon - 可选预测周期筛选
 * @returns 经验卡列表
 */
export async function fetchExperienceCards(
  maturity?: string,
  horizon?: ForecastHorizonKey,
): Promise<MarketExperienceCard[]> {
  const { data } = await apiClient.get<MarketExperienceCardListResponse>(
    '/experience-cards',
    {
      params: {
        maturity,
        horizon,
        limit: 500,
      },
    },
  )
  return data.items
}

/**
 * 获取经验卡完整详情。
 *
 * @param experienceId - 经验卡 ID
 * @returns 包含版本、晋升与案例的详情
 */
export async function fetchExperienceCard(
  experienceId: string,
): Promise<MarketExperienceCard> {
  const { data } = await apiClient.get<MarketExperienceCard>(
    `/experience-cards/${experienceId}`,
  )
  return data
}
