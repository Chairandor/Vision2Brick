"""Convert instance45 vertex colors to OBJ face materials for Studio sculpture import."""
import json
from pathlib import Path
import zipfile

import cv2
import numpy as np
import open3d as o3d
from scipy.cluster.vq import kmeans2, vq
import trimesh

from .complete_instance import DESTINATION, SCENE


def preview(vertices, faces, original, converted, path, right_title='OBJ + MTL: 64 material colors'):
    import matplotlib
    matplotlib.use('Agg')
    import matplotlib.pyplot as plt
    from matplotlib.collections import PolyCollection

    pose = np.linalg.inv(np.loadtxt(SCENE / 'pose/31.txt'))
    camera = vertices @ pose[:3, :3].T + pose[:3, 3]
    xy = camera[:, :2] / camera[:, 2:3]
    xy[:, 1] *= -1
    center = (xy.min(0) + xy.max(0)) / 2
    span = max(np.ptp(xy, axis=0)) * 1.12
    order = np.argsort(-camera[faces, 2].mean(1))
    fig, axes = plt.subplots(1, 2, figsize=(12, 7))
    for ax, colors, title in zip(axes, [original, converted], ['Original vertex colors', right_title]):
        ax.add_collection(PolyCollection(xy[faces][order], facecolors=colors[order], edgecolors='none', linewidths=0, rasterized=True))
        ax.set_xlim(center[0] - span / 2, center[0] + span / 2)
        ax.set_ylim(center[1] - span / 2, center[1] + span / 2)
        ax.set_aspect('equal'); ax.set_xticks([]); ax.set_yticks([])
        ax.set_facecolor('#f5f6f7'); ax.set_title(title, fontsize=13)
        for spine in ax.spines.values(): spine.set_color('#ced4d9')
    fig.suptitle('JackJack instance45 | Studio color export', fontsize=17)
    fig.subplots_adjust(left=.025, right=.98, bottom=.04, top=.87, wspace=.05)
    fig.savefig(path, dpi=150, facecolor='white')
    plt.close(fig)


