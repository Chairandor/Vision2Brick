"""Serve the precomputed scene and a persistent CLIP text encoder over loopback."""
import argparse
from collections import OrderedDict
from functools import lru_cache
import io
import logging
from pathlib import Path
import re
import threading
import time
from urllib.parse import quote

from flask import Flask, Response, abort, jsonify, request, send_file, send_from_directory
import numpy as np

ROOT = Path(__file__).resolve().parents[1]
STATIC = Path(__file__).resolve().parent / "static"
OBJECTS = {
    "吧台椅": "bar stool", "餐椅": "dining chair", "椅子": "chair", "凳子": "stool",
    "餐桌": "dining table", "桌子": "table", "桌面": "tabletop", "吧台": "kitchen island",
    "橱柜": "kitchen cabinet", "柜子": "cabinet", "窗户": "window", "窗帘": "curtain",
    "水槽": "sink", "冰箱": "refrigerator", "烤箱": "oven", "微波炉": "microwave",
    "沙发": "sofa", "垃圾桶": "trash can", "地板": "floor", "墙壁": "wall",
    "门": "door", "灯": "lamp", "厨房": "kitchen",
    "玩偶": "toy doll", "娃娃": "baby doll", "地毯": "carpet", "喷泉": "fountain",
    "狮子浮雕": "lion relief on a wall", "狮子壁画": "lion relief on a wall", "狮子": "lion sculpture",
}
COLORS = {"红色": "red", "棕色": "brown", "白色": "white", "黑色": "black",
          "蓝色": "blue", "绿色": "green", "灰色": "gray", "黄色": "yellow"}


def encode_prompt(prompt):
    """Translate a bounded set of Chinese object phrases; leave other text intact."""
    cleaned = re.sub(r"^(一把|一张|一个|一台|一扇|一盏|一面)", "", prompt.strip())
    if cleaned in OBJECTS:
        return "a " + OBJECTS[cleaned], True
    for color, english in COLORS.items():
        if cleaned.startswith(color):
            noun = cleaned[len(color):].lstrip("的")
            if noun in OBJECTS:
                return "a " + english + " " + OBJECTS[noun], True
    return prompt.strip(), False


class TextEncoder:
    def __init__(self, clip_model, device):
        import clip
        import torch

        self.clip, self.torch, self.device = clip, torch, device
        self.lock = threading.Lock()
        logging.info("Loading shared local CLIP weights on %s", device)
        self.model, _ = clip.load(str(clip_model), device=device)
        self.model.eval()
        with torch.inference_mode():
            warmup = self.model.encode_text(clip.tokenize(["a chair"]).to(device))
        self.dimensions = warmup.shape[-1]


