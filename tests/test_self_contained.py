"""Build tests: the program must be one self-contained binary.

ModelEmbedTest runs cargo with temporary model directories and is skipped when
cargo is missing. It uses the debug build in target/, so the crates that
"cargo test" has compiled are not compiled again.
"""
from pathlib import Path
import os
import re
import shutil
import struct
import subprocess
import sys
import tempfile
import unittest

from nvad.run import DEFAULT_EXECUTABLE

ROOT = Path(__file__).resolve().parents[1]
MODEL_FILES = ("firered_vad_non_stream.nnef.tar", "cmvn_means.bin", "cmvn_istd.bin")
CARGO = shutil.which("cargo")
WINDOWS = sys.platform == "win32"
# Parts of Windows that Rust programs load.
WINDOWS_LIBRARIES = {"kernel32.dll", "ntdll.dll", "advapi32.dll", "bcrypt.dll",
                     "bcryptprimitives.dll", "user32.dll", "userenv.dll", "ws2_32.dll"}


def run(cmd, **kwargs):
    return subprocess.run([str(c) for c in cmd], capture_output=True, text=True,
                          timeout=600, **kwargs)


def dll_imports(path):
    """Names of the DLLs that a 64-bit Windows program loads at start (PE import table)."""
    data = Path(path).read_bytes()
    pe = struct.unpack_from("<I", data, 0x3C)[0]
    section_count, = struct.unpack_from("<H", data, pe + 6)
    optional_size, = struct.unpack_from("<H", data, pe + 20)
    optional = pe + 24
    if struct.unpack_from("<H", data, optional)[0] != 0x20B:
        raise ValueError("{}: not a 64-bit program".format(path))
    import_rva, = struct.unpack_from("<I", data, optional + 120)
    sections = [struct.unpack_from("<IIII", data, optional + optional_size + 40 * i + 8)
                for i in range(section_count)]

    def offset(rva):
        for virtual_size, address, raw_size, raw in sections:
            if address <= rva < address + max(virtual_size, raw_size):
                return rva - address + raw
        raise ValueError("{}: invalid address {:#x}".format(path, rva))

    names = []
    entry = offset(import_rva)
    while True:
        name_rva, = struct.unpack_from("<I", data, entry + 12)
        if name_rva == 0:
            return names
        start = offset(name_rva)
        names.append(data[start:data.index(b"\0", start)].decode("ascii").lower())
        entry += 20


class RuntimeLibrariesTest(unittest.TestCase):
    @unittest.skipUnless(Path(DEFAULT_EXECUTABLE).is_file(),
                         "build/nvad is missing; run scripts/setup.sh")
    def test_runtime_libraries_are_only_system_libraries(self):
        if WINDOWS:
            # Not allowed: the Visual C++ runtime (msvcp140.dll, vcruntime140.dll,
            # api-ms-win-crt-*.dll).
            names = dll_imports(DEFAULT_EXECUTABLE)
            self.assertIn("kernel32.dll", names)
            other = {n for n in names if not n.startswith("api-ms-win-core-")}
            self.assertEqual(other - WINDOWS_LIBRARIES, set())
            return
        tool = ["otool", "-L"] if sys.platform == "darwin" else ["ldd"]
        if shutil.which(tool[0]) is None:
            self.skipTest("{} is not available".format(tool[0]))
        result = run(tool + [DEFAULT_EXECUTABLE])
        self.assertEqual(result.returncode, 0, result.stderr)
        lines = [line.strip() for line in result.stdout.splitlines()[1 if sys.platform == "darwin" else 0:]
                 if line.strip()]
        if sys.platform == "darwin":
            for line in lines:
                entry = line.split()[0]
                self.assertTrue(entry.startswith(("/usr/lib/", "/System/Library/")), entry)
        else:
            names = ("libc.", "libm.", "libgcc_s", "libpthread", "libdl",
                     "ld-linux", "linux-vdso")
            for line in lines:
                name = line.split(" =>")[0].split()[0]
                self.assertTrue(os.path.basename(name).startswith(names), line)
                if "=>" in line:
                    parts = line.split("=>")[1].split()
                    if parts and parts[0].startswith("/"):
                        self.assertTrue(parts[0].startswith(("/lib/", "/lib64/", "/usr/lib/")),
                                        line)


@unittest.skipUnless(CARGO, "cargo is not on PATH")
class ModelEmbedTest(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.model = Path(self.tmp.name) / "model"
        self.model.mkdir()
        for name in MODEL_FILES:
            shutil.copy2(ROOT / "model" / name, self.model / name)

    def tearDown(self):
        self.tmp.cleanup()

    def build(self):
        return run([CARGO, "build", "--locked", "--color=never"], cwd=ROOT,
                   env=dict(os.environ, FIRERED_MODEL_DIR=str(self.model)))

    def test_wrong_cmvn_size_fails_the_build(self):
        path = self.model / "cmvn_means.bin"
        path.write_bytes(path.read_bytes()[:316])
        result = self.build()
        self.assertNotEqual(result.returncode, 0)
        self.assertRegex(result.stderr, r"error: .*cmvn_means\.bin has 316 bytes, expected 320")

    def test_missing_file_fails_the_build(self):
        for name in MODEL_FILES:
            with self.subTest(name=name):
                (self.model / name).rename(self.model / "moved")
                result = self.build()
                (self.model / "moved").rename(self.model / name)
                self.assertNotEqual(result.returncode, 0)
                self.assertRegex(result.stderr, "error: model file .*" + re.escape(name))

    def test_newer_file_causes_a_rebuild(self):
        result = self.build()
        self.assertEqual(result.returncode, 0, result.stderr)
        result = self.build()
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertNotIn("Compiling nvad", result.stderr)
        for name in MODEL_FILES:
            with self.subTest(name=name):
                os.utime(self.model / name)
                result = self.build()
                self.assertEqual(result.returncode, 0, result.stderr)
                self.assertIn("Compiling nvad", result.stderr)


if __name__ == "__main__":
    unittest.main()
