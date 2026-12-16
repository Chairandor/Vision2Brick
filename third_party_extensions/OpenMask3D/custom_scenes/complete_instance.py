"""Recover instance 45's missing source surface with multi-view SAM and cap holes."""
import argparse
import json
from pathlib import Path

import numpy as np
import open3d as o3d
from PIL import Image, ImageDraw
from scipy import ndimage

from .prepare import ROOT


BASE = ROOT / 'output/exports/jackjack_dense_doll'
DESTINATION = BASE / 'completion'
SCENE = ROOT / 'resources/custom_scenes/jackjack_dense'
VIEWS = [0, 4, 8, 12, 16, 20, 24, 28, 31]


def inputs():
    manifest = json.loads((SCENE / 'manifest.json').read_text())
    source = o3d.io.read_triangle_mesh(manifest['source_mesh'])
    source.transform(np.asarray(manifest['upright_from_source']))
    seed = o3d.io.read_triangle_mesh(str(BASE / 'a_baby_doll_rank1_instance45_mesh.ply'))
    ids = np.load(BASE / 'a_baby_doll_rank1_instance45_source_vertex_indices.npy')
    np.testing.assert_allclose(np.asarray(source.vertices)[ids], np.asarray(seed.vertices), atol=1e-9, rtol=0)
    labels, counts, _ = seed.cluster_connected_triangles()
    core_faces = np.asarray(seed.triangles)[np.asarray(labels) == np.argmax(counts)]
    core_ids = ids[np.unique(core_faces)]
    vertices = np.asarray(source.vertices)
    lower, upper = vertices[core_ids].min(axis=0), vertices[core_ids].max(axis=0)
    padding = np.array([.04, .04, .035])
    roi_ids = np.flatnonzero(np.all((vertices >= lower - padding) & (vertices <= upper + padding), axis=1))
    return manifest, source, core_ids, roi_ids


def project(vertices, manifest, view):
    pose = np.linalg.inv(np.loadtxt(SCENE / 'pose' / f'{view}.txt'))
    camera = vertices @ pose[:3, :3].T + pose[:3, 3]
    intrinsic = np.asarray(manifest['intrinsic'])[:3, :3]
    homogeneous = camera @ intrinsic.T
    pixels = np.rint(homogeneous[:, :2] / homogeneous[:, 2:3]).astype(int)
    depth = np.asarray(Image.open(SCENE / 'depth' / f'{view}.png'), dtype=float) / manifest['depth_scale']
    height, width = depth.shape
    inside = ((camera[:, 2] > .01) & (pixels[:, 0] >= 0) & (pixels[:, 0] < width) &
              (pixels[:, 1] >= 0) & (pixels[:, 1] < height))
    visible = np.zeros(len(vertices), dtype=bool)
    observed = depth[pixels[inside, 1], pixels[inside, 0]]
    visible[inside] = (observed > 0) & (np.abs(observed - camera[inside, 2]) < .015)
    return pixels, visible


def spread_points(points, count=12):
    points = np.unique(points, axis=0)
    chosen = [np.argmin(np.linalg.norm(points - points.mean(axis=0), axis=1))]
    distance = np.full(len(points), np.inf)
    for _ in range(min(count, len(points)) - 1):
        distance = np.minimum(distance, np.linalg.norm(points - points[chosen[-1]], axis=1))
        chosen.append(np.argmax(distance))
    return points[chosen]


