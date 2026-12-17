#ifndef FIRERED_CMVN_H_
#define FIRERED_CMVN_H_

#include <stdio.h>
#include <vector>

namespace vad {

// Reads a raw little-endian float32 file into vec. Returns false when the file
// cannot be opened or read, or its size is not a multiple of 4 bytes.
inline bool load_binary_vector(const char* path, std::vector<float>& vec)
{
    FILE* fp = fopen(path, "rb");
    if (!fp) return false;
    long size = -1;
    if (fseek(fp, 0, SEEK_END) == 0) size = ftell(fp);
    if (size < 0 || size % sizeof(float) != 0 || fseek(fp, 0, SEEK_SET) != 0)
    {
        fclose(fp);
        return false;
    }
    size_t dim = size / sizeof(float);
    vec.resize(dim);
    bool ok = fread(vec.data(), sizeof(float), dim, fp) == dim;
    fclose(fp);
    return ok;
}

// Normalizes features in place: f = (f - mean) * istd, per dimension.
// feat holds num_frames rows of feat_dim values. Does nothing when means or
// istd have fewer than feat_dim values.
inline void apply_cmvn(const std::vector<float>& means,
                       const std::vector<float>& istd,
                       std::vector<float>& feat,
                       int num_frames, int feat_dim)
{
    if (means.size() < (size_t)feat_dim || istd.size() < (size_t)feat_dim) return;
    for (int t = 0; t < num_frames; ++t)
    {
        float* f = feat.data() + t * feat_dim;
        for (int d = 0; d < feat_dim; ++d)
        {
            f[d] = (f[d] - means[d]) * istd[d];
        }
    }
}

}  // namespace vad

#endif  // FIRERED_CMVN_H_
