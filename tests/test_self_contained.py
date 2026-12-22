"""Build tests: the program must be one self-contained binary.

They run cmake in temporary directories and are skipped when cmake is missing.
"""
from pathlib import Path
import os
import shutil
import struct
import subprocess
import sys
import tempfile
import unittest

from nvad.run import DEFAULT_EXECUTABLE

ROOT = Path(__file__).resolve().parents[1]
CMAKE = shutil.which("cmake")
WINDOWS = sys.platform == "win32"
SHARED_SUFFIX = {"darwin": "dylib", "win32": "dll"}.get(sys.platform, "so")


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


@unittest.skipUnless(CMAKE, "cmake is not on PATH")
class StaticNcnnTest(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.dir = Path(self.tmp.name)

    def tearDown(self):
        self.tmp.cleanup()

    @unittest.skipUnless(Path(DEFAULT_EXECUTABLE).is_file(),
                         "build/nvad is missing; run scripts/setup.sh")
    def test_runtime_libraries_are_only_system_libraries(self):
        if WINDOWS:
            # Not allowed: ncnn.dll and the C++ runtime (msvcp140.dll,
            # vcruntime140.dll, api-ms-win-crt-*.dll).
            names = dll_imports(DEFAULT_EXECUTABLE)
            self.assertIn("kernel32.dll", names)
            self.assertEqual(set(names) - {"kernel32.dll", "advapi32.dll", "user32.dll"}, set())
            return
        tool = ["otool", "-L"] if sys.platform == "darwin" else ["ldd"]
        if shutil.which(tool[0]) is None:
            self.skipTest("{} is not available".format(tool[0]))
        result = run(tool + [DEFAULT_EXECUTABLE])
        self.assertEqual(result.returncode, 0, result.stderr)
        listing = result.stdout.lower()
        self.assertNotIn("ncnn", listing)
        lines = [line.strip() for line in result.stdout.splitlines()[1 if sys.platform == "darwin" else 0:]
                 if line.strip()]
        if sys.platform == "darwin":
            for line in lines:
                entry = line.split()[0]
                self.assertTrue(entry.startswith(("/usr/lib/", "/System/Library/")), entry)
        else:
            names = ("libc.", "libm.", "libmvec", "libstdc++", "libgcc_s", "libpthread", "libdl",
                     "ld-linux", "linux-vdso")
            for line in lines:
                name = line.split(" =>")[0].split()[0]
                self.assertTrue(os.path.basename(name).startswith(names), line)
                if "=>" in line:
                    parts = line.split("=>")[1].split()
                    if parts and parts[0].startswith("/"):
                        self.assertTrue(parts[0].startswith(("/lib/", "/lib64/", "/usr/lib/")),
                                        line)

    def test_shared_ncnn_is_rejected(self):
        prefix = self.dir / "prefix"
        (prefix / "include" / "ncnn").mkdir(parents=True)
        (prefix / "lib").mkdir()
        shutil.copy(ROOT / "runtime" / "ncnn" / "include" / "ncnn" / "net.h",
                    prefix / "include" / "ncnn" / "net.h")
        if WINDOWS:
            # A DLL comes with an import library that has a static library's name.
            (prefix / "lib" / "ncnn.lib").write_bytes(b"")
            (prefix / "bin").mkdir()
            (prefix / "bin" / "ncnn.dll").write_bytes(b"")
        else:
            (prefix / "lib" / "libncnn.{}".format(SHARED_SUFFIX)).write_bytes(b"")
        result = run([CMAKE, "-S", ROOT, "-B", self.dir / "build",
                      "-DNCNN_ROOT={}".format(prefix)])
        self.assertNotEqual(result.returncode, 0)
        output = result.stdout + result.stderr
        self.assertIn("NCNN", output)
        self.assertIn("static", output)

    def test_interface_target_linking_shared_file_is_rejected(self):
        config = self.dir / "cfg"
        config.mkdir()
        inc = self.dir / "inc" / "ncnn"
        inc.mkdir(parents=True)
        (self.dir / "lib").mkdir()
        shutil.copy(ROOT / "runtime" / "ncnn" / "include" / "ncnn" / "net.h", inc / "net.h")
        shared = self.dir / "lib" / "libncnn.{}".format(SHARED_SUFFIX)
        shared.write_bytes(b"")
        (config / "ncnnConfig.cmake").write_text(
            "add_library(ncnn INTERFACE IMPORTED)\n"
            "set_target_properties(ncnn PROPERTIES "
            "INTERFACE_INCLUDE_DIRECTORIES \"{}\" "
            "INTERFACE_LINK_LIBRARIES \"{}\")\n".format(inc.as_posix(), shared.as_posix()))
        result = run([CMAKE, "-S", ROOT, "-B", self.dir / "build3",
                      "-Dncnn_DIR={}".format(config)])
        self.assertNotEqual(result.returncode, 0)
        output = result.stdout + result.stderr
        self.assertIn("NCNN", output)
        self.assertIn("static", output)

    def test_normal_configure_works(self):
        result = run([CMAKE, "-S", ROOT, "-B", self.dir / "build2"])
        self.assertEqual(result.returncode, 0, result.stdout + result.stderr)


@unittest.skipUnless(CMAKE, "cmake is not on PATH")
class ModelEmbedTest(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.dir = Path(self.tmp.name)
        self.model = self.dir / "model"
        shutil.copytree(ROOT / "model", self.model,
                        ignore=shutil.ignore_patterns("pytorch"))

    def tearDown(self):
        self.tmp.cleanup()

    def build_model_data(self):
        build = self.dir / "build"
        configured = run([CMAKE, "-S", ROOT, "-B", build,
                          "-DFIRERED_MODEL_DIR={}".format(self.model)])
        self.assertEqual(configured.returncode, 0, configured.stdout + configured.stderr)
        result = run([CMAKE, "--build", build, "--target", "firered_model_data"])
        return result, result.stdout + result.stderr

    def test_wrong_cmvn_size_fails_the_build(self):
        path = self.model / "cmvn_means.bin"
        path.write_bytes(path.read_bytes()[:316])
        result, output = self.build_model_data()
        self.assertNotEqual(result.returncode, 0)
        self.assertIn("cmvn_means.bin", output)
        self.assertIn("316", output)

    def test_missing_file_fails_the_build(self):
        (self.model / "cmvn_istd.bin").unlink()
        result, output = self.build_model_data()
        self.assertNotEqual(result.returncode, 0)
        self.assertIn("cmvn_istd.bin", output)


if __name__ == "__main__":
    unittest.main()
