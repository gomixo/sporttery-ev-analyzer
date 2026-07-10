from __future__ import annotations

from datetime import timedelta
from itertools import combinations
from math import prod
from typing import Any
from zoneinfo import ZoneInfo

from .calculations import remove_margin_all_methods, single_ev, validate_decimal_odds
from .io_utils import parse_iso_datetime, utc_now_iso
from .sources import validate_source_names


def analyze(
    normalized: dict[str, Any],
    *,
    ev_threshold: float = 0.0,
    combo_ev_threshold: float = 0.08,
    combo_sizes: tuple[int, ...] = (2,),
    max_source_delta_minutes: int = 5,
    max_data_age_minutes: int = 15,
) -> dict[str, Any]:
    generated_at = utc_now_iso()
    parameters = {
        "ev_threshold": ev_threshold,
        "combo_ev_threshold": combo_ev_threshold,
        "combo_sizes": list(combo_sizes),
        "max_source_delta_minutes": max_source_delta_minutes,
        "max_data_age_minutes": max_data_age_minutes,
    }
    risks = [
        "本工具只输出分析报告，不自动下注、不提交订单、不联系售票系统。",
        "赔率数据高度依赖时间，实际决策必须人工基于最新数据复核。",
        "Shin/指数去水仅作敏感性对比，不自动替代主算法候选判断。",
        "串关概率按跨场独立假设计算；未经样本外验证，不输出资金比例。",
    ]

    source_validation = _source_validation(normalized)
    if not source_validation["is_usable"]:
        return _blocked_report(normalized, generated_at, {}, parameters, risks, source_validation)

    snapshot_integrity = _snapshot_integrity(normalized)
    if not snapshot_integrity["is_usable"]:
        return _blocked_report(
            normalized,
            generated_at,
            {},
            parameters,
            risks,
            source_validation,
            reason="Pinnacle 快照疑似不完整，可能访问了错误页面或盘口未展开，停止分析并建议人工复核。",
        )

    freshness = _freshness(normalized, generated_at, max_source_delta_minutes, max_data_age_minutes)
    if not freshness["is_usable"]:
        return _blocked_report(normalized, generated_at, freshness, parameters, risks, source_validation)

    if not normalized.get("matches"):
        return _blocked_report(
            normalized,
            generated_at,
            freshness,
            parameters,
            risks,
            source_validation,
            reason="没有可计算的匹配赛事，停止分析，建议空仓并人工复核。",
        )

    singles: list[dict[str, Any]] = []
    skipped: list[dict[str, Any]] = []
    data_quality_warnings: list[dict[str, Any]] = []
    for match in normalized.get("matches", []):
        availability_error = _availability_error(match, freshness)
        if availability_error:
            warning = _data_quality_warning(match, availability_error)
            skipped.append(warning)
            data_quality_warnings.append(warning)
            continue
        try:
            sporttery_odds = _float_odds(match["sporttery"]["odds"])
            market_odds = _float_odds(match["market"]["odds"])
            _validate_outcomes(sporttery_odds, market_odds, allow_extra_market=bool(match.get("partial_market_reason")))
            margin_methods = remove_margin_all_methods(market_odds)
            if margin_methods["proportional"]["status"] != "ok":
                raise ValueError(margin_methods["proportional"]["error"])
            fair_probabilities = margin_methods["proportional"]["probabilities"]
        except (KeyError, TypeError, ValueError) as exc:
            warning = _data_quality_warning(match, str(exc))
            skipped.append(warning)
            data_quality_warnings.append(warning)
            continue

        for method_name in ("shin", "power"):
            if margin_methods[method_name]["status"] != "ok":
                data_quality_warnings.append(
                    _data_quality_warning(match, f"{method_name} margin removal failed: {margin_methods[method_name]['error']}")
                )

        for outcome in sporttery_odds:
            probability = fair_probabilities[outcome]
            ev = single_ev(probability, sporttery_odds[outcome])
            singles.append(
                {
                    "match_id": match["match_id"],
                    "home_team": match.get("home_team"),
                    "away_team": match.get("away_team"),
                    "start_time": match.get("start_time"),
                    "event_key": _event_key(match),
                    "market_type": match.get("market_type"),
                    "handicap": match.get("handicap"),
                    "partial_market_reason": match.get("partial_market_reason"),
                    "outcome": outcome,
                    "sporttery_odds": sporttery_odds[outcome],
                    "market_odds": market_odds[outcome],
                    "sporttery_updated_at": match.get("sporttery", {}).get("updated_at"),
                    "market_updated_at": match.get("market", {}).get("updated_at"),
                    "pinnacle_implied_probability": probability,
                    "fair_probability": probability,
                    "single_ev": ev,
                    "method_comparison": _method_comparison(margin_methods, sporttery_odds, outcome),
                }
            )

    if not singles:
        return _blocked_report(
            normalized,
            generated_at,
            freshness,
            parameters,
            risks,
            source_validation,
            reason="没有可计算的 EV 明细，停止分析，建议空仓并人工复核。",
            skipped=skipped,
            data_quality_warnings=data_quality_warnings,
        )

    positive_singles = [item for item in singles if item["single_ev"] > ev_threshold and item["single_ev"] > 0.0]
    combos = _build_combos(positive_singles, combo_ev_threshold, combo_sizes)
    conclusion = "存在可复核的正 EV 串关候选" if combos else "无法配对，建议空仓"
    completeness = _analysis_completeness(snapshot_integrity, normalized.get("unmatched", []), skipped, data_quality_warnings)
    review_summary = _review_summary(
        normalized.get("unmatched", []), skipped, data_quality_warnings, snapshot_integrity.get("warnings", [])
    )

    return {
        "report_status": "ok",
        "analysis_completeness": completeness,
        "generated_at": generated_at,
        "inputs": normalized.get("inputs", {}),
        "schedule_window": normalized.get("schedule_window", {}),
        "source_validation": source_validation,
        "snapshot_integrity": snapshot_integrity,
        "freshness": freshness,
        "parameters": parameters,
        "conclusion": conclusion,
        "single_ev": singles,
        "positive_single_ev": positive_singles,
        "combo_candidates": combos,
        "unmatched": normalized.get("unmatched", []),
        "skipped": skipped,
        "data_quality_warnings": data_quality_warnings,
        "review_summary": review_summary,
        "agent_summary": _agent_summary(
            "ok",
            conclusion,
            singles,
            positive_singles,
            combos,
            review_summary,
            _manual_review_details(normalized.get("matches", []), normalized.get("unmatched", []))
            + _integrity_warning_details(snapshot_integrity),
            completeness,
        ),
        "risks": risks,
    }