def segment(device):
    from segment_anything import SamPredictor, sam_model_registry
    manifest, source, core_ids, roi_ids = inputs()
    DESTINATION.mkdir(parents=True, exist_ok=True)
    vertices = np.asarray(source.vertices)
    model = sam_model_registry['vit_h'](checkpoint=str(ROOT / 'resources/sam_vit_h_4b8939.pth')).to(device)
    model.eval()
    predictor = SamPredictor(model)
    views = []
    for view in VIEWS:
        image = np.asarray(Image.open(SCENE / 'color' / f'{view}.jpg').convert('RGB'))
        pixels, visible = project(vertices[core_ids], manifest, view)
        positive = spread_points(pixels[visible])
        low, high = pixels[visible].min(axis=0), pixels[visible].max(axis=0)
        pad = (high - low) * np.array([.15, .16])
        low = np.maximum(low - pad, [0, 0])
        high = np.minimum(high + pad, [image.shape[1] - 1, image.shape[0] - 1])
        box = np.r_[low, high]
        negatives = np.array([[low[0], low[1]], [high[0], low[1]],
                              [low[0], high[1]], [high[0], high[1]]])
        predictor.set_image(image)
        masks, scores, _ = predictor.predict(point_coords=np.r_[positive, negatives],
                          point_labels=np.r_[np.ones(len(positive)), np.zeros(len(negatives))],
                          box=box, multimask_output=True)
        coverage = masks[:, positive[:, 1], positive[:, 0]].mean(axis=1)
        areas = masks.sum(axis=(1, 2))
        box_area = np.prod(high - low)
        merit = scores + .5 * coverage - .3 * np.maximum(areas / box_area - 1.2, 0)
        selected = int(np.argmax(merit))
        mask = masks[selected]
        Image.fromarray(mask.astype(np.uint8) * 255).save(DESTINATION / f'sam_{view:02d}.png')
        overlay = image.copy()
        overlay[mask] = (.4 * overlay[mask] + .6 * np.array([30, 255, 80])).astype(np.uint8)
        Image.fromarray(overlay).save(DESTINATION / f'sam_{view:02d}_overlay.jpg')
        row = {'view': view, 'sam_score': float(scores[selected]), 'seed_coverage': float(coverage[selected]),
               'mask_pixels': int(mask.sum()), 'box': box.tolist()}
        print(json.dumps(row), flush=True)
        views.append(row)
    (DESTINATION / 'sam_report.json').write_text(json.dumps(views, indent=2))
    sheet = Image.new('RGB', (960, 588), '#17211f')
    draw = ImageDraw.Draw(sheet)
    for index, view in enumerate(VIEWS):
        image = Image.open(DESTINATION / f'sam_{view:02d}_overlay.jpg')
        image.thumbnail((320, 180))
        x, y = index % 3 * 320, index // 3 * 196
        sheet.paste(image, (x, y + 16))
        draw.text((x + 5, y), f'View {view}: SAM foreground', fill='white')
    sheet.save(DESTINATION / 'sam_views.jpg')


def mesh_stats(mesh):
    import trimesh
    faces = np.asarray(mesh.triangles)
    edges = np.sort(np.r_[faces[:, :2], faces[:, 1:], faces[:, [2, 0]]], axis=1)
    _, counts = np.unique(edges, axis=0, return_counts=True)
    check = trimesh.Trimesh(vertices=np.asarray(mesh.vertices), faces=faces, process=False)
    return {'vertices': len(mesh.vertices), 'triangles': len(faces),
            'boundary_edges': int((counts == 1).sum()), 'nonmanifold_edges': int((counts > 2).sum()),
            'watertight': bool(check.is_watertight), 'winding_consistent': bool(check.is_winding_consistent)}


def render_meshes(meshes, labels, output):
    import matplotlib
    matplotlib.use('Agg')
    import matplotlib.pyplot as plt
    from matplotlib.collections import PolyCollection
    fig, axes = plt.subplots(2, len(meshes), figsize=(5.8 * len(meshes), 10), squeeze=False)
    for row, view in enumerate([31, 16]):
        pose = np.linalg.inv(np.loadtxt(SCENE / 'pose' / f'{view}.txt'))
        projections = []
        for mesh in meshes:
            camera = np.asarray(mesh.vertices) @ pose[:3, :3].T + pose[:3, 3]
            xy = camera[:, :2] / camera[:, 2:3]
            xy[:, 1] *= -1
            projections.append((camera, xy))
        all_xy = np.concatenate([item[1] for item in projections])
        center = (all_xy.min(0) + all_xy.max(0)) / 2
        span = max(np.ptp(all_xy, axis=0)) * 1.12
        for column, (mesh, (camera, xy)) in enumerate(zip(meshes, projections)):
            ax = axes[row, column]
            faces = np.asarray(mesh.triangles)
            order = np.argsort(-camera[faces, 2].mean(axis=1))
            normals = np.cross(camera[faces[:, 1]] - camera[faces[:, 0]], camera[faces[:, 2]] - camera[faces[:, 0]])
            normals /= np.maximum(np.linalg.norm(normals, axis=1, keepdims=True), 1e-12)
            light = np.array([-.25, -.3, -1.]); light /= np.linalg.norm(light)
            colors = np.asarray(mesh.vertex_colors)[faces].mean(axis=1)
            colors *= (.7 + .3 * np.abs(normals @ light))[:, None]
            ax.add_collection(PolyCollection(xy[faces][order], facecolors=colors[order],
                              edgecolors='none', linewidths=0, rasterized=True))
            ax.set_xlim(center[0] - span / 2, center[0] + span / 2)
            ax.set_ylim(center[1] - span / 2, center[1] + span / 2)
            ax.set_aspect('equal'); ax.set_xticks([]); ax.set_yticks([])
            ax.set_facecolor('#f5f6f7')
            for spine in ax.spines.values(): spine.set_color('#ced4d9')
            ax.set_title(labels[column] + (' | front' if row == 0 else ' | rear'), fontsize=12)
    fig.suptitle('JackJack dense - instance 45 | mesh completion', fontsize=17, y=.98)
    fig.text(.5, .015, 'Matched cameras and scale. Recovered surfaces come from the source reconstruction; unseen closure is inferred.', ha='center', fontsize=10)
    fig.subplots_adjust(left=.025, right=.985, top=.90, bottom=.045, hspace=.15, wspace=.04)
    fig.savefig(output, dpi=150, facecolor='white')
    plt.close(fig)


