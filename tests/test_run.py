import contextlib
import io
import json
import os
from pathlib import Path
import stat
import tempfile
import unittest
import wave

from firered_vad_ncnn.run import DEFAULT_OPTIONS, detect_speech, main, postprocess_config


def write_wav(path, samples, sample_rate=16_000, channels=1):
    with wave.open(str(path), "wb") as wav:
        wav.setnchannels(channels)
        wav.setsampwidth(2)
        wav.setframerate(sample_rate)
        wav.writeframes(b"\x00\x00" * samples * channels)


def write_fake_executable(path, probabilities):
    """A stand-in for build/firered_vad that prints fixed probabilities.

    It writes its arguments, one per line, to a file named like itself plus
    ".argv" (see argv_of).
    """
    lines = "".join("{}\t{}\\n".format(i, p) for i, p in enumerate(probabilities))
    path.write_text("#!/bin/sh\nprintf '%s\\n' \"$@\" > \"$0.argv\"\nprintf '{}'\n".format(lines))
    path.chmod(path.stat().st_mode | stat.S_IEXEC)


def argv_of(executable):
    """The arguments the fake executable was called with."""
    return Path(str(executable) + ".argv").read_text().splitlines()


class PostprocessConfigTest(unittest.TestCase):
    def test_defaults_match_fire_red_vad_non_streaming_config(self):
        self.assertEqual(
            postprocess_config(**DEFAULT_OPTIONS),
            {
                "smooth_window_size": 5,
                "speech_threshold": 0.4,
                "min_speech_frames": 20,
                "max_speech_frames": 2000,
                "min_silence_frames": 20,
                "merge_silence_frames": 0,
                "extend_speech_frames": 0,
            },
        )

    def test_seconds_convert_to_frames(self):
        config = postprocess_config(
            threshold=0.6, smooth_window=3, min_speech=0.255, min_silence=0.5,
            max_speech=10, merge_silence=0.3, padding=0.15,
        )
        self.assertEqual(
            config,
            {
                "smooth_window_size": 3,
                "speech_threshold": 0.6,
                "min_speech_frames": 26,
                "max_speech_frames": 1000,
                "min_silence_frames": 50,
                "merge_silence_frames": 30,
                "extend_speech_frames": 15,
            },
        )

    def test_rejects_invalid_values(self):
        for name, value in (
            ("threshold", 1.5),
            ("threshold", float("nan")),
            ("smooth_window", 0),
            ("padding", -0.1),
            ("min_speech", float("nan")),
            ("max_speech", 0),
        ):
            with self.subTest(name=name, value=value):
                with self.assertRaises(ValueError):
                    postprocess_config(**dict(DEFAULT_OPTIONS, **{name: value}))

    def test_command_line_reports_invalid_value(self):
        with contextlib.redirect_stderr(io.StringIO()):
            with self.assertRaises(SystemExit):
                main(["x.wav", "--threshold", "2"])


class DetectSpeechTest(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.dir = Path(self.tmp.name)
        self.wav = self.dir / "audio.wav"
        # 2 seconds of audio = 198 frames (25 ms window, 10 ms shift).
        write_wav(self.wav, 32_000)
        self.frames = 1 + (32_000 - 400) // 160
        self.exe = self.dir / "fake_vad"

    def tearDown(self):
        self.tmp.cleanup()

    def test_returns_speech_segment_in_seconds(self):
        probabilities = [0.0] * 30 + [0.9] * 40 + [0.0] * (self.frames - 70)
        write_fake_executable(self.exe, probabilities)
        segments = detect_speech(self.wav, executable=self.exe)
        self.assertEqual(len(segments), 1)
        start, end = segments[0]
        # Speech frames 30..69. Upstream FireRedVAD moves the start back by the
        # smoothing window and keeps the min_silence pause (0.2 s) at the end.
        self.assertGreaterEqual(start, 0.25)
        self.assertLessEqual(start, 0.30)
        self.assertGreaterEqual(end, 0.70)
        self.assertLessEqual(end, 0.95)

    def test_padding_extends_segment(self):
        probabilities = [0.0] * 30 + [0.9] * 40 + [0.0] * (self.frames - 70)
        write_fake_executable(self.exe, probabilities)
        plain = detect_speech(self.wav, executable=self.exe)
        padded = detect_speech(self.wav, executable=self.exe, padding=0.1)
        self.assertAlmostEqual(padded[0][0], plain[0][0] - 0.1, places=3)
        self.assertAlmostEqual(padded[0][1], plain[0][1] + 0.1, places=3)

    def test_silence_gives_no_segments(self):
        write_fake_executable(self.exe, [0.0] * self.frames)
        self.assertEqual(detect_speech(self.wav, executable=self.exe), [])

    def test_text_output_prints_one_segment_per_line(self):
        probabilities = [0.0] * 30 + [0.9] * 40 + [0.0] * (self.frames - 70)
        write_fake_executable(self.exe, probabilities)
        out = io.StringIO()
        with contextlib.redirect_stdout(out):
            main([str(self.wav), "--executable", str(self.exe)])
        lines = out.getvalue().splitlines()
        self.assertEqual(len(lines), 1)
        self.assertRegex(lines[0], r"^\d+\.\d{3}\t\d+\.\d{3}$")

    def test_rejects_frame_count_mismatch(self):
        write_fake_executable(self.exe, [0.0] * (self.frames - 1))
        with self.assertRaises(RuntimeError):
            detect_speech(self.wav, executable=self.exe)

    def test_rejects_wrong_wav_format(self):
        write_wav(self.wav, 8_000, sample_rate=8_000)
        write_fake_executable(self.exe, [0.0])
        with self.assertRaises(ValueError):
            detect_speech(self.wav, executable=self.exe)

    def test_program_gets_wav_and_probabilities_only(self):
        write_fake_executable(self.exe, [0.0] * self.frames)
        detect_speech(self.wav, executable=self.exe)
        self.assertEqual(argv_of(self.exe), [str(self.wav), "--probabilities-only"])

    def test_model_dir_option_is_rejected(self):
        with contextlib.redirect_stderr(io.StringIO()):
            with self.assertRaises(SystemExit) as raised:
                main([str(self.wav), "--model-dir", "model"])
        self.assertEqual(raised.exception.code, 2)

    def test_rejects_unknown_option(self):
        with self.assertRaises(TypeError):
            detect_speech(self.wav, executable=self.exe, left_padding=0.1)


class GainSwitchTest(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.dir = Path(self.tmp.name)
        self.wav = self.dir / "audio.wav"
        write_wav(self.wav, 32_000)
        self.frames = 1 + (32_000 - 400) // 160
        self.exe = self.dir / "fake_vad"
        write_fake_executable(self.exe, [0.0] * self.frames)

    def tearDown(self):
        self.tmp.cleanup()

    def test_gain_false_passes_no_gain(self):
        detect_speech(self.wav, executable=self.exe, gain=False)
        self.assertEqual(argv_of(self.exe),
                         [str(self.wav), "--probabilities-only", "--no-gain"])

    def test_json_records_the_switch(self):
        for extra, expected in (([], True), (["--no-gain"], False)):
            with self.subTest(extra=extra):
                out = io.StringIO()
                with contextlib.redirect_stdout(out):
                    main([str(self.wav), "--executable", str(self.exe), *extra, "--json"])
                self.assertIs(json.loads(out.getvalue())["options"]["gain"], expected)


if __name__ == "__main__":
    unittest.main()
