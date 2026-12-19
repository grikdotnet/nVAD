"""Build tests: the program must be one self-contained binary.

They run cmake in temporary directories and are skipped when cmake is missing.
"""
from pathlib import Path
import os
import shutil
import subprocess
import sys
import tempfile
import unittest

from firered_vad_ncnn.run import DEFAULT_EXECUTABLE

ROOT = Path(__file__).resolve().parents[1]
CMAKE = shutil.which("cmake")


def run(cmd, **kwargs):
    return subprocess.run([str(c) for c in cmd], capture_output=True, text=True,
                          timeout=600, **kwargs)


@unittest.skipUnless(CMAKE, "cmake is not on PATH")
class StaticNcnnTest(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.dir = Path(self.tmp.name)

    def tearDown(self):
        self.tmp.cleanup()

    @unittest.skipUnless(Path(DEFAULT_EXECUTABLE).is_file(),
                         "build/firered_vad is missing; run scripts/setup.sh")
    def test_runtime_libraries_are_only_system_libraries(self):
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
            names = ("libc.", "libm.", "libstdc++", "libgcc_s", "libpthread", "libdl",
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
        suffix = "dylib" if sys.platform == "darwin" else "so"
        (prefix / "lib" / "libncnn.{}".format(suffix)).write_bytes(b"")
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
        suffix = "dylib" if sys.platform == "darwin" else "so"
        shared = self.dir / "lib" / "libncnn.{}".format(suffix)
        shared.write_bytes(b"")
        (config / "ncnnConfig.cmake").write_text(
            "add_library(ncnn INTERFACE IMPORTED)\n"
            "set_target_properties(ncnn PROPERTIES "
            "INTERFACE_INCLUDE_DIRECTORIES \"{}\" "
            "INTERFACE_LINK_LIBRARIES \"{}\")\n".format(self.dir / "inc" / "ncnn", shared))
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
