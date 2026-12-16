"""Extract queried instances using original mesh faces and render a comparison."""
import argparse
import json
from pathlib import Path

import numpy as np
import open3d as o3d
import torch

from .prepare import ROOT, SCENES


def comparison(points, colors, mesh, manifest, view, query, instance_id, path):
    import matplotlib
    matplotlib.use('Agg')
    import matplotlib.pyplot as plt
    from matplotlib.collections import PolyCollection

    pose = np.linalg.inv(np.loadtxt(Path(manifest['point_cloud']).parent / 'pose' / f'{view}.txt'))

    def camera_coordinates(vertices):
        camera = vertices @ pose[:3, :3].T + pose[:3, 3]
        if (camera[:, 2] <= 0).any():
            raise ValueError('Comparison camera has geometry behind it')
        xy = camera[:, :2] / camera[:, 2:3]
        xy[:, 1] *= -1
        return camera, xy

    camera, projected = camera_coordinates(points)
    mesh_camera, mesh_projected = camera_coordinates(np.asarray(mesh.vertices))
    faces = np.asarray(mesh.triangles)
    triangles = mesh_projected[faces]
    depths = mesh_camera[faces, 2].mean(axis=1)
    face_colors = np.asarray(mesh.vertex_colors)[faces].mean(axis=1)
    normals = np.cross(mesh_camera[faces[:, 1]] - mesh_camera[faces[:, 0]],
                       mesh_camera[faces[:, 2]] - mesh_camera[faces[:, 0]])
    normals /= np.maximum(np.linalg.norm(normals, axis=1, keepdims=True), 1e-12)
    light = np.array([-.25, -.3, -1.])
    light /= np.linalg.norm(light)
    face_colors *= (.7 + .3 * np.abs(normals @ light))[:, None]
    point_order, face_order = np.argsort(-camera[:, 2]), np.argsort(-depths)
    lower, upper = projected.min(axis=0), projected.max(axis=0)
    center = (lower + upper) / 2
    span = max(upper - lower) * 1.13

    def draw(ax, surface, detail=False):
        ax.set_aspect('equal')
        ax.set_facecolor('#f5f6f7')
        if surface:
            ax.add_collection(PolyCollection(triangles[face_order],
                              facecolors=face_colors[face_order],
                              edgecolors='#68717a' if detail else 'none',
                              linewidths=.18 if detail else 0, rasterized=True))
        else:
            ax.scatter(projected[point_order, 0], projected[point_order, 1],
                       c=colors[point_order], s=4.0 if detail else .65,
                       edgecolors='none', rasterized=True)
        ax.set_xticks([])
        ax.set_yticks([])
        for spine in ax.spines.values():
            spine.set_color('#ced4d9')

    fig, axes = plt.subplots(1, 2, figsize=(13, 8), facecolor='white')
    fig.suptitle(f'{manifest["name"].replace("_", " ").title()} | prompt: "{query}" | rank 1, instance {instance_id}',
                 fontsize=16, y=.96)
    titles = [f'PLY point cloud\n{len(points):,} colored points',
              f'Triangle mesh (PLY / OBJ)\n{len(mesh.vertices):,} vertices / {len(faces):,} triangles']
    for index, ax in enumerate(axes):
        draw(ax, index == 1)
        ax.set_xlim(center[0] - span / 2, center[0] + span / 2)
        ax.set_ylim(center[1] - span / 2, center[1] + span / 2)
        ax.set_title(titles[index], fontsize=12, pad=12)
        inset = ax.inset_axes([.69, .025, .285, .285])
        draw(inset, index == 1, detail=True)
        detail_center = center + np.array([0, .2 * (upper[1] - lower[1])])
        radius = .055 * span
        inset.set_xlim(detail_center[0] - radius, detail_center[0] + radius)
        inset.set_ylim(detail_center[1] - radius, detail_center[1] + radius)
        inset.set_title('Surface detail' if index else 'Point detail', fontsize=8, pad=3)
    fig.text(.5, .055, f'Same camera (view {view}), scale and vertex colors. Mesh retains original triangles; no hole filling.',
             ha='center', fontsize=10, color='#52606b')
    fig.subplots_adjust(left=.035, right=.98, top=.86, bottom=.12, wspace=.07)
    fig.savefig(path, dpi=160, facecolor='white')
    plt.close(fig)


