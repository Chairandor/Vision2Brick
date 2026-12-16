"""Make an unverified Studio compatibility candidate and a material/texture control.

Preserves V4 geometry and UVs; does not attempt another color reconstruction.
"""
import json
import zipfile

import numpy as np
from PIL import Image
import trimesh
from trimesh.exchange.obj import export_obj

from .complete_instance import DESTINATION
from .export_studio_texture_full import sample


def write_text(path, value):
    # ASCII names, CRLF and a final newline for conservative OBJ readers.
    path.write_bytes((value.rstrip() + '\n').replace('\n', '\r\n').encode('ascii'))


def material(name, color, image=None):
    value = ('newmtl ' + name + '\nKa 0 0 0\nKd ' + color +
             '\nKs 0 0 0\nNs 0\nNi 1\nd 1\nillum 1\n')
    if image:
        value += 'map_Kd ' + image + '\n'
    return value


def control(folder):
    # One OBJ, two separated cubes: left red Kd only, right green/blue JPEG.
    image = np.zeros((64, 64, 3), dtype=np.uint8)
    image[:, :32] = [0, 255, 0]
    image[:, 32:] = [0, 0, 255]
    Image.fromarray(image).save(folder / 'test.jpg', quality=100, subsampling=0)
    cube = trimesh.creation.box(extents=[20, 20, 20])
    text = 'mtllib test.mtl\no MaterialControl\n'
    for offset in [-15, 15]:
        for vertex in cube.vertices + [offset, 0, 10]:
            text += 'v %.8f %.8f %.8f\n' % tuple(vertex)
    # Every triangle spans both colors; texture image has no white region.
    text += 'vt 0.05 0.05\nvt 0.95 0.05\nvt 0.50 0.95\n'
    text += 'g RedMaterial\nusemtl Red\n'
    for face in cube.faces + 1:
        text += 'f %d %d %d\n' % tuple(face)
    text += 'g JpegTexture\nusemtl Checker\n'
    for face in cube.faces + 9:
        text += 'f %d/1 %d/2 %d/3\n' % tuple(face)
    write_text(folder / 'test.obj', text)
    write_text(folder / 'test.mtl', material('Red', '1 0 0') +
               '\n' + material('Checker', '1 1 1', 'test.jpg'))


def main():
    folder = DESTINATION / 'studio_compat_v5'
    folder.mkdir(exist_ok=True)
    source = DESTINATION / 'studio_photo_v4' / 'jackjack45_photo_v4.obj'
    mesh = trimesh.load(str(source), force='mesh', process=False)
    original_xyz = mesh.vertices[mesh.faces].copy()
    original_uv = mesh.visual.uv[mesh.faces].copy()
    image = mesh.visual.material.image.convert('RGB')
    original_colors = sample(np.asarray(image), original_uv.mean(1))
    # Exact tuple equality, not rounded welding; preserve separate UV seams.
    tuples = np.column_stack([mesh.vertices, mesh.visual.uv])
    _, unique, inverse = np.unique(tuples, axis=0, return_index=True, return_inverse=True)
    exported = trimesh.Trimesh(vertices=mesh.vertices[unique],
                              faces=inverse[mesh.faces], process=False)
    exported.visual = trimesh.visual.texture.TextureVisuals(uv=mesh.visual.uv[unique], image=image)
    assert np.array_equal(exported.vertices[exported.faces], original_xyz)
    assert np.array_equal(exported.visual.uv[exported.faces], original_uv)
    # Library exporter assigns matching v/vt indices. No normals are required.
    obj = export_obj(exported, include_normals=False, include_color=False,
                     digits=16, mtl_name='jackjack.mtl', header=None)
    lines = obj.splitlines()
    lines = [('usemtl Photo' if line.startswith('usemtl ') else line) for line in lines]
    write_text(folder / 'jackjack.obj', '\n'.join(lines))
    write_text(folder / 'jackjack.mtl', material('Photo', '1 1 1', 'jackjack.jpg'))
    image.save(folder / 'jackjack.jpg', quality=100, subsampling=0)
    control(folder)
    loaded = trimesh.load(str(folder / 'jackjack.obj'), force='mesh', process=False)
    assert len(loaded.faces) == len(mesh.faces)
    assert np.array_equal(loaded.vertices[loaded.faces], original_xyz)
    assert np.allclose(loaded.visual.uv[loaded.faces], original_uv, atol=1e-15, rtol=0)
    assert loaded.visual.material.image is not None
    colors = sample(np.asarray(loaded.visual.material.image.convert('RGB')),
                    loaded.visual.uv[loaded.faces].mean(1))
    error = np.abs(colors - original_colors)
    surface = trimesh.Trimesh(vertices=loaded.vertices, faces=loaded.faces, process=False)
    surface.merge_vertices()
    assert surface.is_volume
    test_scene = trimesh.load(str(folder / 'test.obj'), process=False)
    assert len(test_scene.geometry) == 2
    controls = list(test_scene.geometry.values())
    assert sum(g.visual.material.image is not None for g in controls) == 1
    report = {'purpose': 'Studio import compatibility experiment, not a confirmed fix',
              'source': str(source), 'geometry_and_uv_preserved': True,
              'triangles': len(loaded.faces), 'vertices_with_uv_seams': len(loaded.vertices),
              'watertight_after_uv_seam_welding': bool(surface.is_watertight),
              'changes': ['matching position/UV indices', 'no normal indices',
                          'RGB JPEG quality 100 without chroma subsampling',
                          'simple illum 1 material, Ka 0', 'ASCII short names and CRLF'],
              'jpeg_color_error_rgb255_mean': float(error.mean()),
              'jpeg_color_error_rgb255_max': float(error.max()),
              'studio_tested': False, 'user_report_v4': 'Geometry visible, all white/gray'}
    (folder / 'validation.json').write_text(json.dumps(report, indent=2))
    (folder / 'README.txt').write_text(
        'V5 仅为兼容性候选，未在 Studio 内验证，不能保证修复。\n'
        '先导入 test.obj：应有两个立方体，一个纯红，一个蓝绿双色。\n'
        '两个全白：材质未生效。红块正常、蓝绿块全白：图片纹理未生效。\n'
        '两块正常：再测试 jackjack.obj，排查复杂模型导入问题。\n'
        '实际模型保留 V4 的几何与 UV，仅改导出表示、材质参数和图片编码。\n'
        'JPEG 有少量压缩误差；原 V4 文件未覆盖。\n', encoding='utf-8')
    archive = DESTINATION / 'instance45_studio_compat_v5.zip'
    with zipfile.ZipFile(archive, 'w', zipfile.ZIP_DEFLATED) as bundle:
        for path in sorted(folder.iterdir()):
            if path.is_file():
                bundle.write(path, arcname=path.name)
    with zipfile.ZipFile(archive) as bundle:
        assert bundle.testzip() is None
    print(json.dumps(report, indent=2), flush=True)
    print('Archive:', archive, archive.stat().st_size, flush=True)


if __name__ == '__main__':
    main()
