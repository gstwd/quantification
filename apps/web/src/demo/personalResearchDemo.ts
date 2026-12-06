import type {
  DailyBar,
  DailyReportDetail,
  DailyReportSummary,
  ExperienceMaturityEvent,
  FactorSpec,
  ForecastPathHistoryItem,
  MarketExperienceCard,
  ScenarioPathForecast,
  ScenarioPathPoint,
} from '../types/api'

/** 每日研究 demo 的事实快照日期。 */
export const DEMO_REPORT_DATE = '2026-11-27'

/**
 * 11 月 27 日的完整日报死数据。
 *
 * 数据用于前端交互和视觉验收，不代表真实市场事实。
 */
export const demoDailyReport: DailyReportDetail = {
  report_id: 'demo-daily-report-20261127',
  report_date: DEMO_REPORT_DATE,
  revision_no: 1,
  status: 'published',
  title: '放量扩散，分化正在抬头',
  market_regime: '放量扩散',
  readiness_status: 'ready',
  published_at: '2026-11-27T09:10:00+00:00',
  content: {
    schema_version: 'daily_report_v2',
    report_date: DEMO_REPORT_DATE,
    next_trade_date: '2026-11-30',
    readiness_status: 'ready',
    title: '放量扩散，分化正在抬头',
    subtitle: '成长与小盘接力，广度全面修复；高位拥挤度同步升温',
    generated_at: '2026-11-27T09:10:00+00:00',
    data_cutoff: '2026-11-27 收盘',
    executive_summary:
      '市场以接近 2 万亿元的成交完成宽度扩张，中证1000 和成长方向明显领涨，风险偏好进入偏热区间。更强的信号是资金与广度同步，而不是指数单日涨幅本身；这也意味着下一交易日更可能出现分化，而非所有方向继续同步加速。',
    market_regime: '放量扩散',
    market_snapshot: {
      trade_date: DEMO_REPORT_DATE,
      indices: [
        { code: '000300', name: '沪深300', close: 4000.42, change_pct: 1.02, trend: [0.18, -0.36, 0.72, 0.84, 1.02] },
        { code: '000905', name: '中证500', close: 6423.18, change_pct: 1.46, trend: [0.22, -0.18, 0.65, 1.08, 1.46] },
        { code: '000852', name: '中证1000', close: 6985.74, change_pct: 2.08, trend: [0.31, -0.11, 0.92, 1.37, 2.08] },
        { code: '000688', name: '科创50', close: 1188.62, change_pct: 1.74, trend: [0.12, -0.44, 0.58, 1.16, 1.74] },
      ],
      turnover_billion: 19880,
      turnover_vs_20d_pct: 22.4,
      main_net_inflow_billion: 86.3,
      breadth: {
        total: 5321,
        advances: 4266,
        unchanged: 94,
        declines: 961,
        advance_ratio_pct: 80.17,
        median_change_pct: 1.18,
        limit_up: 86,
        limit_down: 4,
      },
    },
    timeline: [
      { trade_date: '2026-11-20', label: '11/20', advance_ratio_pct: 41.8, turnover_billion: 14560, csi300_pct: -0.32, csi1000_pct: -0.64, sentiment_score: 37.2 },
      { trade_date: '2026-11-23', label: '11/23', advance_ratio_pct: 48.6, turnover_billion: 15320, csi300_pct: 0.24, csi1000_pct: 0.37, sentiment_score: 43.9 },
      { trade_date: '2026-11-24', label: '11/24', advance_ratio_pct: 56.2, turnover_billion: 16440, csi300_pct: 0.48, csi1000_pct: 0.76, sentiment_score: 52.8 },
      { trade_date: '2026-11-25', label: '11/25', advance_ratio_pct: 62.4, turnover_billion: 17430, csi300_pct: 0.63, csi1000_pct: 1.02, sentiment_score: 61.4 },
      { trade_date: '2026-11-26', label: '11/26', advance_ratio_pct: 71.1, turnover_billion: 18320, csi300_pct: 0.82, csi1000_pct: 1.35, sentiment_score: 73.7 },
      { trade_date: '2026-11-27', label: '11/27', advance_ratio_pct: 80.17, turnover_billion: 19880, csi300_pct: 1.02, csi1000_pct: 2.08, sentiment_score: 88.2 },
    ],
    sentiment: {
      score: 88.2,
      state: 'boiling',
      state_label: '沸点',
      summary: '情绪温度 88.2，处于沸点区间。上涨广度、涨停扩散与成交活跃度同步升至高分位，短线拥挤度明显抬升。',
      components: [
        { key: 'breadth', label: '上涨家数占比', display_value: '96.4 分位', percentile: 96.4, weight_pct: 30, note: '上涨覆盖面接近一年高位。' },
        { key: 'median', label: '涨跌中位数', display_value: '91.8 分位', percentile: 91.8, weight_pct: 25, note: '典型个股同步获得正收益。' },
        { key: 'limit', label: '涨停扩散度', display_value: '87.3 分位', percentile: 87.3, weight_pct: 20, note: '局部赚钱效应显著升温。' },
        { key: 'activity', label: '成交活跃度', display_value: '89.1 分位', percentile: 89.1, weight_pct: 15, note: '成交额较 20 日均值明显放大。' },
        { key: 'pcr', label: '300 期权 PCR', display_value: '72.6 分位', percentile: 72.6, weight_pct: 10, note: '看涨交易活跃，但尚未到达极端。' },
      ],
    },
    market_signals: [
      { key: 'main-flow', label: '主力净流入', value: '+86.30 亿元', delta: '大单与特大单净额', note: '资金方向与价格上涨同向。', tone: 'positive', impact: 'bullish', impact_strength: 2, affected_sectors: ['A股整体', '高弹性成长'] },
      { key: 'io-pcr', label: '300 期权 PCR', value: '0.74', delta: '看跌/看涨成交量比', note: '看涨交易活跃，风险偏好偏强。', tone: 'positive', impact: 'bullish', impact_strength: 2, affected_sectors: ['指数期权', '大盘成长'] },
      { key: 'if-basis', label: 'IF 基差', value: '+12.40 点', delta: '股指期货相对现货', note: '期货升水，机构短线预期偏正面。', tone: 'positive', impact: 'bullish', impact_strength: 2, affected_sectors: ['权重蓝筹', '股指期货'] },
      { key: 'margin', label: '融资余额', value: '18,640 亿元', delta: '交易所两融合计', note: '杠杆资金存量继续回升。', tone: 'neutral', impact: 'neutral', impact_strength: 1, affected_sectors: ['杠杆资金敏感型'] },
    ],
    stock_anomalies: [
      { code: 'DEMO01', name: '先进制造样本', asset_type: 'stock', industry: '机械设备', themes: ['高端制造'], reference_name: '机械设备', reference_change_pct: 1.22, relative_pct: 7.18, change_1d_pct: 8.40, change_5d_pct: 18.62, volume_ratio: 1.94, turnover_rate_pct: 8.26, anomaly_label: '趋势强化', analysis: '趋势强化：单日 +8.40%，五日 +18.62%，相对机械设备 +7.18pp。成交与换手同步放大。' },
      { code: 'DEMO02', name: '科技成长样本', asset_type: 'stock', industry: '电子', themes: ['AI 硬件'], reference_name: '电子', reference_change_pct: 1.76, relative_pct: 5.54, change_1d_pct: 7.30, change_5d_pct: 14.18, volume_ratio: 1.63, turnover_rate_pct: 6.42, anomaly_label: '多日趋势', analysis: '多日趋势：单日 +7.30%，五日 +14.18%，相对电子 +5.54pp。趋势延续但短线拥挤度上升。' },
      { code: 'DEMO03', name: '新能源样本', asset_type: 'stock', industry: '电力设备', themes: ['储能'], reference_name: '电力设备', reference_change_pct: 0.96, relative_pct: 4.84, change_1d_pct: 5.80, change_5d_pct: 6.12, volume_ratio: 1.41, turnover_rate_pct: 5.18, anomaly_label: '单日跃升', analysis: '单日跃升：单日 +5.80%，五日 +6.12%，相对电力设备 +4.84pp。当前更接近补涨而非持续加速。' },
    ],
    index_anomalies: [
      { code: '000852', name: '中证1000', asset_type: 'index', industry: null, themes: [], reference_name: '沪深300', reference_change_pct: 1.02, relative_pct: 1.06, change_1d_pct: 2.08, change_5d_pct: 6.16, volume_ratio: null, turnover_rate_pct: null, anomaly_label: '趋势强化', analysis: '趋势强化：单日 +2.08%，五日 +6.16%，相对沪深300 +1.06pp。小盘风格继续占优。' },
      { code: '000688', name: '科创50', asset_type: 'index', industry: null, themes: [], reference_name: '沪深300', reference_change_pct: 1.02, relative_pct: 0.72, change_1d_pct: 1.74, change_5d_pct: 4.31, volume_ratio: null, turnover_rate_pct: null, anomaly_label: '多日趋势', analysis: '多日趋势：单日 +1.74%，五日 +4.31%，相对沪深300 +0.72pp。科技风格保持强势。' },
    ],
    structure_basis: '申万一级行业 2026-11-27 收盘',
    industry_leaders: [
      { code: 'SW801080', name: '电子', change_pct: 3.26, five_day_change_pct: 7.84, basis: 'industry' },
      { code: 'SW801890', name: '机械设备', change_pct: 2.74, five_day_change_pct: 6.52, basis: 'industry' },
      { code: 'SW801730', name: '电力设备', change_pct: 2.38, five_day_change_pct: 5.63, basis: 'industry' },
      { code: 'SW801750', name: '计算机', change_pct: 2.06, five_day_change_pct: 4.78, basis: 'industry' },
      { code: 'SW801770', name: '通信', change_pct: 1.88, five_day_change_pct: 4.21, basis: 'industry' },
    ],
    industry_laggards: [
      { code: 'SW801780', name: '银行', change_pct: -0.42, five_day_change_pct: -0.88, basis: 'industry' },
      { code: 'SW801160', name: '公用事业', change_pct: -0.26, five_day_change_pct: -0.35, basis: 'industry' },
      { code: 'SW801950', name: '煤炭', change_pct: -0.18, five_day_change_pct: 0.42, basis: 'industry' },
      { code: 'SW801150', name: '医药生物', change_pct: 0.12, five_day_change_pct: -0.64, basis: 'industry' },
      { code: 'SW801200', name: '商贸零售', change_pct: 0.18, five_day_change_pct: 0.26, basis: 'industry' },
    ],
    style_pairs: [
      { key: 'size', left_label: '大盘', right_label: '小盘', left_return_pct: 1.02, right_return_pct: 2.08, spread_pct: 1.06, leader: 'right' },
      { key: 'growth', left_label: '红利', right_label: '创业板50', left_return_pct: 0.21, right_return_pct: 2.16, spread_pct: 1.95, leader: 'right' },
      { key: 'technology', left_label: '红利', right_label: '科创50', left_return_pct: 0.21, right_return_pct: 1.74, spread_pct: 1.53, leader: 'right' },
    ],
    macro_items: [
      { key: 'pmi', label: '制造业 PMI', value: '50.4', previous_value: '49.8', delta: '+0.6', period: '2026-10', tone: 'positive', impact: 'bullish', impact_strength: 1, affected_sectors: ['内需顺周期'] },
      { key: 'cpi', label: 'CPI 同比', value: '0.7%', previous_value: '0.5%', delta: '+0.2pp', period: '2026-10', tone: 'neutral', impact: 'neutral', impact_strength: 1, affected_sectors: ['消费'] },
      { key: 'm1_yoy', label: 'M1 同比', value: '4.2%', previous_value: '3.1%', delta: '+1.1pp', period: '2026-10', tone: 'positive', impact: 'bullish', impact_strength: 1, affected_sectors: ['金融', '周期'] },
      { key: 'm2_yoy', label: 'M2 同比', value: '7.8%', previous_value: '7.6%', delta: '+0.2pp', period: '2026-10', tone: 'neutral', impact: 'neutral', impact_strength: 1, affected_sectors: ['银行'] },
    ],
    news_items: [
      { id: 'demo-policy', category: '资本市场', title: '公开市场流动性保持合理充裕', publisher: '演示来源', source_tier: 'demo', published_at: '2026-11-27', url: 'https://example.com/demo-policy', verification: 'verified', verification_note: '演示数据：仅用于展示信息结构。', excerpt: '流动性环境维持稳定，但没有新增足以单方面解释指数大涨的直接催化。', impact: 'neutral', impact_strength: 1, impact_horizon: 'short', affected_sectors: ['A股整体'] },
      { id: 'demo-industry', category: '产业', title: '先进制造订单预期改善', publisher: '演示来源', source_tier: 'demo', published_at: '2026-11-27', url: 'https://example.com/demo-industry', verification: 'partial', verification_note: '演示数据：消息影响偏结构性。', excerpt: '订单预期改善更可能解释设备与电子方向的结构性领涨。', impact: 'bullish', impact_strength: 2, impact_horizon: 'short', affected_sectors: ['机械设备', '电子'] },
    ],
    claim_checks: [
      { claim: '今天是全市场同步强势，而非单一权重拉动', status: 'supported', data_evidence: '上涨家数占比 80.17%，中位涨幅 +1.18%。', news_evidence: '未见足以解释全市场同步上涨的单一政策消息。', assessment: '宽度、成交与成长风格共同支持“扩散式上涨”判断。' },
      { claim: '强势意味着下一交易日仍会无差别加速', status: 'unsupported', data_evidence: '情绪温度 88.2，RSI 与 KDJ 已进入高位。', news_evidence: '没有新增持续催化。', assessment: '当前证据支持偏多惯性，不支持继续扩大追高假设。' },
    ],
    interpretation: [
      { title: '强势来自扩散，不是单点脉冲', detail: '上涨广度、成交换手与中证1000相对收益同时改善。后续判断应优先观察广度能否守住，而不是只看指数是否继续新高。', evidence_ids: ['breadth', 'csi1000', 'turnover'] },
      { title: '高位不等于立刻见顶', detail: '情绪沸点与超买指标会提高波动，但在资金和趋势同步时，不构成单独反手条件。', evidence_ids: ['sentiment', 'main-flow', 'macd'] },
      { title: '11月30日更像分化确认日', detail: '指数仍可能收涨，但行业与风格内部差异会扩大。强者继续获得溢价，补涨交易需要更高的确认要求。', evidence_ids: ['style', 'industry', 'sentiment'] },
    ],
    risks: [
      '高位情绪与超买指标叠加，盘中波动可能显著放大。',
      '若成交萎缩且上涨广度快速回落，当前扩散结构会转为短线衰竭。',
      '风格集中度过高时，中证1000的相对强势也可能出现快速回吐。',
    ],
    watch_items: [
      { key: 'breadth-follow-through', label: '上涨广度能否守住', current_state: '80.17%，处于近一年高位。', confirm_condition: '11月30日上涨家数占比维持 55% 以上。', invalidate_condition: '上涨家数占比跌破 45%，同时成交额低于 1.5 万亿元。', affected_sectors: ['A股整体', '小盘成长'], confirm_rule: { index_code: '000300', logic: 'all', conditions: [{ feature: { source: 'market', key: 'advance_ratio_pct', params: {} }, operator: 'gt', threshold: 55 }] }, invalidate_rule: { index_code: '000300', logic: 'all', conditions: [{ feature: { source: 'market', key: 'advance_ratio_pct', params: {} }, operator: 'lt', threshold: 45 }] } },
      { key: 'csi1000-relative', label: '中证1000相对强势', current_state: '单日跑赢沪深300 1.06pp，五日跑赢 2.12pp。', confirm_condition: '相对收益继续扩大且换手不过度拥挤。', invalidate_condition: '中证1000相对收益转负并伴随放量回落。', affected_sectors: ['中证1000', '成长'] },
    ],
    calendar_items: [
      { date: '2026-11-30', timing: '09:30', category: '交易', title: '下一交易日开盘与广度确认', implication: '重点观察高开后成交与上涨家数是否同步。', source_url: null },
      { date: '2026-11-30', timing: '尾盘', category: '观察', title: '强弱风格收盘确认', implication: '若中证1000仍领先且广度未显著收缩，扩散结构延续。', source_url: null },
    ],
    warnings: [],
    watch_review: [
      { key: 'breadth-follow-through', label: '上涨广度能否守住', source_report_date: '2026-11-26', status: 'confirmed', confirm_matched: true, invalidate_matched: false, values: { 'market.advance_ratio_pct': 80.17 } },
      { key: 'csi1000-relative', label: '中证1000相对强势', source_report_date: '2026-11-26', status: 'manual', confirm_matched: null, invalidate_matched: null, values: {} },
    ],
    anomaly_clusters: [
      { dimension: 'industry', name: '电子', count: 7, up_count: 7, down_count: 0, avg_change_1d_pct: 7.82, avg_change_5d_pct: 15.4, sample_names: ['科技成长样本', '算力样本', '存储样本'] },
      { dimension: 'theme', name: 'AI 硬件', count: 5, up_count: 5, down_count: 0, avg_change_1d_pct: 8.1, avg_change_5d_pct: 17.2, sample_names: ['科技成长样本', '算力样本'] },
    ],
    extreme_indicators: [
      { index_code: '000001', index_name: '上证指数', key: 'kdj_j', label: 'KDJ J 值', value: 127.27, display_value: '127.27', side: 'high', level: 'notable', percentile: 98.88, tail_pct: 1.12, rank: 74, sample_days: 6519, sample_start: '2000-01-04', streak_days: 1, previous_date: '2026-09-22' },
      { index_code: '000001', index_name: '上证指数', key: 'up_down_streak', label: '连涨 / 连跌', value: 6, display_value: '连涨 6 天', side: 'high', level: 'extreme', percentile: 99.2, tail_pct: 0.4, rank: 25, sample_days: 6519, sample_start: '2000-01-04', streak_days: 3, previous_date: '2025-12-26' },
    ],
    overseas_markets: [
      { key: 'spx', label: '标普 500', group: 'overseas_equity', value: 7344.73, unit: '点', change_1d: 0.65, change_5d: 1.49, change_unit: '%', tone: 'risk_on' },
      { key: 'hxc', label: '纳斯达克中国金龙', group: 'overseas_equity', value: 5321.28, unit: '点', change_1d: -1.49, change_5d: 3.51, change_unit: '%', tone: 'risk_off' },
      { key: 'vix', label: 'VIX 波动率', group: 'overseas_equity', value: 21.96, unit: '点', change_1d: -1.85, change_5d: -4.66, change_unit: '点', tone: 'risk_on' },
      { key: 'us10y', label: '美国 10 年国债', group: 'us_rates', value: 4.93, unit: '%', change_1d: -1, change_5d: 1, change_unit: 'bp', tone: 'neutral' },
      { key: 'dxy', label: '美元指数', group: 'fx', value: 104.44, unit: '点', change_1d: 0.38, change_5d: 0.1, change_unit: '%', tone: 'risk_off' },
      { key: 'usdcnh', label: '美元/离岸人民币', group: 'fx', value: 6.6523, unit: '元', change_1d: -0.04, change_5d: -0.21, change_unit: '%', tone: 'neutral' },
      { key: 'cgb10y', label: '中国 10 年国债', group: 'cn_rates', value: 1.5626, unit: '%', change_1d: -2.1, change_5d: -2.3, change_unit: 'bp', tone: 'neutral' },
      { key: 'cn_us_spread10y', label: '中美 10 年利差', group: 'spread', value: -336.7, unit: 'bp', change_1d: -1.1, change_5d: -3.3, change_unit: 'bp', tone: 'neutral' },
    ],
  },
  anomaly_history: [
    { code: 'DEMO01', window_trade_days: 20, covered_reports: 18, appearances: 4, consecutive_days: 3, first_seen_date: '2026-11-12' },
    { code: 'DEMO02', window_trade_days: 20, covered_reports: 18, appearances: 2, consecutive_days: 1, first_seen_date: '2026-11-19' },
    { code: 'DEMO03', window_trade_days: 20, covered_reports: 18, appearances: 1, consecutive_days: 1, first_seen_date: '2026-11-27' },
  ],
}