def main():
    cv2.setNumThreads(3)
    folder = DESTINATION / 'studio_color'
    folder.mkdir(exist_ok=True)
    source = o3d.io.read_triangle_mesh(str(DESTINATION / 'instance45_completed_mesh.ply'))
    vertices, faces = np.asarray(source.vertices), np.asarray(source.triangles)
    colors = np.asarray(source.vertex_colors)[faces].mean(1).astype(np.float32)
    lab = cv2.cvtColor(colors[None, :, :], cv2.COLOR_RGB2LAB)[0]
    area = .5 * np.linalg.norm(np.cross(vertices[faces[:, 1]] - vertices[faces[:, 0]],
                                       vertices[faces[:, 2]] - vertices[faces[:, 0]]), axis=1)
    rng = np.random.default_rng(45)
    indices = rng.choice(len(faces), size=30000, replace=False, p=area / area.sum())
    palette_lab, _ = kmeans2(lab[indices], 64, iter=25, minit='++', seed=45)
    labels, error = vq(lab, palette_lab)
    palette = np.clip(cv2.cvtColor(palette_lab.astype(np.float32)[None, :, :], cv2.COLOR_LAB2RGB)[0], 0, 1)
    print('Color conversion: 64 CIELAB clusters', flush=True)

    transform = json.loads((DESTINATION / 'stl_export_report.json').read_text())
    positions = vertices * transform['source_to_export_scale'] + np.asarray(transform['translation_mm'])
    obj_path = folder / 'instance45_studio_color.obj'
    mtl_path = folder / 'instance45_studio_color.mtl'
    with mtl_path.open('w') as stream:
        stream.write('# Diffuse material colors derived from original instance45 vertex colors\n')
        for index, rgb in enumerate(palette):
            rgb_text = ' '.join(f'{value:.8f}' for value in rgb)
            stream.write(f'newmtl color_{index:02d}\nKa {rgb_text}\nKd {rgb_text}\nKs 0 0 0\nNs 0\nd 1\nillum 1\n\n')
    with obj_path.open('w') as stream:
        stream.write('# Millimetres; Z up; XY centred; minimum Z = 0\n')
        stream.write(f'mtllib {mtl_path.name}\no instance45_completed\n')
        np.savetxt(stream, positions, fmt='v %.16f %.16f %.16f')
        np.savetxt(stream, np.asarray(source.vertex_normals), fmt='vn %.16f %.16f %.16f')
        for index in range(len(palette)):
            stream.write(f'usemtl color_{index:02d}\n')
            for a, b, c in faces[labels == index] + 1:
                stream.write(f'f {a}//{a} {b}//{b} {c}//{c}\n')

    # Verify the material files through an independent OBJ/MTL parser.
    loaded = trimesh.load(str(obj_path), force='scene', process=False)
    vertex_chunks, face_chunks, offset, materials = [], [], 0, []
    for geometry in loaded.geometry.values():
        vertex_chunks.append(np.asarray(geometry.vertices))
        face_chunks.append(np.asarray(geometry.faces) + offset)
        offset += len(geometry.vertices)
        materials.append(np.asarray(geometry.visual.material.diffuse).tolist())
    merged = trimesh.Trimesh(vertices=np.concatenate(vertex_chunks), faces=np.concatenate(face_chunks), process=False)
    merged.merge_vertices()
    assert len(merged.faces) == len(faces) and merged.is_volume
    assert len({tuple(value) for value in materials}) >= 32
    assert np.allclose(merged.extents, np.ptp(positions, axis=0))
    preview(vertices, faces, colors, palette[labels], folder / 'color_preview.png')
    report = {'source': str(DESTINATION / 'instance45_completed_mesh.ply'),
              'vertices': len(vertices), 'triangles': len(faces), 'materials': len(palette),
              'colors': 'Original face-averaged vertex colors quantized to 64 CIELAB clusters; written as MTL Kd diffuse colors',
              'units': 'millimetres', 'up_axis': 'Z', 'dimensions_mm_xyz': np.ptp(positions, axis=0).tolist(),
              'median_delta_e_ab': float(np.median(error)), 'p95_delta_e_ab': float(np.quantile(error, .95)),
              'validation': {'obj_material_groups_loaded': len(loaded.geometry),
                             'all_triangles_preserved': True, 'combined_mesh_watertight': bool(merged.is_watertight),
                             'winding_consistent': bool(merged.is_winding_consistent), 'positive_volume': bool(merged.is_volume)}}
    (folder / 'export_report.json').write_text(json.dumps(report, indent=2))
    (folder / 'README.txt').write_text(
        'JackJack instance45 彩色 Studio 导入包\n\n'
        '1. 解压 ZIP，保持 OBJ 与 MTL 在同一文件夹，不要单独移动或重命名。\n'
        '2. 在 Studio 使用 File > Import > Import 3D Model... 选择 instance45_studio_color.obj。\n'
        '3. 在 Sculpture 的 Color 设置中选择使用 3D 模型的材质颜色。\n'
        '4. 用 Base Size 设置积木雕塑大小；如需要，用 Orientation 调整方向。\n\n'
        'STL 不保存颜色；本包将原始顶点色近似为 64 种 MTL 材质色，网格几何不变。\n'
        '单位为毫米，Z 轴朝上，模型最低点位于 Z=0。\n'
        '已验证 OBJ/MTL 材质可读且全部三角面保留；Studio 内的实际雕塑转换需要在本机尝试。\n'
        '官方帮助：https://studiohelp.bricklink.com/hc/en-us/articles/6508264220183-Sculpture\n', encoding='utf-8')
    archive = DESTINATION / 'instance45_studio_color.zip'
    with zipfile.ZipFile(archive, 'w', zipfile.ZIP_DEFLATED) as bundle:
        for path in sorted(folder.iterdir()):
            if path.is_file(): bundle.write(path, arcname=path.name)
    print(json.dumps(report, indent=2), flush=True)
    print('Archive:', archive, 'bytes:', archive.stat().st_size, flush=True)


if __name__ == '__main__':
    main()
