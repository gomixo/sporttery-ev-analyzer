import unittest

from sporttery_ev_analyzer.sporttery_parser import capture_to_raw


def _row(league="世界杯", odds=""):
    return f'''<tr id="list_2040466" class="listTr">
      <td>周五<br>098</td><td title="{league}" class="lname">{league}</td><td>07-11<br>03:00</td>
      <td class="vsTd"><span class="vs-left-padding">西班牙</span><span class="vs-right-padding">比利时</span></td>
      <td><div class="hhadGL">-1</div></td><td>{odds}</td>
    </tr>'''


def _capture(row):
    return {
        "url": "https://www.sporttery.cn/jc/jsq/",
        "fetched_at": "2026-07-10T12:00:00+00:00",
        "raw_payload": {"rows": [row]},
    }


class SportteryParserTests(unittest.TestCase):
    def test_maps_all_supported_market_groups_by_fixed_outcome_order(self):
        groups = (
            '<div class="hadOdds">' + ''.join(f'<span class="oddsItem">{v}</span>' for v in (1.46, 3.8, 5.5)) + '</div>'
            '<div class="hhadOdds">' + ''.join(f'<span class="oddsItem">{v}</span>' for v in (2.58, 3.2, 2.33)) + '</div>'
            '<div class="ttgOdds">' + ''.join(f'<span class="oddsItem">{v}</span>' for v in (14, 5.3, 3.65, 3.4, 4.9, 8.5, 16, 24)) + '</div>'
            '<div class="hafuOdds">' + ''.join(f'<span class="oddsItem">{v}</span>' for v in (2.35, 13.5, 26, 4.15, 6.7, 13, 14.5, 13.5, 9.5)) + '</div>'
        )

        match = capture_to_raw(_capture(_row(odds=groups)))["raw_payload"]["matches"][0]

        self.assertEqual(match["source_match_id"], "2040466")
        self.assertEqual(match["start_time"], "2026-07-11T03:00:00+08:00")
        self.assertEqual([market["market_type"] for market in match["markets"]], ["had", "hhad", "ttg", "bqc"])
        self.assertEqual(match["markets"][1]["handicap"], "-1")
        self.assertEqual(match["markets"][2]["odds"]["7+"], 24.0)
        self.assertEqual(match["markets"][3]["odds"]["draw_draw"], 6.7)

    def test_skips_non_world_cup_rows(self):
        self.assertEqual(capture_to_raw(_capture(_row(league="芬超")))["raw_payload"]["matches"], [])

    def test_does_not_emit_unavailable_market(self):
        odds = '<div class="hadOdds"><span class="oddsItem">--</span></div>'
        self.assertEqual(capture_to_raw(_capture(_row(odds=odds)))["raw_payload"]["matches"], [])


if __name__ == "__main__":
    unittest.main()
