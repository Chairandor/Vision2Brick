"""Remove separable source-mesh components while preserving the original texture.

The removed Prox-E proxy primitives locate candidate source components. Ambiguous
component assignments are rejected; this route is intended for parts that are
already geometrically separable in the source GLB.
"""

from __future__ import annotations

import argparse
import json
from pathlib import Path

import numpy as np
import trimesh
from scipy.spatial import cKDTree

from prox_e.orientation import get_orientation_transform
from prox_e.utils import render_obj_with_blender_sequence


def points_inside_superquadric(points: np.ndarray, sq: dict, margin: float = 1.1) -> np.ndarray:
    """Lightweight copy of Prox-E's proxy test, avoiding its CUDA extension import."""
    transform = np.eye(4)
    transform[:3, :3] = np.asarray(sq["rotation"]) @ np.diag(sq["scale"])
    transform[:3, 3] = sq["translation"]
    local = trimesh.transform_points(points, np.linalg.inv(transform))
    e1, e2 = sq["exponents"]
    exp_xy, exp_z = 2.0 / (e2 + 1e-8), 2.0 / (e1 + 1e-8)
    value = (np.abs(local[:, 0]) ** exp_xy + np.abs(local[:, 1]) ** exp_xy) ** (e2 / (e1 + 1e-8))
    value += np.abs(local[:, 2]) ** exp_z
    return value <= margin**exp_z


def _welded_edges(meshes: list[trimesh.Trimesh]) -> tuple[np.ndarray, np.ndarray]:
    merged = trimesh.util.concatenate(meshes)
    coordinates, inverse = np.unique(np.round(np.asarray(merged.vertices), 6), axis=0, return_inverse=True)
    faces = inverse[np.asarray(merged.faces)]
    directed = np.concatenate((faces[:, [0, 1]], faces[:, [1, 2]], faces[:, [2, 0]]))
    undirected = np.sort(directed, axis=1)
    _, first, counts = np.unique(undirected, axis=0, return_index=True, return_counts=True)
    if np.any(counts > 2):
        raise ValueError("删除后网格出现非流形边")
    return coordinates, directed[first[counts == 1]]


def _component_faces(mesh: trimesh.Trimesh) -> list[np.ndarray]:
    return list(trimesh.graph.connected_components(
        mesh.face_adjacency, nodes=np.arange(len(mesh.faces)),
    ))


def _normalization(sample: Path) -> np.ndarray:
    metadata = json.loads((sample / "input_mesh" / "normalized.orientation.json").read_text())
    norm = metadata["normalization"]
    _, orientation = get_orientation_transform(int(metadata["orientation_index"]))
    transform = orientation.copy()
    transform[:3, :3] *= float(norm["scale_factor"])
    transform[:3, 3] = -np.asarray(norm["center"]) * float(norm["scale_factor"])
    return transform


def _removed_primitives(sample: Path) -> list[dict[str, object]]:
    original = {int(item["index"]): item for item in json.loads((sample / "abstraction.json").read_text())}
    edited = {int(item["index"]): item for item in json.loads((sample / "edited_abstraction_final.json").read_text())}
    removed = [original[index] for index in sorted(original.keys() - edited.keys())]
    if not removed or any(original[index] != edited[index] for index in original.keys() & edited.keys()):
        raise ValueError("原代理必须只删除独立部件，不能同时改动其他代理")
    return removed


