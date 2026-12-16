"""Check optimized boolean membership against the original float-mask projection."""
import json
from pathlib import Path
import time
from types import SimpleNamespace

import numpy as np
import torch

from openmask3d.data.load import Camera, PointCloud
from openmask3d.mask_features_computation.features_extractor import PointProjector


def main():
    root = Path(__file__).resolve().parents[1]
    scene = root / 'resources/custom_scenes/redwood'
    masks = np.asarray(torch.load(root / 'output/custom_scenes/redwood/redwood_masks.pt', map_location='cpu'))
    camera = Camera(str(scene / 'intrinsic/intrinsic_color.txt'), [480, 640],
                    str(scene / 'pose'), str(scene / 'depth'), '.png', 1000.)
    points = PointCloud(str(scene / 'redwood.ply'))
    start = time.perf_counter()
    optimized = PointProjector(camera, points, SimpleNamespace(masks=masks, num_masks=masks.shape[1]), .05, np.arange(5))
    optimized_seconds = time.perf_counter() - start
    legacy = np.zeros_like(optimized.visible_points_in_view_in_mask)
    start = time.perf_counter()
    for view in range(5):
        for instance in range(masks.shape[1]):
            visible = (masks[:, instance] * optimized.visible_points_view[view]) > 0
            pixel = optimized.projected_points[view][visible]
            if len(pixel):
                legacy[view, instance, pixel[:, 1], pixel[:, 0]] = True
    legacy_seconds = time.perf_counter() - start
    np.testing.assert_array_equal(legacy, optimized.visible_points_in_view_in_mask)
    counts = legacy.sum(axis=2).sum(axis=2)
    expected_views = np.argsort(-counts, axis=0)[:3].T
    np.testing.assert_array_equal(expected_views, optimized.get_top_k_indices_per_mask(3))
    result = {'projected_visibility_equal': True, 'selected_views_equal': True,
              'instances': masks.shape[1], 'views': 5,
              'legacy_membership_seconds': legacy_seconds, 'optimized_total_seconds': optimized_seconds}
    (root / 'output/custom_scenes/mask_projection_validation.json').write_text(json.dumps(result, indent=2))
    print('Projection membership parity:', result, flush=True)


if __name__ == '__main__':
    main()
