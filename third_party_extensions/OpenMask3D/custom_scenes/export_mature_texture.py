"""Run official MeshLab/OpenMVS texturing, adapting only inputs and coordinates."""
import argparse
import json
import os
import subprocess
import sys

import numpy as np
import open3d as o3d
from PIL import Image
from scipy.spatial.transform import Rotation

from .complete_instance import DESTINATION, SCENE
from .prepare import ROOT

TOOLS = ROOT / 'resources/tools'


def geometry():
    mesh = o3d.io.read_triangle_mesh(str(DESTINATION / 'instance45_completed_mesh.ply'))
    translation = np.asarray(json.loads((DESTINATION / 'stl_export_report.json').read_text())['translation_mm'])
    mesh.vertices = o3d.utility.Vector3dVector(np.asarray(mesh.vertices) * 1000 + translation)
    return mesh, translation


def meshlab():
    os.environ.setdefault('QT_QPA_PLATFORM', 'offscreen')
    sys.path.insert(0, str(TOOLS / 'pymeshlab'))
    import pymeshlab as p
    folder = DESTINATION / 'meshlab_vertex'
    folder.mkdir(exist_ok=True)
    source, _ = geometry()
    rgb = np.c_[np.asarray(source.vertex_colors), np.ones(len(source.vertices))]
    ms = p.MeshSet()
    ms.add_mesh(p.Mesh(vertex_matrix=np.asarray(source.vertices),
                       face_matrix=np.asarray(source.triangles), v_color_matrix=rgb), 'JackJack45')
    ms.compute_texcoord_parametrization_triangle_trivial_per_wedge(
        textdim=4096, border=2, method='Space-optimizing')
    ms.compute_texmap_from_color(textname='jackjack_meshlab.png', textw=4096,
                                 texth=4096, pullpush=True)
    ms.save_current_mesh(str(folder / 'jackjack_meshlab.obj'), save_vertex_color=False,
                         save_wedge_texcoord=True, save_vertex_normal=True)
    (folder / 'algorithm.json').write_text(json.dumps({
        'tool': 'Official PyMeshLab 2022.2.post3',
        'filters': ['compute_texcoord_parametrization_triangle_trivial_per_wedge',
                    'compute_texmap_from_color'],
        'input_color': 'Completed PLY vertex RGB, without palette quantization',
        'texture_size': [4096, 4096], 'border': 2, 'pullpush': True,
        'exporter': 'MeshLab native OBJ exporter', 'studio_tested': False}, indent=2))


def openmvs_command(executable, *arguments):
    base = TOOLS / 'openmvs'
    runtime = base / 'runtime/usr/lib/x86_64-linux-gnu'
    # Private loader affects only this subprocess, not Python or the system.
    return [str(runtime / 'ld-linux-x86-64.so.2'), '--library-path',
            str(runtime) + ':' + os.environ.get('LD_LIBRARY_PATH', '/lib64'),
            str(base / 'release' / executable)] + list(map(str, arguments))


