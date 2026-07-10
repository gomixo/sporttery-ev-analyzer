from __future__ import annotations

import argparse
from hashlib import sha256
from pathlib import Path
from typing import Any

from .analysis import analyze, render_markdown
from .backtest import DEFAULT_THRESHOLDS, backtest, render_markdown as render_backtest_markdown
from .io_utils import read_json, write_json
from .normalization import normalize_pair
from .sporttery_parser import capture_to_raw

DEFAULT_RESULTS_PATH = "data/raw/match_results.json"
DEFAULT_BACKTEST_THRESHOLDS = list(DEFAULT_THRESHOLDS)


def main() -> None:
    parser = argparse.ArgumentParser(prog="sporttery-ev")
    subparsers = parser.add_subparsers(dest="command", required=True)

    normalize_parser = subparsers.add_parser("normalize", help="normalize two raw JSON snapshots")
    normalize_parser.add_argument("--sporttery-raw", required=True, nargs="+")
    normalize_parser.add_argument("--market-raw", required=True, nargs="+")
    normalize_parser.add_argument("--output", required=True)
    normalize_parser.add_argument("--max-start-delta-minutes", type=int, default=30)
    normalize_parser.add_argument("--start-after")
    normalize_parser.add_argument("--start-before")
    normalize_parser.add_argument("--team-aliases")

    map_parser = subparsers.add_parser("map-sporttery", help="map saved Sporttery row HTML to raw JSON")
    map_parser.add_argument("--capture", required=True)
    map_parser.add_argument("--output", required=True)

    analyze_parser = subparsers.add_parser("analyze", help="generate JSON and Markdown EV reports")
    analyze_parser.add_argument("--normalized", required=True)
    analyze_parser.add_argument("--json-output", required=True)
    analyze_parser.add_argument("--md-output", required=True)
    analyze_parser.add_argument("--ev-threshold", type=float, default=0.0)
    analyze_parser.add_argument("--combo-ev-threshold", type=float, default=0.08)
    analyze_parser.add_argument("--combo-size", type=int, action="append")
    analyze_parser.add_argument("--max-source-delta-minutes", type=int, default=5)
    analyze_parser.add_argument("--max-data-age-minutes", type=int, default=15)

    backtest_parser = subparsers.add_parser("backtest", help="backtest historical EV reports against final scores")
    backtest_parser.add_argument("--reports-dir", default="data/analysis")
    backtest_parser.add_argument("--results", default=DEFAULT_RESULTS_PATH)
    backtest_parser.add_argument("--rerun-dir")
    backtest_parser.add_argument("--team-aliases", default="config/world_cup_2026_team_aliases.json")
    backtest_parser.add_argument("--json-output", required=True)
    backtest_parser.add_argument("--md-output", required=True)
    backtest_parser.add_argument("--thresholds", type=float, nargs="+", default=DEFAULT_BACKTEST_THRESHOLDS)
    backtest_parser.add_argument("--exclude-market-type", action="append", default=[])
    backtest_parser.add_argument("--start-after")
    backtest_parser.add_argument("--start-before")

    args = parser.parse_args()
    if args.command == "map-sporttery":
        raw = capture_to_raw(read_json(args.capture))
        raw["capture_fingerprints"] = [_file_fingerprint(args.capture)]
        write_json(args.output, raw)
        return

    if args.command == "normalize":
        normalized = normalize_pair(
            merge_raw_files([_read_raw(path) for path in args.sporttery_raw]),
            merge_raw_files([_read_raw(path) for path in args.market_raw]),
            max_start_delta_minutes=args.max_start_delta_minutes,
            start_after=args.start_after,
            start_before=args.start_before,
            team_aliases=read_json(args.team_aliases) if args.team_aliases else None,
        )
        write_json(args.output, normalized)
        return

    if args.command == "analyze":
        report = analyze(
            read_json(args.normalized),
            ev_threshold=args.ev_threshold,
            combo_ev_threshold=args.combo_ev_threshold,
            combo_sizes=tuple(args.combo_size or [2]),
            max_source_delta_minutes=args.max_source_delta_minutes,
            max_data_age_minutes=args.max_data_age_minutes,
        )
        write_json(args.json_output, report)
        md_path = Path(args.md_output)
        md_path.parent.mkdir(parents=True, exist_ok=True)
        md_path.write_text(render_markdown(report), encoding="utf-8")
        return

    if args.command == "backtest":
        report = backtest(
            args.reports_dir,
            args.results,
            rerun_dir=args.rerun_dir,
            team_aliases=read_json(args.team_aliases) if args.team_aliases else None,
            thresholds=tuple(args.thresholds),
            excluded_market_types=tuple(args.exclude_market_type),
            start_after=args.start_after,
            start_before=args.start_before,
        )
        write_json(args.json_output, report)
        md_path = Path(args.md_output)
        md_path.parent.mkdir(parents=True, exist_ok=True)
        md_path.write_text(render_backtest_markdown(report), encoding="utf-8")
        return



