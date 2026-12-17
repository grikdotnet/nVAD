"""Tests of the real inference program build/firered_vad (src/firered_vad.cpp).

FIRERED_VAD_EXECUTABLE selects another build, e.g. the sanitizer build.

The tests run the program on small generated WAV files with the converted model
in model/. They are skipped when the program has not been built.
"""
import math
import os
from pathlib import Path
import random
import struct
import subprocess
import tempfile
import unittest
import wave

from firered_vad_ncnn.run import DEFAULT_EXECUTABLE

ROOT = Path(__file__).resolve().parents[1]
MODEL = ROOT / "model"
PARAM = MODEL / "firered_vad_non_stream.ncnn.param"
BIN = MODEL / "firered_vad_non_stream.ncnn.bin"
MEANS = MODEL / "cmvn_means.bin"
ISTD = MODEL / "cmvn_istd.bin"
EXECUTABLE = Path(os.environ.get("FIRERED_VAD_EXECUTABLE", DEFAULT_EXECUTABLE))


def write_wav(path, samples, sample_rate=16_000, channels=1):
    with wave.open(str(path), "wb") as wav:
        wav.setnchannels(channels)
        wav.setsampwidth(2)
        wav.setframerate(sample_rate)
        wav.writeframes(struct.pack("<{}h".format(len(samples)), *samples))


def frame_count(num_samples):
    return 1 + (num_samples - 400) // 160


@unittest.skipUnless(EXECUTABLE.is_file(),
                     "{} is missing; run scripts/setup.sh".format(EXECUTABLE))
class FireRedVadProgramTest(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.dir = Path(self.tmp.name)

    def tearDown(self):
        self.tmp.cleanup()

    def run_program(self, *args, param=PARAM, model=BIN, means=MEANS, istd=ISTD):
        cmd = [str(EXECUTABLE), str(param), str(model), str(means), str(istd)]
        cmd += [str(a) for a in args]
        return subprocess.run(cmd, capture_output=True, text=True, timeout=60)

    def wav(self, samples, name="audio.wav", **kwargs):
        path = self.dir / name
        write_wav(path, samples, **kwargs)
        return path

    def probabilities(self, result):
        self.assertEqual(result.returncode, 0, result.stderr)
        rows = [line.split("\t") for line in result.stdout.splitlines()]
        self.assertEqual([int(r[0]) for r in rows], list(range(len(rows))))
        return [float(r[1]) for r in rows]

    def test_prints_one_probability_per_frame(self):
        samples = [0] * 32_000
        probs = self.probabilities(
            self.run_program(self.wav(samples), "--probabilities-only"))
        self.assertEqual(len(probs), frame_count(len(samples)))
        for p in probs:
            self.assertTrue(0.0 <= p <= 1.0, p)

    def test_silence_is_not_speech(self):
        probs = self.probabilities(
            self.run_program(self.wav([0] * 32_000), "--probabilities-only"))
        self.assertLess(max(probs), 0.5)

    def test_output_is_deterministic(self):
        rng = random.Random(1)
        path = self.wav([rng.randint(-3000, 3000) for _ in range(16_000)])
        first = self.run_program(path, "--probabilities-only")
        second = self.run_program(path, "--probabilities-only")
        self.assertEqual(first.returncode, 0, first.stderr)
        self.assertEqual(first.stdout, second.stdout)

    def test_stereo_with_equal_channels_matches_mono(self):
        rng = random.Random(2)
        mono = [int(3000 * math.sin(i / 7.0)) + rng.randint(-500, 500)
                for i in range(16_000)]
        stereo = [s for s in mono for _ in range(2)]
        a = self.run_program(self.wav(mono, "mono.wav"), "--probabilities-only")
        b = self.run_program(self.wav(stereo, "stereo.wav", channels=2),
                             "--probabilities-only")
        self.assertEqual(self.probabilities(a), self.probabilities(b))

    def test_default_output_labels_frames(self):
        result = self.run_program(self.wav([0] * 1_000))
        self.assertEqual(result.returncode, 0, result.stderr)
        lines = result.stdout.splitlines()
        self.assertEqual(len(lines), frame_count(1_000))
        self.assertRegex(lines[0], r"^Frame +0: time=0\.000s, confidence=\S+, silence$")
        self.assertRegex(lines[1], r"^Frame +1: time=0\.010s, ")

    def test_warns_about_other_sample_rate(self):
        result = self.run_program(self.wav([0] * 8_000, sample_rate=8_000),
                                  "--probabilities-only")
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertIn("sample rate is 8000, expected 16000", result.stderr)

    def test_usage_without_arguments(self):
        result = subprocess.run([str(EXECUTABLE)], capture_output=True,
                                text=True, timeout=60)
        self.assertEqual(result.returncode, 1)
        self.assertIn("Usage:", result.stdout)

    def test_rejects_missing_wav(self):
        result = self.run_program(self.dir / "missing.wav")
        self.assertEqual(result.returncode, 1)
        self.assertIn("Failed to read wav", result.stderr)

    def test_rejects_audio_shorter_than_one_frame(self):
        result = self.run_program(self.wav([0] * 399))
        self.assertEqual(result.returncode, 1)
        self.assertIn("No frames computed", result.stderr)

    def test_rejects_missing_cmvn_means(self):
        result = self.run_program(self.wav([0] * 1_000), means=self.dir / "none.bin")
        self.assertEqual(result.returncode, 1)
        self.assertIn("Failed to load cmvn means", result.stderr)

    def test_rejects_missing_cmvn_istd(self):
        result = self.run_program(self.wav([0] * 1_000), istd=self.dir / "none.bin")
        self.assertEqual(result.returncode, 1)
        self.assertIn("Failed to load cmvn istd", result.stderr)

    def test_rejects_missing_model_param(self):
        result = self.run_program(self.wav([0] * 1_000), param=self.dir / "none.param")
        self.assertEqual(result.returncode, 1)
        self.assertIn("load_param failed", result.stderr)

    def test_rejects_missing_model_weights(self):
        result = self.run_program(self.wav([0] * 1_000), model=self.dir / "none.bin")
        self.assertEqual(result.returncode, 1)
        self.assertIn("load_model failed", result.stderr)


if __name__ == "__main__":
    unittest.main()
