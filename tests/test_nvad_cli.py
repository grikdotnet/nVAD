"""Tests of the real inference program build/nvad (src/cli.rs).

NVAD_EXECUTABLE selects another build, e.g. target/debug/nvad.

The tests run the program on small generated WAV files; the model is embedded
in the program. They are skipped when the program has not been built.
"""
import csv
import io
import math
import os
from pathlib import Path
import random
import shutil
import struct
import subprocess
import tempfile
import unittest
import wave

from nvad.run import DEFAULT_EXECUTABLE, detect_speech

ROOT = Path(__file__).resolve().parents[1]
SAMPLE = ROOT / "sample" / "prepared.wav"
EXECUTABLE = Path(os.environ.get("NVAD_EXECUTABLE", DEFAULT_EXECUTABLE))


def write_wav(path, samples, sample_rate=16_000, channels=1):
    with wave.open(str(path), "wb") as wav:
        wav.setnchannels(channels)
        wav.setsampwidth(2)
        wav.setframerate(sample_rate)
        wav.writeframes(struct.pack("<{}h".format(len(samples)), *samples))


def write_raw_wav(path, encoding, bits, channels, data, sample_rate=16_000):
    """Write a WAV file with any format code; 0xFFFE wraps PCM in WAVE_FORMAT_EXTENSIBLE."""
    block = channels * bits // 8
    fmt = struct.pack("<HHIIHH", encoding, channels, sample_rate, sample_rate * block, block, bits)
    if encoding == 0xFFFE:
        guid_tail = b"\x00\x00\x00\x00\x10\x00\x80\x00\x00\xaa\x00\x38\x9b\x71"
        fmt += struct.pack("<HHIH", 22, bits, 0, 1) + guid_tail
    path.write_bytes(b"RIFF" + struct.pack("<I", 4 + 8 + len(fmt) + 8 + len(data)) + b"WAVE"
                     + b"fmt " + struct.pack("<I", len(fmt)) + fmt
                     + b"data" + struct.pack("<I", len(data)) + data)


def tone_samples(level_dbfs, seconds, freq=440.0, start=0):
    """Sine samples whose RMS level is level_dbfs (None = zeros)."""
    count = int(round(seconds * 16_000))
    if level_dbfs is None:
        return [0] * count
    amplitude = 32768 * 10 ** (level_dbfs / 20) * math.sqrt(2)
    return [int(round(amplitude * math.sin(2 * math.pi * freq * (start + i) / 16_000)))
            for i in range(count)]


def tone_wav(path, level_dbfs, seconds):
    """Write a sine WAV file at the given RMS level (dBFS)."""
    write_wav(path, tone_samples(level_dbfs, seconds))
    return path