/** 日报列表中的演示摘要。 */
export const demoDailyReports: DailyReportSummary[] = [
  {
    report_id: demoDailyReport.report_id,
    report_date: demoDailyReport.report_date,
    revision_no: demoDailyReport.revision_no,
    status: demoDailyReport.status,
    title: demoDailyReport.title,
    market_regime: demoDailyReport.market_regime,
    readiness_status: demoDailyReport.readiness_status,
    published_at: demoDailyReport.published_at,
  },
]

/** 因子中心的经验卡死数据。 */
export const demoExperienceCards: MarketExperienceCard[] = [
  {
    experience_id: 'EXP-0001',
    title: '多日情绪冰点后可能反弹',
    version: 5,
    maturity: 'validated',
    applicability: 'inactive',
    horizons: ['next_week'],
    scope: ['A股整体', '沪深300'],
    horizon: '触发后 5 个交易日',
    raw_insight: '市场多日情绪冰点后大概率反弹。',
    current_rule: '最近 5 个交易日中至少 3 日情绪温度低于 20，未来 5 个交易日出现规定强度的反弹。',
    trigger_conditions: ['最近5日至少有3日 sentiment_score < 20', '触发前20日指数未处于单边加速下跌末段', '上涨广度与成交活跃度至少一项出现止跌迹象'],
    outcome_definition: '未来5个交易日内至少一日收盘较触发日上涨2%，且上涨家数占比回升至55%以上。',
    historical_logic: '情绪冰点对应卖压集中释放；当广度与成交出现同步止跌时，短期均值回归概率提升。',
    evidence: { independent_cases: 54, discovery_cases: 32, holdout_cases: 14, prospective_cases: 8, hits: 37, partial_hits: 8, misses: 9, unscorable: 0, hit_rate_pct: 68.5, baseline_rate_pct: 51.2, lift_pp: 17.3, wilson_low_pct: 55.2, wilson_high_pct: 79.8, evaluation_period: '2016–2026-10', note: '已剔除窗口重叠事件，并按市场趋势分层。' },
    counterexamples: ['单边流动性冲击中，冰点可能连续出现。', '重大外部风险未释放前，单纯情绪低温不构成反弹条件。'],
    future_factor_candidates: ['sentiment_score', 'market_breadth', 'turnover_ratio', 'expression: 3-of-5 sentiment freeze'],
    tags: ['情绪', '均值回归', '广度'],
    updated_at: '2026-11-20',
    versions: [
      { version: 1, date: '2025-03-08', summary: '从模糊经验改为“连续冰点 + 5日窗口”。' },
      { version: 3, date: '2025-11-14', summary: '加入上涨广度与成交止跌过滤。' },
      { version: 5, date: '2026-11-20', summary: '完成重叠事件去重并更新样本外统计。' },
    ],
    maturity_events: [
      { date: '2025-09-20', from: 'observing', to: 'candidate', reason: '独立事件达到20个。' },
      { date: '2026-09-26', from: 'candidate', to: 'validated', reason: '完成54个独立事件和样本外验证。' },
    ],
  },
  {
    experience_id: 'EXP-0004',
    title: '放量全面上涨后次日常见分化',
    version: 3,
    maturity: 'candidate',
    applicability: 'active',
    horizons: ['next_day'],
    scope: ['A股整体'],
    horizon: '下一交易日',
    raw_insight: '全场放量大涨后，第二天通常不会所有方向继续同步加速。',
    current_rule: '上涨家数占比超过 75%、成交额较20日均值放大20%以上时，次日更可能进入高位分化而非全面加速。',
    trigger_conditions: ['advance_ratio_pct > 75', 'turnover_vs_20d_pct > 20', 'median_change_pct > 0.8'],
    outcome_definition: '次日上涨家数占比下降10个百分点以上，同时行业收益离散度上升。',
    historical_logic: '全面上涨后，增量资金需要重新选择方向；大范围追涨会迅速抬升短期拥挤度。',
    evidence: { independent_cases: 23, discovery_cases: 13, holdout_cases: 6, prospective_cases: 4, hits: 15, partial_hits: 4, misses: 4, unscorable: 0, hit_rate_pct: 65.2, baseline_rate_pct: 52.4, lift_pp: 12.8, wilson_low_pct: 48.2, wilson_high_pct: 79.1, evaluation_period: '2019–2026-10', note: '当前样本接近候选规则门槛，暂不作为强约束。' },
    counterexamples: ['趋势启动首日出现全面上涨时，次日可能继续加速。', '重大政策催化可显著延长扩散周期。'],
    future_factor_candidates: ['advance_ratio_pct', 'turnover_vs_20d_pct', 'cross_section_dispersion'],
    tags: ['广度', '成交', '次日'],
    updated_at: '2026-11-27',
    versions: [
      { version: 1, date: '2026-02-12', summary: '记录“全面上涨后容易分化”的个人观察。' },
      { version: 2, date: '2026-08-03', summary: '加入成交放量条件。' },
      { version: 3, date: '2026-11-27', summary: '改用上涨广度下降和行业离散度定义分化。' },
    ],
    maturity_events: [
      { date: '2026-11-21', from: 'observing', to: 'candidate', reason: '样本达到门槛且相对基准增量稳定。' },
    ],
  },
  {
    experience_id: 'EXP-0007',
    title: '高情绪不等于立即见顶',
    version: 4,
    maturity: 'candidate',
    applicability: 'active',
    horizons: ['next_day', 'next_week'],
    scope: ['A股整体', '中证1000'],
    horizon: '1–3 个交易日',
    raw_insight: '情绪很热的时候市场仍可能继续上涨，不能只因为超买就反手。',
    current_rule: '情绪温度进入85以上时，只有同时出现广度收缩、成交萎缩或趋势跌破，才提高转弱概率。',
    trigger_conditions: ['sentiment_score >= 85', '趋势指标仍位于零轴上方', '资金流未明显转负'],
    outcome_definition: '未来3个交易日内未出现收盘跌破10日均线，或情绪高位后仍能创出阶段新高。',
    historical_logic: '情绪高位反映资金参与和趋势惯性；单独的拥挤指标不是可靠的反转时点。',
    evidence: { independent_cases: 17, discovery_cases: 10, holdout_cases: 4, prospective_cases: 3, hits: 12, partial_hits: 2, misses: 3, unscorable: 0, hit_rate_pct: 70.6, baseline_rate_pct: 55.9, lift_pp: 14.7, wilson_low_pct: 51.3, wilson_high_pct: 85.0, evaluation_period: '2020–2026-10', note: '样本集中在高波动阶段，仍需扩展市场环境。' },
    counterexamples: ['高位放量滞涨后，情绪指标会滞后于价格转弱。', '趋势结构已经跌破时，高情绪不能继续作为多头证据。'],
    future_factor_candidates: ['sentiment_score', 'ma_deviation_10', 'main_net_inflow'],
    tags: ['情绪', '反转', '趋势'],
    updated_at: '2026-11-24',
    versions: [
      { version: 1, date: '2025-06-18', summary: '记录高位情绪仍可延续的直观经验。' },
      { version: 3, date: '2026-10-09', summary: '加入趋势与资金流反证条件。' },
      { version: 4, date: '2026-11-24', summary: '拆分“高位波动”与“趋势反转”。' },
    ],
    maturity_events: [
      { date: '2026-11-10', from: 'observing', to: 'candidate', reason: '趋势分层后仍保持正增量。' },
    ],
  },
  {
    experience_id: 'EXP-0011',
    title: '小盘动量胜出后的短期延续',
    version: 2,
    maturity: 'validated',
    applicability: 'active',
    horizons: ['next_week', 'next_month'],
    scope: ['中证1000', '沪深300'],
    horizon: '1–5 个交易日',
    raw_insight: '小盘连续跑赢后，短期风格通常还有惯性。',
    current_rule: '中证1000相对沪深300连续3日跑赢，且成交活跃度未降至20日均值以下时，未来3日风格延续概率较高。',
    trigger_conditions: ['中证1000/沪深300相对收益连续3日 > 0', '小盘成交活跃度不低于20日均值', '情绪温度未高于95'],
    outcome_definition: '未来3个交易日中至少2日中证1000继续跑赢沪深300。',
    historical_logic: '风格切换通常具有惯性；成交活跃度提供资金持续性的确认。',
    evidence: { independent_cases: 41, discovery_cases: 24, holdout_cases: 11, prospective_cases: 6, hits: 27, partial_hits: 5, misses: 9, unscorable: 0, hit_rate_pct: 65.9, baseline_rate_pct: 50.8, lift_pp: 15.1, wilson_low_pct: 54.0, wilson_high_pct: 76.1, evaluation_period: '2017–2026-10', note: '按非重叠三交易日窗口统计。' },
    counterexamples: ['小盘成交拥挤极端后，短线风格可能快速反转。', '大盘权重突然放量时，前期相对动量会失效。'],
    future_factor_candidates: ['relative_strength_3d', 'turnover_ratio_20d', 'style_spread'],
    tags: ['风格', '动量', '小盘'],
    updated_at: '2026-11-18',
    versions: [
      { version: 1, date: '2025-04-02', summary: '记录小盘相对强势的风格惯性。' },
      { version: 2, date: '2026-11-18', summary: '加入成交活跃度和极端拥挤过滤。' },
    ],
    maturity_events: [
      { date: '2026-03-15', from: 'observing', to: 'candidate', reason: '独立事件达到20个。' },
      { date: '2026-10-30', from: 'candidate', to: 'validated', reason: '完成跨市场环境样本外验证。' },
    ],
  },
  {
    experience_id: 'EXP-0014',
    title: 'KDJ 超买在强趋势中不应单独反手',
    version: 1,
    maturity: 'observing',
    applicability: 'watch',
    horizons: ['next_day', 'next_week'],
    scope: ['沪深300', '中证1000'],
    horizon: '1–3 个交易日',
    raw_insight: 'KDJ 很热并不代表马上跌，趋势强的时候可能会一直钝化。',
    current_rule: 'J 值高于 95 且 MACD 仍扩张时，不单独降低趋势判断；只把它作为波动放大提示。',
    trigger_conditions: ['KDJ-J > 95', 'MACD 柱体 > 0 且扩张', '5日均线仍向上'],
    outcome_definition: '未来3日内未出现收盘跌破5日均线，且最大涨幅仍为正。',
    historical_logic: '指标钝化是强趋势的特征之一；只看超买会在主升段过早退出。',
    evidence: { independent_cases: 9, discovery_cases: 6, holdout_cases: 2, prospective_cases: 1, hits: 6, partial_hits: 1, misses: 2, unscorable: 0, hit_rate_pct: 66.7, baseline_rate_pct: 54.1, lift_pp: 12.6, wilson_low_pct: 38.8, wilson_high_pct: 86.2, evaluation_period: '2023–2026-10', note: '独立事件不足20个，仅用于观察。' },
    counterexamples: ['高位量价背离时，KDJ 钝化不代表安全。'],
    future_factor_candidates: ['kdj_j', 'macd_histogram', 'ma5_slope'],
    tags: ['KDJ', '动量', '观察'],
    updated_at: '2026-11-26',
    versions: [
      { version: 1, date: '2026-11-26', summary: '首次把个人观察整理为可测规则，等待更多案例。' },
    ],
    maturity_events: [],
  },
  {
    experience_id: 'EXP-0019',
    title: '高位放量滞涨后回撤风险抬升',
    version: 2,
    maturity: 'candidate',
    applicability: 'watch',
    horizons: ['next_week'],
    scope: ['A股整体'],
    horizon: '3–5 个交易日',
    raw_insight: '越涨越放量但指数不创新高，往往是短线筹码开始松动。',
    current_rule: '成交额连续2日高于20日均值20%以上，但指数未能创出5日新高且广度下降时，未来3日回撤风险上升。',
    trigger_conditions: ['turnover_vs_20d_pct > 20 连续2日', '5日新高失败', '上涨家数占比较前高下降10pp'],
    outcome_definition: '未来3个交易日至少一日收盘较触发日回撤1.5%以上。',
    historical_logic: '放量但无法形成价格推进，说明新增资金无法消化上方卖压，筹码交换开始转向。',
    evidence: { independent_cases: 19, discovery_cases: 10, holdout_cases: 6, prospective_cases: 3, hits: 12, partial_hits: 2, misses: 5, unscorable: 0, hit_rate_pct: 63.2, baseline_rate_pct: 48.7, lift_pp: 14.5, wilson_low_pct: 44.4, wilson_high_pct: 78.4, evaluation_period: '2018–2026-10', note: '还差1个独立事件达到候选规则样本门槛。' },
    counterexamples: ['主升趋势中的换手可能带来短暂滞涨后继续突破。', '行业普涨但指数受权重拖累时，不能只看指数新高。'],
    future_factor_candidates: ['volume_price_divergence', 'breadth_change_3d', 'new_high_flag'],
    tags: ['量价', '滞涨', '回撤'],
    updated_at: '2026-11-25',
    versions: [
      { version: 1, date: '2026-06-21', summary: '记录高位放量不涨的盘面经验。' },
      { version: 2, date: '2026-11-25', summary: '加入5日新高失败和广度下降条件。' },
    ],
    maturity_events: [
      { date: '2026-11-25', from: 'observing', to: 'candidate', reason: '量价条件具备独立解释力，样本接近门槛。' },
    ],
  },
  {
    experience_id: 'EXP-0023',
    title: '宽基长期估值低位后，中期收益分布改善',
    version: 2,
    maturity: 'candidate',
    applicability: 'active',
    horizons: ['next_month', 'next_year'],
    scope: ['中证1000', '沪深300', '中证500'],
    horizon: '3–12 个月',
    raw_insight: '宽基进入长期低估值区后，未来一年不一定马上涨，但中期下跌空间和持有成本通常下降。',
    current_rule: '指数 PE 分位低于30%、较两年低点抬升超过8%，且成交活跃度不在历史冰点时，未来6个月收益分布优于长期均值。',
    trigger_conditions: [
      'valuation_percentile < 30',
      'close / rolling_2y_low - 1 > 8%',
      '20日成交活跃度分位 > 25',
    ],
    outcome_definition: '未来6个月最大回撤不超过20%，且期末收益高于同期宽基等权基准。',
    historical_logic: '低估值降低长期持有成本，低点抬升与成交恢复则说明市场从被动出清转向主动定价。',
    evidence: {
      independent_cases: 18,
      discovery_cases: 10,
      holdout_cases: 5,
      prospective_cases: 3,
      hits: 12,
      partial_hits: 3,
      misses: 3,
      unscorable: 0,
      hit_rate_pct: 66.7,
      baseline_rate_pct: 54.8,
      lift_pp: 11.9,
      wilson_low_pct: 45.7,
      wilson_high_pct: 82.7,
      evaluation_period: '2016–2026-10',
      note: '当前接近候选规则门槛，仍需补充不同盈利周期下的样本。',
    },
    counterexamples: [
      '估值低位但盈利预期持续下修时，低估值可能维持很久。',
      '长期趋势仍创新低时，不能用估值分位替代价格确认。',
    ],
    future_factor_candidates: [
      'valuation_percentile',
      'rolling_2y_low_distance',
      'turnover_percentile_20d',
    ],
    tags: ['宽基', '估值', '中期'],
    updated_at: '2026-11-27',
    versions: [
      { version: 1, date: '2026-05-16', summary: '记录低估值宽基的中期持有价值。' },
      { version: 2, date: '2026-11-27', summary: '加入两年低点抬升与成交活跃度确认。' },
    ],
    maturity_events: [
      { date: '2026-11-27', from: 'observing', to: 'candidate', reason: '达到候选样本门槛，等待样本外验证。' },
    ],
  },
]

