import unittest
from pathlib import Path

from sporttery_ev_analyzer.analysis import analyze
from sporttery_ev_analyzer.io_utils import read_json
from sporttery_ev_analyzer.normalization import normalize_pair


class EndToEndFixtureTests(unittest.TestCase):
    def test_fixtures_normalize_and_analyze(self):
        fixtures = Path(__file__).parent / "fixtures"
        normalized = normalize_pair(
            read_json(fixtures / "sporttery_official_three_markets_fixture.json"),
            read_json(fixtures / "pinnacle_three_markets_fixture.json"),
        )

        report = analyze(normalized, max_data_age_minutes=1_000_000)

        self.assertEqual(report["report_status"], "ok")
        self.assertEqual({row["market_type"] for row in report["single_ev"]}, {"1x2", "handicap_3way", "total_goals"})
        self.assertEqual(len(report["single_ev"]), 10)
        self.assertTrue(all("pinnacle_implied_probability" in row for row in report["single_ev"]))


if __name__ == "__main__":
    unittest.main()
