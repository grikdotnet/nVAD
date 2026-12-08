import math
import unittest

from vad_eval import DEFAULT_GATES, evaluate_intervals, normalize_intervals


SAMPLE_RATE = 16_000
TOTAL_SAMPLES = 1_920_000
REFERENCE = [
    (0, 340_352),
    (355_520, 628_032),
    (666_816, 812_864),
    (817_600, 1_193_136),
    (1_193_136, 1_627_320),
    (1_627_320, 1_920_000),
]


class NormalizeIntervalsTest(unittest.TestCase):
    def test_sorts_clips_and_unions_touching_intervals(self):
        actual = normalize_intervals(
            [(20, 30), (-10, 10), (10, 20), (40, 100)], total_samples=50
        )
        self.assertEqual(actual, [(0, 30), (40, 50)])

    def test_rejects_non_finite_or_reversed_intervals(self):
        for bad in [[(math.nan, 1)], [(0, math.inf)], [(2, 1)]]:
            with self.subTest(bad=bad):
                with self.assertRaises(ValueError):
                    normalize_intervals(bad, total_samples=10)

    def test_touching_half_open_intervals_do_not_overlap(self):
        report = evaluate_intervals(
            predictions=[(0, 10)],
            references=[(10, 20)],
            total_samples=20,
            sample_rate=SAMPLE_RATE,
        )
        self.assertEqual(report["intersection_samples"], 0)


class EvaluateIntervalsTest(unittest.TestCase):
    def evaluate(self, predictions):
        return evaluate_intervals(
            predictions=predictions,
            references=REFERENCE,
            total_samples=TOTAL_SAMPLES,
            sample_rate=SAMPLE_RATE,
            gates=DEFAULT_GATES,
        )

    def test_exact_match_passes_with_unit_scores(self):
        report = self.evaluate(REFERENCE)
        self.assertTrue(report["passed"])
        self.assertEqual(report["precision"], 1.0)
        self.assertEqual(report["recall"], 1.0)
        self.assertEqual(report["f1"], 1.0)
        self.assertEqual(report["iou"], 1.0)

    def test_half_second_trim_still_passes(self):
        trimmed = [(start + 8_000, end - 8_000) for start, end in REFERENCE]
        self.assertTrue(self.evaluate(trimmed)["passed"])

    def test_fragmentation_order_and_duplicates_do_not_change_scores(self):
        fragmented = []
        for start, end in reversed(REFERENCE):
            mid = (start + end) // 2
            fragmented.extend([(mid, end), (start, mid), (start, mid)])
        report = self.evaluate(fragmented)
        self.assertTrue(report["passed"])
        self.assertEqual(report["f1"], 1.0)

    def test_always_speech_baseline_fails_precision_gate(self):
        report = self.evaluate([(0, TOTAL_SAMPLES)])
        self.assertAlmostEqual(report["precision"], 0.9694333333, places=8)
        self.assertFalse(report["passed"])
        self.assertTrue(any("precision" in reason for reason in report["fail_reasons"]))

    def test_missing_one_segment_fails_hit_and_coverage_gates(self):
        report = self.evaluate(REFERENCE[:-1])
        self.assertFalse(report["passed"])
        self.assertEqual(report["hit_count"], 5)
        self.assertEqual(report["per_segment"][-1]["coverage"], 0.0)

    def test_gap_only_predictions_have_zero_scores(self):
        report = self.evaluate([(628_032, 666_816)])
        self.assertEqual(report["precision"], 0.0)
        self.assertEqual(report["recall"], 0.0)
        self.assertEqual(report["f1"], 0.0)
        self.assertFalse(report["passed"])

    def test_large_endpoint_error_fails_boundary_gate(self):
        shifted = [(start + 24_001, end) for start, end in REFERENCE]
        report = self.evaluate(shifted)
        self.assertFalse(report["passed"])
        self.assertGreater(report["max_endpoint_error_seconds"], 1.5)

    def test_boundary_gate_can_be_informational(self):
        shifted = [(start + 24_001, end) for start, end in REFERENCE]
        gates = dict(DEFAULT_GATES)
        gates["max_endpoint_error_seconds"] = None
        report = evaluate_intervals(
            shifted,
            REFERENCE,
            total_samples=TOTAL_SAMPLES,
            sample_rate=SAMPLE_RATE,
            gates=gates,
        )
        self.assertTrue(report["passed"])

    def test_empty_predictions_are_well_defined_and_fail(self):
        report = self.evaluate([])
        self.assertEqual(report["precision"], 0.0)
        self.assertEqual(report["recall"], 0.0)
        self.assertEqual(report["f1"], 0.0)
        self.assertFalse(report["passed"])


if __name__ == "__main__":
    unittest.main()
