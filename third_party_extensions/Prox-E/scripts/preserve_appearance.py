"""Calibrate Prox-E's generated texture without changing its local pattern or mesh.

Structure-only edits can shift the generated atlas colors. Global hue alignment
and saturation/brightness histogram mapping preserve the spatial arrangement.
"""

from __future__ import annotations

import argparse
import json
from pathlib import Path

import numpy as np
import trimesh
from PIL import Image

from prox_e.orientation import get_orientation_transform
from prox_e.utils import render_obj_with_blender


def _scene_meshes(path: Path) -> list[trimesh.Trimesh]:
    scene = trimesh.load(path, force="scene", process=False)
    meshes = [mesh for mesh in scene.dump(concatenate=False) if isinstance(mesh, trimesh.Trimesh)]
    if not meshes:
        raise ValueError(f"GLB 没有网格：{path}")
    return meshes


def _reference_image(source: Path) -> Image.Image:
    meshes = _scene_meshes(source)
    images = [
        getattr(getattr(mesh.visual, "material", None), "baseColorTexture", None)
        for mesh in meshes
    ]
    images = [image for image in images if image is not None]
    if images:
        reference = max(images, key=lambda image: image.width * image.height).convert("RGBA")
        reference.thumbnail((512, 512))
        return reference
    samples = [np.asarray(mesh.visual.vertex_colors)[:, :3] for mesh in meshes
               if hasattr(mesh.visual, "vertex_colors")]
    if not samples:
        raise ValueError("原模型缺少可用于颜色校准的贴图或顶点色")
    colors = np.concatenate(samples)
    if len(colors) < 100:
        raise ValueError("原模型缺少可用于颜色校准的贴图或顶点色")
    stride = max(1, len(colors) // 250000)
    return Image.fromarray(colors[::stride][None, :, :].astype(np.uint8), "RGB")


def _histogram_lut(values: np.ndarray, reference: np.ndarray,
                   valid: np.ndarray, reference_valid: np.ndarray) -> np.ndarray:
    source_hist = np.bincount(values[valid], minlength=256).astype(np.float64)
    target_hist = np.bincount(reference[reference_valid], minlength=256).astype(np.float64)
    source_cdf = np.cumsum(source_hist) / source_hist.sum()
    target_cdf = np.cumsum(target_hist) / target_hist.sum()
    return np.searchsorted(target_cdf, source_cdf, side="left").clip(0, 255).astype(np.uint8)


def _dominant_hue(hsv: np.ndarray, valid: np.ndarray) -> tuple[float, float] | None:
    colored = valid & (hsv[:, :, 1] > 64) & (hsv[:, :, 2] > 48)
    hues = hsv[:, :, 0][colored].astype(np.float64)
    if len(hues) < 100:
        return None
    mean = np.exp(2j * np.pi * hues / 256).mean()
    concentration = float(abs(mean))
    if concentration < 0.75:
        return None
    center = np.angle(mean) * 256 / (2 * np.pi)
    unwrapped = (hues - center + 128) % 256 - 128
    return float((center + np.median(unwrapped)) % 256), concentration


def _calibrate(image: Image.Image, reference_hsv: np.ndarray,
               reference_valid: np.ndarray) -> tuple[Image.Image, dict[str, float]]:
    rgba = image.convert("RGBA")
    valid = np.asarray(rgba.getchannel("A"), dtype=np.uint8) > 64
    if valid.sum() < 100 or reference_valid.sum() < 100:
        raise ValueError("贴图有效像素不足，无法校准外观")
    hsv = np.asarray(rgba.convert("RGB").convert("HSV"), dtype=np.uint8).copy()
    before = hsv[valid]
    before_saturation = float(np.median(before[:, 1]))
    before_brightness = float(np.median(before[:, 2]))
    reference_hue = _dominant_hue(reference_hsv, reference_valid)
    generated_hue = _dominant_hue(hsv, valid)
    hue_shift = 0
    if reference_hue and generated_hue:
        difference = (reference_hue[0] - generated_hue[0] + 128) % 256 - 128
        if abs(difference) > 16:
            raise ValueError("生成贴图的主体色相偏移过大，已停止外观校准")
        hue_shift = int(round(difference))
        colored = valid & (hsv[:, :, 1] > 64) & (hsv[:, :, 2] > 48)
        hsv[:, :, 0][colored] = (hsv[:, :, 0][colored].astype(np.int16) + hue_shift) % 256
    for channel in (1, 2):
        mapping = _histogram_lut(
            hsv[:, :, channel], reference_hsv[:, :, channel], valid, reference_valid,
        )
        hsv[:, :, channel] = mapping[hsv[:, :, channel]]
    after = hsv[valid]
    calibrated = Image.fromarray(hsv, "HSV").convert("RGB")
    calibrated.putalpha(rgba.getchannel("A"))
    return calibrated, {
        "hue_shift_degrees": round(hue_shift * 360 / 256, 2),
        "saturation_before": round(before_saturation / 255, 4),
        "saturation_after": round(float(np.median(after[:, 1])) / 255, 4),
        "brightness_before": round(before_brightness / 255, 4),
        "brightness_after": round(float(np.median(after[:, 2])) / 255, 4),
    }


def preserve(source: Path, generated: Path, sample: Path, output: Path) -> dict[str, object]:
    metadata = json.loads((sample / "input_mesh" / "normalized.orientation.json").read_text())
    norm = metadata["normalization"]
    _, orientation = get_orientation_transform(int(metadata["orientation_index"]))
    to_source = np.linalg.inv(orientation)
    to_source[:3, :3] /= float(norm["scale_factor"])
    to_source[:3, 3] = (np.linalg.inv(orientation) @ np.append(norm["center"], 1.0))[:3]

    reference = _reference_image(source)
    reference_hsv = np.asarray(reference.convert("RGB").convert("HSV"), dtype=np.uint8)
    reference_valid = np.asarray(reference.getchannel("A"), dtype=np.uint8) > 64 if reference.mode == "RGBA" else np.ones(reference_hsv.shape[:2], dtype=bool)
    generated_meshes = _scene_meshes(generated)
    original_geometry = [(np.asarray(mesh.vertices).copy(), np.asarray(mesh.faces).copy())
                         for mesh in generated_meshes]
    scene = trimesh.Scene()
    calibrations = []
    for mesh in generated_meshes:
        material = getattr(mesh.visual, "material", None)
        image = getattr(material, "baseColorTexture", None)
        if image is None:
            raise ValueError("生成网格缺少贴图，不能只做外观校准")
        material.baseColorTexture, stats = _calibrate(image, reference_hsv, reference_valid)
        calibrations.append(stats)
        scene.add_geometry(mesh)

    output.parent.mkdir(parents=True, exist_ok=True)
    preview_mesh = output.with_name(output.stem + ".preview_mesh.glb")
    try:
        scene.export(preview_mesh, file_type="glb")
        render_obj_with_blender(str(preview_mesh), str(output.with_suffix(".png")), shade_smooth=True)
    finally:
        preview_mesh.unlink(missing_ok=True)
    for mesh in scene.geometry.values():
        mesh.apply_transform(to_source)
    temporary = output.with_name(output.stem + ".tmp.glb")
    scene.export(temporary, file_type="glb")
    temporary.replace(output)

    exported = _scene_meshes(output)
    if len(exported) != len(original_geometry):
        output.unlink(missing_ok=True)
        raise ValueError("颜色校准改变了网格数量")
    for (vertices, faces), actual in zip(original_geometry, exported):
        expected = trimesh.transform_points(vertices, to_source)
        if not np.array_equal(faces, actual.faces) or not np.allclose(
            expected, actual.vertices, atol=1e-6, rtol=0
        ):
            output.unlink(missing_ok=True)
            raise ValueError("颜色校准意外改变了生成几何")
    report = {
        "method": "global HSV hue alignment and saturation/brightness calibration",
        "source": str(source.resolve()),
        "generated": str(generated.resolve()),
        "output": str(output.resolve()),
        "mesh_geometry_preserved": True,
        "source_frame_restored": True,
        "texture_calibrations": calibrations,
    }
    output.with_suffix(".color_report.json").write_text(
        json.dumps(report, ensure_ascii=False, indent=2) + "\n"
    )
    return report


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--source", type=Path, required=True)
    parser.add_argument("--generated", type=Path, required=True)
    parser.add_argument("--sample", type=Path, required=True)
    parser.add_argument("--output", type=Path, required=True)
    args = parser.parse_args()
    print(json.dumps(preserve(args.source, args.generated, args.sample, args.output), ensure_ascii=False), flush=True)


if __name__ == "__main__":
    main()
