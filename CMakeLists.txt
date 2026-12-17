cmake_minimum_required(VERSION 3.13)
project(firered_vad_ncnn VERSION 1.0.0 LANGUAGES CXX)

set(CMAKE_CXX_STANDARD 14)
set(CMAKE_CXX_STANDARD_REQUIRED ON)
if(NOT CMAKE_BUILD_TYPE AND NOT CMAKE_CONFIGURATION_TYPES)
  set(CMAKE_BUILD_TYPE Release CACHE STRING "Build type" FORCE)
endif()

find_package(Threads REQUIRED)

# Sanitizer build: AddressSanitizer + UndefinedBehaviorSanitizer for our code
# (NCNN itself is not instrumented). Use a separate build directory, for
# example: cmake -S . -B build-sanitize -DFIRERED_SANITIZE=ON
# scripts/test_sanitize.sh builds it and runs the tests against it.
option(FIRERED_SANITIZE "Build with AddressSanitizer and UndefinedBehaviorSanitizer" OFF)
set(FIRERED_SANITIZE_FLAGS
  -fsanitize=address,undefined
  -fno-sanitize-recover=undefined
  -fno-omit-frame-pointer)
function(firered_enable_sanitizers target)
  if(FIRERED_SANITIZE)
    if(MSVC)
      message(FATAL_ERROR "FIRERED_SANITIZE supports GCC and Clang only")
    endif()
    target_compile_options(${target} PRIVATE ${FIRERED_SANITIZE_FLAGS} -g)
    target_link_options(${target} PRIVATE ${FIRERED_SANITIZE_FLAGS})
  endif()
endfunction()

# NCNN lookup, in order:
#   1. an existing `ncnn` target from a parent project (add_subdirectory/FetchContent);
#   2. an installed NCNN found with find_package(ncnn CONFIG), using ncnn_DIR,
#      NCNN_ROOT (CMake or environment variable) or the bundled build in runtime/ncnn;
#   3. a plain `include/` + `lib/` layout under NCNN_ROOT without CMake config files.
set(FIRERED_NCNN_SOURCE "")
if(TARGET ncnn)
  set(FIRERED_NCNN_TARGET ncnn)
  set(FIRERED_NCNN_SOURCE "parent project target")
else()
  if(NOT NCNN_ROOT AND DEFINED ENV{NCNN_ROOT})
    set(NCNN_ROOT "$ENV{NCNN_ROOT}")
  endif()
  if(NOT NCNN_ROOT AND NOT ncnn_DIR)
    set(NCNN_ROOT "${CMAKE_CURRENT_SOURCE_DIR}/runtime/ncnn")
  endif()

  if(ncnn_DIR)
    find_package(ncnn CONFIG QUIET)
  else()
    find_package(ncnn CONFIG QUIET
      PATHS "${NCNN_ROOT}" "${NCNN_ROOT}/lib/cmake/ncnn"
      NO_DEFAULT_PATH)
  endif()

  if(TARGET ncnn)
    set(FIRERED_NCNN_TARGET ncnn)
    set(FIRERED_NCNN_SOURCE "find_package: ${ncnn_DIR}")
  else()
    find_path(NCNN_INCLUDE_DIR net.h
      PATHS "${NCNN_ROOT}/include/ncnn" "${NCNN_ROOT}/include"
      NO_DEFAULT_PATH)
    find_library(NCNN_LIBRARY ncnn PATHS "${NCNN_ROOT}/lib" NO_DEFAULT_PATH)
    if(NOT NCNN_INCLUDE_DIR OR NOT NCNN_LIBRARY)
      message(FATAL_ERROR
        "NCNN not found. Set NCNN_ROOT to an NCNN install prefix, set ncnn_DIR to "
        "the directory with ncnnConfig.cmake, or run scripts/build_ncnn.sh.")
    endif()
    add_library(firered_ncnn_external INTERFACE)
    target_include_directories(firered_ncnn_external INTERFACE "${NCNN_INCLUDE_DIR}")
    target_link_libraries(firered_ncnn_external INTERFACE "${NCNN_LIBRARY}" Threads::Threads)
    set(FIRERED_NCNN_TARGET firered_ncnn_external)
    set(FIRERED_NCNN_SOURCE "library: ${NCNN_LIBRARY}")
  endif()
endif()
message(STATUS "FireRedVAD: using NCNN from ${FIRERED_NCNN_SOURCE}")

add_executable(firered_vad
  src/firered_vad.cpp
  src/frontend/fft.cc)

target_include_directories(firered_vad PRIVATE
  "${CMAKE_CURRENT_SOURCE_DIR}/src")
target_link_libraries(firered_vad PRIVATE
  ${FIRERED_NCNN_TARGET}
  Threads::Threads)
if(NOT WIN32)
  target_link_libraries(firered_vad PRIVATE m)
endif()
firered_enable_sanitizers(firered_vad)

# Unit tests of the C++ frontend (WAV reader, FFT, fbank) and CMVN helpers.
# They do not need NCNN. Run with: ctest --test-dir build --output-on-failure
option(FIRERED_BUILD_TESTS "Build the C++ unit tests" ON)
if(FIRERED_BUILD_TESTS)
  enable_testing()
  add_executable(firered_vad_unit_tests
    tests/cpp/test_main.cpp
    tests/cpp/test_fft.cpp
    tests/cpp/test_fbank.cpp
    tests/cpp/test_wav.cpp
    tests/cpp/test_cmvn.cpp
    src/frontend/fft.cc)
  target_include_directories(firered_vad_unit_tests PRIVATE
    "${CMAKE_CURRENT_SOURCE_DIR}/src"
    "${CMAKE_CURRENT_SOURCE_DIR}/tests/cpp")
  target_compile_definitions(firered_vad_unit_tests PRIVATE
    FIRERED_SOURCE_DIR="${CMAKE_CURRENT_SOURCE_DIR}")
  if(NOT WIN32)
    target_link_libraries(firered_vad_unit_tests PRIVATE m)
  endif()
  firered_enable_sanitizers(firered_vad_unit_tests)
  add_test(NAME firered_vad_unit_tests COMMAND firered_vad_unit_tests)
endif()
