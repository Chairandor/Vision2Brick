"""Attach Prox-E's added proxy to the untouched source GLB.

This route is for add-only instructions. It avoids rebuilding the source mesh
and its UV texture through TRELLIS, which otherwise changes unrelated parts.
"""

from __future__ import annotations

import argparse
import json
from pathlib import Path

import numpy as np
import trimesh
from PIL import Image, ImageFilter
from scipy.ndimage import map_coordinates
from scipy.spatial import cKDTree

from prox_e.abstraction import mesh_from_abstraction
from prox_e.orientation import get_orientation_transform
from prox_e.part_texture import generate_part_texture
from prox_e.utils import render_obj_with_blender


def _by_index(items: list[dict]) -> dict[int, dict]:
    return {int(item["index"]): item for item in items}


def _attach_to_source(new_part: trimesh.Trimesh, source: trimesh.Scene,
                      original: dict[int, dict], scale: float, center: np.ndarray,
                      max_dim: float, inverse_orientation: np.ndarray) -> dict[str, object]:
    """Use the nearest original proxy as an anchor, then overlap its source surface."""
    proxy_ids = list(original)
    proxy_centers = np.asarray([original[i]["translation"] for i in proxy_ids], dtype=float) / scale + center
    proxy_centers = trimesh.transform_points(proxy_centers, inverse_orientation)
    anchor_pos = int(np.argmin(np.linalg.norm(proxy_centers - new_part.centroid, axis=1)))
    anchor_id = proxy_ids[anchor_pos]
    anchor = proxy_centers[anchor_pos]
    source_vertices = np.concatenate([mesh.vertices for mesh in source.geometry.values()])
    radius = max(0.05 * max_dim, float(max(original[anchor_id]["scale"])) / scale * 0.65)
    candidates = source_vertices[np.linalg.norm(source_vertices - anchor, axis=1) < radius]
    # For an accessory above its anchor, search the upper half of that anchor.
    # Use the source-frame up vector after undoing Prox-E's orientation.
    if len(candidates) > 50:
        up = inverse_orientation[:3, :3] @ np.array([0.0, 1.0, 0.0])
        upper = np.dot(new_part.centroid - anchor, up) >= 0
        height = (candidates - anchor) @ up
        directed = candidates[height >= 0] if upper else candidates[height <= 0]
        if len(directed) > 30:
            candidates = directed
    if not len(candidates):
        raise ValueError("找不到新增部件的原模型连接区域")
    distances, indices = cKDTree(candidates).query(new_part.vertices)
    leaf_point = new_part.vertices[int(np.argmin(distances))]
    source_point = candidates[int(indices[np.argmin(distances)])]
    gap = float(np.min(distances))
    overlap = 0.008 * max_dim
    direction = source_point - leaf_point
    if gap > 1e-8:
        direction /= gap
    move = direction * (gap + overlap)
    new_part.apply_translation(move)
    return {"anchor_proxy_index": anchor_id, "initial_anchor_gap": gap,
            "attachment_translation": move.tolist(), "target_overlap": overlap}


def _style_added_part(new_part: trimesh.Trimesh, sample: Path,
                      rgb: list[int]) -> dict[str, object]:
    """Carry the source render's color variation into the new part's material."""
    image_path = sample / "original.png"
    if not image_path.is_file():
        raise ValueError("缺少原模型渲染图，无法匹配新增部件的外观")
    image = np.asarray(Image.open(image_path).convert("RGB"), dtype=float) / 255.0
    foreground = np.max(image, axis=2) > 0.06
    brightness = np.max(image[foreground], axis=1)
    if len(brightness) < 100:
        raise ValueError("原模型渲染图没有足够的可见像素")
    reference_value = float(np.median(brightness))
    gray = np.max(image, axis=2)
    blur = np.asarray(Image.fromarray(np.uint8(gray * 255)).filter(ImageFilter.GaussianBlur(7)), dtype=float) / 255
    detail = np.clip(gray - blur, -0.18, 0.18)
    ys, xs = np.where(foreground)
    vertices = np.asarray(new_part.vertices)
    centered = vertices - vertices.mean(axis=0)
    _, _, axes = np.linalg.svd(centered, full_matrices=False)
    local = centered @ axes.T
    span = np.ptp(local, axis=0)
    length_axis = int(np.argmax(span))
    width_axis = int(np.argsort(span)[-2])
    length = (local[:, length_axis] - local[:, length_axis].min()) / max(span[length_axis], 1e-9)
    width = (local[:, width_axis] - local[:, width_axis].min()) / max(span[width_axis], 1e-9)
    tex_width, tex_height = 1024, 512
    tex_length, tex_width_pos = np.meshgrid(
        np.linspace(0, 1, tex_width), np.linspace(0, 1, tex_height)
    )
    source_x = xs.min() + tex_length * (xs.max() - xs.min())
    source_y = ys.min() + tex_width_pos * (ys.max() - ys.min())
    grain = map_coordinates(detail, [source_y, source_x], order=1, mode="nearest")
    width_signed = 2 * tex_width_pos - 1
    center_vein = 0.13 * np.exp(-((width_signed / 0.075) ** 2))
    side_veins = 0.045 * np.maximum(0, np.cos(2 * np.pi * (7 * tex_length - 0.65 * np.abs(width_signed))))
    shade = np.clip(0.88 + 0.12 * tex_length + 0.7 * grain + center_vein + side_veins, 0.58, 1.25)
    base = 0.78 * np.asarray(rgb[:3], dtype=float) + 0.22 * (reference_value * 255)
    # Keep the requested hue; adapt only the brightness range to the source image.
    base *= np.clip(reference_value / max(np.max(base) / 255, 0.1), 0.9, 1.6)
    texture = np.clip(base[None, None, :] * shade[:, :, None], 0, 255).astype(np.uint8)
    template = sample / "new_part_texture_template.png"
    Image.fromarray(texture, "RGB").save(template)
    new_part.visual = trimesh.visual.TextureVisuals(
        uv=np.column_stack([length, 1 - width]),
        material=trimesh.visual.material.PBRMaterial(
            baseColorTexture=Image.open(template),
            baseColorFactor=[255, 255, 255, 255], metallicFactor=0, roughnessFactor=1,
        ),
    )
    return {"source_reference": str(image_path), "source_median_brightness": reference_value,
            "template": str(template), "style": "source_luminance_plus_leaf_veins_uv_template"}