def segments_wav(path, segments):
    """Write a WAV file from [(level_dbfs or None, seconds), ...]; None = zeros."""
    samples = []
    for level, seconds in segments:
        samples += tone_samples(level, seconds, start=len(samples))
    write_wav(path, samples)
    return path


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

    def run_program(self, *args):
        cmd = [str(EXECUTABLE)] + [str(a) for a in args]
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

    def test_default_output_is_csv(self):
        result = self.run_program(self.wav([0] * 20_000))
        self.assertEqual(result.returncode, 0, result.stderr)
        rows = list(csv.reader(io.StringIO(result.stdout)))
        self.assertEqual(rows[0], ["frame", "time_s", "probability", "speech"])
        self.assertEqual(len(rows) - 1, frame_count(20_000))
        for index, row in enumerate(rows[1:]):
            self.assertEqual(int(row[0]), index)
            self.assertEqual(row[1], "{}.{:03d}".format(index * 10 // 1000, index * 10 % 1000))
            self.assertTrue(0.0 <= float(row[2]) <= 1.0)
            self.assertIn(row[3], ("0", "1"))

    def test_rejects_other_sample_rate(self):
        path = self.wav([0] * 8_000, sample_rate=8_000)
        result = self.run_program(path, "--probabilities-only")
        self.assertEqual(result.returncode, 1)
        self.assertEqual(result.stdout, "")
        self.assertEqual(result.stderr,
                         "error: {}: sample rate is 8000 Hz, expected 16000 Hz\n".format(path))

    def test_detect_speech_accepts_program_encodings(self):
        # 1 s of stereo noise in each encoding the program reads.
        rng = random.Random(3)
        noise = [rng.uniform(-0.1, 0.1) for _ in range(2 * 16_000)]
        encodings = {
            "pcm8": (1, 8, bytes(int(128 + 127 * v) for v in noise)),
            "float32": (3, 32, struct.pack("<{}f".format(len(noise)), *noise)),
            "extensible": (0xFFFE, 16, struct.pack(
                "<{}h".format(len(noise)), *(int(32767 * v) for v in noise))),
        }
        for name, (encoding, bits, data) in encodings.items():
            with self.subTest(encoding=name):
                path = self.dir / (name + ".wav")
                write_raw_wav(path, encoding, bits, 2, data)
                detect_speech(path, executable=EXECUTABLE)

    def test_rejects_missing_wav(self):
        missing = self.dir / "missing.wav"
        result = self.run_program(missing)
        self.assertEqual(result.returncode, 1)
        self.assertEqual(result.stdout, "")
        self.assertEqual(result.stderr, "error: {}: file not found\n".format(missing))

    def test_runs_from_empty_directory(self):
        wav = self.wav([0] * 8_000)
        alone = self.dir / "alone"
        alone.mkdir()
        binary = alone / "nvad"
        shutil.copy(EXECUTABLE, binary)
        expected = self.run_program(wav, "--probabilities-only")
        result = subprocess.run([str(binary), str(wav), "--probabilities-only"],
                                capture_output=True, text=True, timeout=60, cwd=alone)
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertEqual(result.stdout, expected.stdout)

    def test_closed_output_pipe_is_not_an_error(self):
        wav = self.wav([0] * 32_000)
        for args in ([wav], [wav, "--probabilities-only"], ["--help"]):
            with self.subTest(args=args):
                reader, writer = os.pipe()
                os.close(reader)
                try:
                    result = subprocess.run([str(EXECUTABLE)] + [str(a) for a in args],
                                            stdout=writer, stderr=subprocess.PIPE, timeout=60)
                finally:
                    os.close(writer)
                self.assertEqual(result.stderr, b"")
                self.assertEqual(result.returncode, 0)

    def test_rejects_audio_shorter_than_one_frame(self):
        result = self.run_program(self.wav([0] * 399))
        self.assertEqual(result.returncode, 1)
        self.assertIn("No frames computed", result.stderr)


@unittest.skipUnless(EXECUTABLE.is_file(),
                     "{} is missing; run scripts/setup.sh".format(EXECUTABLE))
class GainOptionsTest(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.dir = Path(self.tmp.name)
        self.wav = tone_wav(self.dir / "tone.wav", -40, 1)

    def tearDown(self):
        self.tmp.cleanup()

    def run_program(self, *args):
        cmd = [str(EXECUTABLE)] + [str(a) for a in args]
        return subprocess.run(cmd, capture_output=True, text=True, timeout=60)

    def test_options_in_any_order(self):
        result = self.run_program(self.wav, "--release-ms=2000", "--probabilities-only")
        self.assertEqual(result.returncode, 0, result.stderr)
        lines = result.stdout.splitlines()
        self.assertEqual(len(lines), frame_count(16_000))
        for line in lines:
            self.assertRegex(line, r"^\d+\t[0-9.e+-]+$")

    def test_threshold_sets_speech_labels(self):
        for extra, threshold in (([], 0.4), (["--threshold=0.7"], 0.7),
                                 (["--threshold", "0.01", "--no-gain"], 0.01)):
            with self.subTest(extra=extra):
                gain = ["--no-gain"] if "--no-gain" in extra else []
                raw = self.run_program(self.wav, "--probabilities-only", *gain)
                probabilities = [float(line.split("\t")[1]) for line in raw.stdout.splitlines()]
                result = self.run_program(self.wav, *extra)
                self.assertEqual(result.returncode, 0, result.stderr)
                labels = [row[3] for row in csv.reader(io.StringIO(result.stdout))][1:]
                expected = ["1" if p >= threshold else "0" for p in probabilities]
                self.assertEqual(labels, expected)

    def test_threshold_does_not_change_probabilities(self):
        a = self.run_program(self.wav, "--probabilities-only")
        b = self.run_program(self.wav, "--probabilities-only", "--threshold=0.9")
        self.assertEqual(a.stdout, b.stdout)

    def test_value_forms_are_equal(self):
        a = self.run_program(self.wav, "--max-gain=20", "--probabilities-only")
        b = self.run_program(self.wav, "--max-gain", "20", "--probabilities-only")
        self.assertEqual(a.returncode, 0, a.stderr)
        self.assertEqual(a.stdout, b.stdout)

    def test_rejected_options(self):
        rows = [
            (["--probabilities"], "error: --probabilities: unknown option\n"),
            (["extra.wav"], "error: extra.wav: unknown option\n"),
            (["--attack-ms=100", "--attack-ms=100"], "--attack-ms"),
            (["--max-gain"], "--max-gain"),
            (["--max-gain=abc"], "--max-gain=abc"),
            (["--max-gain=nan"], "--max-gain=nan"),
            (["--max-gain=-1"], "--max-gain=-1"),
            (["--no-gain", "--max-gain=20"], "--max-gain=20"),
            (["--threshold=1.5"], "--threshold=1.5"),
            (["--threshold", "-0.1"], "--threshold -0.1"),
            (["--threshold=0.5", "--threshold=0.5"], "--threshold"),
        ]
        for extra, expected in rows:
            with self.subTest(extra=extra):
                result = self.run_program(self.wav, *extra)
                self.assertEqual(result.returncode, 1)
                self.assertIn("Usage:", result.stdout)
                if expected.endswith("\n"):
                    self.assertEqual(result.stderr, expected)
                else:
                    self.assertIn(expected, result.stderr)
                    self.assertEqual(result.stderr.count("\n"), 1)

    def test_help_without_wav_path(self):
        for args in ([], ["--no-gain"]):
            with self.subTest(args=args):
                result = self.run_program(*args)
                self.assertEqual(result.returncode, 1)
                self.assertTrue(result.stdout.startswith("Usage:"), result.stdout)

    def test_help_options(self):
        plain = self.run_program()
        for flag in ("--help", "-h"):
            with self.subTest(flag=flag):
                result = self.run_program(flag)
                self.assertEqual(result.returncode, 0)
                self.assertEqual(result.stdout, plain.stdout)

    def test_help_content(self):
        text = self.run_program("--help").stdout
        self.assertLessEqual(len(text.splitlines()), 25)
        self.assertIn("wav_file", text)
        for option in ("--probabilities-only", "--threshold", "--no-gain", "--target",
                       "--silence-threshold",
                       "--attack-ms", "--release-ms", "--max-gain"):
            self.assertEqual(sum(option in line for line in text.splitlines()
                                 if line.lstrip().startswith(option)), 1, option)
        for name in ("model.param", "cmvn_means.bin"):
            self.assertNotIn(name, text)
        for default in ("0.4", "-23", "-70", "100", "500", "30"):
            self.assertIn(default, text)

    @unittest.skipUnless(SAMPLE.is_file(), "sample/prepared.wav is missing")
    def test_help_example_runs(self):
        lines = self.run_program("--help").stdout.splitlines()
        index = lines.index("Example:")
        words = lines[index + 1].split()
        self.assertEqual(words[0], EXECUTABLE.name)  # nvad.exe on Windows
        result = subprocess.run([str(EXECUTABLE)] + words[1:], capture_output=True,
                                text=True, timeout=120, cwd=ROOT)
        self.assertEqual(result.returncode, 0, result.stderr)
        with wave.open(str(SAMPLE)) as wav:
            frames = frame_count(wav.getnframes())
        self.assertEqual(len(result.stdout.splitlines()), frames)

    def test_options_are_checked_before_the_wav_file(self):
        result = self.run_program(self.dir / "missing.wav", "--max-gain=-1")
        self.assertEqual(result.returncode, 1)
        self.assertIn("Usage:", result.stdout)
        self.assertIn("--max-gain", result.stderr)
        self.assertNotIn("file not found", result.stderr)


@unittest.skipUnless(EXECUTABLE.is_file(),
                     "{} is missing; run scripts/setup.sh".format(EXECUTABLE))
class GainProgramTest(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.dir = Path(self.tmp.name)

    def tearDown(self):
        self.tmp.cleanup()

    def probabilities(self, wav, *options):
        cmd = [str(EXECUTABLE), str(wav), "--probabilities-only"] + list(options)
        result = subprocess.run(cmd, capture_output=True, text=True, timeout=120)
        self.assertEqual(result.returncode, 0, result.stderr)
        return result.stdout

    def values(self, text):
        return [float(line.split("\t")[1]) for line in text.splitlines()]

    @unittest.skipUnless(SAMPLE.is_file(), "sample/prepared.wav is missing")
    def test_gain_is_applied_by_default(self):
        # 20 s of real speech, 20 dB quieter. (Synthetic tones are not a stable
        # test signal: the model does not call them speech either way.)
        with wave.open(str(SAMPLE)) as source:
            source.setpos(16_000 * 10)
            raw = source.readframes(16_000 * 20)
        samples = struct.unpack("<{}h".format(len(raw) // 2), raw)
        wav = self.dir / "quiet.wav"
        write_wav(wav, [int(round(v / 10)) for v in samples])
        with_gain = self.values(self.probabilities(wav))
        without = self.values(self.probabilities(wav, "--no-gain"))
        self.assertGreater(sum(with_gain) / len(with_gain), sum(without) / len(without))

    @unittest.skipUnless(SAMPLE.is_file(), "sample/prepared.wav is missing")
    def test_scale_invariance(self):
        with wave.open(str(SAMPLE)) as source:
            raw = source.readframes(source.getnframes())
        samples = struct.unpack("<{}h".format(len(raw) // 2), raw)
        quieter = self.dir / "quieter.wav"
        write_wav(quieter, [int(round(v / 2)) for v in samples])

        def difference(*options):
            a = self.values(self.probabilities(SAMPLE, *options))
            b = self.values(self.probabilities(quieter, *options))
            self.assertEqual(len(a), len(b))
            diffs = [abs(x - y) for x, y in zip(a, b)]
            return max(diffs), sum(diffs) / len(diffs)

        largest, mean = difference()
        largest_off, mean_off = difference("--no-gain")
        message = ("with gain: mean {:.5f}, max {:.4f}; --no-gain: mean {:.5f}, max {:.4f}"
                   .format(mean, largest, mean_off, largest_off))
        self.assertGreaterEqual(mean_off, 5 * mean, message)

    def test_zeros_then_loud_equals_no_gain(self):
        wav = segments_wav(self.dir / "mixed.wav", [(None, 1), (-10, 1)])
        self.assertEqual(self.probabilities(wav), self.probabilities(wav, "--no-gain"))

    def test_defaults_equal_explicit_settings(self):
        wav = tone_wav(self.dir / "tone.wav", -45, 3)
        explicit = ["--target=-23", "--silence-threshold=-70", "--attack-ms=100",
                    "--release-ms=500", "--max-gain=30"]
        self.assertEqual(self.probabilities(wav), self.probabilities(wav, *explicit))


if __name__ == "__main__":
    unittest.main()
