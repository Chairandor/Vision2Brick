"""Show the actual retrieved 3D mask projected onto a selected RGB-D view."""
import argparse
import json
from pathlib import Path

import numpy as np
import open3d as o3d
from PIL import Image, ImageDraw, ImageFilter
import torch

from .prepare import ROOT, SCENES


def project(points, manifest, view):
    scene = Path(manifest['point_cloud']).parent
    pose = np.linalg.inv(np.loadtxt(scene / 'pose' / f'{view}.txt'))
    camera = points @ pose[:3, :3].T + pose[:3, 3]
    camera = camera[camera[:, 2] > .01]
    intrinsic = np.asarray(manifest['intrinsic'])[:3, :3]
    projected = camera @ intrinsic.T
    pixels = (projected[:, :2] / projected[:, 2:3]).astype(int)
    with Image.open(scene / 'depth' / f'{view}.png') as image:
        depth = np.asarray(image, dtype=float) / manifest['depth_scale']
    height, width = depth.shape
    inside = ((pixels[:, 0] >= 0) & (pixels[:, 0] < width) &
              (pixels[:, 1] >= 0) & (pixels[:, 1] < height))
    pixels, camera = pixels[inside], camera[inside]
    measured = depth[pixels[:, 1], pixels[:, 0]]
    visible = (measured > 0) & (np.abs(measured - camera[:, 2]) <= manifest['visibility_threshold_m'])
    pixels = pixels[visible]
    mask = np.zeros((height, width), dtype=np.uint8)
    mask[pixels[:, 1], pixels[:, 0]] = 255
    return mask


def preview(name, rank=1):
    output = ROOT / 'output/custom_scenes' / name
    manifest = json.loads((ROOT / 'resources/custom_scenes' / name / 'manifest.json').read_text())
    report = json.loads((output / 'results.json').read_text())
    points = np.asarray(o3d.io.read_point_cloud(manifest['point_cloud']).points)
    masks = np.asarray(torch.load(output / f'{name}_masks.pt', map_location='cpu'))
    for query in report['queries']:
        if len(query['matches']) < rank:
            continue
        match = query['matches'][rank - 1]
        selected = points[masks[:, match['instance_id']] > .5]
        views = [int(Path(path).stem.split('_')[1]) for path in match['crops']]
        if not views:
            continue
        projections = [(view, project(selected, manifest, view)) for view in views]
        view, mask = max(projections, key=lambda item: np.count_nonzero(item[1]))
        with Image.open(Path(manifest['point_cloud']).parent / 'color' / f'{view}.jpg') as image:
            rgb = np.asarray(image.convert('RGB')).copy()
        # Expand projected points by one pixel solely to make sparse points legible.
        visible = np.asarray(Image.fromarray(mask).filter(ImageFilter.MaxFilter(3))) > 0
        overlay = rgb.copy()
        overlay[visible] = (.4 * rgb[visible] + .6 * np.array([40, 255, 90])).astype(np.uint8)
        height, width = mask.shape
        sheet = Image.new('RGB', (width * 2, height + 58), '#17211f')
        sheet.paste(Image.fromarray(rgb), (0, 45))
        sheet.paste(Image.fromarray(overlay), (width, 45))
        draw = ImageDraw.Draw(sheet)
        draw.text((12, 6), f"{name}: {query['query']} | rank {rank}, instance {match['instance_id']}", fill='white')
        draw.text((12, 23), f"RGB view {view} | green: depth-visible 3D mask; {len(selected):,} mesh vertices, {np.count_nonzero(mask):,} projected pixels", fill='#c8efda')
        filename = 'projection.jpg' if rank == 1 else f'projection_rank_{rank}.jpg'
        target = output / 'queries' / query['query'].replace(' ', '_') / filename
        sheet.save(target, quality=92)
        print(target, flush=True)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--scenes', nargs='+', choices=list(SCENES), default=list(SCENES))
    parser.add_argument('--rank', type=int, choices=[1, 2, 3], default=1)
    args = parser.parse_args()
    for name in args.scenes:
        preview(name, args.rank)


if __name__ == '__main__':
    main()