/** demo 模式下因子模板页的占位数据。 */
export const demoFactorSpecs: FactorSpec[] = [
  {
    factor_id: 'sma',
    name: '简单移动平均线',
    category: 'technical',
    version: '1.0.0',
    description: '收盘价的 N 日简单移动平均，用于趋势判定与均线比较。',
    required_data: ['index_daily_bar'],
    is_active: true,
    value_shape: 'asset',
    usage: ['timing', 'filter'],
    parameter_schema: { period: { type: 'integer', minimum: 2, maximum: 250, default: 20, description: '均线周期（交易日）' } },
    default_params: { period: 20 },
    native_0_100: false,
  },
  {
    factor_id: 'rsi',
    name: '相对强弱指标',
    category: 'momentum',
    version: '1.0.0',
    description: '近 N 日平均涨幅与平均跌幅映射到 0–100 的相对强弱指标。',
    required_data: ['index_daily_bar'],
    is_active: true,
    value_shape: 'asset',
    usage: ['timing', 'score'],
    parameter_schema: { period: { type: 'integer', minimum: 2, maximum: 100, default: 14, description: 'RSI 周期（交易日）' } },
    default_params: { period: 14 },
    native_0_100: true,
  },
  {
    factor_id: 'atr',
    name: '平均真实波幅',
    category: 'volatility',
    version: '1.0.0',
    description: '近 N 日真实波幅均值，衡量价格波动幅度。',
    required_data: ['index_daily_bar'],
    is_active: true,
    value_shape: 'asset',
    usage: ['filter', 'risk'],
    parameter_schema: { period: { type: 'integer', minimum: 2, maximum: 250, default: 14, description: 'ATR 周期（交易日）' } },
    default_params: { period: 14 },
    native_0_100: false,
  },
  {
    factor_id: 'market_breadth_ma',
    name: '全市场均线扩散度',
    category: 'technical',
    version: '1.2.0',
    description: '活跃指数中收盘价站上自身 N 日均线的占比，用于观察市场扩散程度。',
    required_data: ['index_daily_bar'],
    is_active: true,
    value_shape: 'market',
    usage: ['timing'],
    parameter_schema: { period: { type: 'integer', minimum: 2, maximum: 250, default: 20, description: '市场宽度均线周期（交易日）' } },
    default_params: { period: 20 },
    native_0_100: true,
  },
]

