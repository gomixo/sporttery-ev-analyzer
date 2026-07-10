from __future__ import annotations

from copy import deepcopy
import json
from datetime import timedelta
from pathlib import Path
from typing import Any

from .io_utils import parse_iso_datetime, utc_now_iso
from .sources import validate_source_names
from .calculations import american_to_decimal

DEFAULT_TEAM_ALIASES_PATH = Path(__file__).resolve().parents[2] / "config" / "world_cup_2026_team_aliases.json"
MARKET_TYPE_ALIASES = {
    "had": "1x2",
    "1x2": "1x2",
    "win_draw_loss": "1x2",
    "match_winner_3way": "1x2",
    "moneyline_3way": "1x2",
    "hhad": "handicap_3way",
    "european_handicap": "handicap_3way",
    "handicap_3way": "handicap_3way",
    "ttg": "total_goals",
    "total_goals": "total_goals",
    "exact_total_goals": "total_goals",
    "total_goals_bucket": "total_goals",
    "bqc": "half_full",
    "half_full": "half_full",
    "htft": "half_full",
    "half_time_full_time": "half_full",
}


def normalize_pair(
    sporttery_raw: dict[str, Any],
    market_raw: dict[str, Any],
    *,
    max_start_delta_minutes: int = 30,
    start_after: str | None = None,
    start_before: str | None = None,
    team_aliases: dict[str, list[str]] | None = None,
) -> dict[str, Any]:
    source_errors = _validate_sources(sporttery_raw, market_raw)
    alias_lookup = _build_alias_lookup(team_aliases if team_aliases is not None else _load_default_team_aliases())
    sporttery_rows = _extract_matches(sporttery_raw)
    market_rows = _extract_matches(market_raw)
    schedule_window = _schedule_window(start_after, start_before)
    sporttery_rows, sporttery_filtered = _filter_by_start_window(sporttery_rows, schedule_window)
    market_rows, market_filtered = _filter_by_start_window(market_rows, schedule_window)
    snapshot_integrity = _snapshot_integrity(sporttery_rows, market_rows)
    used_market_indexes: set[int] = set()
    matches: list[dict[str, Any]] = []
    unmatched: list[dict[str, Any]] = []

    for sporttery_match in sporttery_rows:
        best_index, confidence = _find_market_match(
            sporttery_match,
            market_rows,
            used_market_indexes,
            max_start_delta_minutes=max_start_delta_minutes,
            alias_lookup=alias_lookup,
        )
        if best_index is None:
            unmatched.append({"source": "sporttery", "match": sporttery_match, "reason": "no_market_match"})
            continue

        used_market_indexes.add(best_index)
        market_match = market_rows[best_index]
        merged_markets, merge_unmatched = _merge_markets(sporttery_match, market_match, confidence)
        matches.extend(merged_markets)
        unmatched.extend(merge_unmatched)

    for index, market_match in enumerate(market_rows):
        if index not in used_market_indexes:
            unmatched.append({"source": market_raw.get("source", "market"), "match": market_match, "reason": "no_sporttery_match"})

    source_errors = list(source_errors)
    diagnostic = _time_delta_diagnostic(sporttery_rows, market_rows, alias_lookup, max_start_delta_minutes)
    if diagnostic:
        source_errors.append(diagnostic)

    return {
        "generated_at": utc_now_iso(),
        "inputs": {
            "sporttery": _input_meta(sporttery_raw),
            "market": _input_meta(market_raw),
        },
        "source_validation": {
            "is_usable": not source_errors,
            "errors": source_errors,
        },
        "snapshot_integrity": snapshot_integrity,
        "schedule_window": {
            "start_after": start_after,
            "start_before": start_before,
            "sporttery_filtered": sporttery_filtered,
            "market_filtered": market_filtered,
        },
        "matches": matches,
        "unmatched": unmatched,
    }


