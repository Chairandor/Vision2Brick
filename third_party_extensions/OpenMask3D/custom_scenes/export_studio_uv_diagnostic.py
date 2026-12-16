"""Isolate shared-position/multiple-UV indexing from texture and geometry changes."""
import json
import shutil
import zipfile

import numpy as np
from PIL import Image
import trimesh

from .complete_instance import DESTINATION
from .export_studio_texture_full import sample


def write_obj(path, vertices, faces, uv, texture_faces, material_file, name):
    with path.open('w', newline='\r\n') as stream:
        stream.write(f'mtllib {material_file}\no {name}\n')
        np.savetxt(stream, vertices, fmt='v %.16f %.16f %.16f')
        np.savetxt(stream, uv, fmt='vt %.12f %.12f')
        stream.write('usemtl Surface\n')
        for vf, tf in zip(faces + 1, texture_faces + 1):
            stream.write('f ' + ' '.join(f'{v}/{t}' for v, t in zip(vf, tf)) + '\n')


def material(path, image):
    path.write_text('newmtl Surface\nKa 1 1 1\nKd 1 1 1\nKs 0 0 0\n'
                    'Ns 0\nd 1\nillum 1\nmap_Kd ' + image + '\n')


def pack(archive, folder, names):
    with zipfile.ZipFile(archive, 'w', zipfile.ZIP_DEFLATED) as bundle:
        for name in names:
            bundle.write(folder / name, arcname=name)
    with zipfile.ZipFile(archive) as bundle:
        assert bundle.testzip() is None