def _ear_clip(points: np.ndarray, forbidden_diagonals: set[tuple[int, int]] | None = None) -> list[tuple[int, int, int]]:
    """Triangulate an x-z projected opening without placing a vertex at its center."""
    projected = points[:, [0, 2]]
    area = float(np.sum(projected[:, 0] * np.roll(projected[:, 1], -1)
                        - np.roll(projected[:, 0], -1) * projected[:, 1]))
    if abs(area) < 1e-8:
        raise ValueError("切口投影面积太小，无法可靠封口")
    sign = 1.0 if area > 0 else -1.0
    remaining = list(range(len(projected)))
    triangles: list[tuple[int, int, int]] = []

    def cross(a: np.ndarray, b: np.ndarray, c: np.ndarray) -> np.ndarray:
        ab, ac = b - a, c - a
        return ab[..., 0] * ac[..., 1] - ab[..., 1] * ac[..., 0]

    while len(remaining) > 3:
        best: tuple[float, int, tuple[int, int, int]] | None = None
        for position, current in enumerate(remaining):
            previous = remaining[position - 1]
            following = remaining[(position + 1) % len(remaining)]
            if forbidden_diagonals and tuple(sorted((previous, following))) in forbidden_diagonals:
                continue
            a, b, c = projected[[previous, current, following]]
            if sign * cross(a, b, c) <= 1e-11:
                continue
            others = [index for index in remaining if index not in (previous, current, following)]
            if others:
                inside = projected[others]
                if np.any(
                    (sign * cross(a, b, inside) > 1e-10)
                    & (sign * cross(b, c, inside) > 1e-10)
                    & (sign * cross(c, a, inside) > 1e-10)
                ):
                    continue
            diagonal_length = float(np.linalg.norm(points[previous] - points[following]))
            candidate = (diagonal_length, position, (previous, current, following))
            if best is None or candidate[0] < best[0]:
                best = candidate
        if best is None:
            local = projected[remaining]
            footprint = float(np.ptp(local[:, 0]) * np.ptp(local[:, 1]))
            full_footprint = float(np.ptp(projected[:, 0]) * np.ptp(projected[:, 1]))
            if footprint >= 0.02 * full_footprint:
                raise ValueError(f"切口轮廓无法安全三角剖分（剩余 {len(remaining)} 点，投影范围比例 {footprint / full_footprint:.3f}）")
            # A near-zero-width fold can project onto itself while remaining
            # distinct in 3D. Close only this thin ribbon with short diagonals.
            choices = []
            for position, current in enumerate(remaining):
                previous = remaining[position - 1]
                following = remaining[(position + 1) % len(remaining)]
                if forbidden_diagonals and tuple(sorted((previous, following))) in forbidden_diagonals:
                    continue
                tri = points[[previous, current, following]]
                if np.linalg.norm(np.cross(tri[1] - tri[0], tri[2] - tri[0])) > 1e-10:
                    choices.append((float(np.linalg.norm(tri[0] - tri[2])), position,
                                    (previous, current, following)))
            if not choices:
                raise ValueError("切口薄边无法安全封口")
            best = min(choices)
        _, position, triangle = best
        triangles.append(triangle)
        remaining.pop(position)
    triangles.append(tuple(remaining))
    return triangles


def _cap_open_boundaries(body: trimesh.Trimesh, color: np.ndarray) -> tuple[trimesh.Trimesh, int]:
    coordinates, boundary = _welded_edges([body])
    if len(boundary) == 0:
        return trimesh.Trimesh(), 0
    if body.visual.kind == "texture":
        near = cKDTree(np.asarray(body.vertices)).query(coordinates[np.unique(boundary)], k=1)[1]
        local_colors = np.asarray(body.visual.to_color().vertex_colors)[near, :3]
        color = np.median(local_colors, axis=0).round().astype(np.uint8)
    next_vertex: dict[int, int] = {}
    for start, end in boundary:
        if int(start) in next_vertex:
            raise ValueError("切口不是单一有向闭环，无法自动封口")
        next_vertex[int(start)] = int(end)
    if set(next_vertex) != set(next_vertex.values()):
        raise ValueError("切口边界没有闭合")
    seen: set[int] = set()
    groups: list[list[int]] = []
    for first in next_vertex:
        if first in seen:
            continue
        current, group = first, []
        while current not in seen:
            seen.add(current)
            group.append(current)
            current = next_vertex[current]
        if current != first:
            raise ValueError("切口边界自交或相互连接")
        groups.append(group)
    if len(groups) > 12:
        raise ValueError(f"切口过多（{len(groups)} 个），拒绝自动封口")

    positions: list[list[float]] = []
    faces: list[list[int]] = []
    welded_ids = np.unique(np.round(np.asarray(body.vertices), 6), axis=0, return_inverse=True)[1]
    welded_faces = welded_ids[np.asarray(body.faces)]
    body_edges = np.sort(np.concatenate((welded_faces[:, [0, 1]], welded_faces[:, [1, 2]],
                                         welded_faces[:, [2, 0]])), axis=1)
    unique_edges, edge_counts = np.unique(body_edges, axis=0, return_counts=True)
    existing_internal = set(map(tuple, unique_edges[edge_counts == 2]))
    for group in groups:
        loop = coordinates[group]
        _, _, basis = np.linalg.svd(loop - loop.mean(axis=0), full_matrices=False)
        aligned = (loop - loop.mean(axis=0)) @ basis.T
        projected_loop = aligned[:, [0, 2, 1]]
        offset = len(positions)
        positions.extend(loop.tolist())
        forbidden = {tuple(sorted((i, j))) for i in range(len(group)) for j in range(i + 2, len(group))
                     if tuple(sorted((group[i], group[j]))) in existing_internal}
        # The source boundary follows the retained face winding. Reverse each
        # cap triangle so the shared boundary edges have opposite directions.
        for a, b, c in _ear_clip(projected_loop, forbidden):
            faces.append([offset + c, offset + b, offset + a])
    cap = trimesh.Trimesh(vertices=np.asarray(positions), faces=np.asarray(faces), process=False)
    cap.visual = trimesh.visual.TextureVisuals(
        material=trimesh.visual.material.PBRMaterial(
            baseColorFactor=np.append(color[:3], 255).tolist(),
            metallicFactor=0.0,
            roughnessFactor=1.0,
        )
    )
    return cap, len(groups)