def render_markdown(report: dict[str, Any]) -> str:
    lines = [
        "# 竞彩 +EV 分析报告",
        "",
        f"- 报告状态：{report['report_status']}",
        f"- 分析完整性：{report.get('analysis_completeness') or 'unavailable'}",
        f"- 生成时间：{report['generated_at']}",
        f"- 结论：{report['conclusion']}",
        "",
        "## 数据源校验",
        "",
        f"- 是否通过：{report.get('source_validation', {}).get('is_usable')}",
    ]
    source_errors = report.get("source_validation", {}).get("errors", [])
    lines.extend(f"- {error}" for error in source_errors)
    if not source_errors:
        lines.append("- 无数据源错误。")

    agent_summary = report.get("agent_summary", {})
    lines.extend(
        [
            "",
            "## Agent 摘要",
            "",
            f"- 可计算明细：{agent_summary.get('single_ev_count')}",
            f"- 分析完整性：{agent_summary.get('analysis_completeness') or 'unavailable'}",
            f"- 正 EV 单项：{agent_summary.get('positive_single_count')}",
            f"- 串关候选：{agent_summary.get('combo_count')}",
            f"- 需要人工复核：{agent_summary.get('review_required')}",
            f"- 人工复核原因：{_format_review_reasons(agent_summary.get('manual_review_reasons'))}",
            f"- 人工复核明细：{_format_review_reasons(agent_summary.get('manual_review_details'))}",
            f"- 最优单项：{_format_summary_item(agent_summary.get('top_positive_single'), 'single_ev')}",
            f"- 最优串关：{_format_summary_item(agent_summary.get('top_combo'), 'combo_ev')}",
        ]
    )

    schedule_window = report.get("schedule_window", {})
    lines.extend(
        [
            "",
            "## schedule_window",
            "",
            f"- start_after: {schedule_window.get('start_after')}",
            f"- start_before: {schedule_window.get('start_before')}",
            f"- sporttery_filtered: {schedule_window.get('sporttery_filtered')}",
            f"- market_filtered: {schedule_window.get('market_filtered')}",
        ]
    )

    integrity = report.get("snapshot_integrity", {})
    integrity_errors = integrity.get("errors", [])
    integrity_warnings = integrity.get("warnings", [])
    lines.extend(
        [
            "",
            "## 快照完整性",
            "",
            f"- 可用于已匹配玩法：{integrity.get('is_usable')}",
            f"- 是否完整：{integrity.get('is_complete')}",
            f"- Pinnacle 玩法计数：{_format_counts(integrity.get('market_type_counts', {}))}",
        ]
    )
    lines.extend(f"- {error}" for error in integrity_errors)
    if not integrity_errors:
        lines.append("- 无快照完整性错误。")
    if integrity_warnings:
        lines.extend(
            f"- 警告：{warning.get('sporttery_market_type')} 需要 {warning.get('required_pinnacle_market_type')}；"
            f"{warning.get('message')}"
            for warning in integrity_warnings
        )
    else:
        lines.append("- 无快照完整性警告。")

    freshness = report.get("freshness", {})
    lines.extend(
        [
            "",
            "## 时效性",
            "",
            f"- 竞彩数据抓取时间：{_format_beijing_time(freshness.get('sporttery_fetched_at'))}",
            f"- Pinnacle 数据抓取时间：{_format_beijing_time(freshness.get('market_fetched_at'))}",
            f"- 时间差分钟：{freshness.get('source_delta_minutes')}",
            f"- 竞彩数据年龄分钟：{freshness.get('sporttery_age_minutes')}",
            f"- Pinnacle 数据年龄分钟：{freshness.get('market_age_minutes')}",
            f"- 是否可用于本次分析：{freshness.get('is_usable')}",
            "- Pinnacle 不提供独立发布时间，赔率时间按抓取时间处理；竞彩若有玩法发布时间，只用于数据采集核对，不在明细表逐行展示。",
            "",
            "## 全部 EV 对比明细",
            "",
        ]
    )

    all_items = report.get("single_ev", [])
    if all_items:
        lines.append("| 比赛 | 玩法 | 盘口 | 选项 | 竞彩赔率 | Pinnacle赔率 | Pinnacle比例去水隐含概率 | 比例EV |")
        lines.append("| --- | --- | --- | --- | ---: | ---: | ---: | ---: |")
        for item in all_items:
            match_name = f"{item['home_team']} vs {item['away_team']}"
            comparison = item.get("method_comparison", {})
            lines.append(
                f"| {match_name} | {item['market_type']} | {item.get('handicap', '')} | {item['outcome']} | "
                f"{item['sporttery_odds']:.3f} | {item['market_odds']:.3f} | "
                f"{_format_method_percent(comparison, 'proportional', 'fair_probability')} | "
                f"{_format_ev_percent(item['single_ev'])} |"
            )

        lines.extend(["", "## 辅助去水方法对比（Shin / 指数）", ""])
        lines.append("| 比赛 | 玩法 | 盘口 | 选项 | Pinnacle Shin隐含概率 | Shin EV | Pinnacle指数隐含概率 | 指数EV |")
        lines.append("| --- | --- | --- | --- | ---: | ---: | ---: | ---: |")
        for item in all_items:
            match_name = f"{item['home_team']} vs {item['away_team']}"
            comparison = item.get("method_comparison", {})
            lines.append(
                f"| {match_name} | {item['market_type']} | {item.get('handicap', '')} | {item['outcome']} | "
                f"{_format_method_percent(comparison, 'shin', 'fair_probability')} | "
                f"{_format_method_percent(comparison, 'shin', 'single_ev')} | "
                f"{_format_method_percent(comparison, 'power', 'fair_probability')} | "
                f"{_format_method_percent(comparison, 'power', 'single_ev')} |"
            )
    else:
        lines.append("无可计算 EV 明细。")

    lines.extend(["", "## 正 EV 单项（主算法：比例去水）", ""])
    positives = report.get("positive_single_ev", [])
    if positives:
        lines.append("| 比赛 | 玩法 | 选项 | 竞彩赔率 | Pinnacle去水隐含概率 | EV |")
        lines.append("| --- | --- | --- | ---: | ---: | ---: |")
        for item in positives:
            match_name = f"{item['home_team']} vs {item['away_team']}"
            lines.append(
                f"| {match_name} | {item['market_type']} | {item['outcome']} | "
                f"{item['sporttery_odds']:.3f} | {_format_percent(item['fair_probability'])} | {_format_percent(item['single_ev'])} |"
            )
    else:
        lines.append("无正 EV 单项。")

    lines.extend(["", "## 串关候选（主算法：比例去水）", ""])
    combos = report.get("combo_candidates", [])
    if combos:
        lines.append("| 串关 | 组合 | 组合赔率 | 组合 EV |")
        lines.append("| ---: | --- | ---: | ---: |")
        for combo in combos:
            name = " + ".join(f"{leg['home_team']} vs {leg['away_team']} {leg['outcome']}" for leg in combo["legs"])
            lines.append(
                f"| {combo['combo_size']} 串 1 | {name} | {combo['combo_odds']:.3f} | {_format_percent(combo['combo_ev'])} |"
            )
    else:
        lines.append("无法配对，建议空仓。")

    lines.extend(["", "## 人工复核", ""])
    lines.append(f"- 无法匹配项：{len(report.get('unmatched', []))}")
    lines.append(f"- 跳过项：{len(report.get('skipped', []))}")
    lines.extend(["", "## 数据质量警告", ""])
    review_summary = report.get("review_summary", {})
    lines.append(f"- unmatched_reason_counts: {_format_counts(review_summary.get('unmatched_reason_counts', {}))}")
    lines.append(f"- skipped_reason_counts: {_format_counts(review_summary.get('skipped_reason_counts', {}))}")
    lines.append(f"- warning_reason_counts: {_format_counts(review_summary.get('warning_reason_counts', {}))}")
    lines.append(f"- snapshot_warning_counts: {_format_counts(review_summary.get('snapshot_warning_counts', {}))}")
    warnings = report.get("data_quality_warnings", [])
    if warnings:
        lines.append("| 比赛 | 玩法 | 盘口 | 来源 | 原因 |")
        lines.append("| --- | --- | --- | --- | --- |")
        for warning in warnings:
            match_name = f"{warning.get('home_team')} vs {warning.get('away_team')}"
            lines.append(
                f"| {match_name} | {warning.get('market_type')} | {warning.get('handicap')} | "
                f"{warning.get('source')} | {warning.get('reason')} |"
            )
    else:
        lines.append("无。")
    lines.extend(["", "## 风险提示", ""])
    lines.extend(f"- {risk}" for risk in report.get("risks", []))
    lines.append("")
    return "\n".join(lines)


