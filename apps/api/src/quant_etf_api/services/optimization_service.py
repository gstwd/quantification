"""策略优化服务：管理 AI 自动优化闭环的会话生命周期。

一次优化会话包含：基线策略、草稿候选策略、评估区间与验证窗口、
全区间与逐折回测 ID、绩效指标与聚合统计、最终优化报告。
系统不内置参数搜索，"训练"由 agent 在轮次之间修改候选配置完成，
本服务只负责静态配置的滚动样本外验证与审计记录。
"""

from __future__ import annotations

import difflib
import json
import logging
import statistics
from collections.abc import Callable
from datetime import date
from typing import Any
from uuid import uuid4

from sqlalchemy import or_
from sqlalchemy.orm import Session

from quant_etf_api.config.settings import get_settings
from quant_etf_api.domain.common.enums import (
    DEFAULT_EXECUTION_MODEL,
    ExecutionModel,
    parse_execution_model,
)
from quant_etf_api.domain.common.numeric import mean_or_none, median_or_none
from quant_etf_api.domain.research.acceptance import (
    difference_episodes,
    yearly_sharpe_comparison,
)
from quant_etf_api.domain.research.ledger import total_trials
from quant_etf_api.domain.research.periods import (
    PURPOSE_RESEARCH,
    validate_backtest_period,
)
from quant_etf_api.domain.research.robustness import deflated_sharpe_ratio
from quant_etf_api.domain.research.stability import (
    compute_stability_metrics,
    net_return_series,
)
from quant_etf_api.domain.research.walk_forward import compute_folds
from quant_etf_api.engine.config import StrategyConfig
from quant_etf_api.infra.db.base import utcnow
from quant_etf_api.infra.db.models.core import (
    RobustnessRunModel,
    StrategyOptimizationModel,
)
from quant_etf_api.infra.db.repositories.backtest import BacktestRepository
from quant_etf_api.infra.db.repositories.index_daily_bar import IndexDailyBarRepository
from quant_etf_api.infra.db.repositories.optimization import OptimizationRepository
from quant_etf_api.schemas.backtest import BacktestCreateRequest
from quant_etf_api.schemas.strategy import StrategyConfigCreate, StrategyConfigUpdate
from quant_etf_api.services.backtest_reference_service import BacktestReferenceService
from quant_etf_api.services.backtest_service import BacktestRunCaches, BacktestService
from quant_etf_api.services.period_config import load_period_boundaries
from quant_etf_api.services.research_ledger_service import ResearchLedgerService
from quant_etf_api.services.strategy_config_service import (
    StrategyConfigService,
    compute_config_hash,
)

logger = logging.getLogger(__name__)

# 逐折聚合与报告关注的绩效指标
_FOLD_METRICS: list[str] = [
    "annualized_return_pct",
    "cumulative_return_pct",
    "max_drawdown_pct",
    "sharpe_ratio",
    "sortino_ratio",
    "calmar_ratio",
    "win_rate_pct",
    "benchmark_return_pct",
    "excess_return_pct",
    "annualized_excess_return_pct",
]

# 报告逐折明细中展示的核心指标
_FOLD_DISPLAY_METRICS: list[str] = [
    "annualized_return_pct",
    "cumulative_return_pct",
    "max_drawdown_pct",
    "sharpe_ratio",
]


def load_daily_net_series(
    backtest_repo: BacktestRepository, backtest_id: str | None, cost_bps: float
) -> dict[date, float]:
    """把一条成功回测的逐日结果折算为 {交易日: 日净收益（%）}。

    验收第 8~10 项与 Deflated Sharpe 校准共用同一口径：毛收益按换手扣成本。

    Args:
        backtest_repo: 回测仓库。
        backtest_id: 回测 ID。
        cost_bps: 往返交易成本（基点，按单边换手折算）。

    Returns:
        逐日净收益字典；回测缺失或未成功时为空。
    """
    if not backtest_id:
        return {}
    row = backtest_repo.find_by_id(backtest_id)
    if row is None or row.status != "success":
        return {}
    daily = backtest_repo.find_daily_results(backtest_id)
    if not daily:
        return {}
    net = net_return_series(
        [item.portfolio_return for item in daily],
        [getattr(item, "turnover", None) for item in daily],
        float(cost_bps),
    )
    return {item.trade_date: value for item, value in zip(daily, net)}