/** 演示路径的 20 个未来交易日（只跳过周末，不代表真实交易日历）。 */
function demoPathDates(start: string, count: number): string[] {
  const result: string[] = []
  const cursor = new Date(`${start}T00:00:00Z`)
  while (result.length < count) {
    cursor.setUTCDate(cursor.getUTCDate() + 1)
    const weekday = cursor.getUTCDay()
    if (weekday !== 0 && weekday !== 6) result.push(cursor.toISOString().slice(0, 10))
  }
  return result
}

/**
 * 按锚点线性插值生成演示路径，叠加确定性的小幅摆动。
 *
 * @param dates - 路径日期
 * @param anchors - 下标 → 点位（必须包含 0 与最后一个下标）
 * @param seed - 摆动相位
 * @returns 路径点位
 */
function demoPath(dates: string[], anchors: Record<number, number>, seed: number): ScenarioPathPoint[] {
  const keys = Object.keys(anchors).map(Number).sort((a, b) => a - b)
  return dates.map((trade_date, index) => {
    const left = keys.filter(key => key <= index).pop() ?? 0
    const right = keys.find(key => key >= index) ?? keys[keys.length - 1]
    const base =
      left === right
        ? anchors[left]
        : anchors[left] + ((anchors[right] - anchors[left]) * (index - left)) / (right - left)
    const wiggle = index === dates.length - 1 ? 0 : Math.sin(index * 1.7 + seed) * 10
    return { trade_date, close: Math.round(base + wiggle) }
  })
}