def _blocked_report(
    normalized: dict[str, Any],
    generated_at: str,
    freshness: dict[str, Any],
    parameters: dict[str, Any],
    risks: list[str],
    source_validation: dict[str, Any] | None = None,
    reason: str | None = None,
    skipped: list[dict[str, Any]] | None = None,
    data_quality_warnings: list[dict[str, Any]] | None = None,
) -> dict[str, Any]:
    blocked_reason = reason or "数据时间差过大或时间戳缺失，停止分析，建议空仓并人工复核。"
    if source_validation and not source_validation.get("is_usable", True):
        blocked_reason = "数据源不符合要求，必须使用官方竞彩与 Pinnacle，停止分析。"
    integrity = _snapshot_integrity(normalized)
    review_summary = _review_summary(
        normalized.get("unmatched", []),
        skipped or [],
        data_quality_warnings or [],
        integrity.get("warnings", []),
    )
    return {
        "report_status": "blocked",
        "analysis_completeness": None,
        "generated_at": generated_at,
        "inputs": normalized.get("inputs", {}),
        "schedule_window": normalized.get("schedule_window", {}),
        "source_validation": source_validation or _source_validation(normalized),
        "snapshot_integrity": integrity,
        "freshness": freshness,
        "parameters": parameters,
        "conclusion": blocked_reason,
        "single_ev": [],
        "positive_single_ev": [],
        "combo_candidates": [],
        "unmatched": normalized.get("unmatched", []),
        "skipped": skipped or [],
        "data_quality_warnings": data_quality_warnings or [],
        "review_summary": review_summary,
        "agent_summary": _agent_summary("blocked", blocked_reason, [], [], [], review_summary, [], None),
        "risks": risks,
    }


