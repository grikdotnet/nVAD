"""README check: every program and tool command in the code blocks runs, and the
help text in README equals the output of `build/firered_vad --help`."""
import os
from pathlib import Path
import re
import shlex
import subprocess
import unittest

from firered_vad_ncnn.run import DEFAULT_EXECUTABLE

ROOT = Path(__file__).resolve().parents[1]
README = ROOT / "README.md"
SAMPLE = ROOT / "sample" / "prepared.wav"
EXECUTABLE = Path(os.environ.get("FIRERED_VAD_EXECUTABLE", DEFAULT_EXECUTABLE))
FENCE = "`" * 3


def code_blocks(text):
    """Returns [(language, [lines])] for the fenced blocks of the text."""
    blocks, current, language = [], None, None
    for line in text.splitlines():
        if line.startswith(FENCE):
            if current is None:
                current, language = [], line[len(FENCE):].strip()
            else:
                blocks.append((language, current))
                current = None
        elif current is not None:
            current.append(line)
    return blocks


def commands(blocks):
    """Command lines of bash/sh blocks that start with the program or the tool."""
    found = []
    for language, lines in blocks:
        if language not in ("bash", "sh"):
            continue
        joined, pending = [], ""
        for line in lines:
            if line.endswith("\\"):
                pending += line[:-1] + " "
            else:
                joined.append(pending + line)
                pending = ""
        found += [c for c in joined
                  if c.startswith("build/firered_vad") or c.startswith("python3 -m firered_vad_ncnn.run")]
    return found


@unittest.skipUnless(SAMPLE.is_file(), "sample/prepared.wav is missing; run scripts/fetch_sample.sh")
@unittest.skipUnless(EXECUTABLE.is_file(), "{} is missing; run scripts/setup.sh".format(EXECUTABLE))
class ReadmeTest(unittest.TestCase):
    def setUp(self):
        self.blocks = code_blocks(README.read_text())

    def test_commands_run(self):
        found = commands(self.blocks)
        self.assertGreaterEqual(len(found), 5)
        for command in found:
            with self.subTest(command=command):
                words = shlex.split(command)
                if words[0] == "build/firered_vad":
                    words[0] = str(EXECUTABLE)
                result = subprocess.run(words, cwd=ROOT, capture_output=True, text=True,
                                        timeout=300)
                self.assertEqual(result.returncode, 0, result.stderr)

    def test_help_block_equals_program_help(self):
        helps = [lines for _, lines in self.blocks
                 if lines and lines[0].startswith("Usage: firered_vad")]
        self.assertEqual(len(helps), 1)
        result = subprocess.run([str(EXECUTABLE), "--help"], capture_output=True, text=True,
                                timeout=60)
        self.assertEqual(result.stdout.splitlines(), helps[0])


if __name__ == "__main__":
    unittest.main()
