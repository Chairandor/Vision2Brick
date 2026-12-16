"""Audit exported assets and simulate atlas downsampling without changing models."""
import json

import numpy as np
from PIL import Image
import trimesh

from .complete_instance import DESTINATION
from .export_studio_texture_full import sample


def audit(relative):
    path = DESTINATION / relative
    counts = {'v': 0, 'vt': 0, 'vn': 0, 'f': 0}
    libraries, used, invalid, separate = [], set(), 0, 0
    for line in path.open():
        fields = line.split()
        if not fields:
            continue
        tag = fields[0]
        if tag in counts:
            counts[tag] += 1
        if tag == 'mtllib':
            libraries.append(' '.join(fields[1:]))
        elif tag == 'usemtl':
            used.add(' '.join(fields[1:]))
        elif tag == 'f':
            for corner in fields[1:]:
                indices = corner.split('/')
                for index, kind in enumerate(['v', 'vt', 'vn']):
                    if index >= len(indices) or not indices[index]:
                        continue
                    n = int(indices[index])
                    if n == 0 or n > counts[kind] or n < -counts[kind]:
                        invalid += 1
                if len(indices) > 1 and indices[1] and indices[0] != indices[1]:
                    separate += 1
    material_records, defined = [], set()
    for reference in libraries:
        mtl = path.parent / reference
        record = {'path': str(mtl), 'exists': mtl.exists(), 'materials': []}
        if mtl.exists():
            current = None
            for line in mtl.read_text().splitlines():
                parts = line.split(maxsplit=1)
                if len(parts) != 2:
                    continue
                key, value = parts
                if key == 'newmtl':
                    defined.add(value)
                    current = {'name': value}
                    record['materials'].append(current)
                elif current is not None and key in ['d', 'Tr', 'illum', 'map_Kd']:
                    current[key] = value
                    if key == 'map_Kd':
                        # Resolve literally, without the HTML viewer's basename fallback.
                        image_path = mtl.parent / value
                        current['image_exists_at_referenced_path'] = image_path.exists()
                        if image_path.exists():
                            with Image.open(image_path) as im:
                                im.load()
                                current['image'] = {'size': list(im.size), 'mode': im.mode,
                                                    'format': im.format,
                                                    'progressive': bool(im.info.get('progressive', False))}
                                if 'A' in im.getbands():
                                    alpha = np.asarray(im.getchannel('A'))
                                    current['image']['alpha_range'] = [int(alpha.min()), int(alpha.max())]
        material_records.append(record)
    mesh = trimesh.load(str(path), force='mesh', process=False)
    uv = mesh.visual.uv[mesh.faces]
    image = mesh.visual.material.image.convert('RGB')
    full = sample(np.asarray(image), uv.mean(1))
    areas = np.abs(np.cross(uv[:, 1] - uv[:, 0], uv[:, 2] - uv[:, 0])) / 2
    simulation = []
    limits = [2048, 1024, 512] if max(image.size) >= 2048 else [128, 64]
    resampling = getattr(Image, 'Resampling', Image)
    for limit in limits:
        scale = limit / max(image.size)
        resized = image.resize((max(1, round(image.width * scale)), max(1, round(image.height * scale))),
                               resampling.BILINEAR)
        values = sample(np.asarray(resized), uv.mean(1))
        errors = np.abs(values - full)
        simulation.append({'max_dimension': limit, 'rgb255_mean_absolute_error': float(errors.mean()),
                           'rgb255_absolute_error_p95': float(np.percentile(errors, 95)),
                           'fraction_face_samples_with_channel_error_over_20':
                               float(np.mean(errors.max(1) > 20))})
    return {'file': str(path), 'raw_counts': counts, 'invalid_indices': invalid,
            'face_corners_with_different_v_vt_indices': separate,
            'missing_material_definitions': sorted(used - defined), 'material_libraries': material_records,
            'uv_finite': bool(np.isfinite(uv).all()), 'uv_range': [float(uv.min()), float(uv.max())],
            'uv_area_in_original_texture_pixels_percentiles':
                np.percentile(areas * image.width * image.height, [0, 25, 50, 75, 100]).tolist(),
            'downsample_simulation': simulation,
            'simulation_is_not_observed_studio_behavior': True, 'studio_execution_available': False}


def main():
    files = ['studio_texture_v3_fullcolor/jackjack45_fullcolor_v3.obj',
             'meshlab_vertex/jackjack_meshlab.obj', 'meshlab_studio_opaque/meshlab.obj',
             'studio_uv_diagnostic/B_aligned.obj',
             'studio_resource_isolation_71a35906c6/B_unique/probeB_71a35906c6.obj']
    results = []
    for file in files:
        record = audit(file)
        results.append(record)
        print(file, json.dumps({'invalid_indices': record['invalid_indices'],
            'uv_range': record['uv_range'], 'simulated_resize': record['downsample_simulation']}), flush=True)
    report = DESTINATION / 'studio_texture_audit.json'
    report.write_text(json.dumps(results, indent=2))
    print('Audit:', report, flush=True)


if __name__ == '__main__':
    main()