def _source_validation(normalized: dict[str, Any]) -> dict[str, Any]:
    inputs = normalized.get("inputs", {})
    sporttery_source = str(inputs.get("sporttery", {}).get("source", "unknown"))
    market_source = str(inputs.get("market", {}).get("source", "unknown"))
    errors = validate_source_names(sporttery_source, market_source)

    if "source_validation" in normalized:
        validation = normalized["source_validation"]
        errors.extend(str(error) for error in validation.get("errors", []))
        errors = list(dict.fromkeys(errors))
        return {
            "is_usable": not errors and bool(validation.get("is_usable")),
            "errors": errors,
        }
    return {"is_usable": not errors, "errors": errors}


def _snapshot_integrity(normalized: dict[str, Any]) -> dict[str, Any]:
    integrity = normalized.get("snapshot_integrity")
    if not isinstance(integrity, dict):
        return {
            "is_usable": True,
            "is_complete": True,
            "errors": [],
            "warnings": [],
            "market_type_counts": {},
            "sporttery_market_type_counts": {},
        }
    warnings = [warning for warning in integrity.get("warnings", []) if isinstance(warning, dict)]
    legacy_warnings: list[dict[str, str]] = []
    errors = []
    for error in integrity.get("errors", []):
        text = str(error)
        if text.startswith("market_snapshot_incomplete:"):
            legacy_warnings.append(_legacy_integrity_warning(text))
        else:
            errors.append(text)
    warnings.extend(legacy_warnings)
    return {
        "is_usable": not errors and (bool(integrity.get("is_usable", True)) or bool(legacy_warnings)),
        "is_complete": not errors and not warnings and bool(integrity.get("is_complete", True)),
        "errors": errors,
        "warnings": warnings,
        "market_type_counts": integrity.get("market_type_counts", {}),
        "sporttery_market_type_counts": integrity.get("sporttery_market_type_counts", {}),
    }