def prepare_openmvs(image_scale=4):
    folder = DESTINATION / ('openmvs_photo' if image_scale == 1 else f'openmvs_photo_{image_scale}x')
    sparse = folder / 'input/sparse'
    images = folder / 'input/images'
    sparse.mkdir(parents=True, exist_ok=True)
    images.mkdir(exist_ok=True)
    manifest = json.loads((SCENE / 'manifest.json').read_text())
    k = np.asarray(manifest['intrinsic'])[:3, :3]
    h, w = manifest['resolution_hw']
    # InterfaceCOLMAP subtracts 0.5 from cx/cy: adapt its pixel-center convention.
    (sparse / 'cameras.txt').write_text(
        f'1 PINHOLE {w*image_scale} {h*image_scale} {k[0,0]*image_scale:.16g} {k[1,1]*image_scale:.16g} '
        f'{(k[0,2]+.5)*image_scale:.16g} {(k[1,2]+.5)*image_scale:.16g}\n')
    mesh, translation = geometry()
    assert o3d.io.write_triangle_mesh(str(folder / 'input/mesh_mm.ply'), mesh)
    lines = []
    for view in range(manifest['prepared_frames']):
        pose = np.loadtxt(SCENE / 'pose' / f'{view}.txt')
        r = pose[:3, :3].T
        center = pose[:3, 3] * 1000 + translation
        t = -r @ center
        xyzw = Rotation.from_matrix(r).as_quat()
        qwxyz = xyzw[[3, 0, 1, 2]]
        values = ' '.join(f'{x:.17g}' for x in np.r_[qwxyz, t])
        name = f'{view:02d}.jpg'
        target = images / name
        if not target.exists():
            source = SCENE / 'color' / f'{view}.jpg'
            if image_scale == 1:
                target.symlink_to(source.resolve())
            else:
                # Increase raster coverage of subpixel triangles; no new photo detail.
                resampling = getattr(Image, 'Resampling', Image)
                Image.open(source).convert('RGB').resize((w*image_scale, h*image_scale),
                    resampling.BICUBIC).save(target, quality=100, subsampling=0)
        lines.append(f'{view+1} {values} 1 {name}\n\n')
        # Verify transformed coordinates preserve every camera projection.
        probe = np.asarray(mesh.vertices)[::200]
        camera = (probe - center) @ r.T
        world = (probe - translation) / 1000
        original = world @ r.T - pose[:3, 3] @ r.T
        np.testing.assert_allclose(camera / camera[:, 2:3],
                                   original / original[:, 2:3], atol=1e-10, rtol=1e-10)
    (sparse / 'images.txt').write_text(''.join(lines))
    # TextureMesh needs registered images and an external mesh, not SfM points.
    (sparse / 'points3D.txt').write_text('# External mesh supplied to TextureMesh\n')
    (folder / 'algorithm.json').write_text(json.dumps({
        'tool': 'Official OpenMVS v2.4.0 Linux release',
        'registered_images': manifest['prepared_frames'], 'image_size': [w, h],
        'raster_image_size': [w*image_scale, h*image_scale],
        'image_scale_for_subpixel_triangle_coverage': image_scale,
        'image_scale_adds_source_detail': False,
        'input_mesh': 'Completed instance45; translated and scaled to mm only',
        'adapter': 'Existing intrinsics and poses written as COLMAP text, imported by official InterfaceCOLMAP',
        'pixel_center_adjustment': 'Add 0.5 for COLMAP; InterfaceCOLMAP subtracts it',
        'global_seam_leveling': False, 'local_seam_leveling': False,
        'sharpness_weight': 0, 'decimate': 1, 'close_holes': 0,
        'outlier_threshold': 0.06, 'max_texture_size': 4096, 'max_threads': 8,
        'unobserved_surface_color': 'gray 200/255',
        'reason_for_settings': '640x360 input undersamples tiny triangles; seam leveling produced dark artifacts in this scene',
        'new_sfm_or_geometry_reconstruction': False, 'studio_tested': False}, indent=2))
    return folder


def openmvs(image_scale=4):
    folder = prepare_openmvs(image_scale)
    commands = [
        openmvs_command('InterfaceCOLMAP', '-i', folder / 'input',
                        '-o', folder / 'scene.mvs', '--image-folder', folder / 'input/images',
                        '--max-threads', 8),
        openmvs_command('TextureMesh', '-i', folder / 'scene.mvs',
                        '-m', folder / 'input/mesh_mm.ply', '-o', folder / 'jackjack_openmvs.mvs',
                        '--export-type', 'obj', '--resolution-level', 0,
                        '--decimate', 1, '--close-holes', 0,
                        '--global-seam-leveling', 0, '--local-seam-leveling', 0,
                        '--max-texture-size', 4096, '--sharpness-weight', 0,
                        '--empty-color', 13158600, '--max-threads', 8)]
    (folder / 'commands.json').write_text(json.dumps(commands, indent=2))
    for name, cmd in zip(['interface', 'texture'], commands):
        print('Running', name, flush=True)
        with (folder / (name + '.log')).open('w') as log:
            subprocess.run(cmd, cwd=str(folder), stdout=log, stderr=subprocess.STDOUT, check=True)
        print((folder / (name + '.log')).read_text()[-7000:], flush=True)


if __name__ == '__main__':
    parser = argparse.ArgumentParser()
    parser.add_argument('--tool', choices=['meshlab', 'openmvs'], required=True)
    parser.add_argument('--image-scale', type=int, choices=[1, 2, 4], default=4)
    arguments = parser.parse_args()
    meshlab() if arguments.tool == 'meshlab' else openmvs(arguments.image_scale)
