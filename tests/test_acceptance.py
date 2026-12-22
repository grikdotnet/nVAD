"""Acceptance test: segment sample/prepared.wav and compare with the references.

The manifest is a padded, merged segmentation envelope built from the AMI human
annotation, not raw frame-level VAD truth, and it splits continuous speech at
1:14.57 and 1:41.71. The test therefore checks two views:

- planned segments (raw segments passed through the manifest's planner:
  30 s maximum, 2 s merge gap, 0.5 s padding) against sample/manifest.json;
- raw FireRedVAD segments for endpoint agreement against
  tests/data/prepared_segments.json: the raw segments of this program with the
  default gain, checked by listening. If the defaults or the model change, make
  that file again and check it by listening.

The limits are in ACCEPTANCE_GATES below. They are close to the measured result
and leave a small margin for floating-point differences between platforms.

The test is skipped when the sample or the inference program is missing.
Run scripts/fetch_sample.sh and scripts/setup.sh first.
"""

import json
import os
from pathlib import Path
import sys
import unittest

from nvad.run import DEFAULT_EXECUTABLE, detect_speech
from segment_planner import plan_segments
from vad_eval import evaluate_intervals


ROOT = Path(__file__).resolve().parents[1]
WAV = ROOT / "sample" / "prepared.wav"
MANIFEST = ROOT / "sample" / "manifest.json"
RAW_REFERENCE = ROOT / "tests" / "data" / "prepared_segments.json"
# NVAD_EXECUTABLE selects another build, e.g. the sanitizer build.
EXECUTABLE = Path(os.environ.get("NVAD_EXECUTABLE", DEFAULT_EXECUTABLE))
# Measured: 0.9973, 0.9879, 0.9926, 0.9144, 0.9634, 0.000 s.
ACCEPTANCE_GATES = {
    "precision": 0.995,
    "recall": 0.98,
    "f1": 0.99,
    "silence_recall": 0.85,
    "min_segment_coverage": 0.95,
    "max_endpoint_error_seconds": 0.10,
}


@unittest.skipUnless(WAV.is_file() and MANIFEST.is_file(),
                     "sample/ is missing; run scripts/fetch_sample.sh")
@unittest.skipUnless(EXECUTABLE.is_file(),
                     "{} is missing; run scripts/setup.sh".format(EXECUTABLE))
class SampleManifestAcceptanceTest(unittest.TestCase):
    def test_segments_match_manifest(self):
        with MANIFEST.open() as handle:
            manifest = json.load(handle)
        sample_rate = manifest["audio"]["sample_rate_hz"]
        total_samples = manifest["audio"]["total_samples"]
        references = [(s["start_sample"], s["end_sample"]) for s in manifest["segments"]]

        with RAW_REFERENCE.open() as handle:
            raw_references = [(s["start_sample"], s["end_sample"])
                              for s in json.load(handle)["segments"]]

        segments = detect_speech(WAV, executable=EXECUTABLE)
        raw = [(round(start * sample_rate), round(end * sample_rate)) for start, end in segments]

        raw_comparison = evaluate_intervals(
            raw, raw_references, total_samples=total_samples, sample_rate=sample_rate)
        planned = plan_segments(
            raw,
            total_samples=total_samples,
            max_segment_samples=30 * sample_rate,
            merge_gap_samples=2 * sample_rate,
            padding_samples=sample_rate // 2,
        )
        planned_gates = dict(ACCEPTANCE_GATES, max_endpoint_error_seconds=None)
        planned_comparison = evaluate_intervals(
            planned, references, total_samples=total_samples,
            sample_rate=sample_rate, gates=planned_gates)

        failures = list(planned_comparison["fail_reasons"])
        boundary_limit = ACCEPTANCE_GATES["max_endpoint_error_seconds"]
        if raw_comparison["max_endpoint_error_seconds"] > boundary_limit:
            failures.append("raw_max_endpoint_error_seconds {:.3f} > {:.3f}".format(
                raw_comparison["max_endpoint_error_seconds"], boundary_limit))

        summary = (
            "segments={} precision={:.4f} recall={:.4f} f1={:.4f} "
            "silence_recall={:.4f} min_coverage={:.4f} raw_max_endpoint_error={:.3f}s"
        ).format(
            len(segments),
            planned_comparison["precision"],
            planned_comparison["recall"],
            planned_comparison["f1"],
            planned_comparison["silence_recall"],
            planned_comparison["min_segment_coverage"],
            raw_comparison["max_endpoint_error_seconds"],
        )
        sys.stderr.write("\n  " + summary + "\n")
        self.assertEqual(failures, [], summary)


if __name__ == "__main__":
    unittest.main()
