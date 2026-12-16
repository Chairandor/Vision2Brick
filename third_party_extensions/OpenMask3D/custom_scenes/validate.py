"""Validate the actual prepared files, including mesh order and camera projection."""
import gc
import json
from pathlib import Path

import numpy as np
from PIL import Image

from .prepare import ROOT, SCENES, projection_score


def main():
    import open3d as o3d

    reports = {}
    for name in SCENES:
        folder = ROOT / 'resources/custom_scenes' / name
        manifest = json.loads((folder / 'manifest.json').read_text())
        original = o3d.io.read_point_cloud(manifest['source_mesh'])
        prepared = o3d.io.read_point_cloud(manifest['point_cloud'])
        points = np.asarray(prepared.points)
        assert len(points) == len(original.points) == manifest['num_points']
        transform = np.array(manifest['upright_from_source'])
        sample = np.linspace(0, len(points) - 1, min(1000, len(points)), dtype=int)
        expected = np.asarray(original.points)[sample] @ transform[:3, :3].T
        assert np.allclose(points[sample], expected, atol=1e-8)
        assert np.allclose(np.asarray(prepared.colors)[sample], np.asarray(original.colors)[sample], atol=1/255)
        assert np.allclose(transform[:3, :3].T @ transform[:3, :3], np.eye(3), atol=1e-8)
        assert np.isclose(np.linalg.det(transform[:3, :3]), 1.)
        frames, poses = [], []
        for index in range(manifest['prepared_frames']):
            color, depth = folder / 'color' / f'{index}.jpg', folder / 'depth' / f'{index}.png'
            with Image.open(color) as image:
                assert list(image.size[::-1]) == manifest['resolution_hw']
            with Image.open(depth) as image:
                assert list(image.size[::-1]) == manifest['resolution_hw']
            pose = np.loadtxt(folder / 'pose' / f'{index}.txt')
            assert pose.shape == (4, 4) and np.isfinite(pose).all()
            poses.append(pose)
            frames.append({'depth': depth})
        intrinsic = np.loadtxt(folder / 'intrinsic/intrinsic_color.txt')[:3, :3]
        score, detail = projection_score(points, frames, poses, intrinsic, manifest['depth_scale'])
        assert score > .15, (name, score)
        reports[name] = {'num_points': len(points), 'frames': len(frames),
                         'prepared_depth_agreement': score, 'projection_details': detail,
                         'vertex_order_and_rigid_transform': 'passed', 'rgb_depth_resolution': 'passed'}
        print(f'{name}: {len(points):,} vertices, {len(frames)} views, prepared depth agreement {score:.3f}: OK', flush=True)
        del original, prepared, points
        gc.collect()
    destination = ROOT / 'output/custom_scenes/preparation_validation.json'
    destination.write_text(json.dumps(reports, indent=2))
    print('Validation report:', destination, flush=True)


if __name__ == '__main__':
    main()