def _legacy_integrity_warning(message: str) -> dict[str, str]:
    mappings = {
        "european_handicap": "hhad",
        "exact_total_goals": "ttg",
        "half_time_full_time": "bqc",
    }
    pinnacle_type = next((name for name in mappings if name in message), "unknown")
    return {
        "reason": "pinnacle_market_type_unavailable",
        "sporttery_market_type": mappings.get(pinnacle_type, "unknown"),
        "required_pinnacle_market_type": pinnacle_type,
        "message": message.removeprefix("market_snapshot_incomplete: "),
    }


def _data_quality_warning(match: dict[str, Any], reason: str) -> dict[str, Any]:
    return {
        "match_id": match.get("match_id"),
        "home_team": match.get("home_team"),
        "away_team": match.get("away_team"),
        "market_type": match.get("market_type"),
        "handicap": match.get("handicap"),
        "source": "sporttery,market",
        "reason": reason,
    }


def _review_summary(
    unmatched: list[dict[str, Any]],
    skipped: list[dict[str, Any]],
    warnings: list[dict[str, Any]],
    snapshot_warnings: list[dict[str, Any]] | None = None,
) -> dict[str, dict[str, int]]:
    return {
        "unmatched_reason_counts": _reason_counts(unmatched),
        "skipped_reason_counts": _reason_counts(skipped),
        "warning_reason_counts": _reason_counts(warnings),
        "snapshot_warning_counts": _reason_counts(snapshot_warnings or []),
    }


def _analysis_completeness(
    integrity: dict[str, Any],
    unmatched: list[dict[str, Any]],
    skipped: list[dict[str, Any]],
    warnings: list[dict[str, Any]],
) -> str:
    return "partial" if not integrity.get("is_complete", True) or unmatched or skipped or warnings else "complete"


def _reason_counts(rows: list[dict[str, Any]]) -> dict[str, int]:
    counts: dict[str, int] = {}
    for row in rows:
        reason = str(row.get("reason") or "unknown")
        counts[reason] = counts.get(reason, 0) + 1
    return counts


