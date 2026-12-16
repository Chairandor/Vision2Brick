"""Create a visual, typed edit plan before launching Prox-E inference.

The relay key is read from the sourced environment and is never persisted.
"""

from __future__ import annotations

import argparse
import base64
import json
import os
import re
import time
from pathlib import Path

from openai import APIConnectionError, APIStatusError, APITimeoutError, OpenAI

from prox_e.orientation import load_oriented_normalized_mesh
from prox_e.utils import render_obj_with_blender_sequence


OPERATIONS = {
    "add_part", "remove_part", "local_deform", "global_deform",
    "appearance_only", "combined", "no_op", "unsupported",
}

SYSTEM = """You are planning a precise edit of an existing textured 3D mesh.
You receive four rendered views and the user's instruction. Return ONLY one JSON object.
Use the views to infer an English singular object category; do not infer nonexistent parts.
Classify the requested operation as exactly one of: add_part, remove_part,
local_deform, global_deform, appearance_only, combined, no_op, unsupported.
Preserve the existing object's geometry and texture unless the user explicitly asks
to change them. For add_part, a new part's color is separate from the existing
object's color. An unspecified new-part color should be null, not an invented
change to the existing object's appearance.
Required keys: category, operation, target, anchor, structural_description,
appearance_description, preserve_existing_geometry, preserve_existing_texture,
new_part_color, confidence. Use English noun phrases for descriptions. For a
structure-only edit, appearance_description must be 'a [category]'. For an
appearance-only edit, structural_description must be 'a [category]'.
new_part_color must be null or a #RRGGBB color explicitly requested by the user.
confidence is a number between 0 and 1. Do not claim that a target part is
separate in Prox-E's primitive decomposition: you have not seen that decomposition.
"""


def _json_object(raw: str) -> dict[str, object]:
    start = raw.find("{")
    if start < 0:
        raise ValueError("多模态模型没有返回 JSON 编辑计划")
    value, _ = json.JSONDecoder().raw_decode(raw[start:])
    if not isinstance(value, dict):
        raise ValueError("编辑计划必须是 JSON 对象")
    return value


