import unittest
from inspect import signature

from sporttery_ev_analyzer.analysis import analyze, render_markdown


def _normalized():
    return {
        "generated_at": "2026-06-25T10:03:00+00:00",
        "inputs": {
            "sporttery": {"source": "sporttery", "fetched_at": "2026-06-25T10:00:00+00:00"},
            "market": {"source": "pinnacle", "fetched_at": "2026-06-25T10:02:00+00:00"},
        },
        "matches": [
            {
                "match_id": "M001",
                "home_team": "Alpha FC",
                "away_team": "Beta United",
                "start_time": "2026-06-25T12:00:00+00:00",
                "market_type": "1x2",
                "handicap": "",
                "matched_status": "matched",
                "match_confidence": 1.0,
                "sporttery": {"odds": {"home": 2.15, "draw": 3.2, "away": 3.1}},
                "market": {"odds": {"home": 1.9, "draw": 3.45, "away": 4.2}},
            },
            {
                "match_id": "M002",
                "home_team": "Gamma City",
                "away_team": "Delta Town",
                "start_time": "2026-06-25T13:00:00+00:00",
                "market_type": "1x2",
                "handicap": "",
                "matched_status": "matched",
                "match_confidence": 1.0,
                "sporttery": {"odds": {"home": 2.25, "draw": 3.25, "away": 3.4}},
                "market": {"odds": {"home": 1.95, "draw": 3.4, "away": 4.0}},
            },
        ],
        "schedule_window": {
            "start_after": "2026-06-25T00:00:00+08:00",
            "start_before": "2026-06-26T00:00:00+08:00",
            "sporttery_filtered": 1,
            "market_filtered": 2,
        },
        "unmatched": [],
    }


def _single_ev_row(match_id, home_team, ev):
    return {
        "match_id": match_id,
        "home_team": home_team,
        "away_team": "Away",
        "start_time": "2026-06-25T12:00:00+00:00",
        "market_type": "1x2",
        "handicap": "",
        "outcome": "home",
        "sporttery_odds": 2.0,
        "market_odds": 2.0,
        "fair_probability": 0.5,
        "single_ev": ev,
        "method_comparison": {
            "proportional": {"status": "ok", "fair_probability": 0.5, "single_ev": ev},
            "shin": {"status": "ok", "fair_probability": 0.5, "single_ev": ev},
            "power": {"status": "ok", "fair_probability": 0.5, "single_ev": ev},
        },
    }


