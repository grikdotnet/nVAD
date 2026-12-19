#ifndef FIRERED_MODEL_DATA_H_
#define FIRERED_MODEL_DATA_H_

#include <stddef.h>

namespace vad {
namespace model_data {

// The model files, embedded by cmake/embed_files.cmake (see CMakeLists.txt,
// target firered_model_data). Sizes do not count the NUL after kParam.
extern const char kParam[];                 // NCNN text param, NUL-terminated
extern const size_t kParamSize;
extern const unsigned char kWeights[];      // NCNN weights, 4-byte aligned
extern const size_t kWeightsSize;
extern const unsigned char kCmvnMeans[];    // 80 little-endian float32
extern const size_t kCmvnMeansSize;
extern const unsigned char kCmvnIstd[];     // 80 little-endian float32
extern const size_t kCmvnIstdSize;

}  // namespace model_data
}  // namespace vad

#endif  // FIRERED_MODEL_DATA_H_
