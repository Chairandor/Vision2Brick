"""Prepare and run OpenMask3D on the user-selected reconstruction meshes."""
import argparse
import gc
import json
import os
from pathlib import Path
import subprocess
import sys
import time

import numpy as np

from .prepare import ROOT, SCENES, SOURCE, prepare


def write_summary(path, summary):
    temporary = path.with_suffix('.tmp')
    temporary.write_text(json.dumps(summary, indent=2, ensure_ascii=False))
    temporary.replace(path)


def run_stage(name, stage, arguments, output, environment):
    log_path = output / f'{stage}.log'
    print(f'[{name}] Starting {stage}; log={log_path}', flush=True)
    start = time.perf_counter()
    with log_path.open('w') as log:
        result = subprocess.run([sys.executable, '-u', '-B', *arguments],
                                cwd=ROOT / 'openmask3d', env=environment,
                                stdout=log, stderr=subprocess.STDOUT)
    if result.returncode:
        tail = log_path.read_text(errors='replace')[-5000:]
        raise RuntimeError(f'{stage} exited {result.returncode}: {tail}')
    elapsed = round(time.perf_counter() - start, 2)
    print(f'[{name}] {stage} complete ({elapsed}s)', flush=True)
    return elapsed


def make_report(name, manifest, output, model, device):
    import clip
    import open3d as o3d
    from PIL import Image, ImageDraw
    import torch

    masks = np.asarray(torch.load(output / f'{name}_masks.pt', map_location='cpu'))
    features = np.load(output / f'{name}_openmask3d_features.npy').astype(np.float32)
    pcd = o3d.io.read_point_cloud(manifest['point_cloud'])
    if masks.shape != (manifest['num_points'], len(features)) or features.shape[1] != 768:
        raise ValueError('Output mask/feature dimensions do not match the prepared scene')
    if not np.isfinite(features).all():
        raise ValueError('Nonfinite instance features')
    norms = np.linalg.norm(features, axis=1)
    valid = norms > 1e-3
    if not valid.any():
        raise ValueError('No instances have valid semantic features')
    normalized = features / np.maximum(norms[:, None], 1e-8)
    queries = manifest['queries']
    with torch.no_grad():
        text = model.encode_text(clip.tokenize(queries).to(device)).float()
        text /= text.norm(dim=-1, keepdim=True)
    scores = normalized @ text.cpu().numpy().T
    scores[~valid] = -np.inf
    query_results = []
    for query_index, query in enumerate(queries):
        order = np.argsort(-scores[:, query_index])
        order = order[np.isfinite(scores[order, query_index])][:3]
        folder = output / 'queries' / query.replace(' ', '_')
        folder.mkdir(parents=True, exist_ok=True)
        matches = []
        for rank, instance_id in enumerate(order, 1):
            indices = np.flatnonzero(masks[:, instance_id] > .5)
            filename = folder / f'rank_{rank}_instance_{instance_id}.ply'
            if not o3d.io.write_point_cloud(str(filename), pcd.select_by_index(indices.tolist())):
                raise RuntimeError(f'Failed to export {filename}')
            crops = sorted((output / 'crops').glob(f'crop{instance_id}_*_0.png'))[:3]
            matches.append({'rank': rank, 'instance_id': int(instance_id),
                            'similarity': float(scores[instance_id, query_index]),
                            'num_points': len(indices), 'ply': str(filename),
                            'crops': [str(path) for path in crops]})
        report = {'query': query, 'score_type': 'cosine_similarity', 'matches': matches}
        (folder / 'results.json').write_text(json.dumps(report, indent=2))
        # Save a compact contact sheet for checking the actual image evidence.
        sheet = Image.new('RGB', (900, 230), '#17211f')
        draw = ImageDraw.Draw(sheet)
        draw.text((12, 8), f'{name}: {query}', fill='#c8efda')
        for column, match in enumerate(matches):
            if match['crops']:
                with Image.open(match['crops'][0]) as image:
                    image = image.convert('RGB')
                    image.thumbnail((285, 170))
                    sheet.paste(image, (column * 300 + (300 - image.width) // 2, 35))
            draw.text((column * 300 + 12, 210),
                      f"#{match['rank']} instance {match['instance_id']}  {match['similarity']:.3f}",
                      fill='#c8efda')
        sheet.save(folder / 'preview.jpg', quality=92)
        query_results.append(report)
    # Deterministic instance-colored point cloud; original point order is retained.
    labels = np.full(len(masks), -1, dtype=np.int32)
    for instance_id in range(masks.shape[1]):
        labels[(labels < 0) & (masks[:, instance_id] > .5)] = instance_id
    palette = np.random.default_rng(0).uniform(.15, .95, (masks.shape[1], 3))
    colors = np.full((len(masks), 3), .45)
    assigned = labels >= 0
    colors[assigned] = palette[labels[assigned]]
    pcd.colors = o3d.utility.Vector3dVector(colors)
    o3d.io.write_point_cloud(str(output / f'{name}_instances.ply'), pcd)
    report = {'name': name, 'num_points': masks.shape[0], 'num_masks': masks.shape[1],
              'valid_features': int(valid.sum()), 'num_views': manifest['prepared_frames'],
              'source_mesh': manifest['source_mesh'], 'point_cloud': manifest['point_cloud'],
              'queries': query_results}
    (output / 'results.json').write_text(json.dumps(report, indent=2))
    return report


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--scenes', nargs='+', choices=list(SCENES), default=list(SCENES))
    parser.add_argument('--source-root', type=Path, default=SOURCE)
    parser.add_argument('--gpu', type=int, default=1)
    parser.add_argument('--max-frames', type=int, default=32)
    parser.add_argument('--max-width', type=int, default=640)
    parser.add_argument('--prepare-only', action='store_true')
    parser.add_argument('--skip-prepare', action='store_true')
    parser.add_argument('--summary-path', type=Path)
    args = parser.parse_args()
    if args.max_frames < 1 or args.max_width < 16:
        parser.error('Invalid preparation size')
    base = ROOT / 'output/custom_scenes'
    base.mkdir(parents=True, exist_ok=True)
    summary_path = args.summary_path.resolve() if args.summary_path else base / 'batch_summary.json'
    summary_path.parent.mkdir(parents=True, exist_ok=True)
    summary = json.loads(summary_path.read_text()) if summary_path.exists() else {}
    for previous_name in SCENES:
        previous_report = base / previous_name / 'results.json'
        if previous_name not in args.scenes and previous_report.exists():
            previous = json.loads(previous_report.read_text())
            summary.setdefault(previous_name, {}).update(
                status='complete', num_points=previous['num_points'],
                num_masks=previous['num_masks'], valid_features=previous['valid_features'])
    succeeded = []
    failures = []
    for name in args.scenes:
        output = base / name
        output.mkdir(exist_ok=True)
        start = time.perf_counter()
        entry = {'status': 'preparing'}
        summary[name] = entry
        write_summary(summary_path, summary)
        try:
            if args.skip_prepare:
                manifest = json.loads((ROOT / 'resources/custom_scenes' / name / 'manifest.json').read_text())
            else:
                manifest = prepare(name, args.source_root, args.max_frames, args.max_width)
            entry.update(status='prepared', num_points=manifest['num_points'],
                         prepared_frames=manifest['prepared_frames'], depth_scale=manifest['depth_scale'])
            write_summary(summary_path, summary)
            if args.prepare_only:
                continue
            environment = os.environ.copy()
            environment['OMP_NUM_THREADS'] = '3'
            environment['CUDA_DEVICE_ORDER'] = 'PCI_BUS_ID'
            environment['CUDA_VISIBLE_DEVICES'] = str(args.gpu)
            masks_path = output / f'{name}_masks.pt'
            if not masks_path.exists():
                entry['status'] = 'masks_running'
                write_summary(summary_path, summary)
                entry['mask_seconds'] = run_stage(name, 'masks', [
                    'class_agnostic_mask_computation/get_masks_single_scene.py',
                    f'general.experiment_name=custom_{name}',
                    f'general.checkpoint={ROOT}/resources/scannet200_model.ckpt',
                    'general.train_mode=false', 'data.test_mode=test', 'model.num_queries=120',
                    '+model._recursive_=false', 'general.use_dbscan=true', 'general.dbscan_eps=0.95',
                    'general.save_visualizations=false', f'general.scene_path={manifest["point_cloud"]}',
                    f'general.mask_save_dir={output}', f'hydra.run.dir={output}/hydra_outputs/masks',
                ], output, environment)
            features_path = output / f'{name}_openmask3d_features.npy'
            if not features_path.exists():
                entry['status'] = 'features_running'
                write_summary(summary_path, summary)
                environment.pop('CUDA_VISIBLE_DEVICES', None)
                scene = Path(manifest['point_cloud']).parent
                entry['feature_seconds'] = run_stage(name, 'features', [
                    'compute_features_single_scene.py', f'data.masks.masks_path={masks_path}',
                    f'data.camera.poses_path={scene}/pose',
                    f'data.camera.intrinsic_path={scene}/intrinsic/intrinsic_color.txt',
                    f'data.camera.intrinsic_resolution={json.dumps(manifest["resolution_hw"], separators=(",", ":"))}',
                    f'data.depths.depths_path={scene}/depth', f'data.depths.depth_scale={manifest["depth_scale"]}',
                    'data.depths.depths_ext=.png', f'data.images.images_path={scene}/color',
                    'data.images.images_ext=.jpg', f'data.point_cloud_path={manifest["point_cloud"]}',
                    f'external.sam_checkpoint={ROOT}/resources/sam_vit_h_4b8939.pth',
                    f'external.clip_model={ROOT}/resources/clip/ViT-L-14-336px.pt',
                    'openmask3d.frequency=1', 'openmask3d.top_k=3', 'openmask3d.num_random_rounds=3',
                    '+openmask3d.cache_sam_embeddings=true',
                    f'openmask3d.vis_threshold={manifest["visibility_threshold_m"]}',
                    f'output.output_directory={output}', 'output.save_crops=true',
                    'gpu.optimize_gpu_usage=false', f'+gpu.device=cuda:{args.gpu}',
                    f'hydra.run.dir={output}/hydra_outputs/features',
                ], output, environment)
            entry['status'] = 'features_complete'
            entry['elapsed_seconds'] = round(time.perf_counter() - start, 2)
            succeeded.append((name, manifest, output))
        except Exception as error:
            entry.update(status='failed', error=str(error))
            failures.append(name)
            print(f'[{name}] FAILED: {error}', flush=True)
        write_summary(summary_path, summary)
        gc.collect()
    if succeeded:
        import clip
        device = f'cuda:{args.gpu}'
        model, _ = clip.load(str(ROOT / 'resources/clip/ViT-L-14-336px.pt'), device=device)
        for name, manifest, output in succeeded:
            try:
                result = make_report(name, manifest, output, model, device)
                summary[name].update(status='complete', num_masks=result['num_masks'],
                                     valid_features=result['valid_features'])
                print(f'[{name}] COMPLETE: {result["num_masks"]} masks, '
                      f'{result["valid_features"]} valid features; {output}', flush=True)
            except Exception as error:
                summary[name].update(status='report_failed', error=str(error))
                failures.append(name)
                print(f'[{name}] Report failed: {error}', flush=True)
            write_summary(summary_path, summary)
            gc.collect()
    print(f'Batch summary: {summary_path}', flush=True)
    if failures:
        raise SystemExit(1)


if __name__ == '__main__':
    main()
