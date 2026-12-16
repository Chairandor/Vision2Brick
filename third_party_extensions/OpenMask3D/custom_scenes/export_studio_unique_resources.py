"""Isolate models from name-based material/image reuse without rebaking textures."""
import json
import shutil
import uuid
import zipfile

import numpy as np
import trimesh

from .complete_instance import DESTINATION


def isolate(source, output, stem, material_name):
    output.mkdir(parents=True, exist_ok=True)
    mesh = trimesh.load(str(source), force='mesh', process=False)
    images = []
    mtl_reference = None
    with source.open() as stream, (output / (stem + '.obj')).open('w', newline='\r\n') as target:
        for line in stream:
            if line.startswith('mtllib '):
                mtl_reference = line[7:].strip()
                target.write(f'mtllib {stem}.mtl\n')
            elif line.startswith('usemtl '):
                target.write(f'usemtl {material_name}\n')
            elif line.startswith('o '):
                target.write(f'o {stem}\n')
            else:
                target.write(line)
    assert mtl_reference
    for line in (source.parent / mtl_reference).read_text().splitlines():
        if line.startswith('newmtl '):
            images.append('newmtl ' + material_name)
        elif line.startswith('map_Kd '):
            original_image = source.parent / line[7:].strip()
            shutil.copyfile(original_image, output / (stem + '.jpg'))
            assert original_image.read_bytes() == (output / (stem + '.jpg')).read_bytes()
            images.append('map_Kd ' + stem + '.jpg')
        else:
            images.append(line)
    (output / (stem + '.mtl')).write_text('\n'.join(images) + '\n')
    loaded = trimesh.load(str(output / (stem + '.obj')), force='mesh', process=False)
    assert np.array_equal(mesh.vertices[mesh.faces], loaded.vertices[loaded.faces])
    assert np.array_equal(mesh.visual.uv[mesh.faces], loaded.visual.uv[loaded.faces])
    assert np.array_equal(np.asarray(mesh.visual.material.image), np.asarray(loaded.visual.material.image))
    return {'obj': str(output / (stem + '.obj')), 'new_material_name': material_name,
            'triangles': len(loaded.faces), 'geometry_uv_image_preserved': True,
            'studio_tested': False}


def archive(path, root, folders, extras):
    with zipfile.ZipFile(path, 'w', zipfile.ZIP_DEFLATED) as bundle:
        for folder in folders:
            for item in sorted(folder.iterdir()):
                if item.is_file():
                    bundle.write(item, arcname=str(item.relative_to(root)))
        for extra in extras:
            bundle.write(root / extra, arcname=extra)
    with zipfile.ZipFile(path) as bundle:
        assert bundle.testzip() is None


def main():
    token = uuid.uuid4().hex[:10]
    root = DESTINATION / ('studio_resource_isolation_' + token)
    root.mkdir(exist_ok=True)
    old = DESTINATION / 'studio_uv_diagnostic'
    a = root / 'A_unique'
    b = root / 'B_unique'
    ja = root / 'JackJack_unique'
    results = [
        isolate(old / 'A_shared.obj', a, 'probeA_' + token, 'CubeA_' + token),
        isolate(old / 'B_aligned.obj', b, 'probeB_' + token, 'CubeB_' + token),
        isolate(DESTINATION / 'meshlab_studio_aligned/aligned.obj', ja,
                'jj45_' + token, 'JackJack45_' + token)]
    assert len(set(item['new_material_name'] for item in results)) == 3
    assert all('Surface' not in item['new_material_name'] for item in results)
    (root / 'README.txt').write_text(
        '资源隔离测试：此前方块和JackJack共用了材质名Surface。\n'
        '原方块图仅有六种纯色，若Studio出现JackJack图案，说明读取或复用了其它资源，不能作为UV测试结论。\n'
        '本包A/B的对象名、材质名、OBJ/MTL/JPG文件名各自唯一，名称不与旧模型重合。\n'
        '保存当前工程并完全退出Studio，再打开新工程；本包解压到一个新目录。\n'
        '分别导入A_unique与B_unique目录中唯一的OBJ，Color选Texture。两者应是外观相同的六面纯色方块。\n'
        '如果仍出现JackJack图案，需要记录实际选择的OBJ路径和Studio导入窗口截图，继续查资源加载。\n'
        '几何、每面UV、JPG字节均未改变。仍未在Studio内实测，缓存机制尚未确认。\n', encoding='utf-8')
    (root / 'validation.json').write_text(json.dumps({'token': token, 'models': results,
                                                    'material_cache_hypothesis_confirmed': False}, indent=2))
    archive(DESTINATION / 'studio_texture_resource_isolation.zip', root, [a, b], ['README.txt', 'validation.json'])
    archive(DESTINATION / 'instance45_meshlab_unique_material.zip', root, [ja], ['README.txt', 'validation.json'])
    (DESTINATION / 'studio_resource_isolation_latest.json').write_text(json.dumps({
        'root': str(root), 'token': token, 'models': results}, indent=2))
    print(json.dumps(results, indent=2), flush=True)
    for name in ['studio_texture_resource_isolation.zip', 'instance45_meshlab_unique_material.zip']:
        path = DESTINATION / name
        print(path, path.stat().st_size, flush=True)


if __name__ == '__main__':
    main()
