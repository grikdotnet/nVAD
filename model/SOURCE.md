# Model source

## Converted NCNN model (stored in git)

`model/` holds the fp32 NCNN conversion of the FireRedVAD non-streaming `VAD`
model and its CMVN statistics. `scripts/convert_model.sh` regenerates the CMVN
files from the original weights. The tag `v1.0` has the script that made the
NCNN files.

```
e8857e956f9f8b86a6ef741ab8ab70c83ee5051e2078d7854f1c6618f9dbd0c9  firered_vad_non_stream.ncnn.param
c58c3fae3cc083d7686b8508b08d436791e29da3d2b0c9687b42193eecc671a0  firered_vad_non_stream.ncnn.bin
3c80c1c51be7d363f1d64a1d52687df163f60a060384058a83422a22bd80b5c7  cmvn_means.bin
0f577337a74e728118f323ea6a64d269de85d29d40f4a60b57cabc960ca13add  cmvn_istd.bin
```

## Converted NNEF model (stored in git)

The Rust program uses this file, with the same CMVN files as above.
`scripts/convert_model.sh` regenerates it.

```
1cc2edfcfe21e2c2ed19c2e1f9c08ef30f8bc165fa2fda8ddebb93abe9a06965  firered_vad_non_stream.nnef.tar
```

## Original weights (not stored in git)

The original files come unmodified from the Hugging Face repository
[FireRedTeam/FireRedVAD](https://huggingface.co/FireRedTeam/FireRedVAD),
revision `7990aaccc6b7aec1e527743bd30201f2c4a03b8c`. They are kept locally in
`model/pytorch/`, which git ignores. `scripts/convert_model.sh` downloads
`VAD/model.pth.tar` and `VAD/cmvn.ark` into `model/pytorch/VAD/` and checks
them against the checksums below. The project does not use `Stream-VAD` or `AED`;
their checksums are listed for reference.

License: Apache License 2.0 (see `LICENSE`).

```
c87f6f13edf0f0ec7535ddfc9cc3387d9268cb234b70182d566c5e2edf3ca473  VAD/cmvn.ark
63f4fb1b00a6b8607c118dd48efc18d5e40d67d99b7bf9aa7a8d61540cf23d71  VAD/model.pth.tar
c87f6f13edf0f0ec7535ddfc9cc3387d9268cb234b70182d566c5e2edf3ca473  Stream-VAD/cmvn.ark
ec88a8ae8ac5f004cdbd20c1eac4a9e9d12067c3d51ac5b141afa1f921fb59c9  Stream-VAD/model.pth.tar
c87f6f13edf0f0ec7535ddfc9cc3387d9268cb234b70182d566c5e2edf3ca473  AED/cmvn.ark
ad08a4e05b58ca328154e158d24cff57a2fe796ceabb63bb701544c3f7d4f7ad  AED/model.pth.tar
```

The model weight checksums match the Hugging Face LFS SHA-256 values for that
revision.

To verify the files, run from the repository root:

```sh
grep -E '^[0-9a-f]{64}  (firered|cmvn_)' model/SOURCE.md | (cd model && shasum -a 256 -c)
grep -E '^[0-9a-f]{64}  [A-Za-z-]+/' model/SOURCE.md | (cd model/pytorch && shasum -a 256 -c)
```
