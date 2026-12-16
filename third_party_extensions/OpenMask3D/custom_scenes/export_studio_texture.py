"""Bake the Studio color export into one PNG texture with explicit triangle UVs."""
import json
from pathlib import Path
import zipfile

import numpy as np
import open3d as o3d
from PIL import Image
import trimesh
from trimesh.visual.color import uv_to_color

from .complete_instance import DESTINATION, SCENE


def render_loaded(mesh, face_colors, transform, path):
    import matplotlib
    matplotlib.use('Agg')
    import matplotlib.pyplot as plt
    from matplotlib.collections import PolyCollection

    vertices = (np.asarray(mesh.vertices) - np.asarray(transform['translation_mm'])) / 1000
    faces = np.asarray(mesh.faces)
    fig, axes = plt.subplots(1, 2, figsize=(12, 7))
    for ax, view, label in zip(axes, [31, 16], ['Front', 'Rear']):
        pose = np.linalg.inv(np.loadtxt(SCENE / 'pose' / f'{view}.txt'))
        camera = vertices @ pose[:3, :3].T + pose[:3, 3]
        xy = camera[:, :2] / camera[:, 2:3]
        xy[:, 1] *= -1
        center = (xy.min(0) + xy.max(0)) / 2
        span = max(np.ptp(xy, axis=0)) * 1.12
        order = np.argsort(-camera[faces, 2].mean(1))
        ax.add_collection(PolyCollection(xy[faces][order], facecolors=face_colors[order],
                          edgecolors='none', linewidths=0, rasterized=True))
        ax.set_xlim(center[0] - span / 2, center[0] + span / 2)
        ax.set_ylim(center[1] - span / 2, center[1] + span / 2)
        ax.set_aspect('equal'); ax.set_xticks([]); ax.set_yticks([])
        ax.set_facecolor('#f5f6f7'); ax.set_title(label)
        for spine in ax.spines.values(): spine.set_color('#ced4d9')
    fig.suptitle('JackJack instance45 | OBJ + UV + PNG texture, reloaded from disk', fontsize=15)
    fig.subplots_adjust(left=.025, right=.98, bottom=.04, top=.87, wspace=.05)
    fig.savefig(path, dpi=150, facecolor='white')
    plt.close(fig)