class OptimizationService:
    """策略优化会话服务，提供 start/evaluate/report/finish 等生命周期操作。"""

    def __init__(self, db: Session) -> None:
        """初始化优化服务。

        Args:
            db: SQLAlchemy Session。
        """
        self._db = db
        self._repo = OptimizationRepository(db)
        self._backtest_repo = BacktestRepository(db)
        self._index_bar_repo = IndexDailyBarRepository(db)
        self._config_svc = StrategyConfigService(db)

    # ── 生命周期 ──────────────────────────────────────────────────────────

    def start(
        self,
        strategy_id: str,
        candidate_config: dict[str, Any],
        hypothesis: str,
        start_date: date,
        end_date: date,
        folds: int = 4,
        candidate_strategy_id: str | None = None,
        candidate_version: str | None = None,
        execution_model: ExecutionModel = DEFAULT_EXECUTION_MODEL,
    ) -> dict[str, Any]:
        """开始一次优化会话：创建草稿候选策略并登记会话记录。

        Args:
            strategy_id: 基线策略 ID。
            candidate_config: 候选策略配置 JSON。
            hypothesis: 本轮优化的假设与改动意图。
            start_date: 评估区间起始日期（含）。
            end_date: 评估区间截止日期（含）。
            folds: 验证窗口数量，默认 4。
            candidate_strategy_id: 候选策略 ID，缺省按基线 ID + 会话短 ID 生成。
            candidate_version: 候选版本，缺省继承基线版本。
            execution_model: 本次会话的回测执行模型，写入会话后在
                ``evaluate`` / ``finish`` 中复用。基线与候选两侧必须同口径，
                否则逐折对比比较的是两种执行假设而非两个配置。

        Returns:
            会话摘要字典。

        Raises:
            ValueError: 参数不合法、基线/候选校验失败或候选 ID 已存在。
        """
        hypothesis = (hypothesis or "").strip()
        if not hypothesis:
            raise ValueError("hypothesis 不能为空")
        execution_model = parse_execution_model(execution_model)
        if start_date > end_date:
            raise ValueError("start_date 不能晚于 end_date")
        if folds < 1:
            raise ValueError("folds 必须 >= 1")
        # 研究期/验证期硬约束：优化属于研究行为，不得使用验证期数据，
        # 否则"看了样本外再调参"会让验证期失去样本外意义
        validate_backtest_period(load_period_boundaries(), PURPOSE_RESEARCH, start_date, end_date)

        baseline = self._config_svc.get_config(strategy_id)
        if baseline is None:
            raise ValueError(f"基线策略 {strategy_id} 不存在")
        self._config_svc.require_single(strategy_id, "优化会话")
        baseline_parsed = self._config_svc.get_parsed_config(strategy_id)
        if baseline_parsed is None:
            raise ValueError(f"基线策略 {strategy_id} 配置解析失败")
        validation = self._config_svc.validate_config(candidate_config)
        if not validation.valid:
            raise ValueError(f"候选配置校验失败: {'; '.join(validation.errors)}")
        candidate_config = dict(candidate_config)
        candidate_config.setdefault("schema_version", "2")
        try:
            StrategyConfig(
                strategy_id="_candidate_",
                display_name="_candidate_",
                **candidate_config,
            )
        except Exception as exc:
            raise ValueError(f"候选配置解析失败: {exc}") from exc
        optimization_id = uuid4().hex
        cand_id = candidate_strategy_id or f"{strategy_id}__opt_{optimization_id[:8]}"
        if self._config_svc.get_config(cand_id) is not None:
            raise ValueError(f"候选策略 {cand_id} 已存在")
        cand_version = candidate_version or baseline.version

        self._config_svc.create_config(
            StrategyConfigCreate(
                strategy_id=cand_id,
                display_name=f"{baseline.display_name}（优化候选）",
                version=cand_version,
                description=f"基于 {baseline.display_name} 的优化候选",
                frequency=baseline.frequency,
                config_json=candidate_config,
                status="draft",
                # 候选归入基线的研究线：N、试验预算与验证期留痕按研究线汇总
                lineage_id=strategy_id,
            )
        )

        model = StrategyOptimizationModel(
            optimization_id=optimization_id,
            strategy_id=strategy_id,
            baseline_version=baseline.version,
            baseline_config_hash=compute_config_hash(baseline.config_json),
            candidate_strategy_id=cand_id,
            candidate_version=cand_version,
            candidate_config_hash=compute_config_hash(candidate_config),
            hypothesis=hypothesis,
            execution_model=execution_model,
            status="running",
            start_date=start_date,
            end_date=end_date,
            created_at=utcnow(),
            updated_at=utcnow(),
        )
        self._repo.create(model)
        logger.info(
            "优化会话开始: %s 基线=%s 候选=%s",
            optimization_id,
            strategy_id,
            cand_id,
        )
        return self._to_dict(model)

    def evaluate(
        self,
        optimization_id: str,
        folds: int | None = None,
        async_mode: bool = False,
        on_backtests_created: Callable[[list[str]], None] | None = None,
    ) -> dict[str, Any]:
        """评估会话：运行全区间与逐折回测并汇总滚动样本外指标。

        回测的**创建**与**执行**分成两个阶段：先把 2+2K 条回测行全部落库并写回
        会话，再逐条执行。这样调用方可以在两个阶段之间接管执行环节——
        CLI 的 ``evaluate --workers N`` 就此把整批回测交给本地多进程池并行跑，
        而不需要 uvicorn 或独立 worker 进程（见 ``cli_pool.run_parallel``）。

        Args:
            optimization_id: 优化会话 ID。
            folds: 验证窗口数量，缺省复用会话已有折数，否则默认 4。
            async_mode: True 时仅入队回测任务，由服务端 worker 执行。
            on_backtests_created: 全部回测行创建完成后的回调，入参为回测 ID 列表
                （全区间 2 条 + 逐折 2K 条，顺序为 baseline/candidate 交错）。
                回调返回后再进入执行阶段；仅同步模式生效。

        Returns:
            会话摘要字典。

        Raises:
            ValueError: 会话不存在、已结束、区间无数据或回测失败。
        """
        session = self._repo.find_by_id(optimization_id)
        if session is None:
            raise ValueError(f"优化会话 {optimization_id} 不存在")
        if session.status not in ("running", "evaluated"):
            raise ValueError(f"会话已结束（{session.status}），无法再次评估")

        # 执行模型以会话记录为准：异步评估常常"入队"与"收口"分处两个进程，
        # 靠调用方重复传参一旦遗漏就会让基线与候选跑在不同口径上。
        execution_model = parse_execution_model(
            getattr(session, "execution_model", None) or DEFAULT_EXECUTION_MODEL
        )
        k = folds if folds is not None else (len(session.folds) if session.folds else 4)
        trade_dates = self._index_bar_repo.find_all_trading_dates(
            session.start_date, session.end_date
        )
        if not trade_dates:
            raise ValueError("评估区间内无行情数据，无法切分验证窗口")
        fold_list = [
            {"start": fs.isoformat(), "end": fe.isoformat()}
            for fs, fe in compute_folds(trade_dates, k)
        ]

        # ── 阶段一：只创建回测行（不执行） ──
        created: list[str] = []
        baseline_full = self._create_backtest(
            session.strategy_id,
            session.start_date,
            session.end_date,
            optimization_id,
            execution_model,
        )
        created.append(baseline_full)
        candidate_full = self._create_backtest(
            session.candidate_strategy_id,
            session.start_date,
            session.end_date,
            optimization_id,
            execution_model,
        )
        created.append(candidate_full)

        fold_backtests: list[dict[str, Any]] = []
        for i, fold in enumerate(fold_list):
            fs = date.fromisoformat(fold["start"])
            fe = date.fromisoformat(fold["end"])
            b_id = self._create_backtest(
                session.strategy_id, fs, fe, optimization_id, execution_model
            )
            c_id = self._create_backtest(
                session.candidate_strategy_id, fs, fe, optimization_id, execution_model
            )
            created.extend([b_id, c_id])
            fold_backtests.append(
                {
                    "fold": i,
                    "start": fold["start"],
                    "end": fold["end"],
                    "baseline_backtest_id": b_id,
                    "candidate_backtest_id": c_id,
                }
            )

        self._repo.update(
            optimization_id,
            folds=fold_list,
            baseline_backtest_id=baseline_full,
            candidate_backtest_id=candidate_full,
            fold_backtests=fold_backtests,
            updated_at=utcnow(),
        )

        if async_mode:
            for backtest_id in created:
                self._enqueue_backtest(backtest_id, optimization_id)
            logger.info("优化会话 %s 已入队 %d 个回测任务", optimization_id, 2 + 2 * len(fold_list))
            return self._to_dict(self._repo.find_by_id(optimization_id))

        # ── 阶段二：执行（回调可接管，用于本地多进程并行） ──
        if on_backtests_created is not None:
            on_backtests_created(created)
        else:
            # 串行路径共用一个回测服务与缓存：基线与候选同窗口时只加载一次行情
            backtest_svc = BacktestService(self._db)
            caches = BacktestRunCaches()
            for backtest_id in created:
                self._execute_backtest(backtest_id, backtest_svc, caches)

        self._finalize(session)
        return self._to_dict(self._repo.find_by_id(optimization_id))

    def finish(
        self,
        optimization_id: str,
        verdict: str,
        report_text: str | None = None,
        promote: bool = False,
        strict: bool = True,
        no_strict_reason: str | None = None,
    ) -> dict[str, Any]:
        """结束会话：记录结论与报告，可选将候选配置提升为基线。

        Args:
            optimization_id: 优化会话 ID。
            verdict: 结论，accept=接受，reject=拒绝。
            report_text: 最终优化报告 Markdown，可选。
            promote: verdict=accept 时是否把候选配置写回基线策略。
            strict: 是否强制验收清单全部通过才允许 accept。**默认 True**：
                验收清单是平台的防过拟合底线，历史默认 False 使"未验证的
                accept"成为沉默默认；确需在清单未全过时接受，必须显式传入
                False（CLI 对应 ``--no-strict``）并在报告中说明理由。
            no_strict_reason: 非严格接受的理由；``strict=False`` 且 accept 时必填，
                连同未通过项写入研究台账留痕。

        Returns:
            会话摘要字典。

        Raises:
            ValueError: 会话状态不合法、严格验收未通过或 promote 失败。
        """
        if verdict not in ("accept", "reject"):
            raise ValueError("verdict 必须为 accept 或 reject")
        session = self._repo.find_by_id(optimization_id)
        if session is None:
            raise ValueError(f"优化会话 {optimization_id} 不存在")
        if session.status not in ("running", "evaluated"):
            raise ValueError(f"会话当前状态为 {session.status}，无法结束")

        if session.fold_summary is None:
            finalized = self._finalize_if_ready(session)
            if not finalized:
                raise ValueError("会话仍有回测未完成，无法结束")

        if verdict == "accept" and strict:
            failed = [item for item in self._acceptance_checklist(session) if not item["pass"]]
            if failed:
                details = "; ".join(item["description"] for item in failed)
                raise ValueError(f"严格验收未通过: {details}")
        if verdict == "accept" and not strict:
            reason = (no_strict_reason or "").strip()
            if not reason:
                raise ValueError("非严格接受必须写明理由（--no-strict-reason），理由会写入研究台账")
            self._record_no_strict(session, reason)

        fields: dict[str, Any] = {
            "status": "accepted" if verdict == "accept" else "rejected",
            "finished_at": utcnow(),
            "updated_at": utcnow(),
        }
        if report_text is not None:
            fields["report"] = report_text

        if promote and verdict == "accept":
            candidate = self._config_svc.get_config(session.candidate_strategy_id)
            if candidate is None:
                raise ValueError("候选策略不存在，无法 promote")
            baseline = self._config_svc.get_config(session.strategy_id)
            if baseline is None:
                raise ValueError(f"基线策略 {session.strategy_id} 不存在，无法 promote")
            self._config_svc.update_config(
                session.strategy_id,
                StrategyConfigUpdate(
                    config_json=candidate.config_json,
                    version=session.candidate_version,
                    # 版本历史写进 description：只写 config_json + version 时，描述会停留在
                    # 被替换的配置上，人和 agent 读到的第一手说明与实际配置不一致
                    description=_append_version_history(
                        getattr(baseline, "description", "") or "",
                        session.candidate_version,
                        session.hypothesis,
                        session.fold_summary,
                    ),
                ),
            )
            logger.info(
                "优化会话 %s promote：候选配置已写回基线 %s",
                optimization_id,
                session.strategy_id,
            )

        self._repo.update(optimization_id, **fields)
        return self._to_dict(self._repo.find_by_id(optimization_id))

    # ── 查询与报告 ────────────────────────────────────────────────────────

    def show(self, optimization_id: str) -> dict[str, Any] | None:
        """返回会话详情；异步回测全部完成后自动补齐指标汇总。

        额外返回 ``missing_backtest_ids``：会话引用的回测若已被删除，
        指标会静默变成 None，这里显式列出，避免把"数据缺失"读成"指标为 0"。
        """
        session = self._repo.find_by_id(optimization_id)
        if session is None:
            return None
        if session.fold_summary is None:
            self._finalize_if_ready(session)
            session = self._repo.find_by_id(optimization_id)
        payload = self._to_dict(session)
        payload["missing_backtest_ids"] = self._missing_backtest_ids(session)
        # 验收清单随详情返回：finish 会改状态、不可逆，收尾前就要能看到
        # "哪一项没过、差多少"
        payload["acceptance_checklist"] = (
            self._acceptance_checklist(session) if session.fold_summary is not None else []
        )
        return payload

    def inspect(self, optimization_id: str) -> dict[str, Any] | None:
        """只读查看会话详情（供 HTTP GET 与研究看板使用）。

        与 :meth:`show` 的区别：不会在回测完成后补写指标汇总（GET 读路径必须只读）；
        尚未汇总的会话验收清单为空。

        Args:
            optimization_id: 优化会话 ID。

        Returns:
            会话字典（含 missing_backtest_ids 与 acceptance_checklist），不存在返回 None。
        """
        session = self._repo.find_by_id(optimization_id)
        if session is None:
            return None
        payload = self._to_dict(session)
        payload["missing_backtest_ids"] = self._missing_backtest_ids(session)
        payload["acceptance_checklist"] = (
            self._acceptance_checklist(session) if session.fold_summary is not None else []
        )
        return payload

    def _missing_backtest_ids(self, session: StrategyOptimizationModel) -> list[str]:
        """返回会话引用的、但已不存在的回测 ID（保序去重）。

        Args:
            session: 优化会话 ORM 行。

        Returns:
            已不存在的回测 ID 列表。
        """
        referenced: list[str] = []
        if session.baseline_backtest_id:
            referenced.append(session.baseline_backtest_id)
        if session.candidate_backtest_id:
            referenced.append(session.candidate_backtest_id)
        for fold in session.fold_backtests or []:
            for key in ("baseline_backtest_id", "candidate_backtest_id"):
                value = fold.get(key)
                if value:
                    referenced.append(value)
        if not referenced:
            return []
        return BacktestReferenceService(self._db).missing_ids_for(referenced)

    def list(
        self,
        strategy_id: str | None = None,
        limit: int = 50,
    ) -> list[dict[str, Any]]:
        """返回会话列表摘要，按创建时间倒序。"""
        rows = self._repo.find_all(strategy_id=strategy_id, limit=limit)
        return [self._to_dict(r) for r in rows]

    def generate_report(self, optimization_id: str) -> str:
        """生成优化报告 Markdown 骨架，供 agent 补充分析结论。

        Args:
            optimization_id: 优化会话 ID。

        Returns:
            Markdown 报告全文。
        """
        session = self._repo.find_by_id(optimization_id)
        if session is None:
            raise ValueError(f"优化会话 {optimization_id} 不存在")
        if session.fold_summary is None:
            self._finalize_if_ready(session)
            session = self._repo.find_by_id(optimization_id)

        baseline = self._config_svc.get_config(session.strategy_id)
        candidate = self._config_svc.get_config(session.candidate_strategy_id)
        lines: list[str] = []
        lines.append("# 策略优化报告")
        lines.append("")
        lines.append("## 会话信息")
        lines.append("")
        lines.append("| 字段 | 值 |")
        lines.append("| --- | --- |")
        lines.append(f"| 优化会话 | {session.optimization_id} |")
        lines.append(f"| 基线策略 | {session.strategy_id} (v{session.baseline_version}) |")
        lines.append(
            f"| 候选策略 | {session.candidate_strategy_id} (v{session.candidate_version}) |"
        )
        lines.append(f"| 状态 | {session.status} |")
        lines.append(f"| 评估区间 | {session.start_date} ~ {session.end_date} |")
        lines.append(f"| 验证窗口数 | {len(session.folds or [])} |")
        lines.append("")
        missing_ids = self._missing_backtest_ids(session)
        if missing_ids:
            # 回测被删除后指标会静默变成 None，报告里必须显式标注，
            # 否则复核者会把"数据缺失"误读为"指标为 0/未改善"
            lines.append("## ⚠ 缺失引用")
            lines.append("")
            lines.append(
                f"以下 {len(missing_ids)} 个回测已不存在，对应指标为缺失而非 0："
                f"{', '.join(missing_ids[:10])}"
            )
            lines.append("")
        lines.append("## 假设")
        lines.append("")
        lines.append(session.hypothesis)
        lines.append("")
        lines.append("## 配置变更")
        lines.append("")
        if baseline is not None and candidate is not None:
            old_text = json.dumps(
                baseline.config_json, ensure_ascii=False, indent=2, sort_keys=True
            ).splitlines()
            new_text = json.dumps(
                candidate.config_json, ensure_ascii=False, indent=2, sort_keys=True
            ).splitlines()
            diff = difflib.unified_diff(
                old_text,
                new_text,
                fromfile=f"基线 {session.strategy_id}",
                tofile=f"候选 {session.candidate_strategy_id}",
                lineterm="",
            )
            lines.append("```diff")
            lines.extend(diff)
            lines.append("```")
        else:
            lines.append("（基线或候选配置不可用）")
        lines.append("")
        lines.append("## 全区间绩效")
        lines.append("")
        lines.append("| 指标 | 基线 | 候选 |")
        lines.append("| --- | --- | --- |")
        full = session.metrics_full or {}
        for metric in _FOLD_METRICS:
            base_val = (full.get("baseline") or {}).get(metric)
            cand_val = (full.get("candidate") or {}).get(metric)
            lines.append(f"| {metric} | {_fmt_metric(base_val)} | {_fmt_metric(cand_val)} |")
        lines.append("")
        lines.append("## 滚动样本外验证")
        lines.append("")
        lines.append("### 逐折核心指标")
        lines.append("")
        lines.append("| 折 | 区间 | 指标 | 基线 | 候选 |")
        lines.append("| --- | --- | --- | --- | --- |")
        for fold in session.metrics_folds or []:
            fold_base = fold.get("baseline") or {}
            fold_cand = fold.get("candidate") or {}
            for metric in _FOLD_DISPLAY_METRICS:
                lines.append(
                    "| "
                    f"{fold.get('fold')} | {fold.get('start')} ~ {fold.get('end')} "
                    f"| {metric} | {_fmt_metric(fold_base.get(metric))} "
                    f"| {_fmt_metric(fold_cand.get(metric))} |"
                )
        lines.append("")
        lines.append("### 逐折聚合")
        lines.append("")
        lines.append("| 指标 | 基线均值 | 候选均值 | 基线中位数 | 候选中位数 | 候选胜出 |")
        lines.append("| --- | --- | --- | --- | --- | --- |")
        summary_metrics = (session.fold_summary or {}).get("metrics", {})
        for metric in _FOLD_METRICS:
            row = summary_metrics.get(metric, {})
            lines.append(
                "| "
                f"{metric} | {_fmt_metric(row.get('baseline_mean'))} "
                f"| {_fmt_metric(row.get('candidate_mean'))} "
                f"| {_fmt_metric(row.get('baseline_median'))} "
                f"| {_fmt_metric(row.get('candidate_median'))} "
                f"| {row.get('candidate_wins')}/{row.get('total_folds', '-')} |"
            )
        lines.append("")
        lines.append("## 验收清单")
        lines.append("")
        for item in self._acceptance_checklist(session):
            mark = "x" if item["pass"] else " "
            lines.append(f"- [{mark}] {item['description']}")
        lines.append("")
        lines.append("## 分析结论")
        lines.append("")
        lines.append("（待填写：本轮假设是否成立、数据支持与风险、下一步优化方向）")
        lines.append("")
        return "\n".join(lines)

    # ── 内部辅助 ──────────────────────────────────────────────────────────

    def _create_backtest(
        self,
        strategy_id: str,
        start: date,
        end: date,
        optimization_id: str,
        execution_model: ExecutionModel = DEFAULT_EXECUTION_MODEL,
    ) -> str:
        """创建（但不执行）单条回测行。

        创建与执行分离是本地并行执行的前提：先落库拿到全部回测 ID，
        再交给并行池执行（见 :meth:`evaluate` 的 ``on_backtests_created``）。
        一条回测的创建只是一次插入，成本可忽略。

        Args:
            strategy_id: 策略 ID。
            start: 回测起始日期。
            end: 回测截止日期。
            optimization_id: 关联的优化会话 ID。
            execution_model: 回测执行模型（基线与候选必须一致）。

        Returns:
            回测 ID。

        Raises:
            ValueError: 回测创建失败。
        """
        svc = BacktestService(self._db)
        summary = svc.create_backtest(
            BacktestCreateRequest(
                strategy_id=strategy_id,
                start_date=start,
                end_date=end,
                execution_model=execution_model,
            ),
            optimization_id=optimization_id,
            skip_index_detail=True,
        )
        return summary.backtest_id

    def _execute_backtest(
        self,
        backtest_id: str,
        backtest_svc: BacktestService | None = None,
        caches: BacktestRunCaches | None = None,
    ) -> None:
        """同步执行单条已创建的回测，失败即抛错（串行路径用）。

        Args:
            backtest_id: 回测 ID。
            backtest_svc: 复用的回测服务；None 时新建。
            caches: 同一轮评估内共享的行情快照与因子缓存。

        Raises:
            ValueError: 回测未成功完成。
        """
        (backtest_svc or BacktestService(self._db)).run_backtest(backtest_id, caches=caches)
        row = self._backtest_repo.find_by_id(backtest_id)
        if row is None or row.status != "success":
            message = row.error_message if row is not None else "回测记录不存在"
            raise ValueError(f"回测 {backtest_id} 执行失败: {message}")

    def _enqueue_backtest(self, backtest_id: str, optimization_id: str) -> None:
        """把回测任务入队，由服务端 worker 执行。

        Args:
            backtest_id: 回测 ID。
            optimization_id: 优化会话 ID（作为队列批次号，支持整批取消/暂停，B2）。
        """
        from quant_etf_api.infra.job_queue.queue import backtest_job_key, get_job_queue

        get_job_queue().enqueue(
            "backtest",
            {"backtest_id": backtest_id},
            job_key=backtest_job_key(backtest_id),
            batch_id=optimization_id,
        )

    def _finalize(self, session: StrategyOptimizationModel) -> None:
        """同步评估后汇总全区间与逐折指标并落库。"""
        metrics_full = {
            "baseline": self._collect_metrics(session.baseline_backtest_id),
            "candidate": self._collect_metrics(session.candidate_backtest_id),
        }
        metrics_folds: list[dict[str, Any]] = []
        for fold in session.fold_backtests or []:
            metrics_folds.append(
                {
                    "fold": fold["fold"],
                    "start": fold["start"],
                    "end": fold["end"],
                    "baseline": self._collect_metrics(fold["baseline_backtest_id"]),
                    "candidate": self._collect_metrics(fold["candidate_backtest_id"]),
                }
            )
        self._repo.update(
            session.optimization_id,
            metrics_full=metrics_full,
            metrics_folds=metrics_folds,
            fold_summary=_compute_fold_summary(metrics_folds),
            status="evaluated",
            updated_at=utcnow(),
        )

    def _finalize_if_ready(self, session: StrategyOptimizationModel) -> bool:
        """异步模式下所有回测终态后补齐指标汇总。

        Returns:
            是否已进入终态（成功补齐或标记失败）。
        """
        ids: list[str] = []
        if session.baseline_backtest_id:
            ids.append(session.baseline_backtest_id)
        if session.candidate_backtest_id:
            ids.append(session.candidate_backtest_id)
        for fold in session.fold_backtests or []:
            ids.append(fold["baseline_backtest_id"])
            ids.append(fold["candidate_backtest_id"])
        if not ids:
            return False

        rows = [self._backtest_repo.find_by_id(bid) for bid in ids]
        if any(r is None or r.status not in ("success", "failed") for r in rows):
            return False
        if any(r.status == "failed" for r in rows):
            self._repo.update(
                session.optimization_id,
                status="failed",
                finished_at=utcnow(),
                updated_at=utcnow(),
            )
            return True
        self._finalize(session)
        return True

    def _collect_metrics(self, backtest_id: str | None) -> dict[str, Any] | None:
        """读取回测汇总指标（含净成本口径），未成功或缺失时返回 None。

        净口径字段：``net_sharpe_ratio`` / ``net_annualized_return_pct`` /
        ``annualized_turnover`` 由逐日结果现算后并入（落库汇总只有毛口径），
        报告可直接引用净口径数字。

        Args:
            backtest_id: 回测 ID。

        Returns:
            指标字典；回测缺失或未成功时返回 None。
        """
        if not backtest_id:
            return None
        row = self._backtest_repo.find_by_id(backtest_id)
        if row is None or row.status != "success":
            return None
        metrics = dict(row.metrics or {})
        if not metrics:
            return None
        try:
            metrics.update(self._net_metrics(backtest_id))
        except Exception:
            # 净口径是增强信息：现算失败不应让会话指标整体不可用
            logger.warning("现算净口径指标失败: backtest_id=%s", backtest_id, exc_info=True)
        return metrics

    def _net_metrics(self, backtest_id: str, cost_bps: float | None = None) -> dict[str, Any]:
        """现算单条回测的净成本口径指标。

        Args:
            backtest_id: 回测 ID。
            cost_bps: 成本覆盖（基点）；None 时取回测固化的 ``_cost_bps``，
                再缺失则取系统默认值。

        Returns:
            ``StabilityMetrics.net_metrics_payload()`` 的字段；无逐日结果时返回空字典。
        """
        row = self._backtest_repo.find_by_id(backtest_id)
        if row is None:
            return {}
        daily = self._backtest_repo.find_daily_results(backtest_id)
        if not daily:
            return {}
        if cost_bps is None:
            cost_bps = (row.params or {}).get("_cost_bps") or get_settings().default_cost_bps
        metrics = compute_stability_metrics(
            [item.portfolio_return for item in daily],
            [item.trade_date for item in daily],
            benchmark_returns=[getattr(item, "benchmark_return", None) for item in daily],
            turnovers=[getattr(item, "turnover", None) for item in daily],
            cost_bps=float(cost_bps),
        )
        return metrics.net_metrics_payload()

    def _acceptance_checklist(self, session: StrategyOptimizationModel) -> list[dict[str, Any]]:
        """按默认阈值计算验收清单（严格模式强制全部通过）。"""
        summary_metrics = (session.fold_summary or {}).get("metrics", {})
        sharpe = summary_metrics.get("sharpe_ratio", {})
        drawdown = summary_metrics.get("max_drawdown_pct", {})
        cumulative = summary_metrics.get("cumulative_return_pct", {})
        total_folds = int(sharpe.get("total_folds") or 0)

        items: list[dict[str, Any]] = []
        items.append(
            self._check_item(
                "sharpe_nonnegative",
                "验证窗平均夏普 ≥ 基线（Δ≥0）",
                _ge(sharpe.get("candidate_mean"), sharpe.get("baseline_mean")),
            )
        )
        base_dd = drawdown.get("baseline_mean")
        cand_dd = drawdown.get("candidate_mean")
        items.append(
            self._check_item(
                "drawdown_limited",
                "验证窗平均最大回撤劣化 ≤ 2pct",
                # 回撤为负值：劣化 ≤ 2pct 等价于候选回撤不低于基线回撤 - 2pct
                # （原实现用 +2 会把"回撤改善"误判为超限）
                cand_dd is None or base_dd is None or cand_dd >= (base_dd - 2.0),
            )
        )
        wins = int(sharpe.get("candidate_wins") or 0)
        threshold = (total_folds + 1) // 2
        items.append(
            self._check_item(
                "sharpe_majority",
                f"夏普胜出折数 ≥ 50%（{wins}/{total_folds}）",
                total_folds > 0 and wins >= threshold,
            )
        )
        items.append(
            self._check_item(
                "return_nonnegative",
                "验证窗平均累计收益 ≥ 基线（Δ≥0）",
                _ge(cumulative.get("candidate_mean"), cumulative.get("baseline_mean")),
            )
        )
        items.append(self._check_net_cost(session))
        items.append(self._check_neighborhood(session))
        items.append(self._check_segment_consistency(session))
        full_series = self._full_period_net_series(session)
        items.append(self._check_deflated_sharpe(session, full_series))
        items.append(self._check_yearly_consistency(full_series))
        items.append(self._check_difference_events(full_series))
        return items

    def _full_period_net_series(
        self, session: StrategyOptimizationModel
    ) -> tuple[dict[date, float], dict[date, float]] | None:
        """读取全区间基线与候选的逐日净收益（%，系统默认成本）。

        Args:
            session: 优化会话 ORM 行。

        Returns:
            (基线, 候选) 两个 {交易日: 日净收益} 字典；任一侧缺失时返回 None。
        """
        cost_bps = get_settings().default_cost_bps
        base = self._daily_net_series(session.baseline_backtest_id, cost_bps)
        cand = self._daily_net_series(session.candidate_backtest_id, cost_bps)
        if not base or not cand:
            return None
        return base, cand

    def _daily_net_series(self, backtest_id: str | None, cost_bps: float) -> dict[date, float]:
        """把一条成功回测的逐日结果折算为 {交易日: 日净收益（%）}。

        Args:
            backtest_id: 回测 ID。
            cost_bps: 往返交易成本（基点，按单边换手折算）。

        Returns:
            逐日净收益字典；回测缺失或未成功时为空。
        """
        return load_daily_net_series(self._backtest_repo, backtest_id, cost_bps)

    def _check_deflated_sharpe(
        self,
        session: StrategyOptimizationModel,
        series: tuple[dict[date, float], dict[date, float]] | None,
    ) -> dict[str, Any]:
        """第 8 项：候选相对基线的逐日超额净收益，其 Deflated Sharpe 达到门槛。

        检验的是"改进本身"而不是候选的绝对夏普：基线本身很强时，任何改动的
        绝对夏普都能轻松过门槛，统计检验就失去意义。超额序列取两侧共同交易日的
        「候选 − 基线」日净收益；两侧完全相同（零波动）时 DSR 为 0、不通过。
        研究线越长、试验越多，同样的超额越可能只是运气；N 来自研究台账
        （稳健性变体 + 已评估会话 + 研究批量评估 + 人工补录，按研究线汇总）。
        N 统计失败时本项判为不通过（不退回兜底值）。候选绝对夏普的 DSR 只作参考。

        Args:
            session: 优化会话 ORM 行。
            series: 全区间 (基线, 候选) 逐日净收益。

        Returns:
            单条验收清单项。
        """
        threshold = get_settings().acceptance_min_deflated_sharpe
        description = (
            f"统计显著性：候选相对基线的超额净收益 Deflated Sharpe ≥ {threshold:g}"
            "（N=研究线累计试验数）"
        )
        if series is None or len(series[1]) < 3:
            return self._check_item("deflated_sharpe", description + "（缺少全区间回测）", False)
        baseline, candidate = series
        common = sorted(set(baseline) & set(candidate))
        if len(common) < 3:
            return self._check_item("deflated_sharpe", description + "（共同交易日不足）", False)
        ledger = ResearchLedgerService(self._db)
        try:
            breakdown = ledger.trial_breakdown(session.strategy_id)
        except Exception as exc:
            logger.warning("统计试验次数失败，第 8 项判为不通过", exc_info=True)
            self._db.rollback()
            return self._check_item(
                "deflated_sharpe",
                description + "（试验次数 N 统计失败）",
                False,
                evidence={"error": str(exc)},
            )
        n_trials = total_trials(breakdown)
        excess = [(candidate[d] - baseline[d]) / 100 for d in common]
        dsr = deflated_sharpe_ratio(excess, n_trials)
        absolute = deflated_sharpe_ratio([candidate[d] / 100 for d in common], n_trials)
        return self._check_item(
            "deflated_sharpe",
            description,
            dsr.deflated_sharpe >= threshold,
            evidence={
                "basis": "excess_vs_baseline",
                "deflated_sharpe": dsr.deflated_sharpe,
                "sharpe_annualized": dsr.sharpe_annualized,
                "expected_max_sharpe_annualized": dsr.expected_max_sharpe_annualized,
                "candidate_deflated_sharpe": absolute.deflated_sharpe,
                "candidate_sharpe_annualized": absolute.sharpe_annualized,
                "common_days": len(common),
                "n_trials": n_trials,
                "n_trials_breakdown": breakdown,
                "lineage_id": ledger.lineage_scope(session.strategy_id)["lineage_id"],
                "threshold": threshold,
            },
        )

    def _check_yearly_consistency(
        self, series: tuple[dict[date, float], dict[date, float]] | None
    ) -> dict[str, Any]:
        """第 9 项：剔除最好年份后候选年均夏普仍不低于基线，且胜出年数不少于一半。

        Args:
            series: 全区间 (基线, 候选) 逐日净收益。

        Returns:
            单条验收清单项。
        """
        description = "分年度一致性：剔除最好年份后候选年均净夏普 ≥ 基线且胜出年数不少于一半"
        if series is None:
            return self._check_item("yearly_consistency", description + "（缺少全区间回测）", False)
        comparison = yearly_sharpe_comparison(series[0], series[1])
        return self._check_item(
            "yearly_consistency",
            description,
            bool(comparison["pass"]),
            evidence=comparison,
        )

    def _check_difference_events(
        self, series: tuple[dict[date, float], dict[date, float]] | None
    ) -> dict[str, Any]:
        """第 10 项：候选与基线的差异来自足够多的独立事件。

        Args:
            series: 全区间 (基线, 候选) 逐日净收益。

        Returns:
            单条验收清单项。
        """
        settings = get_settings()
        min_episodes = settings.acceptance_min_diff_episodes
        min_days = settings.acceptance_min_diff_days
        description = (
            f"差异事件数：候选与基线收益差异区段 ≥ {min_episodes} 段且差异日 ≥ {min_days} 天"
        )
        if series is None:
            return self._check_item("difference_events", description + "（缺少全区间回测）", False)
        stats = difference_episodes(series[0], series[1])
        return self._check_item(
            "difference_events",
            description,
            stats["episodes"] >= min_episodes and stats["diff_days"] >= min_days,
            evidence={**stats, "min_episodes": min_episodes, "min_days": min_days},
        )

    def _record_no_strict(self, session: StrategyOptimizationModel, reason: str) -> None:
        """把非严格接受连同未通过项写入研究台账（关联行，不计入 N）。

        Args:
            session: 优化会话 ORM 行。
            reason: 非严格接受理由。
        """
        failed = [item["key"] for item in self._acceptance_checklist(session) if not item["pass"]]
        ResearchLedgerService(self._db).record_trial(
            kind="optimization",
            strategy_id=session.strategy_id,
            trial_count=0,
            ref_id=session.optimization_id,
            execution_model=getattr(session, "execution_model", None),
            note=f"--no-strict 接受（未通过：{', '.join(failed) or '无'}）：{reason}",
        )

    def _check_net_cost(self, session: StrategyOptimizationModel) -> dict[str, Any]:
        """按净成本口径比较候选与基线（毛口径好看但扣成本后失效应被拒绝）。

        逐折回测的逐日结果里带有单边换手率，因此可以在验收阶段直接折算净
        夏普，无需重跑回测；成本假设取系统默认值。

        Args:
            session: 优化会话 ORM 行。

        Returns:
            单条验收清单项。
        """
        cost_bps = get_settings().default_cost_bps
        baseline_net: list[float] = []
        candidate_net: list[float] = []
        for fold in session.fold_backtests or []:
            base = self._collect_net_metrics(fold.get("baseline_backtest_id"), cost_bps)
            cand = self._collect_net_metrics(fold.get("candidate_backtest_id"), cost_bps)
            # 只比较同一折两侧都有净指标的数据，避免缺失值改变比较样本。
            if base is None or cand is None:
                continue
            baseline_net.append(base)
            candidate_net.append(cand)
        base_mean = mean_or_none(baseline_net)
        cand_mean = mean_or_none(candidate_net)
        return self._check_item(
            "net_cost_nonnegative",
            f"净成本口径（{cost_bps:g}bp）验证窗平均夏普 ≥ 基线",
            _ge(cand_mean, base_mean),
            evidence={
                "cost_bps": cost_bps,
                "paired_folds": len(baseline_net),
                "total_folds": len(session.fold_backtests or []),
                "baseline_mean": base_mean,
                "candidate_mean": cand_mean,
            },
        )

    def _check_neighborhood(self, session: StrategyOptimizationModel) -> dict[str, Any]:
        """要求已完成参数邻域扰动且不存在方向反转（参数脆弱即拒绝）。

        **证据必须匹配当前配置**（防止旧批次复用）：只接受满足以下任一条的
        最近一次成功 scan 批次——

        - 跑在本次会话的基线上且 ``baseline_config_hash`` 与会话基线一致；
        - ``baseline_config_hash`` 与会话候选配置一致（等价于已对候选做过扫描）；
        候选策略 ID 相同不能替代哈希匹配，因为草稿配置可能在扫描后发生修改。

        同样要求**执行口径一致**（``execution_model`` 与会话相同）：开盘口径下的
        邻域平台不能为收盘口径的会话背书——两种执行的逐日收益归属不同，
        邻域稳定度不是同一个量。

        历史缺陷：只按 ``strategy_id`` 取最近批次，promote 之后基线配置已变，
        上一轮的扫描结果仍会让本项通过（过期证据）。

        未做过匹配的 scan 批次时判定为不通过：参数是否处于平台必须用证据回答，
        不能靠"看起来稳定"。

        Args:
            session: 优化会话 ORM 行。

        Returns:
            单条验收清单项；未通过时 ``evidence`` 为空。
        """
        session_model = parse_execution_model(
            getattr(session, "execution_model", None) or DEFAULT_EXECUTION_MODEL
        )
        try:
            row = (
                self._db.query(RobustnessRunModel)
                .filter(
                    RobustnessRunModel.kind == "scan",
                    RobustnessRunModel.status == "success",
                    RobustnessRunModel.execution_model == session_model,
                    or_(
                        (
                            (RobustnessRunModel.strategy_id == session.strategy_id)
                            & (
                                RobustnessRunModel.baseline_config_hash
                                == session.baseline_config_hash
                            )
                        ),
                        RobustnessRunModel.baseline_config_hash == session.candidate_config_hash,
                    ),
                )
                .order_by(RobustnessRunModel.created_at.desc())
                .first()
            )
        except Exception:
            logger.warning("读取参数邻域扰动结果失败", exc_info=True)
            row = None
        if row is None:
            return self._check_item(
                "neighborhood_no_reversal",
                (
                    "参数邻域无方向反转（需对当前配置执行 robustness scan："
                    f"{session.strategy_id} 或候选 {session.candidate_strategy_id}，"
                    f"且执行口径同为 {session_model}）"
                ),
                False,
            )
        neighborhood = (row.summary or {}).get("neighborhood") or {}
        scan_params = row.scan_params or {}
        matched_config = (
            "candidate"
            if row.baseline_config_hash == session.candidate_config_hash
            else "baseline"
        )
        return self._check_item(
            "neighborhood_no_reversal",
            "参数邻域无方向反转且落在参数高原",
            bool(neighborhood.get("is_plateau")) and not bool(neighborhood.get("reversal")),
            evidence={
                "robustness_id": row.robustness_id,
                "matched_config": matched_config,
                "preset": scan_params.get("preset"),
                "windows": scan_params.get("windows"),
                "execution_model": getattr(row, "execution_model", None),
                "n_variants": neighborhood.get("n_variants"),
                "is_plateau": neighborhood.get("is_plateau"),
                "reversal": neighborhood.get("reversal"),
                "tolerance": neighborhood.get("tolerance"),
            },
        )

    def _check_segment_consistency(self, session: StrategyOptimizationModel) -> dict[str, Any]:
        """要求改善不是只来自某一个验证折（剔除最好折后仍不劣于基线）。

        Args:
            session: 优化会话 ORM 行。

        Returns:
            单条验收清单项。
        """
        deltas: list[tuple[float, float, float]] = []
        for fold in session.metrics_folds or []:
            base = (fold.get("baseline") or {}).get("sharpe_ratio")
            cand = (fold.get("candidate") or {}).get("sharpe_ratio")
            if base is None or cand is None:
                continue
            deltas.append((float(cand) - float(base), float(base), float(cand)))
        if len(deltas) < 2:
            return self._check_item(
                "segment_consistency",
                "分段一致性：剔除最好折后候选夏普仍不低于基线（需 ≥2 折数据）",
                False,
            )
        best_delta = max(deltas, key=lambda item: item[0])
        remaining = [item for item in deltas if item is not best_delta]
        base_mean = statistics.mean(item[1] for item in remaining)
        cand_mean = statistics.mean(item[2] for item in remaining)
        return self._check_item(
            "segment_consistency",
            "分段一致性：剔除最好折后候选夏普仍不低于基线",
            cand_mean >= base_mean,
        )

    def _collect_net_metrics(self, backtest_id: str | None, cost_bps: float) -> float | None:
        """读取单折回测的净口径夏普（按逐日单边换手率折算成本）。

        Args:
            backtest_id: 回测 ID。
            cost_bps: 往返交易成本（基点，按单边换手折算）。

        Returns:
            净口径年化夏普；回测缺失或失败时返回 None。
        """
        if not backtest_id:
            return None
        row = self._backtest_repo.find_by_id(backtest_id)
        if row is None or row.status != "success":
            return None
        return self._net_metrics(backtest_id, cost_bps).get("net_sharpe_ratio")

    @staticmethod
    def _check_item(
        key: str,
        description: str,
        passed: bool,
        evidence: dict[str, Any] | None = None,
    ) -> dict[str, Any]:
        """构造单条验收清单项。

        Args:
            key: 清单项标识。
            description: 中文判据说明。
            passed: 是否通过。
            evidence: 可选的证据明细（如参数邻域扫描的批次 ID 与口径），
                便于报告引用；不通过时为 None。

        Returns:
            清单项字典。
        """
        return {
            "key": key,
            "description": description,
            "pass": passed,
            "evidence": evidence,
        }

    @staticmethod
    def _to_dict(model: StrategyOptimizationModel) -> dict[str, Any]:
        """将 ORM 行转换为字典（供 CLI JSON 输出）。"""
        return {column.name: getattr(model, column.name) for column in model.__table__.columns}


