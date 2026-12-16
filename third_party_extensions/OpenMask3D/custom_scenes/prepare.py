"""Read source reconstructions without modifying them and prepare aligned inputs."""
import os
import json
from pathlib import Path

import numpy as np
from PIL import Image

ROOT = Path(__file__).resolve().parents[1]
SOURCE = Path(os.environ.get('OPENMASK3D_SOURCE', ROOT / 'demo_data'))
SCENES = {
    'redwood': {'mesh': 'redwood_output/redwood_tsdf_mesh.ply',
                'data': 'open3d_data/extract/SampleRedwoodRGBDImages', 'threshold': .05,
                'queries': ['a chair', 'a table', 'a wall']},
    'lion': {'mesh': 'result_batches/2026-10-07_pose_estimation_experiment_batch01/lion_known_full/model/mesh_raw.ply',
             'data': 'intrinsic3d/lion-rgbd', 'threshold': .05,
             'queries': ['a lion sculpture', 'a lion relief on a wall', 'a wall']},
    'jackjack': {'mesh': 'result_batches/2026-09-30_jackjack_batch01/model/integrated.ply',
                 'data': 'jackjack_extracted', 'threshold': .03,
                 'queries': ['a toy doll', 'a baby doll', 'a carpet']},
    'jackjack_dense': {'mesh': 'result_batches/2026-10-04_jackjack_dense_batch01/model/integrated.ply',
                       'data': 'jackjack_dense_extracted', 'threshold': .03,
                       'queries': ['a toy doll', 'a baby doll', 'a carpet']},
    'lounge': {'mesh': 'result_batches/2026-10-05_lounge_tsdf_batch01/model/lounge_tsdf.ply',
               'data': 'open3d_data/extract/LoungeRGBDImages', 'threshold': .10,
               'queries': ['a chair', 'a sofa', 'a table']},
    'fountain': {'mesh': 'fountain_output/fountain_tsdf_mesh.ply',
                 'data': 'open3d_data/extract/SampleFountainRGBDImages', 'threshold': .10,
                 'queries': ['a fountain', 'a plant', 'a wall']},
}


def read_log(path):
    lines = [line.strip() for line in Path(path).read_text().splitlines() if line.strip()]
    if len(lines) % 5:
        raise ValueError(f'Invalid five-line trajectory log: {path}')
    return [(tuple(map(int, lines[i].split())),
             np.array([list(map(float, lines[i + j].split())) for j in range(1, 5)]))
            for i in range(0, len(lines), 5)]


def scale_intrinsic(intrinsic, original_size, target_size):
    sx, sy = target_size[0] / original_size[0], target_size[1] / original_size[1]
    result = np.array(intrinsic, dtype=float, copy=True)
    result[0, 0] *= sx
    result[1, 1] *= sy
    result[0, 2] = (result[0, 2] + .5) * sx - .5
    result[1, 2] = (result[1, 2] + .5) * sy - .5
    return result


def up_rotation(poses):
    # Camera +Y points down. Use its mean opposite direction as approximate gravity-up.
    up = -np.mean(np.asarray(poses)[:, :3, 1], axis=0)
    length = np.linalg.norm(up)
    if length < .2:
        raise ValueError('Camera up directions disagree; cannot infer a stable upright frame')
    up /= length
    target = np.array([0., 0., 1.])
    cross = np.cross(up, target)
    dot = np.clip(up @ target, -1., 1.)
    transform = np.eye(4)
    if dot < -1 + 1e-8:
        transform[:3, :3] = np.diag([1., -1., -1.])
    elif dot < 1 - 1e-8:
        skew = np.array([[0, -cross[2], cross[1]], [cross[2], 0, -cross[0]], [-cross[1], cross[0], 0]])
        transform[:3, :3] = np.eye(3) + skew + skew @ skew / (1 + dot)
    return transform, up


