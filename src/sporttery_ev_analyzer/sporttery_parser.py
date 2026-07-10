from __future__ import annotations

from datetime import datetime
from html.parser import HTMLParser
from typing import Any
from zoneinfo import ZoneInfo

from .io_utils import parse_iso_datetime


OUTCOMES = {
    "had": ("home", "draw", "away"),
    "hhad": ("home", "draw", "away"),
    "ttg": ("0", "1", "2", "3", "4", "5", "6", "7+"),
    "bqc": (
        "home_home", "home_draw", "home_away",
        "draw_home", "draw_draw", "draw_away",
        "away_home", "away_draw", "away_away",
    ),
}
ODDS_CLASSES = {"had": "hadOdds", "hhad": "hhadOdds", "ttg": "ttgOdds", "bqc": "hafuOdds"}


class _Node:
    def __init__(self, tag: str, attrs: list[tuple[str, str | None]]) -> None:
        self.tag = tag
        self.attrs = dict(attrs)
        self.children: list[_Node | str] = []


class _TreeParser(HTMLParser):
    def __init__(self) -> None:
        super().__init__()
        self.root = _Node("root", [])
        self.stack = [self.root]

    def handle_starttag(self, tag: str, attrs: list[tuple[str, str | None]]) -> None:
        node = _Node(tag, attrs)
        self.stack[-1].children.append(node)
        if tag not in {"br", "img", "input", "meta", "link"}:
            self.stack.append(node)

    def handle_endtag(self, tag: str) -> None:
        for index in range(len(self.stack) - 1, 0, -1):
            if self.stack[index].tag == tag:
                del self.stack[index:]
                return

    def handle_data(self, data: str) -> None:
        if data.strip():
            self.stack[-1].children.append(data.strip())


def capture_to_raw(capture: dict[str, Any]) -> dict[str, Any]:
    fetched_at = str(capture["fetched_at"])
    fetched = parse_iso_datetime(fetched_at).astimezone(ZoneInfo("Asia/Shanghai"))
    rows = capture.get("raw_payload", {}).get("rows")
    if not isinstance(rows, list):
        raise ValueError("Sporttery HTML capture must contain raw_payload.rows")
    matches = [match for html in rows if (match := _parse_row(str(html), fetched))]
    return {
        "source": "sporttery_browser",
        "url": capture.get("url"),
        "fetched_at": fetched_at,
        "notes": capture.get("notes"),
        "raw_payload": {"matches": matches},
    }


def _parse_row(html: str, fetched_at: datetime) -> dict[str, Any] | None:
    parser = _TreeParser()
    parser.feed(html)
    row = _find(parser.root, tag="tr")
    if row is None:
        return None
    cells = [child for child in row.children if isinstance(child, _Node) and child.tag == "td"]
    if len(cells) < 4:
        raise ValueError("Sporttery row has fewer than four cells")
    if str(cells[1].attrs.get("title") or _text(cells[1])) != "世界杯":
        return None
    date_parts = _text_parts(cells[2])
    if len(date_parts) != 2:
        raise ValueError(f"invalid Sporttery start time cell: {date_parts}")
    month = int(date_parts[0].split("-")[0])
    year = fetched_at.year + (1 if month < fetched_at.month - 6 else -1 if month > fetched_at.month + 6 else 0)
    start_time = f"{year:04d}-{date_parts[0]}T{date_parts[1]}:00+08:00"
    parse_iso_datetime(start_time)
    markets = []
    for market_type in OUTCOMES:
        container = _find(row, class_name=ODDS_CLASSES[market_type])
        if container is None:
            continue
        values = [_decimal(_text(node)) for node in _find_all(container, class_name="oddsItem")]
        if len(values) != len(OUTCOMES[market_type]) or any(value is None for value in values):
            continue
        handicap = ""
        if market_type == "hhad":
            handicap = _text(_find(row, class_name="hhadGL")).replace(" ", "")
        markets.append(
            {
                "market_type": market_type,
                "handicap": handicap,
                "odds": dict(zip(OUTCOMES[market_type], values)),
                "sale_status": "open",
            }
        )
    if not markets:
        return None
    source_match_id = str(row.attrs.get("id", "")).removeprefix("list_")
    home_team = _text(_find(row, class_name="vs-left-padding"))
    away_team = _text(_find(row, class_name="vs-right-padding"))
    if not source_match_id or not home_team or not away_team:
        raise ValueError("Sporttery row is missing match id or team names")
    return {
        "source_match_id": source_match_id,
        "home_team": home_team,
        "away_team": away_team,
        "start_time": start_time,
        "markets": markets,
    }


def _find(node: _Node, *, tag: str | None = None, class_name: str | None = None) -> _Node | None:
    return next(iter(_find_all(node, tag=tag, class_name=class_name)), None)


def _find_all(node: _Node, *, tag: str | None = None, class_name: str | None = None) -> list[_Node]:
    found = []
    for child in node.children:
        if not isinstance(child, _Node):
            continue
        classes = str(child.attrs.get("class") or "").split()
        if (tag is None or child.tag == tag) and (class_name is None or class_name in classes):
            found.append(child)
        found.extend(_find_all(child, tag=tag, class_name=class_name))
    return found


def _text(node: _Node | None) -> str:
    return "" if node is None else "".join(_text(child) if isinstance(child, _Node) else child for child in node.children).strip()


def _text_parts(node: _Node) -> list[str]:
    return [part for child in node.children for part in (_text(child) if isinstance(child, _Node) else child).split() if part]


def _decimal(value: str) -> float | None:
    try:
        odds = float(value)
    except ValueError:
        return None
    return odds if odds > 1 else None