const DEMO_PATH_PREVIOUS_DATE = '2026-11-26'
const demoPathDatesCurrent = demoPathDates(DEMO_REPORT_DATE, 20)
const demoPathDatesPrevious = demoPathDates(DEMO_PATH_PREVIOUS_DATE, 20)

/** 演示主指数日线：合成的 60 个交易日走势，不代表真实行情。 */
export const demoPathBars: DailyBar[] = (() => {
  const closes = [
    3797, 3801, 3767, 3707, 3716, 3731, 3735, 3713, 3658, 3690, 3697, 3648, 3681, 3651, 3599,
    3638, 3608, 3686, 3690, 3649, 3661, 3664, 3681, 3656, 3634, 3603, 3585, 3588, 3578, 3534,
    3539, 3548, 3476, 3477, 3606,
  ]
  const dates: string[] = []
  const cursor = new Date(`${DEMO_REPORT_DATE}T00:00:00Z`)
  while (dates.length < closes.length) {
    const weekday = cursor.getUTCDay()
    if (weekday !== 0 && weekday !== 6) dates.unshift(cursor.toISOString().slice(0, 10))
    cursor.setUTCDate(cursor.getUTCDate() - 1)
  }
  return closes.map((close, index) => ({
    trade_date: dates[index],
    open_price: close,
    high_price: close + 12,
    low_price: close - 12,
    close_price: close,
    change_pct: index === 0 ? 0 : Number(((close / closes[index - 1] - 1) * 100).toFixed(2)),
    volume: 0,
  })) as DailyBar[]
})()