def _read_raw(path: str) -> dict[str, Any]:
    raw = dict(read_json(path))
    raw["input_fingerprints"] = [_file_fingerprint(path)]
    return raw


def _file_fingerprint(path: str) -> dict[str, str]:
    return {"path": path, "sha256": sha256(Path(path).read_bytes()).hexdigest()}


def _match_identity(match: dict[str, Any]) -> tuple:
    """返回比赛身份键，用于合并多份 raw 中同一场比赛的不同玩法市场。

    优先用 source_match_id（同源快照稳定 ID）；缺失时回退球队名+start_time 三元组。
    """
    source_id = match.get("source_match_id")
    if source_id:
        return ("id", str(source_id))
    return (
        "teams",
        str(match.get("home_team", "")),
        str(match.get("away_team", "")),
        str(match.get("start_time", "")),
    )


def merge_raw_files(raws: list[dict[str, Any]]) -> dict[str, Any]:
    """把多份同源 raw 快照合并成一份，供 normalize_pair 使用。

    had/hhad 与 ttg 在 Sporttery 不同页面，分页抓取后无需外部脚本即可直接传入。
    source 和 odds_format 必须在所有份中一致；fetched_at 取最早一份以保证时效校验保守。
    """
    if not raws:
        raise ValueError("at least one raw snapshot is required")
    if len(raws) == 1:
        return raws[0]

    first = raws[0]
    source = first.get("source")
    odds_format = first.get("odds_format")
    for raw in raws[1:]:
        if raw.get("source") != source:
            raise ValueError(f"cannot merge raws with different sources: {source} vs {raw.get('source')}")
        if raw.get("odds_format") != odds_format:
            raise ValueError(f"cannot merge raws with different odds_format: {odds_format} vs {raw.get('odds_format')}")

    # 按比赛身份合并 markets 进同一行，避免产生重复行触发 normalize_pair 的
    # used_market_indexes 锁死（复盘 2026-06-29 §3.3 / Gemini 报告 §3.1）。
    # 优先用 source_match_id（同源快照稳定 ID）；缺失时回退球队+start_time 三元组。
    merged_matches: list[dict[str, Any]] = []
    by_identity: dict[tuple, int] = {}
    for raw in raws:
        payload = raw.get("raw_payload", raw)
        matches = payload.get("matches")
        if not isinstance(matches, list):
            continue
        for match in matches:
            identity = _match_identity(match)
            if identity in by_identity:
                target = merged_matches[by_identity[identity]]
                target.setdefault("markets", []).extend(match.get("markets", []))
            else:
                by_identity[identity] = len(merged_matches)
                merged_matches.append(dict(match))

    # fetched_at 取最早一份，保证下游时效性校验保守
    fetched_values = [raw.get("fetched_at") for raw in raws if raw.get("fetched_at")]
    fetched_at = min(fetched_values) if fetched_values else first.get("fetched_at")

    merged: dict[str, Any] = dict(first)
    merged["fetched_at"] = fetched_at
    merged["input_fingerprints"] = [
        fingerprint
        for raw in raws
        for fingerprint in raw.get("input_fingerprints", [])
    ]
    merged["capture_fingerprints"] = [
        fingerprint
        for raw in raws
        for fingerprint in raw.get("capture_fingerprints", [])
    ]
    merged["raw_payload"] = {"matches": merged_matches}
    return merged


if __name__ == "__main__":
    main()
