import contextlib
import io
import json
import os
from pathlib import Path
import stat
import tempfile
import unittest
import wave

from nvad.run import (DEFAULT_OPTIONS, detect_speech, main, postprocess_config,
                                  read_wav_info)
from test_nvad_cli import write_raw_wav


def write_wav(path, samples, sample_rate=16_000, channels=1):
    with wave.open(str(path), "wb") as wav:
        wav.setnchannels(channels)
        wav.setsampwidth(2)
        wav.setframerate(sample_rate)
        wav.writeframes(b"\x00\x00" * samples * channels)


# Windows cannot start a shell script, so the stand-in is a batch file there.
WINDOWS = os.name == "nt"
FAKE_NAME = "fake_vad.cmd" if WINDOWS else "fake_vad"

# Writes the arguments to "<itself>.argv", then prints "<itself>.out".
FAKE_BATCH = """@echo off
set "self=%~f0"
type nul > "%self%.argv"
:next
if "%~1"=="" goto done
>> "%self%.argv" echo(%~1
shift
goto next
:done
type "%self%.out"
"""


def write_script(path, shell, batch):
    """Write an executable script: batch text on Windows, shell text elsewhere."""
    path.write_text(batch if WINDOWS else shell)
    path.chmod(path.stat().st_mode | stat.S_IEXEC)


def write_fake_executable(path, probabilities):
    """A stand-in for build/nvad that prints fixed probabilities.

    It writes its arguments, one per line, to a file named like itself plus
    ".argv" (see argv_of).
    """
    lines = "".join("{}\t{}\\n".format(i, p) for i, p in enumerate(probabilities))
    shell = "#!/bin/sh\nprintf '%s\\n' \"$@\" > \"$0.argv\"\nprintf '{}'\n".format(lines)
    if WINDOWS:
        Path(str(path) + ".out").write_text(lines.replace("\\n", "\n"))
    write_script(path, shell, FAKE_BATCH)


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
        self.exe = self.dir / FAKE_NAME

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

    def test_frames_give_frame_indices(self):
        probabilities = [0.0] * 30 + [0.9] * 40 + [0.0] * (self.frames - 70)
        write_fake_executable(self.exe, probabilities)
        seconds = detect_speech(self.wav, executable=self.exe)
        frames = detect_speech(self.wav, executable=self.exe, frames=True)
        self.assertEqual(len(frames), 1)
        self.assertTrue(all(isinstance(v, int) for v in frames[0]))
        # Away from the end of the file, seconds are frames times 10 ms.
        self.assertEqual([round(v * 100) for v in seconds[0]], list(frames[0]))

    def test_frames_on_command_line(self):
        probabilities = [0.0] * 30 + [0.9] * 40 + [0.0] * (self.frames - 70)
        write_fake_executable(self.exe, probabilities)
        expected = detect_speech(self.wav, executable=self.exe, frames=True)
        out = io.StringIO()
        with contextlib.redirect_stdout(out):
            main([str(self.wav), "--executable", str(self.exe), "--frames"])
        self.assertEqual(out.getvalue(), "".join("{}\t{}\n".format(*s) for s in expected))
        out = io.StringIO()
        with contextlib.redirect_stdout(out):
            main([str(self.wav), "--executable", str(self.exe), "--frames", "--json"])
        result = json.loads(out.getvalue())
        self.assertIs(result["options"]["frames"], True)
        self.assertEqual([tuple(s) for s in result["segments"]], expected)

    def test_reports_program_error(self):
        write_script(self.exe,
                     "#!/bin/sh\necho 'error: bad input' >&2\nexit 1\n",
                     "@echo off\necho error: bad input>&2\nexit /b 1\n")
        with self.assertRaisesRegex(RuntimeError, "error: bad input"):
            detect_speech(self.wav, executable=self.exe)
        with contextlib.redirect_stderr(io.StringIO()):
            with self.assertRaises(SystemExit) as raised:
                main([str(self.wav), "--executable", str(self.exe)])
        self.assertIn("error: bad input", str(raised.exception.code))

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


class ReadWavInfoTest(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.path = Path(self.tmp.name) / "audio.wav"

    def tearDown(self):
        self.tmp.cleanup()

    def test_accepts_program_encodings(self):
        # 100 samples per channel in each encoding; the count must not depend on it.
        for encoding, bits, channels in ((1, 8, 1), (1, 16, 2), (1, 32, 1), (3, 32, 2),
                                         (0xFFFE, 16, 2)):
            with self.subTest(encoding=encoding, bits=bits, channels=channels):
                write_raw_wav(self.path, encoding, bits, channels,
                              bytes(100 * channels * bits // 8))
                info = read_wav_info(self.path)
                self.assertEqual(info["total_samples"], 100)
                self.assertEqual(info["channels"], channels)

    def test_skips_other_chunks(self):
        write_wav(self.path, 100)
        data = self.path.read_bytes()
        # Insert an odd-sized LIST chunk (padded to even size) before the fmt chunk.
        self.path.write_bytes(data[:12] + b"LIST\x03\x00\x00\x00abc\x00" + data[12:])
        self.assertEqual(read_wav_info(self.path)["total_samples"], 100)

    def test_rejects_unsupported_files(self):
        cases = {
            "24-bit": lambda: write_raw_wav(self.path, 1, 24, 1, bytes(300)),
            "a-law": lambda: write_raw_wav(self.path, 6, 8, 1, bytes(100)),
            "8 kHz": lambda: write_raw_wav(self.path, 1, 16, 1, bytes(200), sample_rate=8_000),
            "not wav": lambda: self.path.write_bytes(b"ID3" + bytes(100)),
        }
        for name, write in cases.items():
            with self.subTest(case=name):
                write()
                with self.assertRaises(ValueError):
                    read_wav_info(self.path)


class GainSwitchTest(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.dir = Path(self.tmp.name)
        self.wav = self.dir / "audio.wav"
        write_wav(self.wav, 32_000)
        self.frames = 1 + (32_000 - 400) // 160
        self.exe = self.dir / FAKE_NAME
        write_fake_executable(self.exe, [0.0] * self.frames)

    def tearDown(self):
        self.tmp.cleanup()

    def test_gain_false_passes_no_gain(self):
        detect_speech(self.wav, executable=self.exe, gain=False)
        self.assertEqual(argv_of(self.exe),
                         [str(self.wav), "--probabilities-only", "--no-gain"])

    def test_gain_flag_is_removed(self):
        with contextlib.redirect_stderr(io.StringIO()):
            with self.assertRaises(SystemExit) as raised:
                main([str(self.wav), "--executable", str(self.exe), "--gain"])
        self.assertEqual(raised.exception.code, 2)

    def test_json_records_the_switch(self):
        for extra, expected in (([], True), (["--no-gain"], False)):
            with self.subTest(extra=extra):
                out = io.StringIO()
                with contextlib.redirect_stdout(out):
                    main([str(self.wav), "--executable", str(self.exe), *extra, "--json"])
                self.assertIs(json.loads(out.getvalue())["options"]["gain"], expected)


if __name__ == "__main__":
    unittest.main()