/**
 * 演示风格对四条腿日线：合成的 120 个交易日走势，不代表真实行情。
 * 规模轴比值缓慢走高、风险轴比值先抬后平，用于展示两轴一致的形态。
 */
export const demoStyleBars: Record<string, DailyBar[]> = (() => {
  const count = 120
  const dates: string[] = []
  const cursor = new Date(`${DEMO_REPORT_DATE}T00:00:00Z`)
  while (dates.length < count) {
    const weekday = cursor.getUTCDay()
    if (weekday !== 0 && weekday !== 6) dates.unshift(cursor.toISOString().slice(0, 10))
    cursor.setUTCDate(cursor.getUTCDate() - 1)
  }
  const series = (base: number, drift: number, wave: number, phase: number): DailyBar[] =>
    dates.map((trade_date, index) => {
      const close = Number((base * (1 + drift * index + wave * Math.sin(index / 7 + phase))).toFixed(2))
      return {
        trade_date,
        open_price: close,
        high_price: close,
        low_price: close,
        close_price: close,
        change_pct: 0,
        volume: 0,
      } as DailyBar
    })
  return {
    '000016': series(2900, 0.0004, 0.012, 0),
    '000852': series(6500, -0.0006, 0.02, 1),
    H30269: series(10800, 0.0003, 0.01, 2),
    '399673': series(3000, -0.0008, 0.03, 0.5),
  }
})()