def repair():
    from scipy.spatial import cKDTree
    observed = o3d.io.read_triangle_mesh(str(DESTINATION / 'instance45_recovered_surface.ply'))
    points = o3d.geometry.PointCloud()
    points.points = observed.vertices
    observed.compute_vertex_normals()
    points.normals = observed.vertex_normals
    points.colors = observed.vertex_colors
    intermediate = DESTINATION / 'instance45_poisson_intermediate.ply'
    if intermediate.exists() and intermediate.stat().st_mtime >= (DESTINATION / 'instance45_recovered_surface.ply').stat().st_mtime:
        completed = o3d.io.read_triangle_mesh(str(intermediate))
    else:
        print('Starting Poisson completion of recovered surface', flush=True)
        completed, _ = o3d.geometry.TriangleMesh.create_from_point_cloud_poisson(
            points, depth=10, scale=1.15, linear_fit=True, n_threads=3)
        labels, counts, _ = completed.cluster_connected_triangles()
        completed.remove_triangles_by_mask(np.asarray(labels) != np.argmax(counts))
        completed.remove_unreferenced_vertices()
    print('Poisson result:', mesh_stats(completed), flush=True)
    assert o3d.io.write_triangle_mesh(str(intermediate), completed)
    closure_method = 'Poisson implicit closure'
    if not mesh_stats(completed)['watertight']:
        original_positions = np.array(completed.vertices, copy=True)
        tensor = o3d.t.geometry.TriangleMesh.from_legacy(completed, vertex_dtype=o3d.core.Dtype.Float64)
        filled_tensor = tensor.fill_holes(hole_size=.2)
        filled_indices = np.array(filled_tensor.triangle.indices.numpy(), copy=True)
        if filled_tensor.vertex.positions.shape[0] != len(original_positions):
            raise ValueError('Boundary triangulation unexpectedly changed vertex count')
        # VTK triangulates using existing vertices. Preserve a separate coordinate
        # copy rather than relying on the tensor/VTK output buffer lifetime.
        capped = o3d.geometry.TriangleMesh(o3d.utility.Vector3dVector(original_positions),
                                         o3d.utility.Vector3iVector(filled_indices))
        capped.orient_triangles()
        if mesh_stats(capped)['watertight'] and mesh_stats(capped)['winding_consistent'] and capped.is_vertex_manifold():
            completed = capped
            closure_method = 'Poisson surface reconstruction plus triangulation of remaining boundary loops'
            print('Boundary triangulation passed closed-manifold and winding checks', flush=True)
    if not mesh_stats(completed)['watertight']:
        raise ValueError('Boundary closure failed its manifold check')
    import trimesh
    check = trimesh.Trimesh(vertices=np.asarray(completed.vertices), faces=np.asarray(completed.triangles), process=False)
    if check.volume < 0:
        completed.triangles = o3d.utility.Vector3iVector(np.asarray(completed.triangles)[:, [0, 2, 1]])
    tree = cKDTree(np.asarray(observed.vertices))
    distance, neighbors = tree.query(np.asarray(completed.vertices), k=4)
    if distance[:, 0].max() > .05 or np.quantile(distance[:, 0], .95) > .002:
        raise ValueError('Completed geometry deviates excessively from observed surface')
    weights = 1 / np.maximum(distance, 1e-6) ** 2
    colors = (np.asarray(observed.vertex_colors)[neighbors] * weights[:, :, None]).sum(1) / weights.sum(1)[:, None]
    completed.vertex_colors = o3d.utility.Vector3dVector(np.clip(colors, 0, 1))
    completed.compute_vertex_normals()
    after = mesh_stats(completed)
    if not after['watertight'] or not after['winding_consistent'] or after['boundary_edges'] or after['nonmanifold_edges']:
        raise ValueError(f'Completion remains open: {after}')
    assert o3d.io.write_triangle_mesh(str(DESTINATION / 'instance45_completed_mesh.ply'), completed)
    from trimesh.exchange.obj import export_obj
    exported = trimesh.Trimesh(vertices=np.asarray(completed.vertices), faces=np.asarray(completed.triangles),
                 vertex_normals=np.asarray(completed.vertex_normals),
                 vertex_colors=np.rint(np.asarray(completed.vertex_colors) * 255).astype(np.uint8), process=False)
    obj_text = export_obj(exported, digits=16, include_texture=False)
    (DESTINATION / 'instance45_completed_mesh.obj').write_text(obj_text.rstrip('\n') + '\n')
    before = o3d.io.read_triangle_mesh(str(BASE / 'a_baby_doll_rank1_instance45_mesh.ply'))
    report = {'original': mesh_stats(before), 'recovered': mesh_stats(observed), 'completed': after,
              'nearest_observed_distance_m': {'median': float(np.median(distance[:, 0])),
                  'p95': float(np.quantile(distance[:, 0], .95)), 'max': float(distance[:, 0].max())},
              'method': 'Nine-view SAM foreground consensus recovers source triangles, followed by Poisson surface closure; colors transferred from recovered source surface. Unseen bottom surfaces are inferred.',
              'closure_method': closure_method,
              'coordinate_system': 'Same prepared Z-up coordinates as original instance45 export'}
    (DESTINATION / 'completion_report.json').write_text(json.dumps(report, indent=2))
    render_meshes([before, completed], ['Before: incomplete mask', 'After: completed mesh'], DESTINATION / 'before_after.png')
    print(json.dumps(report), flush=True)


