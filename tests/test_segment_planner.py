import unittest

from segment_planner import plan_segments


class SegmentPlannerTest(unittest.TestCase):
    def test_reproduces_documented_manifest_from_human_activity(self):
        activity = [
            (2_304, 296_192),
            (297_472, 332_352),
            (363_520, 488_448),
            (502_528, 620_032),
            (674_816, 804_864),
            (825_600, 1_186_048),
            (1_200_224, 1_528_576),
            (1_545_472, 1_626_112),
            (1_628_528, 1_920_000),
        ]
        expected = [
            (0, 340_352),
            (355_520, 628_032),
            (666_816, 812_864),
            (817_600, 1_193_136),
            (1_193_136, 1_627_320),
            (1_627_320, 1_920_000),
        ]
        self.assertEqual(
            plan_segments(
                activity,
                total_samples=1_920_000,
                max_segment_samples=480_000,
                merge_gap_samples=32_000,
                padding_samples=8_000,
            ),
            expected,
        )

    def test_padding_shares_a_short_boundary_gap(self):
        self.assertEqual(
            plan_segments(
                [(100, 200), (210, 300)],
                total_samples=400,
                max_segment_samples=150,
                merge_gap_samples=20,
                padding_samples=20,
            ),
            [(80, 205), (205, 320)],
        )


if __name__ == "__main__":
    unittest.main()
