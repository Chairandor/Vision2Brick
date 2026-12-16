"""Bake the original mesh vertex-color interpolation without palette quantization."""
import json
import zipfile

import numpy as np
import open3d as o3d
from PIL import Image
from scipy.ndimage import map_coordinates
import trimesh

from .complete_instance import DESTINATION
from .export_studio_color import preview


def sample(image, uv):
    height, width = image.shape[:2]
    xy = np.asarray([uv[:, 0] * width - .5, (1 - uv[:, 1]) * height - .5])
    return np.column_stack([map_coordinates(image[:, :, channel].astype(np.float32),
                           [xy[1], xy[0]], order=1, mode='nearest') for channel in range(3)])


def main():
    folder = DESTINATION / 'studio_texture_v3_fullcolor'
    folder.mkdir(exist_ok=True)
    mesh = o3d.io.read_triangle_mesh(str(DESTINATION / 'instance45_completed_mesh.ply'))
    vertices, faces = np.asarray(mesh.vertices), np.asarray(mesh.triangles)
    colors = np.asarray(mesh.vertex_colors)
    triangle_colors = colors[faces] * 255
    size, tile = 4096, 8
    columns = size // tile
    face_ids = np.arange(len(faces))
    x, y = face_ids % columns * tile, face_ids // columns * tile
    assert y.max() + tile <= size
    atlas = np.full((size, size, 3), 255, dtype=np.uint8)
    xx, yy = np.meshgrid(np.arange(tile), np.arange(tile))
    w1, w2 = (xx.ravel() - 1) / 5, (yy.ravel() - 1) / 5
    weights = np.column_stack([1 - w1 - w2, w1, w2])
    # Linear color extension around each triangle supplies padding for filtering.
    for start in range(0, len(faces), 4096):
        stop = min(start + 4096, len(faces))
        pixels = np.einsum('pc,nck->npk', weights, triangle_colors[start:stop])
        pixels = np.rint(np.clip(pixels, 0, 255)).astype(np.uint8).reshape(-1, tile, tile, 3)
        atlas[y[start:stop, None, None] + np.arange(tile)[None, :, None],
              x[start:stop, None, None] + np.arange(tile)[None, None, :]] = pixels
    uv = np.empty((len(faces), 3, 2), dtype=float)
    for corner, (dx, dy) in enumerate([(1.5, 1.5), (6.5, 1.5), (1.5, 6.5)]):
        uv[:, corner, 0] = (x + dx) / size
        uv[:, corner, 1] = 1 - (y + dy) / size
    texture_path = folder / 'jackjack45_fullcolor_v3.png'
    Image.fromarray(atlas, 'RGB').save(texture_path)
    mtl = folder / 'jackjack45_fullcolor_v3.mtl'
    mtl.write_text('newmtl FullColor\nKa 1 1 1\nKd 1 1 1\nKs 0 0 0\nNs 0\nd 1\nillum 2\n'
                   f'map_Kd {texture_path.name}\nmap_Ka {texture_path.name}\n')
    transform = json.loads((DESTINATION / 'stl_export_report.json').read_text())
    positions = vertices * 1000 + np.asarray(transform['translation_mm'])
    obj = folder / 'jackjack45_fullcolor_v3.obj'
    with obj.open('w') as stream:
        stream.write(f'mtllib {mtl.name}\no JackJack45\ng JackJack45\n')
        np.savetxt(stream, positions, fmt='v %.16f %.16f %.16f')
        np.savetxt(stream, np.asarray(mesh.vertex_normals), fmt='vn %.16f %.16f %.16f')
        np.savetxt(stream, uv.reshape(-1, 2), fmt='vt %.10f %.10f')
        stream.write('usemtl FullColor\ns 1\n')
        for index, face in enumerate(faces + 1):
            a, b, c = face
            first = index * 3 + 1
            stream.write(f'f {a}/{first}/{a} {b}/{first+1}/{b} {c}/{first+2}/{c}\n')
    print('Full-color OBJ / MTL / 4096 PNG written', flush=True)
    loaded = trimesh.load(str(obj), force='mesh', process=False)
    assert len(loaded.faces) == len(faces) and loaded.visual.material.image is not None
    disk_image = np.asarray(loaded.visual.material.image.convert('RGB'))
    disk_uv = loaded.visual.uv[loaded.faces]
    sampled = sample(disk_image, disk_uv.mean(1))
    expected = triangle_colors.mean(1)
    centroid_error = np.abs(sampled - expected)
    vertex_samples = sample(disk_image, disk_uv.reshape(-1, 2)).reshape(-1, 3, 3)
    vertex_error = np.abs(vertex_samples - triangle_colors)
    assert centroid_error.max() <= 1.1 and vertex_error.max() <= 1.1
    merged = trimesh.Trimesh(vertices=np.asarray(loaded.vertices), faces=np.asarray(loaded.faces), process=False)
    merged.merge_vertices()
    assert merged.is_volume and len(merged.vertices) == len(vertices)
    preview(vertices, faces, colors[faces].mean(1), sampled / 255, folder / 'original_vs_texture.png',
            right_title='Full-color UV + PNG (reloaded)')
    report = {'source': str(DESTINATION / 'instance45_completed_mesh.ply'), 'palette_quantization': False,
              'texture_size': [size, size], 'triangles': len(faces), 'uv_coordinates': len(faces) * 3,
              'geometry_preserved': True, 'watertight': bool(merged.is_watertight),
              'source_vertex_color_error_rgb255_max': float(vertex_error.max()),
              'face_centroid_color_error_rgb255_max': float(centroid_error.max()),
              'face_centroid_color_error_rgb255_mean': float(centroid_error.mean()),
              'studio_tested': False,
              'note': 'Colors match completed PLY vertex colors; this is not a rebake of original camera photographs.'}
    (folder / 'validation.json').write_text(json.dumps(report, indent=2))
    (folder / 'README.txt').write_text(
        'JackJack instance45 — 原始顶点色烘焙 V3\n\n'
        '取消 V1/V2 的64色量化，直接从补全 PLY 原始顶点色进行逐三角形插值烘焙。\n'
        '包含单材质 OBJ、MTL、4096×4096 PNG 纹理和 UV 坐标，几何形状不变。\n'
        '解压到新目录，OBJ、MTL、PNG放在一起，Studio 重新导入 jackjack45_fullcolor_v3.obj，Color 选 Texture。\n'
        'original_vs_texture.png 对比原 PLY 颜色与重新读取 OBJ/PNG 的颜色。\n'
        'PNG 是 UV 图集，平铺看起来是很多小块，不是一张玩偶正面照片；需要贴回 OBJ 查看。\n'
        '本版保留的是补全 PLY 的已有颜色，不会恢复原照片中没有保存在 PLY 里的细节。\n'
        '尚未在用户本机 Studio 实测。\n', encoding='utf-8')
    archive = DESTINATION / 'instance45_studio_fullcolor_v3.zip'
    with zipfile.ZipFile(archive, 'w', zipfile.ZIP_DEFLATED) as bundle:
        for path in sorted(folder.iterdir()):
            if path.is_file(): bundle.write(path, arcname=path.name)
    with zipfile.ZipFile(archive) as bundle: assert bundle.testzip() is None
    print(json.dumps(report, indent=2), flush=True)
    print('Archive:', archive, 'bytes:', archive.stat().st_size, flush=True)


if __name__ == '__main__':
    main()