def _agent_summary(
    status: str,
    conclusion: str,
    singles: list[dict[str, Any]],
    positives: list[dict[str, Any]],
    combos: list[dict[str, Any]],
    review_summary: dict[str, dict[str, int]],
    manual_review_details: list[str],
    analysis_completeness: str | None,
) -> dict[str, Any]:
    return {
        "report_status": status,
        "analysis_completeness": analysis_completeness,
        "conclusion": conclusion,
        "single_ev_count": len(singles),
        "positive_single_count": len(positives),
        "combo_count": len(combos),
        "review_required": status != "ok" or analysis_completeness == "partial" or any(review_summary.values()),
        "manual_review_reasons": _manual_review_reasons(status, review_summary),
        "manual_review_details": manual_review_details,
        "top_positive_single": _compact_single(max(positives, key=lambda item: item["single_ev"], default=None)),
        "top_combo": _compact_combo(combos[0] if combos else None),
    }


def _compact_single(item: dict[str, Any] | None) -> dict[str, Any] | None:
    if not item:
        return None
    return {
        "match_id": item.get("match_id"),
        "match": f"{item.get('home_team')} vs {item.get('away_team')}",
        "market_type": item.get("market_type"),
        "handicap": item.get("handicap"),
        "outcome": item.get("outcome"),
        "sporttery_odds": item.get("sporttery_odds"),
        "pinnacle_implied_probability": item.get("pinnacle_implied_probability", item.get("fair_probability")),
        "fair_probability": item.get("fair_probability"),
        "single_ev": item.get("single_ev"),
    }


def _compact_combo(combo: dict[str, Any] | None) -> dict[str, Any] | None:
    if not combo:
        return None
    return {
        "combo_size": combo.get("combo_size"),
        "combo_odds": combo.get("combo_odds"),
        "combo_probability": combo.get("combo_probability"),
        "combo_ev": combo.get("combo_ev"),
        "legs": [_compact_single(leg) for leg in combo.get("legs", [])],
    }


def _freshness(
    normalized: dict[str, Any],
    generated_at: str,
    max_source_delta_minutes: int,
    max_data_age_minutes: int,
) -> dict[str, Any]:
    inputs = normalized.get("inputs", {})
    sporttery_time = inputs.get("sporttery", {}).get("fetched_at")
    market_time = inputs.get("market", {}).get("fetched_at")
    if not sporttery_time or not market_time:
        return {
            "sporttery_fetched_at": sporttery_time,
            "market_fetched_at": market_time,
            "source_delta_minutes": None,
            "sporttery_age_minutes": None,
            "market_age_minutes": None,
            "max_data_age_minutes": max_data_age_minutes,
            "is_usable": False,
            "reason": "missing_fetched_at",
        }
    generated_at_dt = parse_iso_datetime(generated_at)
    sporttery_dt = parse_iso_datetime(sporttery_time)
    market_dt = parse_iso_datetime(market_time)
    delta = abs(sporttery_dt - market_dt)
    sporttery_age = generated_at_dt - sporttery_dt
    market_age = generated_at_dt - market_dt
    max_future_skew = timedelta(seconds=120)
    sporttery_future_ok = sporttery_age >= -max_future_skew
    market_future_ok = market_age >= -max_future_skew
    sporttery_effective_age = max(sporttery_age, timedelta(0))
    market_effective_age = max(market_age, timedelta(0))
    source_delta_ok = delta <= timedelta(minutes=max_source_delta_minutes)
    sporttery_age_ok = sporttery_effective_age <= timedelta(minutes=max_data_age_minutes)
    market_age_ok = market_effective_age <= timedelta(minutes=max_data_age_minutes)
    is_usable = source_delta_ok and sporttery_age_ok and market_age_ok and sporttery_future_ok and market_future_ok
    reason = None
    if not source_delta_ok:
        reason = "source_time_delta_too_large"
    elif not sporttery_future_ok or not market_future_ok:
        reason = "source_fetched_at_in_future"
    elif not sporttery_age_ok or not market_age_ok:
        reason = "data_age_too_large"
    return {
        "sporttery_fetched_at": sporttery_time,
        "market_fetched_at": market_time,
        "source_delta_minutes": round(delta.total_seconds() / 60, 2),
        "sporttery_age_minutes": round(sporttery_age.total_seconds() / 60, 2),
        "market_age_minutes": round(market_age.total_seconds() / 60, 2),
        "max_data_age_minutes": max_data_age_minutes,
        "is_usable": is_usable,
        "reason": reason,
    }


