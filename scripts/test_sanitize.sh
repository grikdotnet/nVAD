#!/usr/bin/env sh
# Build the inference program and the C++ unit tests with AddressSanitizer and
# UndefinedBehaviorSanitizer into build-sanitize/, then run:
#   1. the C++ unit tests (ctest);
#   2. the Python tests that run the real program (tests/test_firered_vad_cli.py,
#      tests/test_acceptance.py) against the sanitized program.
# Any sanitizer report makes the program exit with code 23, so the tests fail.
#
# Leak checks: on Linux, LeakSanitizer runs as part of AddressSanitizer.
# On macOS, LeakSanitizer is not available; the script builds an
# uninstrumented debug copy into build-sanitize/plain/ and runs it under the
# system `leaks --atExit` tool instead.
#
# NCNN: the same NCNN_ROOT / ncnn_DIR variables as scripts/setup.sh.
set -eu

ROOT_DIR="$(CDPATH= cd -- "$(dirname -- "$0")/.." && pwd)"
PYTHON_BIN="${PYTHON:-python3}"
BUILD_DIR="$ROOT_DIR/build-sanitize"
JOBS="${JOBS:-$(getconf _NPROCESSORS_ONLN || echo 4)}"

CMAKE_NCNN_ARGS=""
if [ -n "${ncnn_DIR:-}" ]; then
  CMAKE_NCNN_ARGS="-Dncnn_DIR=$ncnn_DIR"
elif [ -n "${NCNN_ROOT:-}" ]; then
  CMAKE_NCNN_ARGS="-DNCNN_ROOT=$NCNN_ROOT"
elif [ ! -d "$ROOT_DIR/runtime/ncnn/lib" ]; then
  sh "$ROOT_DIR/scripts/build_ncnn.sh" "${NCNN_VERSION:-20261020}"
fi

case "$(uname -s)" in
  Darwin) OS=mac; DETECT_LEAKS=0 ;;
  *)      OS=other; DETECT_LEAKS=1 ;;
esac

ASAN_OPTIONS="detect_leaks=$DETECT_LEAKS:abort_on_error=0:exitcode=23:strict_string_checks=1:check_initialization_order=1:detect_stack_use_after_return=1"
UBSAN_OPTIONS="print_stacktrace=1:halt_on_error=1:exitcode=23"
export ASAN_OPTIONS UBSAN_OPTIONS

echo "[sanitize] Building with AddressSanitizer + UndefinedBehaviorSanitizer"
cmake -S "$ROOT_DIR" -B "$BUILD_DIR" -DCMAKE_BUILD_TYPE=RelWithDebInfo \
  -DFIRERED_SANITIZE=ON $CMAKE_NCNN_ARGS
cmake --build "$BUILD_DIR" -- -j"$JOBS"

echo "[sanitize] C++ unit tests"
ctest --test-dir "$BUILD_DIR" --output-on-failure

echo "[sanitize] Python tests of the real program"
cd "$ROOT_DIR"
FIRERED_VAD_EXECUTABLE="$BUILD_DIR/firered_vad" PYTHONPATH="$ROOT_DIR/tests" \
  "$PYTHON_BIN" -m unittest -v test_firered_vad_cli test_acceptance

if [ "$OS" = mac ]; then
  PLAIN_DIR="$BUILD_DIR/plain"
  echo "[sanitize] Leak check with macOS leaks (uninstrumented debug build)"
  cmake -S "$ROOT_DIR" -B "$PLAIN_DIR" -DCMAKE_BUILD_TYPE=Debug \
    -DFIRERED_SANITIZE=OFF $CMAKE_NCNN_ARGS
  cmake --build "$PLAIN_DIR" -- -j"$JOBS"

  # leaks can read the memory of a process only when its binary has the
  # get-task-allow entitlement; otherwise it prints "not debuggable" and
  # checks just part of the heap. Ad-hoc sign the debug binaries with it.
  ENTITLEMENTS="$PLAIN_DIR/debug.entitlements"
  cat >"$ENTITLEMENTS" <<'EOF'
<?xml version="1.0" encoding="UTF-8"?>
<!DOCTYPE plist PUBLIC "-//Apple//DTD PLIST 1.0//EN" "http://www.apple.com/DTDs/PropertyList-1.0.dtd">
<plist version="1.0"><dict>
  <key>com.apple.security.get-task-allow</key><true/>
</dict></plist>
EOF
  codesign -s - -f --entitlements "$ENTITLEMENTS" \
    "$PLAIN_DIR/firered_vad_unit_tests" "$PLAIN_DIR/firered_vad"

  WAV="$ROOT_DIR/sample/prepared.wav"
  if [ ! -f "$WAV" ]; then
    WAV="$PLAIN_DIR/leak_check.wav"
    "$PYTHON_BIN" - "$WAV" <<'EOF'
import random, struct, sys, wave
rng = random.Random(1)
with wave.open(sys.argv[1], "wb") as w:
    w.setnchannels(1)
    w.setsampwidth(2)
    w.setframerate(16000)
    w.writeframes(struct.pack("<32000h", *[rng.randint(-3000, 3000) for _ in range(32000)]))
EOF
  fi

  # leaks exits 1 when it finds leaks; its report goes to the log file.
  run_leaks() {
    log="$PLAIN_DIR/leaks_$1.txt"
    shift
    if MallocStackLogging=1 leaks --atExit -- "$@" >"$log" 2>&1; then
      if grep -q "not debuggable" "$log"; then
        echo "[sanitize] leaks could not inspect the process; see $log" >&2
        exit 1
      fi
      grep -E "[0-9]+ leaks? for" "$log" | tail -1
    else
      cat "$log"
      echo "[sanitize] leaks reported a problem; see $log" >&2
      exit 1
    fi
  }
  run_leaks unit_tests "$PLAIN_DIR/firered_vad_unit_tests"
  run_leaks firered_vad "$PLAIN_DIR/firered_vad" \
    "$ROOT_DIR/model/firered_vad_non_stream.ncnn.param" \
    "$ROOT_DIR/model/firered_vad_non_stream.ncnn.bin" \
    "$ROOT_DIR/model/cmvn_means.bin" "$ROOT_DIR/model/cmvn_istd.bin" \
    "$WAV" --probabilities-only
fi

echo "[sanitize] All sanitizer checks passed"