class AnalysisTests(unittest.TestCase):
    def test_live_freshness_defaults_are_strict(self):
        parameters = signature(analyze).parameters
        self.assertEqual(parameters["max_source_delta_minutes"].default, 5)
        self.assertEqual(parameters["max_data_age_minutes"].default, 15)

    def test_analyze_builds_only_cross_match_positive_ev_combos(self):
        report = analyze(_normalized(), combo_ev_threshold=0.08, max_data_age_minutes=1000000)

        self.assertEqual(report["report_status"], "ok")
        self.assertTrue(all(item["single_ev"] > 0 for item in report["positive_single_ev"]))
        self.assertTrue(report["combo_candidates"])
        self.assertTrue(all(combo["legs"][0]["match_id"] != combo["legs"][1]["match_id"] for combo in report["combo_candidates"]))
        self.assertTrue(all(leg["single_ev"] > 0 for combo in report["combo_candidates"] for leg in combo["legs"]))
        first_combo = report["combo_candidates"][0]
        self.assertTrue(first_combo["independence_assumption"])
        self.assertNotIn("stake_ratio", first_combo)
        self.assertAlmostEqual(
            first_combo["combo_ev"],
            first_combo["combo_probability"] * first_combo["combo_odds"] - 1,
        )

    def test_analyze_can_build_three_leg_combos_with_multiplicative_ev(self):
        normalized = _normalized()
        normalized["matches"].append(
            {
                "match_id": "M003",
                "home_team": "Echo",
                "away_team": "Foxtrot",
                "start_time": "2026-06-25T14:00:00+00:00",
                "market_type": "1x2",
                "handicap": "",
                "matched_status": "matched",
                "match_confidence": 1.0,
                "sporttery": {"odds": {"home": 2.2, "draw": 3.2, "away": 3.3}},
                "market": {"odds": {"home": 1.9, "draw": 3.4, "away": 4.1}},
            }
        )

        report = analyze(normalized, combo_sizes=(3,), combo_ev_threshold=0.0, max_data_age_minutes=1000000)

        self.assertTrue(report["combo_candidates"])
        first_combo = report["combo_candidates"][0]
        self.assertEqual(first_combo["combo_size"], 3)
        self.assertEqual(len(first_combo["legs"]), 3)
        self.assertAlmostEqual(
            first_combo["combo_ev"],
            first_combo["combo_probability"] * first_combo["combo_odds"] - 1,
        )

    def test_combo_candidates_skip_same_event_even_with_different_match_ids(self):
        normalized = _normalized()
        normalized["matches"] = [
            {
                "match_id": "M001-1x2",
                "home_team": "Alpha FC",
                "away_team": "Beta United",
                "start_time": "2026-06-25T12:00:00+00:00",
                "market_type": "1x2",
                "handicap": "",
                "matched_status": "matched",
                "match_confidence": 1.0,
                "sporttery": {"odds": {"home": 2.4, "draw": 3.2, "away": 3.1}},
                "market": {"odds": {"home": 1.9, "draw": 3.45, "away": 4.2}},
            },
            {
                "match_id": "M001-hhad",
                "home_team": "Alpha FC",
                "away_team": "Beta United",
                "start_time": "2026-06-25T12:00:00+00:00",
                "market_type": "handicap_3way",
                "handicap": "-1",
                "matched_status": "matched",
                "match_confidence": 1.0,
                "sporttery": {"odds": {"home": 2.4, "draw": 3.2, "away": 3.1}},
                "market": {"odds": {"home": 1.9, "draw": 3.45, "away": 4.2}},
            },
        ]

        report = analyze(normalized, combo_ev_threshold=0.0, max_data_age_minutes=1000000)

        self.assertTrue(report["positive_single_ev"])
        self.assertEqual(report["combo_candidates"], [])

    def test_analyze_includes_advanced_method_comparison_without_changing_primary_fields(self):
        report = analyze(_normalized(), combo_ev_threshold=0.08, max_data_age_minutes=1000000)
        first = report["single_ev"][0]

        self.assertEqual(round(first["fair_probability"], 6), 0.499225)
        self.assertEqual(first["method_comparison"]["proportional"]["status"], "ok")
        self.assertEqual(first["method_comparison"]["shin"]["status"], "ok")
        self.assertEqual(first["method_comparison"]["power"]["status"], "ok")
        self.assertEqual(round(first["method_comparison"]["shin"]["fair_probability"], 6), 0.505907)
        self.assertEqual(round(first["method_comparison"]["power"]["fair_probability"], 6), 0.508442)

    def test_report_preserves_schedule_window_for_agent_handoff(self):
        report = analyze(_normalized(), max_data_age_minutes=1000000)
        markdown = render_markdown(report)

        self.assertEqual(report["schedule_window"]["sporttery_filtered"], 1)
        self.assertIn("## schedule_window", markdown)
        self.assertIn("start_after: 2026-06-25T00:00:00+08:00", markdown)
        self.assertIn("market_filtered: 2", markdown)

    def test_agent_summary_is_stable_for_handoff(self):
        report = analyze(_normalized(), combo_ev_threshold=0.08, max_data_age_minutes=1000000)
        markdown = render_markdown(report)

        summary = report["agent_summary"]
        self.assertEqual(summary["report_status"], "ok")
        self.assertEqual(report["analysis_completeness"], "complete")
        self.assertEqual(summary["analysis_completeness"], "complete")
        self.assertEqual(summary["single_ev_count"], len(report["single_ev"]))
        self.assertEqual(summary["positive_single_count"], len(report["positive_single_ev"]))
        self.assertEqual(summary["combo_count"], len(report["combo_candidates"]))
        self.assertEqual(summary["top_positive_single"]["single_ev"], max(item["single_ev"] for item in report["positive_single_ev"]))
        self.assertIn("## Agent 摘要", markdown)
        self.assertIn("最优单项", markdown)

    def test_analyze_blocks_when_source_time_delta_is_too_large(self):
        normalized = _normalized()
        normalized["inputs"]["market"]["fetched_at"] = "2026-06-25T14:30:00+00:00"

        report = analyze(normalized, max_source_delta_minutes=180, max_data_age_minutes=1000000)

        self.assertEqual(report["report_status"], "blocked")
        self.assertEqual(report["single_ev"], [])
        self.assertEqual(report["combo_candidates"], [])
        self.assertEqual(report["freshness"]["reason"], "source_time_delta_too_large")
        self.assertEqual(report["agent_summary"]["report_status"], "blocked")
        self.assertEqual(report["agent_summary"]["single_ev_count"], 0)
        self.assertTrue(report["agent_summary"]["review_required"])

    def test_single_positive_candidate_does_not_force_pairing(self):
        normalized = _normalized()
        normalized["matches"] = normalized["matches"][:1]

        report = analyze(normalized, max_data_age_minutes=1000000)

        self.assertTrue(report["positive_single_ev"])
        self.assertEqual(report["combo_candidates"], [])
        self.assertEqual(report["conclusion"], "无法配对，建议空仓")

    def test_negative_ev_threshold_does_not_admit_non_positive_combo_leg(self):
        normalized = _normalized()
        normalized["matches"][0]["sporttery"]["odds"]["home"] = 1.98

        report = analyze(
            normalized,
            ev_threshold=-0.05,
            combo_ev_threshold=0.0,
            max_data_age_minutes=1000000,
        )

        self.assertTrue(normalized["matches"][0]["match_id"] not in {item["match_id"] for item in report["positive_single_ev"]})
        self.assertEqual(report["combo_candidates"], [])

    def test_analyze_blocks_when_data_age_is_too_large(self):
        normalized = _normalized()

        report = analyze(normalized, max_data_age_minutes=1)

        self.assertEqual(report["report_status"], "blocked")
        self.assertEqual(report["single_ev"], [])
        self.assertEqual(report["combo_candidates"], [])
        self.assertEqual(report["freshness"]["reason"], "data_age_too_large")
        self.assertEqual(report["parameters"]["max_data_age_minutes"], 1)

    def test_analyze_blocks_when_source_fetched_at_is_in_future(self):
        normalized = _normalized()
        normalized["inputs"]["sporttery"]["fetched_at"] = "2999-06-25T10:00:00+00:00"
        normalized["inputs"]["market"]["fetched_at"] = "2999-06-25T10:01:00+00:00"

        report = analyze(normalized, max_data_age_minutes=1000000)

        self.assertEqual(report["report_status"], "blocked")
        self.assertEqual(report["single_ev"], [])
        self.assertEqual(report["combo_candidates"], [])
        self.assertEqual(report["freshness"]["reason"], "source_fetched_at_in_future")

    def test_analyze_skips_snapshot_at_or_after_kickoff(self):
        normalized = _normalized()
        normalized["matches"][0]["start_time"] = "2026-06-25T10:01:00+00:00"
        normalized["matches"] = normalized["matches"][:1]

        report = analyze(normalized, max_data_age_minutes=1000000)

        self.assertEqual(report["report_status"], "blocked")
        self.assertEqual(report["skipped"][0]["reason"], "snapshot_at_or_after_kickoff")

    def test_analyze_skips_closed_sporttery_market(self):
        normalized = _normalized()
        normalized["matches"][0]["sporttery"]["sale_status"] = "closed"
        normalized["matches"] = normalized["matches"][:1]

        report = analyze(normalized, max_data_age_minutes=1000000)

        self.assertEqual(report["report_status"], "blocked")
        self.assertEqual(report["skipped"][0]["reason"], "sporttery_market_not_on_sale: closed")

    def test_invalid_odds_are_reported_as_data_quality_warnings(self):
        normalized = _normalized()
        normalized["matches"] = [
            {
                "match_id": "M003",
                "home_team": "Korea Republic",
                "away_team": "Japan",
                "start_time": "2026-06-25T12:00:00+00:00",
                "market_type": "1x2",
                "handicap": "",
                "matched_status": "matched",
                "match_confidence": 1.0,
                "sporttery": {"odds": {"home": "-", "draw": 3.0, "away": 3.5}},
                "market": {"odds": {"home": 1.9, "draw": 3.2, "away": 4.0}},
            },
            {
                "match_id": "M004",
                "home_team": "Brazil",
                "away_team": "Germany",
                "start_time": "2026-06-25T13:00:00+00:00",
                "market_type": "1x2",
                "handicap": "",
                "matched_status": "matched",
                "match_confidence": 1.0,
                "sporttery": {"odds": {"home": 0, "draw": 3.0, "away": 3.5}},
                "market": {"odds": {"home": 1.9, "draw": 3.2, "away": 4.0}},
            },
        ]

        report = analyze(normalized, max_data_age_minutes=1000000)
        markdown = render_markdown(report)

        self.assertEqual(report["report_status"], "blocked")
        self.assertEqual(report["combo_candidates"], [])
        self.assertEqual(report["single_ev"], [])
        self.assertEqual(len(report["skipped"]), 2)
        self.assertEqual(len(report["data_quality_warnings"]), 2)
        self.assertEqual(report["review_summary"]["skipped_reason_counts"]["could not convert string to float: '-'"], 1)
        self.assertIn("skipped_reason_counts:", markdown)
        self.assertIn("数据质量警告", markdown)
        self.assertEqual(report["conclusion"], "没有可计算的 EV 明细，停止分析，建议空仓并人工复核。")

    def test_non_pinnacle_market_source_blocks_report(self):
        normalized = _normalized()
        normalized["inputs"]["market"]["source"] = "polymarket"

        report = analyze(normalized, max_data_age_minutes=1000000)
        markdown = render_markdown(report)

        self.assertEqual(report["report_status"], "blocked")
        self.assertEqual(report["single_ev"], [])
        self.assertFalse(report["source_validation"]["is_usable"])
        self.assertIn("market source must be one of", markdown)

    def test_non_official_sporttery_source_blocks_report(self):
        normalized = _normalized()
        normalized["inputs"]["sporttery"]["source"] = "500"

        report = analyze(normalized, max_data_age_minutes=1000000)

        self.assertEqual(report["report_status"], "blocked")
        self.assertEqual(report["combo_candidates"], [])
        self.assertFalse(report["source_validation"]["is_usable"])

    def test_analyze_does_not_trust_forged_source_validation(self):
        normalized = _normalized()
        normalized["inputs"]["market"]["source"] = "polymarket"
        normalized["source_validation"] = {"is_usable": True, "errors": []}

        report = analyze(normalized, max_data_age_minutes=1000000)

        self.assertEqual(report["report_status"], "blocked")
        self.assertFalse(report["source_validation"]["is_usable"])
        self.assertTrue(report["source_validation"]["errors"])

    def test_analyze_blocks_when_no_matches_are_calculable(self):
        normalized = _normalized()
        normalized["matches"] = []
        normalized["snapshot_integrity"] = {
            "is_usable": True,
            "is_complete": False,
            "errors": [],
            "warnings": [{
                "reason": "pinnacle_market_type_unavailable",
                "sporttery_market_type": "bqc",
                "required_pinnacle_market_type": "half_time_full_time",
            }],
        }

        report = analyze(normalized, max_data_age_minutes=1000000)

        self.assertEqual(report["report_status"], "blocked")
        self.assertIsNone(report["analysis_completeness"])
        self.assertEqual(report["conclusion"], "没有可计算的匹配赛事，停止分析，建议空仓并人工复核。")

    def test_markdown_outputs_all_ev_rows_not_only_positive_rows(self):
        report = analyze(_normalized(), max_data_age_minutes=1000000)
        markdown = render_markdown(report)

        self.assertIn("全部 EV 对比明细", markdown)
        self.assertIn("Beta United", markdown)
        self.assertIn("-12.02%", markdown)

    def test_markdown_outputs_ev_as_percent(self):
        report = analyze(_normalized(), max_data_age_minutes=1000000)
        markdown = render_markdown(report)

        self.assertIn("7.33%", markdown)
        self.assertNotIn("0.0733", markdown)

    def test_markdown_outputs_three_margin_methods_and_primary_label(self):
        report = analyze(_normalized(), max_data_age_minutes=1000000)
        markdown = render_markdown(report)

        self.assertIn("Pinnacle比例去水隐含概率", markdown)
        self.assertIn("Pinnacle Shin隐含概率", markdown)
        self.assertIn("Pinnacle指数隐含概率", markdown)
        self.assertIn("正 EV 单项（主算法：比例去水）", markdown)
        self.assertIn("串关候选（主算法：比例去水）", markdown)

    def test_markdown_splits_primary_and_auxiliary_margin_tables(self):
        report = analyze(_normalized(), max_data_age_minutes=1000000)
        markdown = render_markdown(report)
        primary, auxiliary = markdown.split("## 辅助去水方法对比（Shin / 指数）")

        self.assertIn("| 比赛 | 玩法 | 盘口 | 选项 | 竞彩赔率 | Pinnacle赔率 | Pinnacle比例去水隐含概率 | 比例EV |", primary)
        self.assertNotIn("Shin隐含概率", primary)
        self.assertNotIn("指数概率", primary)
        self.assertIn("Pinnacle Shin隐含概率", auxiliary)
        self.assertIn("指数EV", auxiliary)

    def test_markdown_ev_markers_keep_input_order_and_skip_deep_negative_marker(self):
        report = {
            "report_status": "ok",
            "generated_at": "2026-06-25T10:03:00+00:00",
            "conclusion": "demo",
            "source_validation": {"is_usable": True, "errors": []},
            "snapshot_integrity": {"is_usable": True, "errors": [], "market_type_counts": {}},
            "freshness": {},
            "single_ev": [
                _single_ev_row("M1", "First", 0.01),
                _single_ev_row("M2", "Second", -0.01),
                _single_ev_row("M3", "Third", -0.03),
                _single_ev_row("M4", "Fourth", -0.06),
            ],
            "positive_single_ev": [],
            "combo_candidates": [],
            "unmatched": [],
            "skipped": [],
            "data_quality_warnings": [],
            "risks": [],
        }

        markdown = render_markdown(report)

        self.assertLess(markdown.index("First vs Away"), markdown.index("Second vs Away"))
        self.assertLess(markdown.index("Second vs Away"), markdown.index("Third vs Away"))
        self.assertLess(markdown.index("Third vs Away"), markdown.index("Fourth vs Away"))
        self.assertIn("🟢 **1.00%**", markdown)
        self.assertIn("🟡 -1.00%", markdown)
        self.assertIn("🟠 -3.00%", markdown)
        self.assertIn("| Fourth vs Away | 1x2 |  | home | 2.000 | 2.000 | 50.00% | -6.00% |", markdown)

    def test_markdown_outputs_freshness_times_in_beijing_and_omits_row_times(self):
        report = analyze(_normalized(), max_data_age_minutes=1000000)
        markdown = render_markdown(report)

        self.assertIn("竞彩数据抓取时间：2026-06-25 18:00:00 北京时间", markdown)
        self.assertIn("Pinnacle 数据抓取时间：2026-06-25 18:02:00 北京时间", markdown)
        self.assertIn("Pinnacle 不提供独立发布时间", markdown)
        self.assertNotIn("竞彩赔率时间", markdown)
        self.assertNotIn("Pinnacle时间", markdown)

    def test_advanced_method_failure_does_not_block_primary_report(self):
        normalized = _normalized()
        normalized["matches"] = [
            {
                "match_id": "M005",
                "home_team": "Even A",
                "away_team": "Even B",
                "start_time": "2026-06-25T12:00:00+00:00",
                "market_type": "1x2",
                "handicap": "",
                "matched_status": "matched",
                "match_confidence": 1.0,
                "sporttery": {"odds": {"home": 2.9, "draw": 2.9, "away": 2.9}},
                "market": {"odds": {"home": 3.0, "draw": 3.0, "away": 3.0}},
            }
        ]

        report = analyze(normalized, max_data_age_minutes=1000000)
        markdown = render_markdown(report)

        self.assertEqual(report["report_status"], "ok")
        self.assertEqual(report["single_ev"][0]["method_comparison"]["shin"]["status"], "failed")
        self.assertIn("shin margin removal failed", report["data_quality_warnings"][0]["reason"])
        self.assertIn("N/A", markdown)

    def test_partial_total_goals_uses_full_market_but_outputs_only_sporttery_outcomes(self):
        normalized = _normalized()
        normalized["matches"] = [
            {
                "match_id": "M006",
                "source_match_ids": {"sporttery": "S006", "market": "P006"},
                "home_team": "Total",
                "away_team": "Goals",
                "start_time": "2026-06-25T12:00:00+00:00",
                "market_type": "total_goals",
                "handicap": "",
                "partial_market_reason": "total_goals_tail_not_equivalent",
                "matched_status": "matched",
                "match_confidence": 1.0,
                "sporttery": {"odds": {"0": 8.0, "1": 4.0}},
                "market": {"odds": {"0": 8.0, "1": 4.0, "2+": 2.0}},
            }
        ]
        normalized["unmatched"] = [
            {
                "reason": "total_goals_tail_not_equivalent",
                "match": {"source_match_id": "S006"},
                "market": {"odds": {"0": 8.0, "1": 4.0, "7+": 20.0}},
            }
        ]

        report = analyze(normalized, max_data_age_minutes=1000000)
        markdown = render_markdown(report)

        self.assertEqual(report["report_status"], "ok")
        self.assertEqual(report["analysis_completeness"], "partial")
        self.assertEqual([item["outcome"] for item in report["single_ev"]], ["0", "1"])
        self.assertTrue(all(item["partial_market_reason"] == "total_goals_tail_not_equivalent" for item in report["single_ev"]))
        self.assertEqual(round(sum(item["fair_probability"] for item in report["single_ev"]), 6), 0.428571)
        detail = report["agent_summary"]["manual_review_details"][0]
        self.assertIn("Sporttery=0@8.0,1@4.0,7+@20.0", detail)
        self.assertIn("Pinnacle=0@8.0,1@4.0,2+@2.0", detail)
        self.assertIn("calculated=0,1", detail)
        self.assertIn("skipped=2+,7+", detail)
        self.assertIn("人工复核明细：Total vs Goals total_goals tail mismatch", markdown)

    def test_legacy_missing_market_integrity_becomes_partial_report(self):
        normalized = _normalized()
        normalized["snapshot_integrity"] = {
            "is_usable": False,
            "errors": ["market_snapshot_incomplete: sporttery has hhad but Pinnacle has no european_handicap"],
            "market_type_counts": {"1x2": 6},
            "sporttery_market_type_counts": {"had": 4, "hhad": 6, "ttg": 6},
        }

        report = analyze(normalized, max_data_age_minutes=1000000)
        markdown = render_markdown(report)

        self.assertEqual(report["report_status"], "ok")
        self.assertEqual(report["analysis_completeness"], "partial")
        self.assertTrue(report["single_ev"])
        self.assertEqual(report["snapshot_integrity"]["errors"], [])
        self.assertEqual(report["snapshot_integrity"]["warnings"][0]["sporttery_market_type"], "hhad")
        self.assertEqual(report["agent_summary"]["analysis_completeness"], "partial")
        self.assertTrue(report["agent_summary"]["review_required"])
        self.assertIn("pinnacle_market_type_unavailable=1", report["agent_summary"]["manual_review_reasons"])
        self.assertIn("分析完整性：partial", markdown)
        self.assertIn("可用于已匹配玩法：True", markdown)
        self.assertIn("Pinnacle 玩法计数：1x2=6", markdown)

    def test_hard_snapshot_integrity_error_still_blocks_report(self):
        normalized = _normalized()
        normalized["snapshot_integrity"] = {
            "is_usable": False,
            "is_complete": False,
            "errors": ["snapshot_schema_invalid"],
            "warnings": [],
        }

        report = analyze(normalized, max_data_age_minutes=1000000)

        self.assertEqual(report["report_status"], "blocked")
        self.assertIsNone(report["analysis_completeness"])
        self.assertEqual(report["single_ev"], [])
        self.assertEqual(report["snapshot_integrity"]["errors"], ["snapshot_schema_invalid"])

    def test_missing_half_full_keeps_matched_1x2_rows(self):
        normalized = _normalized()
        normalized["snapshot_integrity"] = {
            "is_usable": True,
            "is_complete": False,
            "errors": [],
            "warnings": [{
                "reason": "pinnacle_market_type_unavailable",
                "sporttery_market_type": "bqc",
                "required_pinnacle_market_type": "half_time_full_time",
                "message": "Sporttery has bqc but Pinnacle has no half_time_full_time",
            }],
        }
        normalized["unmatched"] = [{"reason": "no_equivalent_market", "market": {"market_type": "bqc"}}]

        report = analyze(normalized, max_data_age_minutes=1000000)

        self.assertEqual(report["report_status"], "ok")
        self.assertEqual(report["analysis_completeness"], "partial")
        self.assertEqual({row["market_type"] for row in report["single_ev"]}, {"1x2"})
        self.assertEqual(report["review_summary"]["snapshot_warning_counts"], {"pinnacle_market_type_unavailable": 1})
        self.assertIn(
            "missing market: Sporttery bqc requires Pinnacle half_time_full_time",
            report["agent_summary"]["manual_review_details"],
        )
        self.assertNotIn("half_full", {row["market_type"] for row in report["single_ev"]})


    def test_total_goals_tail_warning_does_not_block_other_markets(self):
        normalized = _normalized()
        normalized["matches"] = []
        for match_index, match_id in enumerate(("M001", "M002", "M003")):
            for market_type, handicap in (("1x2", ""), ("handicap_3way", "-1")):
                normalized["matches"].append(
                    {
                        "match_id": f"{match_id}-{market_type}",
                        "home_team": f"Home {match_index}",
                        "away_team": f"Away {match_index}",
                        "start_time": "2026-06-25T12:00:00+00:00",
                        "market_type": market_type,
                        "handicap": handicap,
                        "matched_status": "matched",
                        "match_confidence": 1.0,
                        "sporttery": {"odds": {"home": 2.15, "draw": 3.2, "away": 3.1}},
                        "market": {"odds": {"home": 1.9, "draw": 3.45, "away": 4.2}},
                    }
                )
        normalized["snapshot_integrity"] = {
            "is_usable": True,
            "errors": [],
            "market_type_counts": {"1x2": 3, "european_handicap": 3, "exact_total_goals": 3},
            "sporttery_market_type_counts": {"had": 3, "hhad": 3, "ttg": 3},
        }
        normalized["unmatched"] = [{"reason": "total_goals_tail_not_equivalent"} for _ in range(3)]

        report = analyze(normalized, max_data_age_minutes=1000000)

        self.assertEqual(report["report_status"], "ok")
        self.assertEqual(report["analysis_completeness"], "partial")
        self.assertEqual(len(report["single_ev"]), 18)
        self.assertEqual({item["market_type"] for item in report["single_ev"]}, {"1x2", "handicap_3way"})
        self.assertEqual(len(report["unmatched"]), 3)
        self.assertEqual(report["review_summary"]["unmatched_reason_counts"]["total_goals_tail_not_equivalent"], 3)
        self.assertIn("total_goals_tail_not_equivalent=3", report["agent_summary"]["manual_review_reasons"])
        self.assertIn("人工复核原因：total_goals_tail_not_equivalent=3", render_markdown(report))


if __name__ == "__main__":
    unittest.main()
