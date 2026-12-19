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
    # Prefer the static library when a directory has both kinds.
    find_library(NCNN_LIBRARY
      NAMES "${CMAKE_STATIC_LIBRARY_PREFIX}ncnn${CMAKE_STATIC_LIBRARY_SUFFIX}" ncnn
      PATHS "${NCNN_ROOT}/lib" NO_DEFAULT_PATH)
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

# The program must be one self-contained binary: NCNN has to be static.
if(FIRERED_NCNN_TARGET STREQUAL "firered_ncnn_external")
  get_filename_component(_firered_ncnn_ext "${NCNN_LIBRARY}" EXT)
  if(NOT _firered_ncnn_ext STREQUAL CMAKE_STATIC_LIBRARY_SUFFIX)
    message(FATAL_ERROR
      "NCNN must be a static library (${CMAKE_STATIC_LIBRARY_SUFFIX}), but found "
      "${NCNN_LIBRARY}. Build NCNN with -DNCNN_SHARED_LIB=OFF (scripts/build_ncnn.sh does).")
  endif()
else()
  set(_firered_ncnn_real "${FIRERED_NCNN_TARGET}")
  get_target_property(_firered_ncnn_aliased "${_firered_ncnn_real}" ALIASED_TARGET)
  if(_firered_ncnn_aliased)
    set(_firered_ncnn_real "${_firered_ncnn_aliased}")
  endif()
  get_target_property(_firered_ncnn_type "${_firered_ncnn_real}" TYPE)
  if(_firered_ncnn_type STREQUAL "INTERFACE_LIBRARY")
    get_target_property(_firered_ncnn_links "${_firered_ncnn_real}" INTERFACE_LINK_LIBRARIES)
    set(_firered_n_static 0)
    set(_firered_n_shared 0)
    foreach(_l IN LISTS _firered_ncnn_links)
      if(_l STREQUAL "Threads::Threads" OR _l MATCHES "\\$<")
        continue()
      endif()
      if(TARGET "${_l}")
        set(_lt "${_l}")
        get_target_property(_al "${_lt}" ALIASED_TARGET)
        if(_al)
          set(_lt "${_al}")
        endif()
        get_target_property(_ltype "${_lt}" TYPE)
        if(_ltype STREQUAL "STATIC_LIBRARY")
          math(EXPR _firered_n_static "${_firered_n_static} + 1")
        elseif(_ltype MATCHES "SHARED_LIBRARY|MODULE_LIBRARY")
          math(EXPR _firered_n_shared "${_firered_n_shared} + 1")
        endif()
      elseif(_l MATCHES "[/\\\\]" OR _l MATCHES "\\.[A-Za-z]+$")
        string(LENGTH "${_l}" _llen)
        string(LENGTH "${CMAKE_STATIC_LIBRARY_SUFFIX}" _slen)
        string(LENGTH "${CMAKE_SHARED_LIBRARY_SUFFIX}" _hlen)
        set(_ltail_s "")
        set(_ltail_h "")
        if(_llen GREATER _slen)
          math(EXPR _o "${_llen} - ${_slen}")
          string(SUBSTRING "${_l}" ${_o} ${_slen} _ltail_s)
        endif()
        if(_llen GREATER _hlen)
          math(EXPR _o "${_llen} - ${_hlen}")
          string(SUBSTRING "${_l}" ${_o} ${_hlen} _ltail_h)
        endif()
        if(_ltail_s STREQUAL CMAKE_STATIC_LIBRARY_SUFFIX)
          math(EXPR _firered_n_static "${_firered_n_static} + 1")
        elseif(_ltail_h STREQUAL CMAKE_SHARED_LIBRARY_SUFFIX)
          math(EXPR _firered_n_shared "${_firered_n_shared} + 1")
        endif()
      endif()
    endforeach()
    if(_firered_n_static GREATER 0 AND _firered_n_shared EQUAL 0)
      set(_firered_ncnn_type "STATIC_LIBRARY")
    else()
      set(_firered_ncnn_type "INTERFACE_LIBRARY without a static NCNN library")
    endif()
  endif()
  if(NOT _firered_ncnn_type STREQUAL "STATIC_LIBRARY")
    message(FATAL_ERROR
      "NCNN must be a static library, but target ${FIRERED_NCNN_TARGET} is ${_firered_ncnn_type}. "
      "Build NCNN with -DNCNN_SHARED_LIB=OFF (scripts/build_ncnn.sh does).")
  endif()
endif()
message(STATUS "FireRedVAD: using NCNN from ${FIRERED_NCNN_SOURCE}")

# The model is embedded into the program: the four files in FIRERED_MODEL_DIR
# are turned into a C++ source by cmake/embed_files.cmake. A changed file
# regenerates the source and relinks the program. To use another model,
# configure with -DFIRERED_MODEL_DIR=<dir> (same file names).
set(FIRERED_MODEL_DIR "${CMAKE_CURRENT_SOURCE_DIR}/model" CACHE PATH
  "Directory with the model files to embed")
set(FIRERED_MODEL_FILES
  "${FIRERED_MODEL_DIR}/firered_vad_non_stream.ncnn.param"
  "${FIRERED_MODEL_DIR}/firered_vad_non_stream.ncnn.bin"
  "${FIRERED_MODEL_DIR}/cmvn_means.bin"
  "${FIRERED_MODEL_DIR}/cmvn_istd.bin")
set(FIRERED_MODEL_SOURCE "${CMAKE_BINARY_DIR}/generated/model_data.cc")
add_custom_command(
  OUTPUT "${FIRERED_MODEL_SOURCE}"
  COMMAND "${CMAKE_COMMAND}" -E make_directory "${CMAKE_BINARY_DIR}/generated"
  COMMAND "${CMAKE_COMMAND}"
    "-DMODEL_DIR=${FIRERED_MODEL_DIR}" "-DOUTPUT=${FIRERED_MODEL_SOURCE}"
    -P "${CMAKE_CURRENT_SOURCE_DIR}/cmake/embed_files.cmake"
  DEPENDS ${FIRERED_MODEL_FILES} "${CMAKE_CURRENT_SOURCE_DIR}/cmake/embed_files.cmake"
  COMMENT "Embedding the model from ${FIRERED_MODEL_DIR}"
  VERBATIM)
add_library(firered_model_data STATIC "${FIRERED_MODEL_SOURCE}")
target_include_directories(firered_model_data PRIVATE
  "${CMAKE_CURRENT_SOURCE_DIR}/src")
set_target_properties(firered_model_data PROPERTIES POSITION_INDEPENDENT_CODE ON)

add_executable(firered_vad
  src/firered_vad.cpp
  src/frontend/fft.cc)

target_include_directories(firered_vad PRIVATE
  "${CMAKE_CURRENT_SOURCE_DIR}/src")
target_link_libraries(firered_vad PRIVATE
  firered_model_data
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
    tests/cpp/test_feature_gain.cpp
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