def recover():
    manifest, source, core_ids, roi_ids = inputs()
    vertices = np.asarray(source.vertices)
    support, observations = np.zeros(len(roi_ids), dtype=int), np.zeros(len(roi_ids), dtype=int)
    for view in VIEWS:
        pixels, visible = project(vertices[roi_ids], manifest, view)
        foreground = np.asarray(Image.open(DESTINATION / f'sam_{view:02d}.png')) > 0
        foreground = ndimage.binary_dilation(foreground, iterations=1)
        observations += visible
        support[visible] += foreground[pixels[visible, 1], pixels[visible, 0]]
    accepted = (support >= 2) & (support / np.maximum(observations, 1) >= .75)
    selected = np.zeros(len(vertices), dtype=bool)
    selected[core_ids] = True
    selected[roi_ids[accepted]] = True
    faces = np.asarray(source.triangles)
    faces = faces[np.all(selected[faces], axis=1)]
    used = np.unique(faces)
    mapping = np.full(len(vertices), -1, dtype=int)
    mapping[used] = np.arange(len(used))
    mesh = o3d.geometry.TriangleMesh()
    mesh.vertices = o3d.utility.Vector3dVector(vertices[used])
    mesh.vertex_colors = o3d.utility.Vector3dVector(np.asarray(source.vertex_colors)[used])
    mesh.triangles = o3d.utility.Vector3iVector(mapping[faces])
    labels, counts, _ = mesh.cluster_connected_triangles()
    mesh.remove_triangles_by_mask(np.asarray(labels) != np.argmax(counts))
    mesh.remove_unreferenced_vertices()
    mesh.compute_vertex_normals()
    assert o3d.io.write_triangle_mesh(str(DESTINATION / 'instance45_recovered_surface.ply'), mesh)
    np.savez_compressed(DESTINATION / 'recovery_votes.npz', roi_source_vertex_indices=roi_ids,
                        observations=observations, foreground_votes=support)
    report = {'seed_vertices': len(core_ids), 'roi_vertices': len(roi_ids),
              'accepted_vertices': int(accepted.sum()), 'recovered': mesh_stats(mesh)}
    (DESTINATION / 'recovery_report.json').write_text(json.dumps(report, indent=2))
    print(json.dumps(report), flush=True)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--stage', choices=['sam', 'recover', 'repair'], required=True)
    parser.add_argument('--device', default='cuda:1')
    args = parser.parse_args()
    if args.stage == 'sam': segment(args.device)
    elif args.stage == 'recover': recover()
    else: repair()


if __name__ == '__main__':
    main()