class QueryEngine:
    def __init__(self, scene, results, clip_model, device, max_points=50000, encoder=None, info=None):
        import open3d as o3d

        encoder = encoder or TextEncoder(clip_model, device)
        clip, torch = encoder.clip, encoder.torch
        self.clip, self.torch = clip, torch
        self.model = encoder.model
        self.scene_path = Path(scene).resolve()
        self.results = Path(results).resolve()
        self.device = device
        self.lock = encoder.lock
        self.info = info or {}
        self.scene_id = self.info.get("scene_id", self.scene_path.stem)
        self.suffix = "?scene=" + quote(self.scene_id, safe="")
        self.cache = OrderedDict()
        pcd = o3d.io.read_point_cloud(str(self.scene_path))
        self.points = np.asarray(pcd.points).astype(np.float32)
        self.colors = np.rint(np.clip(np.asarray(pcd.colors), 0, 1) * 255).astype(np.uint8)
        if len(self.colors) != len(self.points):
            self.colors = np.full((len(self.points), 3), 175, dtype=np.uint8)
        stem = self.scene_path.stem
        self.masks = np.asarray(torch.load(self.results / (stem + "_masks.pt"), map_location="cpu")) > .5
        features = np.load(self.results / (stem + "_openmask3d_features.npy")).astype(np.float32)
        if not len(self.points) or features.ndim != 2 or self.masks.shape != (len(self.points), len(features)):
            raise ValueError("Scene, masks and features do not match")
        norms = np.linalg.norm(features, axis=1)
        self.valid = np.isfinite(features).all(axis=1) & (norms > 1e-3)
        self.features = np.nan_to_num(features / np.maximum(norms[:, None], 1e-8))
        self.mask_sizes = self.masks.sum(axis=0)
        self.valid &= self.mask_sizes > 0
        if not self.valid.any():
            raise ValueError("No valid instance features")
        self.indices = np.sort(np.random.default_rng(0).choice(
            len(self.points), size=min(max_points, len(self.points)), replace=False))
        self.crop_files = {}
        for path in sorted((self.results / "crops").glob("crop*_0.png")):
            match = re.fullmatch(r"crop(\d+)_(\d+)_0\.png", path.name)
            if match:
                self.crop_files.setdefault(int(match[1]), []).append(path.name)
        if encoder.dimensions != features.shape[-1]:
            raise ValueError("CLIP model and saved features do not match")
        logging.info("Ready %s: %s points, %s masks, %s searchable instances",
                     self.scene_id, len(self.points), len(features), int(self.valid.sum()))

    def metadata(self):
        return {"title": self.info.get("title", self.scene_path.stem), "scene_id": self.scene_id,
                "num_points": len(self.points), "num_masks": len(self.valid),
                "searchable_instances": int(self.valid.sum()), "preview_points": len(self.indices),
                "device": self.device, "frames": self.info.get("frames", [0]),
                "kind": self.info.get("kind", "RGB-D SCENE"),
                "prompts": self.info.get("prompts", [{"label": "椅子", "query": "a chair"}]),
                "description": self.info.get("description", "使用已有三维实例和语义特征进行文本检索。")}

    def scene_preview(self):
        return {"scene_id": self.scene_id, "positions": np.round(self.points[self.indices], 4).tolist(),
                "colors": self.colors[self.indices].tolist()}

    def query(self, prompt, top_k):
        encoded, translated = encode_prompt(prompt)
        start = time.perf_counter()
        with self.lock:
            cached = encoded in self.cache
            if cached:
                scores = self.cache.pop(encoded)
            else:
                try:
                    tokens = self.clip.tokenize([encoded]).to(self.device)
                except RuntimeError as exc:
                    raise ValueError("提示词过长，请缩短描述。") from exc
                with self.torch.inference_mode():
                    text = self.model.encode_text(tokens).float()
                    text /= text.norm(dim=-1, keepdim=True)
                scores = self.features @ text.cpu().numpy()[0]
                scores[~self.valid] = -np.inf
            self.cache[encoded] = scores
            if len(self.cache) > 64:
                self.cache.popitem(last=False)
            order = np.argsort(-scores)
            order = order[np.isfinite(scores[order])][:top_k]
        matches = [{"rank": rank, "instance_id": int(idx), "similarity": float(scores[idx]),
                    "num_points": int(self.mask_sizes[idx]),
                    "crops": ["/api/crops/" + name + self.suffix for name in self.crop_files.get(int(idx), [])[:3]],
                    "preview_url": f"/api/instances/{idx}/preview" + self.suffix,
                    "download_url": f"/api/instances/{idx}/download.ply" + self.suffix}
                   for rank, idx in enumerate(order, 1)]
        warning = None
        if re.search(r"[\u4e00-\u9fff]", encoded):
            warning = "这段中文尚未转换；当前模型建议使用英文描述。"
        return {"scene_id": self.scene_id, "query": prompt, "encoded_query": encoded, "translated": translated,
                "cached": cached, "elapsed_ms": round((time.perf_counter() - start) * 1000, 1),
                "score_type": "cosine_similarity", "matches": matches, "warning": warning}

    def check_instance(self, instance_id):
        if not 0 <= instance_id < len(self.valid):
            raise KeyError("Unknown instance")

    @lru_cache(maxsize=24)
    def instance_preview(self, instance_id):
        self.check_instance(instance_id)
        indices = np.flatnonzero(self.masks[:, instance_id] > .5)
        if len(indices) > 20000:
            indices = indices[np.linspace(0, len(indices) - 1, 20000, dtype=int)]
        return {"instance_id": instance_id, "positions": np.round(self.points[indices], 4).tolist()}

    @lru_cache(maxsize=16)
    def instance_ply(self, instance_id):
        self.check_instance(instance_id)
        select = self.masks[:, instance_id] > .5
        points, colors = self.points[select], self.colors[select]
        vertices = np.empty(len(points), dtype=[("x", "<f4"), ("y", "<f4"), ("z", "<f4"),
                                               ("red", "u1"), ("green", "u1"), ("blue", "u1")])
        for i, axis in enumerate(("x", "y", "z")):
            vertices[axis] = points[:, i]
        for i, color in enumerate(("red", "green", "blue")):
            vertices[color] = colors[:, i]
        header = ("ply\nformat binary_little_endian 1.0\n" + f"element vertex {len(points)}\n" +
                  "property float x\nproperty float y\nproperty float z\n" +
                  "property uchar red\nproperty uchar green\nproperty uchar blue\nend_header\n")
        return header.encode("ascii") + vertices.tobytes()


class SceneCollection:
    def __init__(self, engines, default_scene):
        self.engines = engines
        self.default_scene = default_scene
        if default_scene not in engines:
            raise ValueError("Default scene is not available")

    def catalog(self):
        return {"default_scene": self.default_scene,
                "scenes": [dict(engine.metadata(), scene_id=name) for name, engine in self.engines.items()]}


