#!/usr/bin/env bash
# Runtime environment for the locally prepared Prox-E installation.
# Usage: source ${V2B_WORKSPACE:?Set V2B_WORKSPACE first}/third_party/Prox-E/scripts/proxe_env.sh

set -a

export PROXE_ROOT="${V2B_WORKSPACE:?Set V2B_WORKSPACE first}/third_party/Prox-E"
export PROXE_ENV="${V2B_WORKSPACE:?Set V2B_WORKSPACE first}/.venv-prox-e"
export PROXE_DATA="${V2B_WORKSPACE:?Set V2B_WORKSPACE first}/models/prox-e"
export BLENDER_PATH="${V2B_WORKSPACE:?Set V2B_WORKSPACE first}/third_party/blender/blender"
export PROXE_DINOV2_REPO="${V2B_WORKSPACE:?Set V2B_WORKSPACE first}/third_party/dinov2"
export PROXE_DINOV2_WEIGHTS="${PROXE_DATA}/dinov2_vitl14_reg4_pretrain.pth"

export PATH="${PROXE_ENV}/bin:/usr/local/cuda-12.6/bin:${PATH:-}"
export CUDA_HOME="/usr/local/cuda-12.6"
export LD_LIBRARY_PATH="/usr/local/cuda-12.6/lib64:${LD_LIBRARY_PATH:-}"

# GCC 12 is bundled in the isolated environment; the system GCC 8 is too old
# for the PyTorch/CUDA extensions used by Prox-E.
export CC="${PROXE_ENV}/bin/x86_64-conda-linux-gnu-gcc"
export CXX="${PROXE_ENV}/bin/x86_64-conda-linux-gnu-g++"
export TORCH_CUDA_ARCH_LIST="8.0+PTX"

export TORCH_EXTENSIONS_DIR="${V2B_WORKSPACE:?Set V2B_WORKSPACE first}/.cache/prox-e/torch-extensions"
export TORCH_HOME="${V2B_WORKSPACE:?Set V2B_WORKSPACE first}/.cache/prox-e/torch"
export HF_HOME="${V2B_WORKSPACE:?Set V2B_WORKSPACE first}/.cache/prox-e/huggingface"
export HF_HUB_CACHE="${HF_HOME}/hub"
export PIP_CACHE_DIR="${V2B_WORKSPACE:?Set V2B_WORKSPACE first}/.cache/prox-e/pip"

export PROXE_TRELLIS_IMAGE_MODEL="${PROXE_DATA}/TRELLIS-image-large"
export PROXE_TRELLIS_TEXT_MODEL="${PROXE_DATA}/TRELLIS-text-large"

# FlashAttention's prebuilt wheel needs a newer glibc on this host. xFormers
# provides the compatible attention implementation for the same code paths.
export ATTN_BACKEND="xformers"
export SPARSE_ATTN_BACKEND="xformers"

# Open3D 0.18 is the newest wheel compatible with this server's old glibc,
# but it segfaults with NumPy 2.x. Prepend an isolated NumPy 1.26 runtime so
# the official Open3D voxelization code can run unchanged.
export PROXE_OPEN3D_NUMPY="${V2B_WORKSPACE:?Set V2B_WORKSPACE first}/.compat/proxe-numpy126"
export PYTHONPATH="${PROXE_OPEN3D_NUMPY}:${PROXE_ROOT}:${PROXE_ROOT}/prox_e/submodules/supergen:${PYTHONPATH:-}"

set +a