def _compute_fold_summary(metrics_folds: list[dict[str, Any]]) -> dict[str, Any]:
    """计算逐折指标的配对均值、中位数与候选胜出折数。

    口径（配对比较）：只有基线侧与候选侧**同时有数值**的折才进入统计，避免
    "某折缺候选值却仍计入基线均值"，使 Δ 与胜出折数建立在同一时间样本上
    （与稳健性汇总"只在共同窗口比较"的原则一致）。

    Args:
        metrics_folds: 逐折指标列表，元素含 fold/start/end/baseline/candidate。

    Returns:
        聚合统计字典：``{"total_folds": 评估折数, "metrics": {指标: {...}}}``；
        每个指标含 ``evaluated_folds`` / ``paired_folds`` 与配对均值、中位数、
        胜出折数。``total_folds`` 为配对折数（验收清单阈值依赖它）。
    """
    summary: dict[str, Any] = {"total_folds": len(metrics_folds), "metrics": {}}
    for metric in _FOLD_METRICS:
        pairs: list[tuple[float, float]] = []
        for fold in metrics_folds:
            base_val = (fold.get("baseline") or {}).get(metric)
            cand_val = (fold.get("candidate") or {}).get(metric)
            if isinstance(base_val, (int, float)) and isinstance(cand_val, (int, float)):
                pairs.append((float(base_val), float(cand_val)))
        baseline_values = [base for base, _ in pairs]
        candidate_values = [cand for _, cand in pairs]
        summary["metrics"][metric] = {
            "baseline_mean": mean_or_none(baseline_values),
            "candidate_mean": mean_or_none(candidate_values),
            "baseline_median": median_or_none(baseline_values),
            "candidate_median": median_or_none(candidate_values),
            "candidate_wins": sum(1 for base, cand in pairs if cand > base),
            "evaluated_folds": len(metrics_folds),
            "paired_folds": len(pairs),
            "total_folds": len(pairs),
        }
    return summary