def main():
    old = DESTINATION / 'studio_color'
    folder = DESTINATION / 'studio_texture_v2'
    folder.mkdir(exist_ok=True)
    palette_by_name = {}
    name = None
    for line in (old / 'instance45_studio_color.mtl').read_text().splitlines():
        parts = line.split()
        if parts and parts[0] == 'newmtl': name = parts[1]
        elif parts and parts[0] == 'Kd': palette_by_name[name] = [float(value) for value in parts[1:4]]
    names = sorted(palette_by_name)
    palette = np.rint(np.asarray([palette_by_name[name] for name in names]) * 255).astype(np.uint8)
    name_to_id = {name: index for index, name in enumerate(names)}
    geometry_lines, faces, labels = [], [], []
    material = None
    with (old / 'instance45_studio_color.obj').open() as stream:
        for line in stream:
            if line.startswith(('v ', 'vn ')):
                geometry_lines.append(line)
            elif line.startswith('usemtl '):
                material = name_to_id[line.split()[1]]
            elif line.startswith('f '):
                faces.append([int(value.split('/')[0]) for value in line.split()[1:]])
                labels.append(material)
    faces = np.asarray(faces, dtype=np.int32)
    labels = np.asarray(labels, dtype=np.int32)
    assert faces.shape == (220394, 3) and len(names) == 64

    # Each palette cell has padding around a nondegenerate UV triangle. A single
    # material and map_Kd image make colors available to texture-only importers.
    texture = np.zeros((512, 512, 3), dtype=np.uint8)
    uv = []
    for index, rgb in enumerate(palette):
        x, y = index % 8 * 64, index // 8 * 64
        texture[y:y + 64, x:x + 64] = rgb
        for dx, dy in [(16.5, 16.5), (47.5, 16.5), (16.5, 47.5)]:
            uv.append([(x + dx) / 512, 1 - (y + dy) / 512])
    texture_path = folder / 'jackjack45_texture_v2.png'
    Image.fromarray(texture, 'RGB').save(texture_path)
    mtl_path = folder / 'jackjack45_texture_v2.mtl'
    mtl_path.write_text('newmtl JackJack45Texture\nKa 1 1 1\nKd 1 1 1\nKs 0 0 0\n'
                        'Ns 0\nNi 1\nd 1\nillum 2\n'
                        f'map_Kd {texture_path.name}\nmap_Ka {texture_path.name}\n')
    obj_path = folder / 'jackjack45_texture_v2.obj'
    with obj_path.open('w') as stream:
        stream.write(f'# Millimetres, Z up\nmtllib {mtl_path.name}\no JackJack45\ng JackJack45\n')
        stream.writelines(geometry_lines)
        np.savetxt(stream, np.asarray(uv), fmt='vt %.10f %.10f')
        stream.write('usemtl JackJack45Texture\ns 1\n')
        for face, color_id in zip(faces, labels):
            a, b, c = face
            first = color_id * 3 + 1
            stream.write(f'f {a}/{first}/{a} {b}/{first + 1}/{b} {c}/{first + 2}/{c}\n')
    print('Written OBJ, MTL, UV coordinates and PNG texture', flush=True)

    # Check the actual exported image and UV assignments through an independent
    # parser rather than rendering directly from the source colors.
    loaded = trimesh.load(str(obj_path), force='mesh', process=False)
    image = loaded.visual.material.image
    assert image is not None and image.size == (512, 512)
    assert loaded.visual.uv is not None and len(loaded.faces) == len(faces)
    actual = uv_to_color(loaded.visual.uv[loaded.faces].mean(axis=1), image)
    expected = palette[labels]
    np.testing.assert_allclose(actual[:, :3], expected, atol=1)
    combined = trimesh.Trimesh(vertices=np.asarray(loaded.vertices), faces=np.asarray(loaded.faces), process=False)
    combined.merge_vertices()
    assert combined.is_volume
    transform = json.loads((DESTINATION / 'stl_export_report.json').read_text())
    render_loaded(loaded, actual / 255, transform, folder / 'texture_preview.png')
    report = {'source': str(old / 'instance45_studio_color.obj'),
              'obj': obj_path.name, 'mtl': mtl_path.name, 'texture': texture_path.name,
              'materials': 1, 'uv_coordinates': len(uv), 'texture_size': [512, 512],
              'palette_colors': len(palette), 'triangles': len(combined.faces),
              'vertices_after_merging_uv_seams': len(combined.vertices),
              'all_face_texture_colors_match_palette': True,
              'watertight_after_merging_uv_seams': bool(combined.is_watertight),
              'consistent_winding': bool(combined.is_winding_consistent),
              'studio_tested': False}
    (folder / 'validation.json').write_text(json.dumps(report, indent=2))
    (folder / 'README.txt').write_text(
        'JackJack instance45 — Studio UV + PNG 纹理版 V2\n\n'
        '本版使用单个材质、明确 UV 坐标和 map_Kd PNG 纹理图，保留 64 色近似及原网格形状。\n'
        '1. 解压到一个新的本地文件夹，保持 OBJ、MTL、PNG 三个文件在一起。\n'
        '2. 在 Studio 重新执行 File > Import > Import 3D Model...。\n'
        '3. 选择 jackjack45_texture_v2.obj，Color 选择 Texture。\n'
        '4. 设置 Base Size 和 Orientation，然后 Import。\n\n'
        '三件套：\njackjack45_texture_v2.obj\njackjack45_texture_v2.mtl\njackjack45_texture_v2.png\n\n'
        '已独立重新读取并检查 PNG 被加载、UV 采样颜色正确、全部三角面保留且几何闭合。\n'
        'texture_preview.png 来自重新读取的 OBJ 及贴图，不是仅用源顶点色渲染。\n'
        '尚未在用户本机 Studio 内验证，若仍无色请提供 Studio 版本和导入设置截图。\n', encoding='utf-8')
    archive = DESTINATION / 'instance45_studio_texture_v2.zip'
    with zipfile.ZipFile(archive, 'w', zipfile.ZIP_DEFLATED) as bundle:
        for path in sorted(folder.iterdir()):
            if path.is_file(): bundle.write(path, arcname=path.name)
    with zipfile.ZipFile(archive) as bundle:
        assert bundle.testzip() is None
    print(json.dumps(report, indent=2), flush=True)
    print('Archive:', archive, 'bytes:', archive.stat().st_size, flush=True)


if __name__ == '__main__':
    main()
