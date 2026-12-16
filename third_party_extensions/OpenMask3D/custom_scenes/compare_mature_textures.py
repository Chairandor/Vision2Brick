"""Validate native exports and render their actual loaded texture samples."""
import json
import zipfile

import matplotlib
matplotlib.use('Agg')
import matplotlib.pyplot as plt
from matplotlib.collections import PolyCollection
import numpy as np
from PIL import Image
from scipy.spatial import cKDTree
import trimesh

from .complete_instance import DESTINATION, SCENE
from .export_mature_texture import geometry
from .export_studio_texture_full import sample


def load(path, expected):
    scene = trimesh.load(str(path), force='scene', process=False)
    vertices, faces, colors, textures = [], [], [], []
    zero_uv_area = 0
    offset = 0
    for name, mesh in scene.geometry.items():
        assert mesh.visual.kind == 'texture', (name, mesh.visual.kind)
        image = mesh.visual.material.image
        assert image is not None, name
        uv = mesh.visual.uv[mesh.faces]
        assert np.isfinite(uv).all() and uv.min() >= -1e-6 and uv.max() <= 1.000001
        area = np.abs(np.cross(uv[:, 1] - uv[:, 0], uv[:, 2] - uv[:, 0]))
        zero_uv_area += int((area < 1e-16).sum())
        colors.append(sample(np.asarray(image.convert('RGB')), uv.mean(1)) / 255)
        vertices.append(mesh.vertices)
        faces.append(mesh.faces + offset)
        offset += len(mesh.vertices)
        textures.append({'part': name, 'texture_size': list(image.size), 'triangles': len(mesh.faces)})
    v, f, rgb = np.vstack(vertices), np.vstack(faces), np.vstack(colors)
    assert len(f) == len(expected.triangles)
    mesh = trimesh.Trimesh(vertices=v, faces=f, process=False)
    mesh.merge_vertices()
    error = cKDTree(np.asarray(expected.vertices)).query(mesh.vertices)[0]
    assert error.max() < 0.0002, error.max()
    assert mesh.is_volume
    report = {'triangles': len(f), 'vertices_after_uv_seam_welding': len(mesh.vertices),
              'watertight': bool(mesh.is_watertight), 'max_geometry_error_mm': float(error.max()),
              'texture_parts': textures, 'rgb_mean': rgb.mean(0).tolist(), 'studio_tested': False}
    report['zero_area_uv_triangles'] = zero_uv_area
    (path.parent / 'validation.json').write_text(json.dumps(report, indent=2))
    return v, f, rgb, report


def main():
    mesh, translation = geometry()
    paths = [DESTINATION / 'meshlab_vertex/jackjack_meshlab.obj',
             DESTINATION / 'openmvs_photo_4x/jackjack_openmvs.obj']
    loaded = [load(path, mesh) for path in paths]
    manifest = json.loads((SCENE / 'manifest.json').read_text())
    k = np.asarray(manifest['intrinsic'])[:3, :3]
    fig, axes = plt.subplots(2, 3, figsize=(15, 10))
    for row, view in enumerate([31, 16]):
        inv = np.linalg.inv(np.loadtxt(SCENE / 'pose' / f'{view}.txt'))
        ref = np.asarray(mesh.vertices)
        ref = (ref - translation) / 1000
        ref = ref @ inv[:3, :3].T + inv[:3, 3]
        ref_xy = ref @ k.T
        ref_xy = ref_xy[:, :2] / ref_xy[:, 2:3]
        mid = (ref_xy.min(0) + ref_xy.max(0)) / 2
        span = np.ptp(ref_xy, axis=0).max() * 1.12
        axes[row, 0].imshow(Image.open(SCENE / 'color' / f'{view}.jpg'))
        for column, (v, f, rgb, _) in enumerate(loaded, start=1):
            world = (v - translation) / 1000
            cam = world @ inv[:3, :3].T + inv[:3, 3]
            projected = cam @ k.T
            xy = projected[:, :2] / projected[:, 2:3]
            order = np.argsort(-cam[f, 2].mean(1))
            axes[row, column].add_collection(PolyCollection(
                xy[f][order], facecolors=rgb[order], edgecolors='none',
                linewidths=0, rasterized=True))
        for column, title in enumerate(['Source RGB photo', 'MeshLab | PLY color bake',
                                         'OpenMVS | camera photo texture']):
            ax = axes[row, column]
            ax.set_xlim(mid[0] - span/2, mid[0] + span/2)
            ax.set_ylim(mid[1] + span/2, mid[1] - span/2)
            ax.set_aspect('equal')
            ax.set_xticks([]); ax.set_yticks([])
            ax.set_title(title, fontsize=12); ax.set_facecolor('#f5f6f7')
    fig.suptitle('Instance45 | native MeshLab and OpenMVS outputs', fontsize=17)
    fig.subplots_adjust(left=.02, right=.985, top=.9, bottom=.035, wspace=.04, hspace=.15)
    comparison = DESTINATION / 'meshlab_vs_openmvs.png'
    fig.savefig(comparison, dpi=140, facecolor='white')
    plt.close(fig)
    sizes = {}
    for path, (_, _, _, report) in zip(paths, loaded):
        label = 'meshlab' if path.parent.name == 'meshlab_vertex' else 'openmvs'
        archive = DESTINATION / ('instance45_' + label + '_native.zip')
        (path.parent / 'README.txt').write_text(
            ('MeshLab 顶点色烘焙：保留 PLY 颜色，不能恢复点云中没有的眼睛细节。\n'
             if label == 'meshlab' else
             'OpenMVS TextureMesh：使用32张本地保留照片和相机参数，关闭会导致本场景异常变暗的接缝优化。\n'
             '照片经4倍双三次插值以改善细小三角形的光栅覆盖，不会增加原照片细节。\n') +
            '使用工具原生 OBJ/MTL/贴图输出。几何仅统一到毫米坐标，未重新补全或减面。\n'
            '解压后导入 OBJ；MTL 与所有纹理文件保持原来的相对位置。\n'
            '已验证独立读取纹理、几何和闭合性；尚未在 Studio 内验证。\n', encoding='utf-8')
        with zipfile.ZipFile(archive, 'w', zipfile.ZIP_DEFLATED) as bundle:
            for item in sorted(path.parent.iterdir()):
                if item.is_file() and ((item.name.startswith(path.stem) and item.suffix.lower() in ['.obj', '.mtl', '.png', '.jpg']) or
                                       item.name in ['README.txt', 'algorithm.json', 'validation.json']):
                    bundle.write(item, arcname=item.name)
            bundle.write(comparison, arcname=comparison.name)
        with zipfile.ZipFile(archive) as bundle:
            assert bundle.testzip() is None
        sizes[label] = {'archive': str(archive), 'bytes': archive.stat().st_size, 'validation': report}
    (DESTINATION / 'mature_texture_results.json').write_text(json.dumps(sizes, indent=2))
    print(json.dumps(sizes, indent=2), flush=True)


if __name__ == '__main__':
    main()