def _fmt_metric(value: Any) -> str:
    """格式化指标值，None 显示为 '-'。"""
    if value is None:
        return "-"
    if isinstance(value, float):
        return f"{value:.4f}"
    return str(value)


def _append_version_history(
    description: str,
    version: str | None,
    hypothesis: str,
    fold_summary: dict[str, Any] | None,
) -> str:
    """把本次 promote 的版本号、假设与关键指标追加进策略描述。

    策略的版本历史一直写在 ``description`` 里（人和 agent 的第一手说明），
    但 promote 只回写 config_json 与 version，导致"描述写 ma_10d 与 ma_17d、
    实际配置已删 ma_17d"这类漂移。这里把摘要补上，保持描述与配置同步。

    Args:
        description: 基线原有描述。
        version: 候选版本号。
        hypothesis: 本轮假设。
        fold_summary: 逐折聚合结果（可能为 None）。

    Returns:
        追加了版本记录的描述文本。
    """
    sharpe = ((fold_summary or {}).get("metrics") or {}).get("sharpe_ratio") or {}
    wins = sharpe.get("candidate_wins")
    total = sharpe.get("total_folds")
    base_mean = sharpe.get("baseline_mean")
    cand_mean = sharpe.get("candidate_mean")
    detail = ""
    if None not in (wins, total, base_mean, cand_mean):
        detail = f"（逐折夏普均值 {base_mean:.3f}→{cand_mean:.3f}，胜出 {wins}/{total}）"
    hypothesis_text = " ".join((hypothesis or "").split())
    if len(hypothesis_text) > 200:
        hypothesis_text = hypothesis_text[:200] + "…"
    entry = f"v{version or '?'}（优化 promote）：{hypothesis_text}{detail}"
    base = (description or "").rstrip()
    if not base:
        return entry
    return f"{base}；{entry}"


def _ge(candidate: Any, baseline: Any) -> bool:
    """候选 >= 基线，任一缺失视为不通过。"""
    if candidate is None or baseline is None:
        return False
    return candidate >= baseline
