"""Normalize an existing MeshLab bake for Studio; preserve geometry and UVs."""
import json
import zipfile

import numpy as np
from PIL import Image
import trimesh

from .complete_instance import DESTINATION
from .export_studio_texture_full import sample


def main():
    source = DESTINATION / 'meshlab_vertex/jackjack_meshlab.obj'
    folder = DESTINATION / 'meshlab_studio_opaque'
    folder.mkdir(exist_ok=True)
    original = trimesh.load(str(source), force='mesh', process=False)
    records = {'v': [], 'vt': [], 'f': []}
    for line in source.read_text().splitlines():
        tokens = line.split()
        if not tokens:
            continue
        if tokens[0] in ['v', 'vt']:
            records[tokens[0]].append(line)
        elif tokens[0] == 'f':
            # Studio already displayed colors from OpenMVS's v/vt-only OBJ.
            records['f'].append('f ' + ' '.join('/'.join(x.split('/')[:2]) for x in tokens[1:]))
    # Native MeshLab interleaves normals/vertices and UVs/faces. Group all arrays
    # before faces, omit normals, and keep the numeric position/UV text exactly.
    text = '\n'.join(['mtllib meshlab.mtl', 'o JackJack45'] + records['v'] +
                      records['vt'] + ['usemtl Surface'] + records['f']) + '\n'
    (folder / 'meshlab.obj').write_bytes(text.replace('\n', '\r\n').encode('ascii'))
    (folder / 'meshlab.mtl').write_bytes(
        b'newmtl Surface\r\nKa 1 1 1\r\nKd 1 1 1\r\nKs 0 0 0\r\n'
        b'Ns 0\r\nNi 1\r\nd 1\r\nillum 1\r\nmap_Kd meshlab.jpg\r\n')
    original.visual.material.image.convert('RGB').save(folder / 'meshlab.jpg', quality=100, subsampling=0)
    loaded = trimesh.load(str(folder / 'meshlab.obj'), force='mesh', process=False)
    # Check the loaded geometry/UV per face, independent of OBJ vertex splitting.
    assert len(loaded.faces) == len(original.faces) == 220394
    assert np.array_equal(loaded.vertices[loaded.faces], original.vertices[original.faces])
    assert np.array_equal(loaded.visual.uv[loaded.faces], original.visual.uv[original.faces])
    uv = loaded.visual.uv[loaded.faces].mean(1)
    before = sample(np.asarray(original.visual.material.image.convert('RGB')), uv)
    after = sample(np.asarray(loaded.visual.material.image.convert('RGB')), uv)
    error = np.abs(before - after)
    surface = trimesh.Trimesh(vertices=loaded.vertices, faces=loaded.faces, process=False)
    surface.merge_vertices()
    assert surface.is_volume and len(surface.vertices) == 110199
    report = {'source': str(source), 'new_texture_algorithm': False,
              'geometry_and_uv_exactly_preserved': True,
              'triangles': len(loaded.faces), 'watertight': bool(surface.is_watertight),
              'changes': ['MTL named like OBJ, no ./ prefix', 'd 1 opacity, no Tr',
                          'v/vt faces without normal indices', 'all vertices/UVs before all faces',
                          'RGB JPEG quality 100, no chroma subsampling', 'CRLF and final newline'],
              'jpeg_error_rgb255_mean': float(error.mean()),
              'jpeg_error_rgb255_max': float(error.max()),
              'studio_tested': False, 'root_cause_confirmed': False}
    (folder / 'validation.json').write_text(json.dumps(report, indent=2))
    (folder / 'README.txt').write_text(
        '保留用户认可的 MeshLab 贴图与 UV，仅调整 OBJ/MTL/图片编码兼容性。\n'
        '导入 meshlab.obj，同目录 meshlab.mtl 与 meshlab.jpg 必须保留。\n'
        '透明度明确为 d 1，移除 Tr；不再输出法线索引；数组集中在面列表之前。\n'
        'JPG 编码有少量误差，不代表逐像素无损；原始 MeshLab 文件未修改。\n'
        '尚未在 Studio 内实测，不能保证已修复，也不能据此确认原来故障的唯一原因。\n', encoding='utf-8')
    archive = DESTINATION / 'instance45_meshlab_studio_opaque.zip'
    with zipfile.ZipFile(archive, 'w', zipfile.ZIP_DEFLATED) as bundle:
        for name in ['meshlab.obj', 'meshlab.mtl', 'meshlab.jpg', 'validation.json', 'README.txt']:
            bundle.write(folder / name, arcname=name)
    with zipfile.ZipFile(archive) as bundle:
        assert bundle.testzip() is None
    print(json.dumps(report, indent=2))
    print(archive, archive.stat().st_size, flush=True)


if __name__ == '__main__':
    main()
