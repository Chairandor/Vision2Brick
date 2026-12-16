"""Rank precomputed OpenMask3D instances by text and export matching PLYs."""
import argparse
import json
from pathlib import Path

import clip
import numpy as np
import open3d as o3d
import torch


def main():
    root = Path(__file__).resolve().parent
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--query", required=True)
    parser.add_argument("--results", type=Path, default=root / "output/demo")
    parser.add_argument("--scene", type=Path, default=root / "resources/scene_example/scene_example.ply")
    parser.add_argument("--clip-model", default=str(root / "resources/clip/ViT-L-14-336px.pt"))
    parser.add_argument("--device", default="cuda:1")
    parser.add_argument("--top-k", type=int, default=3)
    parser.add_argument("--output", type=Path)
    args = parser.parse_args()
    if args.top_k < 1:
        parser.error("--top-k must be positive")

    stem = args.scene.stem
    features = np.load(args.results / f"{stem}_openmask3d_features.npy").astype(np.float32)
    masks = np.asarray(torch.load(args.results / f"{stem}_masks.pt", map_location="cpu"))
    scene = o3d.io.read_point_cloud(str(args.scene))
    if features.ndim != 2 or masks.shape != (len(scene.points), len(features)):
        raise ValueError("Point cloud, instance masks, and feature dimensions do not match")

    model, _ = clip.load(args.clip_model, device=args.device)
    with torch.no_grad():
        text = model.encode_text(clip.tokenize([args.query]).to(args.device)).float()
        text /= text.norm(dim=-1, keepdim=True)
    text = text.cpu().numpy()[0]
    if features.shape[1] != len(text):
        raise ValueError("CLIP model does not match saved instance feature dimensions")
    norms = np.linalg.norm(features, axis=1)
    scores = (features / np.maximum(norms[:, None], 1e-8)) @ text
    scores[(norms < 1e-3) | ~np.isfinite(scores)] = -np.inf
    order = np.argsort(-scores)
    order = order[np.isfinite(scores[order])][:args.top_k]
    if not len(order):
        raise ValueError("No instances have valid features")

    destination = args.output or args.results / "text_queries"
    destination.mkdir(parents=True, exist_ok=True)
    matches = []
    for rank, idx in enumerate(order, start=1):
        indices = np.flatnonzero(masks[:, idx] > 0.5)
        path = destination / f"rank_{rank}_instance_{idx}.ply"
        instance = scene.select_by_index(indices.tolist())
        if not o3d.io.write_point_cloud(str(path), instance):
            raise RuntimeError(f"Could not export {path}")
        match = {"rank": rank, "instance_id": int(idx), "similarity": float(scores[idx]),
                 "num_points": len(indices), "ply": str(path)}
        matches.append(match)
        print(json.dumps(match, ensure_ascii=False))
    report = {"query": args.query, "score_type": "cosine_similarity", "matches": matches}
    (destination / "results.json").write_text(json.dumps(report, indent=2, ensure_ascii=False))


if __name__ == "__main__":
    main()