def export(name, query_reports, destination):
    manifest = json.loads((ROOT / 'resources/custom_scenes' / name / 'manifest.json').read_text())
    original = o3d.io.read_triangle_mesh(manifest['source_mesh'])
    if len(original.vertices) != manifest['num_points'] or not len(original.triangles):
        raise ValueError('Original mesh does not match mask vertex order')
    transform = np.asarray(manifest['upright_from_source'])
    vertices = np.asarray(original.vertices) @ transform[:3, :3].T + transform[:3, 3]
    prepared = np.asarray(o3d.io.read_point_cloud(manifest['point_cloud']).points)
    np.testing.assert_allclose(vertices, prepared, rtol=0, atol=1e-9)
    colors = np.asarray(original.vertex_colors)
    faces = np.asarray(original.triangles)
    masks = np.asarray(torch.load(ROOT / 'output/custom_scenes' / name / f'{name}_masks.pt', map_location='cpu'))
    if masks.shape[0] != len(vertices):
        raise ValueError('Mask/mesh dimension mismatch')
    destination.mkdir(parents=True, exist_ok=True)
    reports = []
    for query_report in query_reports:
        result = json.loads(query_report.read_text())
        match = result['matches'][0]
        instance_id = match['instance_id']
        selected = masks[:, instance_id] > .5
        selected_indices = np.flatnonzero(selected)
        assert len(selected_indices) == match['num_points']
        retained = faces[np.all(selected[faces], axis=1)]
        if not len(retained):
            raise ValueError(f'Instance {instance_id} has no original mesh faces')
        used = np.unique(retained)
        mapping = np.full(len(vertices), -1, dtype=np.int32)
        mapping[used] = np.arange(len(used))
        mesh = o3d.geometry.TriangleMesh()
        mesh.vertices = o3d.utility.Vector3dVector(vertices[used])
        mesh.vertex_colors = o3d.utility.Vector3dVector(colors[used])
        mesh.triangles = o3d.utility.Vector3iVector(mapping[retained])
        mesh.compute_vertex_normals()
        point_cloud = o3d.geometry.PointCloud()
        point_cloud.points = o3d.utility.Vector3dVector(vertices[selected])
        point_cloud.colors = o3d.utility.Vector3dVector(colors[selected])
        prefix = result['query'].replace(' ', '_') + f'_rank1_instance{instance_id}'
        cloud_path = destination / (prefix + '_points.ply')
        mesh_path = destination / (prefix + '_mesh.ply')
        obj_path = destination / (prefix + '_mesh.obj')
        assert o3d.io.write_point_cloud(str(cloud_path), point_cloud)
        for path in [mesh_path, obj_path]:
            if not o3d.io.write_triangle_mesh(str(path), mesh, write_triangle_uvs=False):
                raise RuntimeError(f'Failed to write {path}')
        reloaded = o3d.io.read_triangle_mesh(str(mesh_path))
        np.testing.assert_allclose(np.asarray(reloaded.vertices), vertices[used], atol=1e-9, rtol=0)
        np.testing.assert_array_equal(np.asarray(reloaded.triangles), mapping[retained])
        assert np.isfinite(np.asarray(reloaded.vertices)).all()
        np.save(destination / (prefix + '_source_vertex_indices.npy'), used)
        crop_views = [int(path.stem.split('_')[1]) for path in
                      (ROOT / 'output/custom_scenes' / name / 'crops').glob(f'crop{instance_id}_*_0.png')]
        view = max(crop_views) if crop_views else manifest['prepared_frames'] - 1
        figure = destination / (prefix + '_comparison.png')
        comparison(vertices[selected], colors[selected], mesh, manifest, view, result['query'], instance_id, figure)
        components, component_faces, _ = mesh.cluster_connected_triangles()
        row = {'query': result['query'], 'rank': 1, 'instance_id': instance_id,
               'similarity': match['similarity'], 'point_count': len(selected_indices),
               'mesh_vertices': len(mesh.vertices), 'mesh_triangles': len(mesh.triangles),
               'connected_components': len(component_faces),
               'largest_component_triangles': int(max(component_faces)),
               'source_mesh': manifest['source_mesh'], 'source_query_report': str(query_report),
               'coordinate_system': 'prepared Z-up; transform saved in scene manifest',
               'extraction': 'Retain original triangles only if all three vertices are in the queried mask. Remove unreferenced vertices. No reconstruction, smoothing or hole filling.',
               'point_cloud': str(cloud_path), 'mesh_ply': str(mesh_path), 'mesh_obj': str(obj_path),
               'comparison': str(figure), 'validation': 'PLY reload matches source vertex coordinates and retained triangle indices'}
        reports.append(row)
        print(json.dumps(row, ensure_ascii=False), flush=True)
    (destination / 'export_report.json').write_text(json.dumps(reports, ensure_ascii=False, indent=2))


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--scene', choices=list(SCENES), default='jackjack_dense')
    parser.add_argument('--query-reports', nargs='+', type=Path, required=True)
    parser.add_argument('--output', type=Path, required=True)
    args = parser.parse_args()
    export(args.scene, args.query_reports, args.output.resolve())


if __name__ == '__main__':
    main()