def projection_score(points, frames, poses, intrinsic, depth_scale):
    selected = np.unique(np.linspace(0, len(frames) - 1, min(5, len(frames)), dtype=int))
    sample = points[np.random.default_rng(0).choice(len(points), min(20000, len(points)), replace=False)]
    diagnostics = []
    for index in selected:
        depth = np.asarray(Image.open(frames[index]['depth']), dtype=float) / depth_scale
        world_to_camera = np.linalg.inv(poses[index])
        camera = sample @ world_to_camera[:3, :3].T + world_to_camera[:3, 3]
        positive = camera[:, 2] > .01
        camera = camera[positive]
        if not len(camera):
            diagnostics.append({'frame': int(index), 'inside': 0, 'fraction_within_5cm': 0.})
            continue
        pixels = camera @ intrinsic.T
        pixels = (pixels[:, :2] / pixels[:, 2:3]).astype(int)
        inside = ((pixels[:, 0] >= 0) & (pixels[:, 0] < depth.shape[1]) &
                  (pixels[:, 1] >= 0) & (pixels[:, 1] < depth.shape[0]))
        pixels, camera = pixels[inside], camera[inside]
        sensor = depth[pixels[:, 1], pixels[:, 0]]
        observed = sensor > 0
        residuals = np.abs(sensor[observed] - camera[observed, 2])
        diagnostics.append({'frame': int(index), 'inside': int(inside.sum()),
                            'fraction_within_5cm': float(np.mean(residuals < .05)) if len(residuals) else 0.,
                            'median_depth_error_m': float(np.median(residuals)) if len(residuals) else None})
    return float(np.median([row['fraction_within_5cm'] for row in diagnostics])), diagnostics


def source_records(name, source_root, max_frames):
    spec = SCENES[name]
    data = source_root / spec['data']
    prime = np.array([[525., 0, 319.5], [0, 525., 239.5], [0, 0, 1.]])
    depth_scale = 1000.
    if name == 'lion':
        colors = sorted(data.glob('frame-*.color.png'))
        frames = [{'source_id': int(p.name.split('.')[0].split('-')[1]), 'color': p,
                   'depth': p.with_name(p.name.replace('.color.', '.depth.')),
                   'pose_file': p.with_name(p.name.replace('.color.png', '.pose.txt'))} for p in colors]
        intrinsic = np.loadtxt(data / 'depthIntrinsics.txt')[:3, :3]
    else:
        color_dir = 'image' if name == 'fountain' else 'color'
        colors = sorted(p for p in (data / color_dir).iterdir() if p.suffix.lower() in {'.jpg', '.png'})
        depths = sorted((data / 'depth').glob('*.png'))
        if len(colors) != len(depths):
            raise ValueError(f'{name}: RGB and depth counts do not match')
        frames = [{'source_id': int(p.stem) if p.stem.isdigit() else i, 'color': p, 'depth': d}
                  for i, (p, d) in enumerate(zip(colors, depths))]
        if name.startswith('jackjack'):
            metadata = json.loads((data / 'intrinsic.json').read_text())
            intrinsic = np.array([[metadata['fx'], 0, metadata['cx']],
                                  [0, metadata['fy'], metadata['cy']], [0, 0, 1.]])
            depth_scale = float(metadata['open3d_depth_scale'])
            trajectory = read_log(data / 'scene/trajectory.log')
        elif name == 'lounge':
            intrinsic = prime
            trajectory = read_log(data / 'lounge_trajectory.log')
        elif name == 'redwood':
            intrinsic = prime
            trajectory = read_log(data / 'odometry.log')
        else:
            intrinsic = prime
            trajectory = read_log(data / 'scene/key.log')
        if name == 'lounge':
            by_id = {header[2]: pose for header, pose in trajectory}
            for frame in frames:
                frame['raw_pose'] = by_id[frame['source_id']]
        else:
            poses = [pose for _, pose in trajectory]
            if len(poses) == len(frames) - 1 and name == 'fountain':
                poses.append(poses[-1].copy())
                frames[-1]['reused_last_pose'] = True
            if len(poses) != len(frames):
                raise ValueError(f'{name}: {len(poses)} poses for {len(frames)} images')
            for frame, pose in zip(frames, poses):
                frame['raw_pose'] = pose
    total = len(frames)
    if not total:
        raise ValueError(f'No RGB-D frames found for {name}')
    indices = np.unique(np.linspace(0, total - 1, min(max_frames, total), dtype=int))
    frames = [frames[i] for i in indices]
    for frame in frames:
        if 'pose_file' in frame:
            frame['raw_pose'] = np.loadtxt(frame['pose_file'])
        if not frame['depth'].is_file() or not np.isfinite(frame['raw_pose']).all():
            raise ValueError(f'Invalid RGB-D or pose for frame {frame["source_id"]}')
    return frames, intrinsic, depth_scale, total