def _schedule_window(start_after: str | None, start_before: str | None) -> tuple[Any, Any]:
    if start_after and start_before and parse_iso_datetime(start_after) >= parse_iso_datetime(start_before):
        raise ValueError("start_after must be earlier than start_before")
    return (
        parse_iso_datetime(start_after) if start_after else None,
        parse_iso_datetime(start_before) if start_before else None,
    )


def _filter_by_start_window(rows: list[dict[str, Any]], window: tuple[Any, Any]) -> tuple[list[dict[str, Any]], int]:
    start_after, start_before = window
    if start_after is None and start_before is None:
        return rows, 0
    kept = []
    for row in rows:
        start_time = parse_iso_datetime(str(row["start_time"]))
        if start_after is not None and start_time < start_after:
            continue
        if start_before is not None and start_time >= start_before:
            continue
        kept.append(row)
    return kept, len(rows) - len(kept)


def _extract_matches(raw: dict[str, Any]) -> list[dict[str, Any]]:
    payload = raw.get("raw_payload", raw)
    matches = payload.get("matches")
    if not isinstance(matches, list):
        raise ValueError("raw snapshot must contain raw_payload.matches")
    matches = deepcopy(matches)
    if _canon(raw.get("odds_format")) == "american":
        _convert_odds_to_decimal(matches)
    return matches


def _convert_odds_to_decimal(matches: list[dict[str, Any]]) -> None:
    """对声明 odds_format=american 的快照原地转小数。

    Pinnacle API 返回美式整数 price；竞彩 DOM 已是欧式小数，故只需对市场侧转换。
    转换作用于当前 odds 与 odds_history 全部历史行，下游 _market_key /
    _partial_total_goals_market / _latest_market_snapshot 只需处理小数。
    """
    for match in matches:
        for market in match.get("markets", []):
            market["odds"] = _convert_odds_dict(market.get("odds", {}))
            history = market.get("odds_history", [])
            if isinstance(history, list):
                for row in history:
                    row["odds"] = _convert_odds_dict(row.get("odds", {}))


def _convert_odds_dict(odds: dict[str, Any]) -> dict[str, float]:
    converted: dict[str, float] = {}
    for name, value in odds.items():
        try:
            converted[str(name)] = american_to_decimal(int(value))
        except (ValueError, TypeError) as exc:
            raise ValueError(f"cannot convert american odds {name}={value!r}: {exc}") from exc
    return converted


def _input_meta(raw: dict[str, Any]) -> dict[str, Any]:
    return {
        "source": raw.get("source", "unknown"),
        "url": raw.get("url"),
        "fetched_at": raw.get("fetched_at"),
        "notes": raw.get("notes"),
        "input_fingerprints": raw.get("input_fingerprints", []),
        "capture_fingerprints": raw.get("capture_fingerprints", []),
    }


def _validate_sources(sporttery_raw: dict[str, Any], market_raw: dict[str, Any]) -> list[str]:
    sporttery_source = str(sporttery_raw.get("source", "unknown"))
    market_source = str(market_raw.get("source", "unknown"))
    return validate_source_names(sporttery_source, market_source)


def _find_market_match(
    sporttery_match: dict[str, Any],
    market_rows: list[dict[str, Any]],
    used_indexes: set[int],
    *,
    max_start_delta_minutes: int,
    alias_lookup: dict[str, str],
) -> tuple[int | None, float]:
    best: tuple[int | None, float] = (None, 0.0)
    for index, market_match in enumerate(market_rows):
        if index in used_indexes:
            continue
        confidence = _match_confidence(sporttery_match, market_match, max_start_delta_minutes, alias_lookup)
        if confidence > best[1]:
            best = (index, confidence)
    if best[1] < 1.0:
        return None, best[1]
    return best