def compose(source: Path, sample: Path, output: Path, *, min_overlap: float = 0.13,
            cut_height: float | None = None) -> dict[str, object]:
    scene = trimesh.load(source, force="scene", process=False)
    source_meshes = [mesh for mesh in scene.dump(concatenate=False) if isinstance(mesh, trimesh.Trimesh)]
    if len(source_meshes) != 1:
        raise ValueError("精确保留贴图的删除路线目前只接受单网格 GLB")
    original = source_meshes[0]
    removed = _removed_primitives(sample)
    transform = _normalization(sample)
    components = _component_faces(original)
    scores: list[float] = []
    for component in components:
        mesh = original.submesh([component], append=True, repair=False)
        points = trimesh.transform_points(np.asarray(mesh.vertices), transform)
        inside = np.zeros(len(points), dtype=bool)
        for primitive in removed:
            inside |= points_inside_superquadric(points, primitive, margin=1.1)
        scores.append(float(inside.mean()) if len(points) else 0.0)
    selected = [index for index, score in enumerate(scores) if score >= min_overlap]
    if not selected:
        raise ValueError("没有可与目标代理对应的独立原网格部件")
    selected_min = min(scores[index] for index in selected)
    unselected_max = max((score for index, score in enumerate(scores) if index not in selected), default=0.0)
    if selected_min - unselected_max < 0.02:
        raise ValueError("目标部件与主体的代理重叠分数太接近，拒绝自动删除")
    removed_faces = sum(len(components[index]) for index in selected)
    if removed_faces > 0.35 * len(original.faces):
        raise ValueError("候选删除区域超过原网格的 35%，拒绝自动删除")

    keep = np.ones(len(original.faces), dtype=bool)
    for index in selected:
        keep[components[index]] = False
    retained = original.submesh([np.flatnonzero(keep)], append=True, repair=False)
    selected_mesh = original.submesh([np.flatnonzero(~keep)], append=True, repair=False)
    span = float(np.ptp(original.bounds, axis=0).max())
    if selected_mesh.bounds[0, 1] > original.bounds[0, 1] + 0.02 * span or (
        retained.bounds[0, 1] - selected_mesh.bounds[0, 1] < 0.10 * span
    ):
        raise ValueError("当前精确保留路线仅支持向下伸出的独立附属部件")
    center = float(np.quantile(retained.vertices[:, 1], 0.15))
    candidates = [cut_height] if cut_height is not None else [round(center, 2)] + list(
        np.linspace(center - 0.03 * span, center + 0.015 * span, 25)
    )
    failures = []
    for candidate in candidates:
        try:
            sliced_vertices, sliced_faces, sliced_uv = trimesh.intersections.slice_faces_plane(
                original.vertices, original.faces, [0, 1, 0], [0, float(candidate), 0],
                uv=original.visual.uv, face_index=np.flatnonzero(~keep),
            )
            body = trimesh.Trimesh(
                vertices=np.vstack((original.vertices, sliced_vertices)),
                faces=np.vstack((original.faces[keep], sliced_faces + len(original.vertices))),
                process=False,
            )
            # Match newly clipped and original UV-seam positions after GLB's
            # float32 export; otherwise a few cap edges reopen on reload.
            body.vertices = np.round(body.vertices, 6)
            body.visual = trimesh.visual.TextureVisuals(
                uv=np.vstack((original.visual.uv, sliced_uv)), material=original.visual.material,
            )
            cap, boundary_loops = _cap_open_boundaries(body, np.array([180, 80, 4]))
            if boundary_loops > 8 or cap.area > 0.10 * original.area:
                raise ValueError("截口范围过大，拒绝自动封口")
            meshes = [body] + ([cap] if len(cap.faces) else [])
            _, boundary = _welded_edges(meshes)
            if len(boundary):
                raise ValueError(f"封口后仍有 {len(boundary)} 条开放边")
            cut_height = float(candidate)
            break
        except (ValueError, IndexError) as exc:
            failures.append(str(exc))
    else:
        raise ValueError("切除腿部后无法安全封口：" + failures[-1])
    result = trimesh.Scene()
    for mesh in meshes:
        result.add_geometry(mesh)
    output.parent.mkdir(parents=True, exist_ok=True)
    temporary = output.with_name(output.stem + ".tmp.glb")
    result.export(temporary, file_type="glb")
    temporary.replace(output)
    exported = trimesh.load(output, force="scene", process=False)
    _, exported_boundary = _welded_edges(list(exported.dump(concatenate=False)))
    if len(exported_boundary):
        output.unlink(missing_ok=True)
        raise ValueError(f"导出的 GLB 仍有 {len(exported_boundary)} 条开放边")
    retained = next((mesh for mesh in exported.dump(concatenate=False)
                     if isinstance(mesh, trimesh.Trimesh) and len(mesh.faces) == len(body.faces)), None)
    if retained is None or not np.allclose(body.vertices, retained.vertices, atol=1e-6, rtol=0) or not np.array_equal(body.faces, retained.faces):
        output.unlink(missing_ok=True)
        raise ValueError("导出后原网格几何发生变化")
    old_image = getattr(getattr(original.visual, "material", None), "baseColorTexture", None)
    new_image = getattr(getattr(retained.visual, "material", None), "baseColorTexture", None)
    texture_exact = old_image is not None and new_image is not None and np.array_equal(
        np.asarray(old_image.convert("RGBA")), np.asarray(new_image.convert("RGBA"))
    )
    if not texture_exact or not np.allclose(body.visual.uv, retained.visual.uv, atol=1e-6, rtol=0):
        output.unlink(missing_ok=True)
        raise ValueError("导出后未能保留原贴图")
    report = {
        "method": "source component removal",
        "source": str(source.resolve()),
        "output": str(output.resolve()),
        "removed_proxy_indices": [int(item["index"]) for item in removed],
        "selected_component_indices": selected,
        "selected_overlap_range": [round(selected_min, 4), round(max(scores[index] for index in selected), 4)],
        "highest_preserved_overlap": round(unselected_max, 4),
        "identified_appendage_faces": removed_faces,
        "preserved_faces": int(len(body.faces)),
        "cap_faces": int(len(cap.faces)),
        "capped_boundary_loops": boundary_loops,
        "cut_height": cut_height,
        "source_texture_pixels_reused": texture_exact,
    }
    output.with_suffix(".removal_report.json").write_text(json.dumps(report, ensure_ascii=False, indent=2) + "\n")
    render_obj_with_blender_sequence(
        str(output), [70], [str(output.with_suffix(".png"))],
        res_x=512, res_y=512, dist=max(1.5, span * 1.6), cycles_gpu=False,
    )
    return report


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--source", type=Path, required=True)
    parser.add_argument("--sample", type=Path, required=True)
    parser.add_argument("--output", type=Path, required=True)
    parser.add_argument("--cut-height", type=float)
    args = parser.parse_args()
    print(json.dumps(compose(args.source, args.sample, args.output, cut_height=args.cut_height), ensure_ascii=False), flush=True)


if __name__ == "__main__":
    main()