def main():
    diagnostic = DESTINATION / 'studio_uv_diagnostic'
    diagnostic.mkdir(exist_ok=True)
    cube = trimesh.creation.box(extents=[80, 80, 80])
    colors = np.array([[235, 30, 30], [25, 190, 50], [35, 70, 230],
                       [245, 205, 25], [230, 45, 210], [25, 205, 215]], dtype=np.uint8)
    atlas = np.zeros((256, 384, 3), dtype=np.uint8)
    for i, color in enumerate(colors):
        atlas[(i//3)*128:(i//3+1)*128, (i%3)*128:(i%3+1)*128] = color
    Image.fromarray(atlas).save(diagnostic / 'cube.jpg', quality=100, subsampling=0)
    uv = []
    for normal in cube.face_normals:
        axis = int(np.argmax(np.abs(normal)))
        index = axis * 2 + int(normal[axis] < 0)
        x, y = index % 3 * 128, index // 3 * 128
        uv.extend([[(x+32)/384, 1-(y+32)/256],
                   [(x+96)/384, 1-(y+32)/256],
                   [(x+32)/384, 1-(y+96)/256]])
    uv = np.asarray(uv)
    texture_faces = np.arange(len(uv)).reshape(-1, 3)
    write_obj(diagnostic / 'A_shared.obj', cube.vertices, cube.faces, uv,
              texture_faces, 'cube.mtl', 'Cube')
    write_obj(diagnostic / 'B_aligned.obj', cube.vertices[cube.faces].reshape(-1, 3),
              texture_faces, uv, texture_faces, 'cube.mtl', 'Cube')
    material(diagnostic / 'cube.mtl', 'cube.jpg')
    a = trimesh.load(str(diagnostic / 'A_shared.obj'), force='mesh', process=False)
    b = trimesh.load(str(diagnostic / 'B_aligned.obj'), force='mesh', process=False)
    assert np.array_equal(a.vertices[a.faces], b.vertices[b.faces])
    assert np.array_equal(a.visual.uv[a.faces], b.visual.uv[b.faces])
    assert np.array_equal(np.asarray(a.visual.material.image), np.asarray(b.visual.material.image))
    (diagnostic / 'README.txt').write_text(
        '这是单变量诊断，不是再次重做贴图。\n'
        'A_shared.obj 与 B_aligned.obj 在标准OBJ读取器中外形与颜色完全相同，均为六面不同纯色的立方体。\n'
        '唯一变化：A共享几何顶点、使用独立UV索引；B每个顶点有自己的UV，v/vt索引相同。\n'
        '同一Studio设置分别导入A和B，Color选Texture，Base Size相同。\n'
        'A乱而B正常：支持Studio处理独立UV索引有问题的假设。\n'
        'A/B都正常：此假设不足以解释玩偶问题，继续检查微小图集的采样。\n'
        'A/B都乱：优先检查基础图片读取或UV方向等问题，不再改玩偶贴图。\n'
        '尚未在Studio内实测，不能称为已确认的修复。\n', encoding='utf-8')
    pack(DESTINATION / 'studio_uv_diagnostic.zip', diagnostic,
         ['A_shared.obj', 'B_aligned.obj', 'cube.mtl', 'cube.jpg', 'README.txt'])

    folder = DESTINATION / 'meshlab_studio_aligned'
    folder.mkdir(exist_ok=True)
    source = DESTINATION / 'meshlab_studio_opaque'
    mesh = trimesh.load(str(source / 'meshlab.obj'), force='mesh', process=False)
    # Trimesh splits UV seams at import. Export these existing position/UV pairs
    # with the same index, without changing any triangle's mapped coordinates.
    write_obj(folder / 'aligned.obj', mesh.vertices, mesh.faces, mesh.visual.uv,
              mesh.faces, 'aligned.mtl', 'JackJack45')
    shutil.copyfile(source / 'meshlab.jpg', folder / 'aligned.jpg')
    (folder / 'aligned.mtl').write_bytes(
        (source / 'meshlab.mtl').read_bytes().replace(b'meshlab.jpg', b'aligned.jpg'))
    loaded = trimesh.load(str(folder / 'aligned.obj'), force='mesh', process=False)
    assert np.array_equal(mesh.vertices[mesh.faces], loaded.vertices[loaded.faces])
    assert np.array_equal(mesh.visual.uv[mesh.faces], loaded.visual.uv[loaded.faces])
    assert (source / 'meshlab.jpg').read_bytes() == (folder / 'aligned.jpg').read_bytes()
    rgb_a = sample(np.asarray(mesh.visual.material.image), mesh.visual.uv[mesh.faces].mean(1))
    rgb_b = sample(np.asarray(loaded.visual.material.image), loaded.visual.uv[loaded.faces].mean(1))
    assert np.array_equal(rgb_a, rgb_b)
    merged = trimesh.Trimesh(vertices=loaded.vertices, faces=loaded.faces, process=False)
    merged.merge_vertices()
    assert merged.is_volume and len(merged.faces) == 220394
    report = {'source': str(source / 'meshlab.obj'), 'geometry_and_uv_per_face_exact': True,
              'texture_file_bytes_identical': True, 'sampled_colors_exact': True,
              'v_and_vt_indices_identical': True, 'triangles': len(loaded.faces),
              'exported_vertices_with_uv_seams': len(mesh.vertices),
              'welded_vertices': len(merged.vertices), 'watertight_after_welding': True,
              'hypothesis': 'Studio may mishandle shared position vertices with independent UV indices',
              'hypothesis_confirmed': False, 'studio_tested': False}
    (folder / 'validation.json').write_text(json.dumps(report, indent=2))
    (folder / 'README.txt').write_text(
        '保留上版MeshLab兼容模型的几何、每个面的UV坐标、JPG文件字节和材质参数。\n'
        '只拆开UV接缝上的共享顶点，令每个顶点与其UV使用同一编号。\n'
        '导入aligned.obj，保持aligned.mtl和aligned.jpg在同目录。\n'
        '此版用于验证索引兼容性，尚未在Studio内验证，不保证已修复。\n', encoding='utf-8')
    pack(DESTINATION / 'instance45_meshlab_studio_aligned.zip', folder,
         ['aligned.obj', 'aligned.mtl', 'aligned.jpg', 'validation.json', 'README.txt'])
    print(json.dumps(report, indent=2), flush=True)
    for name in ['studio_uv_diagnostic.zip', 'instance45_meshlab_studio_aligned.zip']:
        path = DESTINATION / name
        print(path, path.stat().st_size, flush=True)


if __name__ == '__main__':
    main()