def _match_confidence(
    first: dict[str, Any],
    second: dict[str, Any],
    max_start_delta_minutes: int,
    alias_lookup: dict[str, str],
) -> float:
    teams_match = (
        _canon_team(first.get("home_team"), alias_lookup) == _canon_team(second.get("home_team"), alias_lookup)
        and _canon_team(first.get("away_team"), alias_lookup) == _canon_team(second.get("away_team"), alias_lookup)
    )
    if not teams_match:
        return 0.0

    first_start = parse_iso_datetime(str(first["start_time"]))
    second_start = parse_iso_datetime(str(second["start_time"]))
    delta = abs(first_start - second_start)
    if delta > timedelta(minutes=max_start_delta_minutes):
        return 0.0
    return 1.0


def _time_delta_diagnostic(
    sporttery_rows: list[dict[str, Any]],
    market_rows: list[dict[str, Any]],
    alias_lookup: dict[str, str],
    max_start_delta_minutes: int,
) -> str | None:
    """当球队名匹配但 start_time 偏差超阈值时，提示可能的时区误标。

    场景：浏览器抓取的本地时间（如北京时间）被直接加 Z 后缀当 UTC 写盘，
    导致与对端 UTC 时间相差整时区小时数，全部 unmatched 但无显式报错。
    仅在存在"球队名匹配但时间不匹配"的明确信号时返回诊断字符串。
    """
    mismatched = 0
    median_delta_hours: float | None = None
    deltas: list[float] = []
    for sporttery_match in sporttery_rows:
        for market_match in market_rows:
            teams_match = (
                _canon_team(sporttery_match.get("home_team"), alias_lookup)
                == _canon_team(market_match.get("home_team"), alias_lookup)
                and _canon_team(sporttery_match.get("away_team"), alias_lookup)
                == _canon_team(market_match.get("away_team"), alias_lookup)
            )
            if not teams_match:
                continue
            try:
                sporttery_start = parse_iso_datetime(str(sporttery_match["start_time"]))
                market_start = parse_iso_datetime(str(market_match["start_time"]))
            except (KeyError, ValueError):
                continue
            delta = abs(sporttery_start - market_start)
            if delta > timedelta(minutes=max_start_delta_minutes):
                mismatched += 1
                deltas.append(delta.total_seconds() / 3600)
    if not mismatched:
        return None
    if deltas:
        deltas.sort()
        median_delta_hours = deltas[len(deltas) // 2]
    hours_text = f" ~{median_delta_hours:.0f}h" if median_delta_hours is not None else ""
    return (
        f"possible_timezone_mismatch: {mismatched} sporttery rows match team names but "
        f"start_time delta exceeds {max_start_delta_minutes}min threshold"
        f"{hours_text}; check whether start_time is mislabeled UTC vs local time"
    )


def _merge_markets(
    sporttery_match: dict[str, Any],
    market_match: dict[str, Any],
    confidence: float,
) -> tuple[list[dict[str, Any]], list[dict[str, Any]]]:
    market_snapshots = [_latest_market_snapshot(market) for market in market_match.get("markets", [])]
    matched_market_ids: set[int] = set()
    market_by_key = {
        _market_key(market): (index, market)
        for index, market in enumerate(market_snapshots)
        if _market_key(market) is not None
    }
    unsupported_market_types = {
        _canon(market.get("market_type"))
        for market in market_snapshots
        if _market_key(market) is None
    }
    merged: list[dict[str, Any]] = []
    unmatched: list[dict[str, Any]] = []
    for sporttery_market in sporttery_match.get("markets", []):
        sporttery_market = _latest_market_snapshot(sporttery_market)
        key = _market_key(sporttery_market)
        if key is None:
            unmatched.append({"source": "sporttery", "match": sporttery_match, "market": sporttery_market, "reason": "unsupported_market_type"})
            continue
        indexed_market = market_by_key.get(key)
        sporttery_odds = sporttery_market.get("odds", {})
        matched_outcomes = sorted(str(outcome) for outcome in sporttery_odds)
        partial_reason = None
        if not indexed_market and key[0] == "total_goals":
            indexed_market = _partial_total_goals_market(key, sporttery_market, market_snapshots)
            if indexed_market:
                _, partial_market = indexed_market
                matched_outcomes = _shared_total_goals_outcomes(sporttery_market, partial_market)
                sporttery_odds = {outcome: sporttery_odds[outcome] for outcome in matched_outcomes}
                partial_reason = "total_goals_tail_not_equivalent"
                unmatched.append(
                    {
                        "source": "sporttery,market",
                        "match": sporttery_match,
                        "market": sporttery_market,
                        "reason": partial_reason,
                    }
                )
        if not indexed_market:
            unmatched.append(
                {
                    "source": "market",
                    "match": market_match,
                    "market": sporttery_market,
                    "reason": _no_equivalent_market_reason(key[0], unsupported_market_types),
                }
            )
            continue
        market_index, market_market = indexed_market
        matched_market_ids.add(market_index)
        match_id = sporttery_match.get("match_id") or sporttery_match.get("source_match_id")
        market_type, _, _ = key
        market_odds = market_market.get("odds", {})
        merged.append(
            {
                "match_id": str(match_id),
                "source_match_ids": {
                    "sporttery": sporttery_match.get("source_match_id"),
                    "market": market_match.get("source_match_id"),
                },
                "home_team": sporttery_match.get("home_team"),
                "away_team": sporttery_match.get("away_team"),
                "start_time": sporttery_match.get("start_time"),
                "market_type": market_type,
                "source_market_types": {
                    "sporttery": sporttery_market.get("market_type"),
                    "market": market_market.get("market_type"),
                },
                "handicap": sporttery_market.get("handicap"),
                "matched_outcomes": matched_outcomes,
                "partial_market_reason": partial_reason,
                "matched_status": "matched",
                "match_confidence": confidence,
                "sporttery": {
                    "odds": sporttery_odds,
                    "updated_at": sporttery_market.get("updated_at"),
                    "sale_status": sporttery_market.get("sale_status") or sporttery_match.get("sale_status"),
                },
                "market": {
                    "odds": market_odds,
                    "updated_at": market_market.get("updated_at"),
                },
            }
        )
    for index, market in enumerate(market_snapshots):
        if index not in matched_market_ids and _market_key(market) is None:
            unmatched.append({"source": "market", "match": market_match, "market": market, "reason": "unsupported_market_type"})
    return merged, unmatched


def _snapshot_integrity(sporttery_rows: list[dict[str, Any]], market_rows: list[dict[str, Any]]) -> dict[str, Any]:
    sporttery_counts = _market_type_counts(sporttery_rows)
    market_counts = _market_type_counts(market_rows)
    warnings = [
        _missing_market_warning(sporttery_type, pinnacle_type)
        for sporttery_type, pinnacle_type in (
            ("hhad", "european_handicap"),
            ("ttg", "exact_total_goals"),
            ("bqc", "half_time_full_time"),
        )
        if sporttery_counts.get(sporttery_type, 0) and not market_counts.get(pinnacle_type, 0)
    ]
    return {
        "is_usable": True,
        "is_complete": not warnings,
        "errors": [],
        "warnings": warnings,
        "sporttery_market_type_counts": sporttery_counts,
        "market_type_counts": market_counts,
    }


def _missing_market_warning(sporttery_market_type: str, pinnacle_market_type: str) -> dict[str, str]:
    return {
        "reason": "pinnacle_market_type_unavailable",
        "sporttery_market_type": sporttery_market_type,
        "required_pinnacle_market_type": pinnacle_market_type,
        "message": f"Sporttery has {sporttery_market_type} but Pinnacle has no {pinnacle_market_type}",
    }


def _market_type_counts(rows: list[dict[str, Any]]) -> dict[str, int]:
    counts: dict[str, int] = {}
    for match in rows:
        for market in match.get("markets", []):
            market_type = str(market.get("market_type", ""))
            counts[market_type] = counts.get(market_type, 0) + 1
    return counts


def _partial_total_goals_market(
    key: tuple[str, str, frozenset[str]],
    sporttery_market: dict[str, Any],
    market_snapshots: list[dict[str, Any]],
) -> tuple[int, dict[str, Any]] | None:
    market_type, handicap, _ = key
    for index, market in enumerate(market_snapshots):
        market_key = _market_key(market)
        if not market_key or market_key[:2] != (market_type, handicap):
            continue
        if _shared_total_goals_outcomes(sporttery_market, market):
            return index, market
    return None


def _shared_total_goals_outcomes(first: dict[str, Any], second: dict[str, Any]) -> list[str]:
    first_odds = first.get("odds", {})
    second_odds = second.get("odds", {})
    if not isinstance(first_odds, dict) or not isinstance(second_odds, dict):
        return []
    return sorted((set(first_odds) & set(second_odds)), key=_outcome_sort_key)


def _outcome_sort_key(outcome: str) -> tuple[int, str]:
    text = str(outcome)
    number = text.rstrip("+")
    if number.isdigit():
        return int(number), text
    return 999, text


def _load_default_team_aliases() -> dict[str, list[str]]:
    if not DEFAULT_TEAM_ALIASES_PATH.exists():
        return {}
    with DEFAULT_TEAM_ALIASES_PATH.open("r", encoding="utf-8") as handle:
        data = json.load(handle)
    if not isinstance(data, dict):
        raise ValueError("team aliases must be a JSON object")
    return {str(team): [str(alias) for alias in aliases] for team, aliases in data.items()}


def _build_alias_lookup(team_aliases: dict[str, list[str]]) -> dict[str, str]:
    lookup: dict[str, str] = {}
    for canonical, aliases in team_aliases.items():
        canonical_key = _canon(canonical)
        lookup[canonical_key] = canonical_key
        for alias in aliases:
            lookup[_canon(alias)] = canonical_key
    return lookup


def _canon_team(value: Any, alias_lookup: dict[str, str]) -> str:
    value_key = _canon(value)
    return alias_lookup.get(value_key, value_key)


def _market_key(market: dict[str, Any]) -> tuple[str, str, frozenset[str]] | None:
    market_type = MARKET_TYPE_ALIASES.get(_canon(market.get("market_type")))
    if market_type is None:
        return None
    odds = market.get("odds", {})
    if not isinstance(odds, dict) or not odds:
        return None
    # 非让球玩法（胜平负、总进球数）的 "0" 与 "" 等价，统一为 ""，避免 Sporttery had 用 "0" 而
    # Pinnacle 1x2 用 "" 导致 unmatched（复盘 2026-06-28 §4.1）。让球玩法的 "0" 是有效盘口，保留。
    handicap = str(market.get("handicap", ""))
    if market_type != "handicap_3way" and handicap == "0":
        handicap = ""
    return market_type, handicap, frozenset(str(outcome) for outcome in odds)


def _no_equivalent_market_reason(sporttery_market_type: str, unsupported_market_types: set[str]) -> str:
    if sporttery_market_type == "handicap_3way" and "asian_handicap" in unsupported_market_types:
        return "asian_handicap_is_not_equivalent_to_sporttery_3way_handicap"
    if sporttery_market_type == "total_goals" and "over_under" in unsupported_market_types:
        return "over_under_is_not_equivalent_to_sporttery_total_goals"
    return "no_equivalent_market"


def _latest_market_snapshot(market: dict[str, Any]) -> dict[str, Any]:
    history = market.get("odds_history", [])
    if not isinstance(history, list) or not history:
        snapshot = dict(market)
        snapshot["updated_at"] = market.get("updated_at") or market.get("published_at")
        return snapshot

    latest = max(history, key=lambda row: parse_iso_datetime(str(row.get("updated_at") or row.get("published_at"))))
    snapshot = dict(market)
    snapshot["odds"] = latest.get("odds", {})
    snapshot["updated_at"] = latest.get("updated_at") or latest.get("published_at")
    return snapshot


def _canon(value: Any) -> str:
    return str(value or "").strip().casefold().replace(" ", "")