/** 演示的上一版情景路径（11 月 26 日），用于历史路径叠加与概率趋势。 */
export const demoPathHistory: ForecastPathHistoryItem[] = [
  {
    forecast_id: 'mf_demo_path_1126',
    as_of_trade_date: DEMO_PATH_PREVIOUS_DATE,
    last_close: 3477,
    base_scenario_key: 'breakdown',
    scenarios: [
      { key: 'breakout', label: '头肩底突破', probability_pct: 20, direction: 'bullish', path_points: demoPath(demoPathDatesPrevious, { 0: 3490, 10: 3600, 19: 3700 }, 1) },
      { key: 'range', label: '区间震荡', probability_pct: 35, direction: 'neutral', path_points: demoPath(demoPathDatesPrevious, { 0: 3480, 10: 3560, 19: 3540 }, 2) },
      { key: 'breakdown', label: '破位下行', probability_pct: 45, direction: 'bearish', path_points: demoPath(demoPathDatesPrevious, { 0: 3470, 10: 3400, 19: 3330 }, 3) },
    ],
  },
]

/** 演示的情景路径预测（11 月 27 日，纯技术）。 */
export const demoPathForecast: ScenarioPathForecast = {
  schema_version: 'market_forecast_v2',
  forecast_id: 'mf_demo_path_1127',
  as_of_trade_date: DEMO_REPORT_DATE,
  generated_at: '2026-11-27T12:10:00Z',
  data_cutoff: '2026-11-27 收盘',
  readiness_status: 'ready',
  daily_report_id: 'demo-daily-report-20261127',
  fact_snapshot_hash: 'demo-fact',
  feature_snapshot_hash: 'demo-feature',
  experience_library_hash: 'demo-library',
  verdict_title: '放量长阳收复 3600，潜在头肩底右肩待确认',
  verdict: '急跌缩量见底后出现放量反包，短线转为反弹试压；3700 颈线未破前以区间震荡为基准。',
  primary_index_code: '000001',
  last_close: 3606,
  path_dates: demoPathDatesCurrent,
  pattern_state: {
    name: '潜在头肩底',
    status: 'forming',
    structure: '左肩 3575 / 头 3455 / 颈线 3700 / 右肩待形成',
    description: '头部缩量创新低后放量长阳收复 3600，右肩需要回踩不破 3530 才成形。',
    primary_pattern_key: 'hs_bottom',
  },
  patterns: [
    {
      key: 'hs_bottom',
      name: '头肩底',
      category: 'reversal',
      timeframe: 'intermediate',
      prior_trend: 'down',
      bias: 'bullish',
      status: 'forming',
      start_date: '2026-09-29',
      structure: '左肩 3575 / 头 3455 / 颈线 3700 / 右肩待形成',
      trigger_level: 3700,
      target_price: 3945,
      volume_check: '头部缩量、反包放量，符合底部量能特征；突破颈线需放量确认',
      failure_implication: '跌破 3455 头部低点则视为下降趋势延续',
    },
    {
      key: 'v_rebound',
      name: '放量反包（看涨吞没）',
      category: 'reversal',
      timeframe: 'short',
      prior_trend: 'down',
      bias: 'bullish',
      status: 'confirmed',
      start_date: '2026-11-24',
      structure: '急跌低点 3455 / 反包阳线收复 3600',
      trigger_level: 3600,
      target_price: 3700,
      volume_check: '反包日成交放大至 20 日均量 1.4 倍',
      failure_implication: '收盘重回 3530 下方则短线反转失败',
    },
  ],
  key_levels: [
    { price: 3700, label: '颈线 / 横盘上沿', kind: 'neckline' },
    { price: 3730, label: 'MA60', kind: 'resistance' },
    { price: 3530, label: '右肩支撑', kind: 'support' },
    { price: 3455, label: '年内低点', kind: 'support' },
    { price: 3945, label: '头肩底测算', kind: 'target' },
  ],
  scenarios: [
    {
      key: 'breakout',
      label: '头肩底突破',
      probability_pct: 30,
      direction: 'bullish',
      summary: '回踩 3560–3590 形成右肩后放量突破 3700。',
      expected_path: '12/03≈3570 → 12/14 破 3700 → 12/24≈3800',
      path_points: demoPath(demoPathDatesCurrent, { 0: 3610, 4: 3570, 10: 3705, 19: 3800 }, 1),
      confirmation: '回踩缩量守住 3530，突破日成交 ≥1 万亿元',
      invalidation: '收盘跌破 3530',
      pattern_keys: ['hs_bottom', 'v_rebound'],
    },
    {
      key: 'range',
      label: '区间震荡',
      probability_pct: 40,
      direction: 'neutral',
      summary: '3700 压制、3550 承接，区间往复磨底。',
      expected_path: '3580 ↔ 3680 往复 → 12/24≈3640',
      path_points: demoPath(demoPathDatesCurrent, { 0: 3612, 4: 3580, 8: 3670, 12: 3600, 19: 3640 }, 2),
      confirmation: '波动收窄、成交递减',
      invalidation: '放量突破 3700 或跌破 3530',
      pattern_keys: ['hs_bottom'],
    },
    {
      key: 'breakdown',
      label: '破位下行',
      probability_pct: 30,
      direction: 'bearish',
      summary: '反抽失败后跌破 3530 与 3455，延续头肩顶下跌。',
      expected_path: '12/08 破 3530 → 12/15 破 3455 → 12/24≈3360',
      path_points: demoPath(demoPathDatesCurrent, { 0: 3600, 6: 3530, 12: 3450, 19: 3360 }, 3),
      confirmation: '放量跌破 3530，反弹不过 3600',
      invalidation: '收复 3700',
      pattern_keys: [],
    },
  ],
  base_scenario_key: 'range',
  direction: 'neutral',
  direction_probability_pct: 40,
  reference_base_rate_pct: 33,
  base_rate_deviation_note: null,
  technical_analysis:
    '量价：11/25–11/26 缩量创新低（0.6 万亿元），11/27 放量 0.9 万亿元长阳反包，抛压衰竭特征明显。\n均线：收盘站上 MA10、MA20，MA60 仍向下，中期空头排列未改。',
  indicators: [
    { key: 'ma20', label: 'MA20', display_value: '3605', stance: 'mixed', note: '走平，收盘略高于均线', source: 'context.recent_bars' },
    { key: 'ma60', label: 'MA60', display_value: '3756', stance: 'negative', note: '向下，构成中期压力', source: 'context.recent_bars' },
    { key: 'rsi14', label: 'RSI14', display_value: '46', stance: 'mixed', note: '从超卖区回升', source: 'context.features' },
    { key: 'volume_ratio', label: '量比(20)', display_value: '1.25', stance: 'positive', note: '反弹放量', source: 'context.features' },
  ],
  invalidations: ['收盘跌破 3455 年内低点：头肩底与区间情景同时失效'],
  invalidation_rules: [],
  resolution_rules: [{ metric: 'end_return_pct', operator: 'gte', threshold: -2, benchmark_index_code: null }],
  probability_changes: [
    { scenario_key: 'breakout', from_pct: 20, to_pct: 30, reason: '放量长阳收复 3600，右肩雏形出现' },
    { scenario_key: 'range', from_pct: 35, to_pct: 40, reason: '3700 压力未破，区间概率上升' },
    { scenario_key: 'breakdown', from_pct: 45, to_pct: 30, reason: '缩量新低后反包，抛压衰竭' },
  ],
  experience_snapshots: demoExperienceCards.map(card => ({
    experience_id: card.experience_id,
    title: card.title,
    version: card.version,
    maturity: card.maturity,
    applicable: card.applicability !== 'inactive',
    triggered: card.applicability === 'active',
    trigger_values: {},
    note: '只积累数据，不参与概率调整。',
  })),
  revision_action: 'adjusted',
  revision_title: '反包长阳后上调突破与震荡情景',
  revision_reason: '11/27 放量反包改变了短线结构，主路径从破位下行切换为区间震荡。',
  chain_id: 'mfc_demo_path',
  previous_horizon_id: 'mfh_demo_1126',
  warnings: [],
  style_views: [
    {
      pair_key: 'size',
      numerator_code: '000016',
      denominator_code: '000852',
      last_ratio: demoStyleRatio('000016', '000852'),
      probabilities: { numerator: 45, neutral: 33, denominator: 22 },
      call: 'numerator',
      call_probability_pct: 45,
      reference_base_rate_pct: 36,
      base_rate_deviation_note: null,
      technical_analysis: '比值站上 MA20 且 MA20 拐头向上，上证50 相对中证1000 维持上升通道。',
      confirmation: '比值回踩 MA20 不破',
      invalidation: '比值收盘跌破 MA60',
      key_levels: [],
      change_reason: null,
      ratio_patterns: [],
      legs: [
        {
          index_code: '000016',
          role: 'numerator',
          trend: 'up',
          patterns: [],
          summary: '日线沿 MA20 上行，回踩缩量，周线 MA10 拐头向上。',
        },
        {
          index_code: '000852',
          role: 'denominator',
          trend: 'down',
          patterns: [],
          summary: '跌破 MA60 后反抽无量，MA20 下穿 MA60，仍是下降结构。',
        },
      ],
    },
    {
      pair_key: 'risk',
      numerator_code: 'H30269',
      denominator_code: '399673',
      last_ratio: demoStyleRatio('H30269', '399673'),
      probabilities: { numerator: 42, neutral: 34, denominator: 24 },
      call: 'numerator',
      call_probability_pct: 42,
      reference_base_rate_pct: 36,
      base_rate_deviation_note: null,
      technical_analysis: '比值高位横盘整理，未跌破箱体下沿，防御一侧仍占上风但斜率放缓。',
      confirmation: '比值重新放大并创 60 日新高',
      invalidation: '比值跌破箱体下沿',
      key_levels: [],
      change_reason: null,
      ratio_patterns: [
        {
          key: 'ratio_double_top',
          name: '比值双顶',
          category: 'reversal',
          timeframe: 'intermediate',
          prior_trend: 'up',
          bias: 'bearish',
          status: 'forming',
          start_date: '2026-10-20',
          structure: '左顶 / 右顶略低 / 颈线为两顶间低点',
          trigger_level: 4.46,
          target_price: 3.9,
          volume_check: '比值无量能，参考创业板50 反弹日是否放量',
          failure_implication: '比值重新创高则双顶失败，防御一侧趋势延续',
        },
      ],
      legs: [
        {
          index_code: 'H30269',
          role: 'numerator',
          trend: 'sideways',
          patterns: [],
          summary: '高位箱体震荡，MA20 走平，TD 买入结构计数偏高。',
        },
        {
          index_code: '399673',
          role: 'denominator',
          trend: 'down',
          patterns: [
            {
              key: 'v_rebound',
              name: '放量反包',
              category: 'reversal',
              timeframe: 'short',
              prior_trend: 'down',
              bias: 'bullish',
              status: 'forming',
              start_date: '2026-11-21',
              structure: '急跌低点后长阳反包，待站上 MA60 确认',
              trigger_level: 2480,
              target_price: 2600,
              volume_check: '反包日放量，需持续量能配合',
              failure_implication: '重新跌破反包低点，下降趋势延续',
            },
          ],
          summary: '周线下降趋势中出现放量反包，若站上 MA60 将与比值双顶相互印证。',
        },
      ],
    },
  ],
}

/** 演示风格对在基准日的比值。 */
function demoStyleRatio(numerator: string, denominator: string): number {
  const numBars = demoStyleBars[numerator]
  const denBars = demoStyleBars[denominator]
  const num = numBars[numBars.length - 1]?.close_price ?? 1
  const den = denBars[denBars.length - 1]?.close_price ?? 1
  return Number((num / den).toFixed(4))
}
