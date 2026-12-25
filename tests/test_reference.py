"""Reference test: the probabilities must match the original PyTorch model.

tests/data/prepared_probabilities*.f32 hold the output of the PyTorch model for
sample/prepared.wav: one little-endian float32 per 10 ms frame, with the default
gain and with --no-gain. The input of the model was made by the C++ version of
nvad (tag v1.0), built with -ffp-contract=off. Do not make these files with the
program under test.

The test prints the largest difference. It is skipped when the sample or the
program is missing: run scripts/fetch_sample.sh and scripts/setup.sh first.
"""
from array import array
import os
from pathlib import Path
import struct
import subprocess
import sys
import tempfile
import unittest

from nvad.run import DEFAULT_EXECUTABLE

ROOT = Path(__file__).resolve().parents[1]
WAV = ROOT / "sample" / "prepared.wav"
REFERENCE = ROOT / "tests" / "data" / "prepared_probabilities.f32"
REFERENCE_NO_GAIN = ROOT / "tests" / "data" / "prepared_probabilities_no_gain.f32"
EXECUTABLE = Path(os.environ.get("NVAD_EXECUTABLE", DEFAULT_EXECUTABLE))
# Largest allowed difference of one probability: about 10 times the largest
# measured difference on the five release platforms.
LIMIT = 0.00002


def read_floats(path):
    values = array("f")
    values.frombytes(Path(path).read_bytes())
    if sys.byteorder == "big":
        values.byteswap()
    return values


def program_probabilities(*options):
    command = [str(EXECUTABLE), str(WAV), "--probabilities-only"] + list(options)
    result = subprocess.run(command, capture_output=True, text=True, timeout=120)
    if result.returncode != 0:
        raise AssertionError("status {}: {}".format(result.returncode, result.stderr))
    return [float(line.split("\t")[1]) for line in result.stdout.splitlines()]


@unittest.skipUnless(WAV.is_file(), "sample/ is missing; run scripts/fetch_sample.sh")
@unittest.skipUnless(EXECUTABLE.is_file(),
                     "{} is missing; run scripts/setup.sh".format(EXECUTABLE))
class ReferenceTest(unittest.TestCase):
    def check(self, name, probabilities, reference_path):
        reference = read_floats(reference_path)
        self.assertEqual(len(probabilities), len(reference), "number of frames")
        largest, frame = max((abs(p - r), i)
                             for i, (p, r) in enumerate(zip(probabilities, reference)))
        message = "{}: largest difference {:.3g} at frame {}".format(name, largest, frame)
        sys.stderr.write("\n  " + message + "\n")
        self.assertLessEqual(largest, LIMIT, message)

    def test_default_gain(self):
        self.check("default gain", program_probabilities(), REFERENCE)

    def test_no_gain(self):
        self.check("--no-gain", program_probabilities("--no-gain"), REFERENCE_NO_GAIN)

    def test_changed_reference_is_found(self):
        data = bytearray(REFERENCE.read_bytes())
        value, = struct.unpack_from("<f", data, 4 * 5000)
        struct.pack_into("<f", data, 4 * 5000, value + 0.01)
        with tempfile.TemporaryDirectory() as folder:
            changed = Path(folder) / "changed.f32"
            changed.write_bytes(data)
            with self.assertRaisesRegex(AssertionError, "at frame 5000"):
                self.check("changed copy", program_probabilities(), changed)


if __name__ == "__main__":
    unittest.main()