def create_app(engine):
    name = getattr(engine, "scene_id", "default")
    collection = engine if isinstance(engine, SceneCollection) else SceneCollection({name: engine}, name)
    app = Flask(__name__, static_folder=str(STATIC), static_url_path="/static")
    app.config["MAX_CONTENT_LENGTH"] = 4096

    def selected_engine(scene_id=None):
        if scene_id is None:
            scene_id = request.args.get("scene", collection.default_scene)
        if not isinstance(scene_id, str):
            abort(400, description="场景编号必须是字符串。")
        if scene_id not in collection.engines:
            abort(404, description="场景不存在。")
        return collection.engines[scene_id]

    @app.errorhandler(400)
    @app.errorhandler(404)
    def invalid_request(error):
        return jsonify(error=error.description), error.code

    @app.after_request
    def headers(response):
        response.headers["X-Content-Type-Options"] = "nosniff"
        response.headers["Referrer-Policy"] = "same-origin"
        response.headers["X-Frame-Options"] = "SAMEORIGIN"
        return response

    @app.get("/")
    def index():
        return send_from_directory(STATIC, "index.html")

    @app.get("/static/plotly.min.js")
    def plotly_js():
        from plotly.offline import get_plotlyjs
        return Response(get_plotlyjs(), mimetype="application/javascript",
                        headers={"Cache-Control": "public, max-age=86400"})

    @app.get("/api/health")
    def health():
        return jsonify(status="ready", scene_count=len(collection.engines), **selected_engine().metadata())

    @app.get("/api/scenes")
    def scenes():
        return jsonify(collection.catalog())

    @app.get("/api/scene")
    def scene():
        return jsonify(selected_engine().scene_preview())

    @app.post("/api/query")
    def query():
        if request.headers.get("Origin") and request.headers["Origin"].rstrip("/") != request.host_url.rstrip("/"):
            return jsonify(error="仅接受当前网页发起的查询。"), 403
        data = request.get_json(silent=True)
        if not isinstance(data, dict):
            return jsonify(error="请求必须是 JSON 对象。"), 400
        prompt = data.get("query")
        top_k = data.get("top_k", 3)
        if not isinstance(prompt, str) or not prompt.strip() or len(prompt) > 256:
            return jsonify(error="请输入 1–256 个字符的提示词。"), 400
        if type(top_k) is not int or not 1 <= top_k <= 10:
            return jsonify(error="返回数量必须是 1–10 的整数。"), 400
        engine = selected_engine(data.get("scene_id"))
        try:
            return jsonify(engine.query(prompt.strip(), top_k))
        except ValueError as exc:
            return jsonify(error=str(exc)), 400
        except Exception:
            app.logger.exception("Text query failed")
            return jsonify(error="服务器查询失败，请查看服务日志。"), 500

    @app.get("/api/instances/<int:instance_id>/preview")
    def instance_preview(instance_id):
        try:
            return jsonify(selected_engine().instance_preview(instance_id))
        except KeyError:
            return jsonify(error="实例不存在。"), 404

    @app.get("/api/instances/<int:instance_id>/download.ply")
    def instance_download(instance_id):
        engine = selected_engine()
        try:
            data = engine.instance_ply(instance_id)
        except KeyError:
            return jsonify(error="实例不存在。"), 404
        return send_file(io.BytesIO(data), mimetype="application/octet-stream", as_attachment=True,
                         download_name=f"{getattr(engine, 'scene_id', 'scene')}_instance_{instance_id}.ply")

    @app.get("/api/crops/<path:name>")
    def crop(name):
        if not re.fullmatch(r"crop\d+_\d+_\d+\.png", name):
            return jsonify(error="图片不存在。"), 404
        return send_from_directory(selected_engine().results / "crops", name)

    @app.get("/api/frames/<int:frame_id>.jpg")
    def frame(frame_id):
        return send_from_directory(selected_engine().scene_path.parent / "color", f"{frame_id}.jpg")

    return app


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--host", default="127.0.0.1")
    parser.add_argument("--port", type=int, default=8765)
    parser.add_argument("--device", default="cuda:1")
    parser.add_argument("--scene", type=Path)
    parser.add_argument("--results", type=Path)
    parser.add_argument("--clip-model", type=Path, default=ROOT / "resources/clip/ViT-L-14-336px.pt")
    args = parser.parse_args()
    logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(message)s")
    if (args.scene is None) != (args.results is None):
        parser.error("--scene and --results must be supplied together")
    encoder = TextEncoder(args.clip_model, args.device)
    if args.scene is not None:
        engine = QueryEngine(args.scene, args.results, args.clip_model, args.device, encoder=encoder)
        collection = SceneCollection({engine.scene_id: engine}, engine.scene_id)
    else:
        from web_demo.catalog import scene_catalog
        engines = {info["scene_id"]: QueryEngine(info["scene"], info["results"], args.clip_model,
                   args.device, encoder=encoder, info=info) for info in scene_catalog()}
        collection = SceneCollection(engines, "jackjack")
    app = create_app(collection)
    app.run(host=args.host, port=args.port, threaded=True, debug=False, use_reloader=False)


if __name__ == "__main__":
    main()
