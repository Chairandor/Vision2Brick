#!/usr/bin/env bash
# Run the downloaded official example with local weights and fewer sampled views.
set -euo pipefail

TASK_ROOT="$(cd -- "$(dirname -- "${BASH_SOURCE[0]}")" && pwd)"
TASK_PYTHON="${OPENMASK3D_PYTHON:-python}"
TASK_GPU="${GPU_ID:-1}"
TASK_OUTPUT="${OUTPUT_DIR:-${TASK_ROOT}/output/demo}"
TASK_SCENE="${TASK_ROOT}/resources/scene_example"
export OMP_NUM_THREADS="${OMP_NUM_THREADS:-3}"
export CUDA_DEVICE_ORDER=PCI_BUS_ID

for asset in "${TASK_SCENE}/scene_example.ply" \
  "${TASK_ROOT}/resources/scannet200_model.ckpt" \
  "${TASK_ROOT}/resources/sam_vit_h_4b8939.pth" \
  "${TASK_ROOT}/resources/clip/ViT-L-14-336px.pt"; do
  if [[ ! -s "$asset" ]]; then
    echo "Missing asset: $asset" >&2
    exit 1
  fi
done
mkdir -p "${TASK_OUTPUT}"
exec > >(tee "${TASK_OUTPUT}/run.log") 2>&1
echo "Demo GPU for mask prediction: ${TASK_GPU}; frame stride: ${FRAME_STRIDE:-50}"
cd "${TASK_ROOT}/openmask3d"

if [[ ! -s "${TASK_OUTPUT}/scene_example_masks.pt" ]]; then
  CUDA_VISIBLE_DEVICES="${TASK_GPU}" "${TASK_PYTHON}" \
    class_agnostic_mask_computation/get_masks_single_scene.py \
    general.experiment_name=demo \
    general.checkpoint="${TASK_ROOT}/resources/scannet200_model.ckpt" \
    general.train_mode=false data.test_mode=test model.num_queries=120 \
    +model._recursive_=false \
    general.use_dbscan=true general.dbscan_eps=0.95 \
    general.save_visualizations=false \
    general.scene_path="${TASK_SCENE}/scene_example.ply" \
    general.mask_save_dir="${TASK_OUTPUT}" \
    hydra.run.dir="${TASK_OUTPUT}/hydra_outputs/masks"
fi

# The original feature extractor selects a physical GPU via nvidia-smi.
# Expose all GPUs here so its selected index is also a valid CUDA index.
env -u CUDA_VISIBLE_DEVICES "${TASK_PYTHON}" compute_features_single_scene.py \
  data.masks.masks_path="${TASK_OUTPUT}/scene_example_masks.pt" \
  data.camera.poses_path="${TASK_SCENE}/pose" \
  data.camera.intrinsic_path="${TASK_SCENE}/intrinsic/intrinsic_color.txt" \
  'data.camera.intrinsic_resolution=[968,1296]' \
  data.depths.depths_path="${TASK_SCENE}/depth" \
  data.depths.depth_scale=1000 data.depths.depths_ext=.png \
  data.images.images_path="${TASK_SCENE}/color" data.images.images_ext=.jpg \
  data.point_cloud_path="${TASK_SCENE}/scene_example.ply" \
  external.sam_checkpoint="${TASK_ROOT}/resources/sam_vit_h_4b8939.pth" \
  external.clip_model="${TASK_ROOT}/resources/clip/ViT-L-14-336px.pt" \
  openmask3d.frequency="${FRAME_STRIDE:-50}" \
  openmask3d.top_k="${TOP_K_VIEWS:-3}" \
  openmask3d.num_random_rounds="${SAM_ROUNDS:-3}" \
  output.output_directory="${TASK_OUTPUT}" output.save_crops=true \
  gpu.optimize_gpu_usage=false \
  hydra.run.dir="${TASK_OUTPUT}/hydra_outputs/features"

echo "Demo results: ${TASK_OUTPUT}"