def _float_odds(odds: dict[str, Any]) -> dict[str, float]:
    converted = {str(name): float(value) for name, value in odds.items()}
    validate_decimal_odds(converted)
    return converted


def _availability_error(match: dict[str, Any], freshness: dict[str, Any]) -> str | None:
    status = str(match.get("sporttery", {}).get("sale_status") or "").strip().casefold()
    if status in {"closed", "off_sale", "stopped", "suspended"}:
        return f"sporttery_market_not_on_sale: {status}"
    start_time = match.get("start_time")
    snapshot_times = [freshness.get("sporttery_fetched_at"), freshness.get("market_fetched_at")]
    if not start_time or any(not value for value in snapshot_times):
        return "missing_start_or_snapshot_time"
    if max(parse_iso_datetime(str(value)) for value in snapshot_times) >= parse_iso_datetime(str(start_time)):
        return "snapshot_at_or_after_kickoff"
    return None


def _validate_outcomes(sporttery_odds: dict[str, float], market_odds: dict[str, float], *, allow_extra_market: bool = False) -> None:
    sporttery_outcomes = set(sporttery_odds)
    market_outcomes = set(market_odds)
    if sporttery_outcomes == market_outcomes:
        return
    if allow_extra_market and sporttery_outcomes < market_outcomes:
        return
    raise ValueError(f"outcome mismatch: sporttery={sorted(sporttery_outcomes)} market={sorted(market_outcomes)}")


def _method_comparison(
    margin_methods: dict[str, dict[str, Any]],
    sporttery_odds: dict[str, float],
    outcome: str,
) -> dict[str, dict[str, Any]]:
    comparison: dict[str, dict[str, Any]] = {}
    for method_name, result in margin_methods.items():
        if result["status"] != "ok":
            comparison[method_name] = {"status": "failed", "error": result["error"]}
            continue
        probability = result["probabilities"][outcome]
        comparison[method_name] = {
            "status": "ok",
            "pinnacle_implied_probability": probability,
            "fair_probability": probability,
            "single_ev": single_ev(probability, sporttery_odds[outcome]),
            **result["params"],
        }
    return comparison


def _build_combos(
    positive_singles: list[dict[str, Any]],
    combo_ev_threshold: float,
    combo_sizes: tuple[int, ...],
) -> list[dict[str, Any]]:
    combos: list[dict[str, Any]] = []
    for size in sorted(set(combo_sizes)):
        if size < 2:
            raise ValueError("combo_sizes must be at least 2")
        for legs in combinations(positive_singles, size):
            if _has_same_event(legs):
                continue
            combo_odds = prod(leg["sporttery_odds"] for leg in legs)
            combo_probability = prod(leg["fair_probability"] for leg in legs)
            expected_value = single_ev(combo_probability, combo_odds)
            if expected_value < combo_ev_threshold:
                continue
            combos.append(
                {
                    "combo_size": size,
                    "legs": list(legs),
                    "combo_odds": combo_odds,
                    "combo_probability": combo_probability,
                    "combo_ev": expected_value,
                    "independence_assumption": True,
                }
            )
    return sorted(combos, key=lambda item: item["combo_ev"], reverse=True)


def _event_key(item: dict[str, Any]) -> str:
    return "|".join(str(item.get(name) or "") for name in ("home_team", "away_team", "start_time"))


def _same_event(first: dict[str, Any], second: dict[str, Any]) -> bool:
    return str(first.get("match_id")) == str(second.get("match_id")) or _event_key(first) == _event_key(second)


def _has_same_event(legs: tuple[dict[str, Any], ...]) -> bool:
    return any(_same_event(first, second) for first, second in combinations(legs, 2))


def _format_percent(value: Any) -> str:
    return f"{float(value) * 100:.2f}%"


def _ev_marker(value: Any) -> str:
    ev = float(value)
    if ev > 0:
        return "🟢"
    if ev >= -0.025:
        return "🟡"
    if ev >= -0.05:
        return "🟠"
    return ""


def _format_ev_percent(value: Any) -> str:
    percent = _format_percent(value)
    if float(value) > 0:
        percent = f"**{percent}**"
    marker = _ev_marker(value)
    return f"{marker} {percent}" if marker else percent