def prepare(name, source_root=SOURCE, max_frames=32, max_width=640):
    import open3d as o3d

    destination = ROOT / 'resources/custom_scenes' / name
    manifest_path = destination / 'manifest.json'
    if manifest_path.exists():
        manifest = json.loads(manifest_path.read_text())
        if manifest.get('max_frames') != max_frames or manifest.get('max_width') != max_width:
            raise ValueError(f'{destination} already uses different preparation settings')
        return manifest
    source_mesh = source_root / SCENES[name]['mesh']
    print(f'[{name}] Reading {source_mesh}', flush=True)
    pcd = o3d.io.read_point_cloud(str(source_mesh))
    points, colors = np.asarray(pcd.points), np.asarray(pcd.colors)
    if not len(points) or len(colors) != len(points) or not np.isfinite(points).all():
        raise ValueError(f'{name}: point cloud must have finite XYZ and RGB')
    frames, intrinsic, depth_scale, total = source_records(name, source_root, max_frames)
    raw_poses = [frame['raw_pose'] for frame in frames]
    candidates = {'raw_log_is_camera_to_world': raw_poses,
                  'raw_log_is_world_to_camera': [np.linalg.inv(p) for p in raw_poses]}
    alignments = {}
    for convention, poses in candidates.items():
        score, detail = projection_score(points, frames, poses, intrinsic, depth_scale)
        alignments[convention] = {'score': score, 'frames': detail}
    convention = max(alignments, key=lambda key: alignments[key]['score'])
    if alignments[convention]['score'] < .15:
        raise ValueError(f'{name}: mesh/depth alignment is insufficient: {alignments}')
    poses = candidates[convention]
    transform, source_up = up_rotation(poses)
    print(f'[{name}] {len(points):,} vertices; {len(frames)}/{total} frames; scale={depth_scale:g}; '
          f'{convention}, depth agreement={alignments[convention]["score"]:.3f}', flush=True)
    for directory in ['color', 'depth', 'pose', 'intrinsic']:
        (destination / directory).mkdir(parents=True, exist_ok=True)
    source_size = Image.open(frames[0]['depth']).size
    ratio = min(1., max_width / source_size[0])
    target_size = (round(source_size[0] * ratio), round(source_size[1] * ratio))
    output_intrinsic = scale_intrinsic(intrinsic, source_size, target_size)
    matrix = np.eye(4)
    matrix[:3, :3] = output_intrinsic
    np.savetxt(destination / 'intrinsic/intrinsic_color.txt', matrix, fmt='%.12f')
    provenance = []
    for index, (frame, pose) in enumerate(zip(frames, poses)):
        with Image.open(frame['color']) as image:
            rgb = image.convert('RGB').resize(target_size, Image.Resampling.BILINEAR)
            rgb.save(destination / 'color' / f'{index}.jpg', quality=95)
        with Image.open(frame['depth']) as image:
            if image.size != source_size:
                raise ValueError(f'{name}: depth resolutions vary')
            depth = image.resize(target_size, Image.Resampling.NEAREST)
            array = np.asarray(depth)
            if array.min() < 0 or array.max() > 65535:
                raise ValueError('Depth is not a 16-bit unsigned measurement')
            Image.fromarray(array.astype(np.uint16)).save(destination / 'depth' / f'{index}.png')
        np.savetxt(destination / 'pose' / f'{index}.txt', transform @ pose, fmt='%.12f')
        provenance.append({'index': index, 'source_id': frame['source_id'],
                           'color': str(frame['color']), 'depth': str(frame['depth']),
                           'reused_last_pose': frame.get('reused_last_pose', False)})
    output = o3d.geometry.PointCloud()
    output.points = o3d.utility.Vector3dVector(points @ transform[:3, :3].T)
    output.colors = o3d.utility.Vector3dVector(colors)
    cloud_path = destination / f'{name}.ply'
    if not o3d.io.write_point_cloud(str(cloud_path), output, write_ascii=False):
        raise RuntimeError(f'Failed to write {cloud_path}')
    manifest = {'name': name, 'source_mesh': str(source_mesh), 'point_cloud': str(cloud_path),
                'num_points': len(points), 'vertex_order_preserved': True,
                'source_extent_m': np.ptp(points, axis=0).tolist(),
                'total_source_frames': total, 'prepared_frames': len(frames),
                'max_frames': max_frames, 'max_width': max_width, 'depth_scale': depth_scale,
                'resolution_hw': [target_size[1], target_size[0]], 'intrinsic': matrix.tolist(),
                'pose_convention': convention, 'projection_alignment': alignments,
                'upright_from_source': transform.tolist(), 'estimated_source_up': source_up.tolist(),
                'visibility_threshold_m': SCENES[name]['threshold'], 'frames': provenance,
                'queries': SCENES[name]['queries']}
    manifest_path.write_text(json.dumps(manifest, indent=2))
    return manifest