def validate_plan(raw: dict[str, object], instruction: str, override: str = "") -> dict[str, object]:
    category = (override or str(raw.get("category") or "")).strip().lower()
    if not re.fullmatch(r"[a-z][a-z0-9_-]{0,47}", category):
        raise ValueError("无法可靠识别模型类别，请在网页填写英文类别后重试")
    operation = str(raw.get("operation") or "")
    if operation not in OPERATIONS:
        raise ValueError(f"无法识别编辑类型：{operation}")
    confidence = float(raw.get("confidence", 0))
    if not 0 <= confidence <= 1:
        raise ValueError("编辑计划的置信度无效")
    if confidence < 0.55:
        raise ValueError("模型无法确定编辑目标，请把要改的部位和位置说得更具体")
    structural = str(raw.get("structural_description") or "").strip()
    appearance = str(raw.get("appearance_description") or "").strip()
    if not structural or not appearance:
        raise ValueError("编辑计划缺少结构或外观描述")
    preserve_geometry = raw.get("preserve_existing_geometry")
    preserve_texture = raw.get("preserve_existing_texture")
    if not isinstance(preserve_geometry, bool) or not isinstance(preserve_texture, bool):
        raise ValueError("编辑计划缺少明确的保形、保色约束")
    if operation == "add_part":
        preserve_geometry = True
        preserve_texture = True
        appearance = f"a {category}"
        if category not in structural.lower().split():
            target = str(raw.get("target") or "new part").strip()
            anchor = str(raw.get("anchor") or "the requested location").strip()
            structural = f"a {category} with {target} at {anchor}"
    if operation == "remove_part":
        # The requested part may disappear, but the rest of the object is protected.
        preserve_geometry = True
    if operation == "appearance_only":
        structural = f"a {category}"
    if operation in {"no_op", "unsupported"}:
        raise ValueError("这条指令不属于当前可执行的 3D 编辑：" + operation)
    color = raw.get("new_part_color")
    if color is not None and not re.fullmatch(r"#[0-9a-fA-F]{6}", str(color)):
        raise ValueError("新增部件的颜色必须是 #RRGGBB 或留空")
    route = "proxy_addition" if operation == "add_part" else "proxe_full"
    return {
        "version": 1,
        "instruction": instruction,
        "category": category,
        "operation": operation,
        "route": route,
        "target": str(raw.get("target") or "").strip()[:120],
        "anchor": str(raw.get("anchor") or "").strip()[:120],
        "structural_description": structural[:500],
        "appearance_description": appearance[:500],
        "preserve_existing_geometry": preserve_geometry,
        "preserve_existing_texture": preserve_texture,
        "new_part_color": color,
        "confidence": confidence,
    }


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--input_mesh", type=Path, required=True)
    parser.add_argument("--instruction", required=True)
    parser.add_argument("--output", type=Path, required=True)
    parser.add_argument("--category", default="")
    args = parser.parse_args()
    args.output.parent.mkdir(parents=True, exist_ok=True)
    preview = args.output.parent / "input_views"
    preview.mkdir(exist_ok=True)
    normalized = preview / "normalized.obj"
    load_oriented_normalized_mesh(args.input_mesh, normalized, orientation_index=0)
    names = ["front", "right", "back", "left"]
    paths = [preview / f"{name}.png" for name in names]
    print("正在渲染原模型的四个视角...", flush=True)
    render_obj_with_blender_sequence(
        str(normalized), [70, 160, 250, 340], [str(p) for p in paths],
        res_x=384, res_y=384, cycles_gpu=False,
    )
    for path in paths:
        if not path.is_file():
            raise RuntimeError(f"缺少原模型截图：{path}")
    content: list[dict[str, object]] = [{
        "type": "text",
        "text": f"User instruction: {args.instruction}\n"
                f"Category override: {args.category or 'none'}\n"
                "The next four images show the same 3D mesh from four viewpoints.",
    }]
    for name, path in zip(names, paths):
        content.append({"type": "text", "text": f"View: {name}"})
        content.append({
            "type": "image_url",
            "image_url": {"url": "data:image/png;base64," + base64.b64encode(path.read_bytes()).decode("ascii")},
        })
    model = os.environ.get("PROXE_STRUCTURE_MODEL", "").strip()
    if not model:
        raise ValueError("中转站配置缺少 PROXE_STRUCTURE_MODEL")
    client = OpenAI(api_key=os.environ.get("OPENAI_API_KEY"), base_url=os.environ.get("OPENAI_BASE_URL"), timeout=180)
    print(f"正在用 {model} 分析截图和编辑指令...", flush=True)
    for attempt in range(1, 4):
        try:
            response = client.chat.completions.create(
                model=model,
                messages=[{"role": "system", "content": SYSTEM}, {"role": "user", "content": content}],
                temperature=0,
            )
            break
        except (APIConnectionError, APITimeoutError) as exc:
            if attempt == 3:
                raise RuntimeError("中转站连接连续失败，请稍后重试；模型文件和指令尚未进入编辑阶段") from exc
            delay = 5 * attempt
            print(f"中转站连接中断，{delay} 秒后重试（{attempt}/2）...", flush=True)
            time.sleep(delay)
        except APIStatusError as exc:
            if attempt == 3 or exc.status_code not in (429, 500, 502, 503, 504):
                raise
            delay = 5 * attempt
            print(f"中转站返回 HTTP {exc.status_code}，{delay} 秒后重试（{attempt}/2）...", flush=True)
            time.sleep(delay)
    raw = response.choices[0].message.content or ""
    plan = validate_plan(_json_object(raw), args.instruction, args.category)
    plan["source"] = str(args.input_mesh.resolve())
    args.output.write_text(json.dumps(plan, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    print(f"编辑计划：{plan['operation']} / {plan['route']}；类别：{plan['category']}；目标：{plan['target']}；位置：{plan['anchor']}", flush=True)
    print(f"原模型保形：{plan['preserve_existing_geometry']}；原贴图保留：{plan['preserve_existing_texture']}", flush=True)


if __name__ == "__main__":
    main()