def _format_beijing_time(value: Any) -> str:
    if not value:
        return "无"
    return parse_iso_datetime(str(value)).astimezone(ZoneInfo("Asia/Shanghai")).strftime("%Y-%m-%d %H:%M:%S 北京时间")


def _format_method_percent(comparison: dict[str, Any], method_name: str, field: str) -> str:
    method = comparison.get(method_name, {})
    if method.get("status") != "ok" or field not in method:
        return "N/A"
    return _format_percent(method[field])


def _format_counts(counts: Any) -> str:
    if not isinstance(counts, dict) or not counts:
        return "无"
    return ", ".join(f"{key}={counts[key]}" for key in sorted(counts))


def _manual_review_reasons(status: str, review_summary: dict[str, dict[str, int]]) -> list[str]:
    reasons = []
    if status != "ok":
        reasons.append("report_blocked")
    for group in (
        "unmatched_reason_counts",
        "skipped_reason_counts",
        "warning_reason_counts",
        "snapshot_warning_counts",
    ):
        for reason, count in sorted(review_summary.get(group, {}).items()):
            reasons.append(f"{reason}={count}")
    return reasons


def _manual_review_details(matches: list[dict[str, Any]], unmatched: list[dict[str, Any]]) -> list[str]:
    details = []
    for match in matches:
        if match.get("partial_market_reason") != "total_goals_tail_not_equivalent":
            continue
        original = _find_unmatched_total_goals(match, unmatched)
        sporttery_odds = (original or {}).get("odds") or match.get("sporttery", {}).get("odds", {})
        market_odds = match.get("market", {}).get("odds", {})
        shared = sorted(set(map(str, match.get("sporttery", {}).get("odds", {}))) & set(map(str, market_odds)), key=_outcome_sort_key)
        details.append(
            f"{match.get('home_team')} vs {match.get('away_team')} total_goals tail mismatch: "
            f"Sporttery={_format_odds_keys(sporttery_odds)}; Pinnacle={_format_odds_keys(market_odds)}; "
            f"calculated={','.join(shared) or 'none'}; skipped={_format_tail_diff(sporttery_odds, market_odds, shared)}"
        )
    return details


def _integrity_warning_details(integrity: dict[str, Any]) -> list[str]:
    return [
        f"missing market: Sporttery {warning.get('sporttery_market_type')} requires Pinnacle "
        f"{warning.get('required_pinnacle_market_type')}"
        for warning in integrity.get("warnings", [])
    ]


def _find_unmatched_total_goals(match: dict[str, Any], unmatched: list[dict[str, Any]]) -> dict[str, Any] | None:
    for row in unmatched:
        if row.get("reason") != "total_goals_tail_not_equivalent":
            continue
        row_match = row.get("match", {})
        if row_match.get("source_match_id") == match.get("source_match_ids", {}).get("sporttery"):
            return row.get("market")
    return None


def _format_odds_keys(odds: Any) -> str:
    if not isinstance(odds, dict):
        return "none"
    return ",".join(f"{key}@{odds[key]}" for key in sorted(map(str, odds), key=_outcome_sort_key))


def _format_tail_diff(sporttery_odds: Any, market_odds: Any, shared: list[str]) -> str:
    sporttery_keys = set(map(str, sporttery_odds)) if isinstance(sporttery_odds, dict) else set()
    market_keys = set(map(str, market_odds)) if isinstance(market_odds, dict) else set()
    skipped = sorted((sporttery_keys | market_keys) - set(shared), key=_outcome_sort_key)
    return ",".join(skipped) if skipped else "none"


def _outcome_sort_key(outcome: str) -> tuple[int, str]:
    number = str(outcome).rstrip("+")
    return (int(number), str(outcome)) if number.isdigit() else (999, str(outcome))


def _format_review_reasons(reasons: Any) -> str:
    if not isinstance(reasons, list) or not reasons:
        return "无"
    return ", ".join(str(reason) for reason in reasons)


def _format_summary_item(item: Any, ev_field: str) -> str:
    if not isinstance(item, dict):
        return "无"
    if ev_field == "combo_ev":
        return f"{item.get('combo_size')} 串 1 / EV {_format_percent(item.get('combo_ev'))}"
    return f"{item.get('match')} / {item.get('market_type')} {item.get('outcome')} / EV {_format_percent(item.get(ev_field))}"
