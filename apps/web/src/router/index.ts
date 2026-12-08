import { createRouter, createWebHistory } from 'vue-router'

import BacktestCreatePage from '../pages/BacktestCreatePage.vue'
import BacktestComparisonCreatePage from '../pages/BacktestComparisonCreatePage.vue'
import BacktestComparisonDetailPage from '../pages/BacktestComparisonDetailPage.vue'
import BacktestDetailPage from '../pages/BacktestDetailPage.vue'
import BacktestListPage from '../pages/BacktestListPage.vue'
import DashboardPage from '../pages/DashboardPage.vue'
import DailyReportPage from '../pages/DailyReportPage.vue'
import DataManagementPage from '../pages/DataManagementPage.vue'
import FactorDetailPage from '../pages/FactorDetailPage.vue'
import FactorsPage from '../pages/FactorsPage.vue'
import RunsPage from '../pages/RunsPage.vue'
import IndexDetailPage from '../pages/IndexDetailPage.vue'
import IndexListPage from '../pages/IndexListPage.vue'
import IndustryDetailPage from '../pages/IndustryDetailPage.vue'
import IndustryListPage from '../pages/IndustryListPage.vue'
import LifecyclePage from '../pages/LifecyclePage.vue'
import ResearchPage from '../pages/ResearchPage.vue'
import MacroPage from '../pages/MacroPage.vue'
import NationalTeamPage from '../pages/NationalTeamPage.vue'
import StockDetailPage from '../pages/StockDetailPage.vue'
import StockListPage from '../pages/StockListPage.vue'
import StrategiesPage from '../pages/StrategiesPage.vue'
import StrategyDetailPage from '../pages/StrategyDetailPage.vue'

const router = createRouter({
  history: createWebHistory(),
  routes: [
    { path: '/', component: DashboardPage },
    { path: '/daily-report', component: DailyReportPage },
    { path: '/data-management', component: DataManagementPage },
    { path: '/indexes', component: IndexListPage },
    { path: '/industries', component: IndustryListPage },
    { path: '/stocks', component: StockListPage },
    { path: '/stocks/:stockCode', component: StockDetailPage, props: true },
    { path: '/indexes/:indexCode', component: IndexDetailPage, props: true },
    { path: '/industries/:industryCode', component: IndustryDetailPage, props: true },
    { path: '/macro', component: MacroPage },
    { path: '/national-team', component: NationalTeamPage },
    { path: '/strategies', component: StrategiesPage },
    { path: '/strategies/:strategyId', component: StrategyDetailPage, props: true },
    { path: '/lifecycle', component: LifecyclePage },
    { path: '/research', component: ResearchPage },
    { path: '/factors', component: FactorsPage },
    { path: '/factors/:factorId', component: FactorDetailPage, props: true },
    { path: '/runs', component: RunsPage },
    { path: '/backtests', component: BacktestListPage },
    { path: '/backtests/new', component: BacktestCreatePage },
    { path: '/backtests/comparison/new', component: BacktestComparisonCreatePage },
    { path: '/backtests/comparison/:comparisonId', component: BacktestComparisonDetailPage, props: true },
    { path: '/backtests/:backtestId', component: BacktestDetailPage, props: true },
  ],
})

export default router