def compose(source: Path, sample: Path, plan: dict, output: Path,
            texture_mode: str = "model") -> dict[str, object]:
    original = _by_index(json.loads((sample / "abstraction.json").read_text()))
    edited = _by_index(json.loads((sample / "edited_abstraction_final.json").read_text()))
    if not original.keys() <= edited.keys():
        raise ValueError("新增部件任务删除了原有代理部件，已拒绝输出")
    changed = [i for i in original if original[i] != edited[i]]
    added = sorted(edited.keys() - original.keys())
    if changed or not added:
        raise ValueError(f"新增部件任务改动了原代理 {changed}，或没有生成新部件")

    metadata = json.loads((sample / "input_mesh" / "normalized.orientation.json").read_text())
    norm = metadata["normalization"]
    scale = float(norm["scale_factor"])
    center = np.asarray(norm["center"], dtype=np.float64)
    _, orientation = get_orientation_transform(int(metadata["orientation_index"]))
    inverse_orientation = np.linalg.inv(orientation)

    proxy_mesh = mesh_from_abstraction([edited[i] for i in added], resolution=30)
    span = float(np.ptp(proxy_mesh.bounds, axis=0).max())
    pitch = max(0.002, span / 150)
    voxels = proxy_mesh.voxelized(pitch).fill()
    new_part = voxels.marching_cubes
    new_part.apply_transform(voxels.transform)
    if not new_part.is_watertight:
        raise ValueError("新增部件的网格不闭合，已拒绝输出")
    new_part.vertices = new_part.vertices / scale + center
    new_part.apply_transform(inverse_orientation)

    explicit = plan.get("new_part_color")
    if explicit:
        rgb = [int(str(explicit)[i:i + 2], 16) for i in (1, 3, 5)]
    else:
        colors = [edited[i].get("color", [48, 48, 48]) for i in added]
        rgb = np.median(np.asarray(colors, dtype=np.float64), axis=0).round().astype(int).tolist()
    source_scene = trimesh.load(source, process=False)
    scene = source_scene if isinstance(source_scene, trimesh.Scene) else trimesh.Scene(source_scene)
    source_max_dim = float(np.ptp(scene.bounds, axis=0).max())
    attachment = _attach_to_source(new_part, scene, original, scale, center, source_max_dim, inverse_orientation)
    style = _style_added_part(new_part, sample, rgb)
    if texture_mode == "model":
        generated = sample / "new_part_texture_model.png"
        texture_info = generate_part_texture(sample, plan, Path(style["template"]), generated)
        uv = np.asarray(new_part.visual.uv).copy()
        new_part.visual = trimesh.visual.TextureVisuals(
            uv=uv,
            material=trimesh.visual.material.PBRMaterial(
                baseColorTexture=Image.open(generated).convert("RGB"),
                baseColorFactor=[255, 255, 255, 255], metallicFactor=0,
                roughnessFactor=1,
            ),
        )
        style.update({"style": "image_model_uv_texture", "generation": texture_info})
    elif texture_mode != "procedural":
        raise ValueError(f"未知的新增部件贴图模式：{texture_mode}")
    old_geometry_count = len(scene.geometry)
    scene.add_geometry(new_part, geom_name="proxe_added_part")
    output.parent.mkdir(parents=True, exist_ok=True)
    output.write_bytes(scene.export(file_type="glb"))
    # A larger camera distance is needed because the source GLB is not normalized.
    render_obj_with_blender(
        str(output), str(output.with_suffix(".png")),
        dist=max(1.5, source_max_dim * 2.0), cycles_gpu=False,
    )
    return {
        "route": "proxy_addition",
        "added_primitive_indices": added,
        "source_geometry_count": old_geometry_count,
        "output_geometry_count": len(scene.geometry),
        "source_texture_preserved": True,
        "new_part_color": rgb,
        "voxel_pitch": pitch,
        "attachment": attachment,
        "appearance": style,
    }


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--source", type=Path, required=True)
    parser.add_argument("--sample", type=Path, required=True)
    parser.add_argument("--plan", type=Path, required=True)
    parser.add_argument("--output", type=Path, default=None)
    parser.add_argument("--texture-mode", choices=("model", "procedural"), default="model")
    args = parser.parse_args()
    plan = json.loads(args.plan.read_text(encoding="utf-8"))
    if plan.get("route") != "proxy_addition" or plan.get("source") != str(args.source.resolve()):
        raise ValueError("编辑计划与输入模型不匹配")
    output = args.output or args.sample / "output.glb"
    report = compose(args.source, args.sample, plan, output, args.texture_mode)
    report_path = (
        args.sample / "composition_report.json"
        if output.name == "output.glb" else output.with_name(output.stem + "_composition_report.json")
    )
    report_path.write_text(
        json.dumps(report, ensure_ascii=False, indent=2) + "\n", encoding="utf-8"
    )
    print(f"保留原模型和贴图，已添加代理部件 {report['added_primitive_indices']}：{output}", flush=True)


if __name__ == "__main__":
    main()
