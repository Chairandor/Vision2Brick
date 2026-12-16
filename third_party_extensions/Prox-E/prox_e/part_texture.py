"""Generate a UV texture for an added proxy from the original object's appearance."""

from __future__ import annotations

import base64
import hashlib
import io
import json
import os
import re
import time
from pathlib import Path

import numpy as np
from PIL import Image


def _data_url(path: Path) -> str:
    return "data:image/png;base64," + base64.b64encode(path.read_bytes()).decode("ascii")


def _image_from_response(message: object) -> Image.Image:
    if hasattr(message, "model_dump"):
        payload = message.model_dump()
    else:
        payload = message
    raw = json.dumps(payload, ensure_ascii=False) if not isinstance(payload, str) else payload
    match = re.search(r"data:image/[^;\" ]+;base64,([A-Za-z0-9+/=]+)", raw)
    if not match:
        raise RuntimeError("图像模型没有返回可解码的图片")
    return Image.open(io.BytesIO(base64.b64decode(match.group(1)))).convert("RGB")


def _color_match(image: Image.Image, color_hex: str) -> float:
    color = np.asarray(Image.new("RGB", (1, 1), color_hex).convert("HSV"), dtype=np.uint8)[0, 0]
    pixels = np.asarray(image.resize((128, 128)).convert("HSV"), dtype=np.int16)
    if color[1] < 35:
        return float(np.mean(pixels[..., 1] < 100))
    diff = np.abs(pixels[..., 0] - int(color[0]))
    diff = np.minimum(diff, 256 - diff)
    return float(np.mean((diff < 28) & (pixels[..., 1] > 55)))


def generate_part_texture(sample: Path, plan: dict, template: Path,
                          output: Path) -> dict[str, object]:
    """Ask the configured image model for a material map; cache by exact inputs."""
    from openai import OpenAI, APIConnectionError, APITimeoutError, APIStatusError

    base_url = os.environ.get("OPENAI_BASE_URL")
    api_key = os.environ.get("PROXE_APPEARANCE_API_KEY") or os.environ.get("OPENAI_API_KEY")
    model = os.environ.get("PROXE_APPEARANCE_MODEL")
    if not (base_url and api_key and model):
        raise RuntimeError("新增部件贴图需要 OPENAI_BASE_URL、图像模型密钥和 PROXE_APPEARANCE_MODEL")
    original = sample / "original.png"
    proxy = sample / "edited_final_render.png"
    if not original.is_file() or not proxy.is_file() or not template.is_file():
        raise FileNotFoundError("缺少原模型、编辑代理或 UV 模板图片")
    target = str(plan.get("target") or "new part")
    color = str(plan.get("new_part_color") or "#808080")
    signature = hashlib.sha256()
    for path in (original, proxy, template):
        signature.update(path.read_bytes())
    signature.update(json.dumps({"target": target, "color": color, "model": model}, sort_keys=True).encode())
    cache = output.with_suffix(".json")
    digest = signature.hexdigest()
    if output.is_file() and cache.is_file():
        saved = json.loads(cache.read_text())
        if saved.get("input_sha256") == digest:
            print(f"复用图像模型已生成的新增部件贴图：{output}", flush=True)
            return saved

    prompt = (
        f"Create a photorealistic UV MATERIAL TEXTURE for the NEW 3D part: {target}. "
        f"Its requested base color is {color}. Image 1 shows the ORIGINAL textured object; "
        "match its photographic detail scale, lighting softness, roughness and color richness. "
        "Image 2 shows the edited proxy and the new part's shape and location. "
        "Image 3 is the UV texture TEMPLATE and is the image to edit. "
        "Return ONLY a full-bleed rectangular texture with the SAME layout and dominant color "
        "as Image 3. Keep material detail aligned across the rectangle. "
        "Do not draw the full object, a cutout, a scene, a shadow, a border, or any text. "
        "The whole image must contain the new part's material; no blank or white background."
    )
    content = [{"type": "text", "text": prompt}]
    for path in (original, proxy, template):
        content.append({"type": "image_url", "image_url": {"url": _data_url(path)}})
    client = OpenAI(api_key=api_key, base_url=base_url, timeout=300, max_retries=1)
    print(f"正在用图像模型 {model} 绘制新增部件的 UV 贴图...", flush=True)
    for attempt in range(1, 4):
        try:
            response = client.chat.completions.create(
                model=model,
                messages=[{"role": "user", "content": content}],
                extra_body={"generation_config": {"responseModalities": ["IMAGE"]}},
            )
            image = _image_from_response(response.choices[0].message)
            score = _color_match(image, color)
            if score < 0.55:
                image.save(output.with_name(output.stem + f"_rejected_{attempt}.png"))
                raise ValueError(f"图像模型返回的贴图主色与要求不符（匹配比例 {score:.0%}）")
            size = Image.open(template).size
            image = image.resize(size, Image.Resampling.LANCZOS)
            output.parent.mkdir(parents=True, exist_ok=True)
            image.save(output)
            metadata = {"input_sha256": digest, "model": model, "target": target,
                        "requested_color": color, "color_match": score,
                        "reference_images": [str(original), str(proxy), str(template)],
                        "texture": str(output)}
            cache.write_text(json.dumps(metadata, ensure_ascii=False, indent=2) + "\n")
            print(f"新增部件贴图已生成：{output}；主色匹配 {score:.0%}", flush=True)
            return metadata
        except APIConnectionError:
            if attempt == 1 and any(os.environ.get(key) for key in ("HTTPS_PROXY", "https_proxy", "HTTP_PROXY", "http_proxy")):
                import httpx

                client.close()
                client = OpenAI(
                    api_key=api_key, base_url=base_url, timeout=300, max_retries=1,
                    http_client=httpx.Client(trust_env=False, timeout=300),
                )
                print("本机代理连接失败，改为直连同一个中转站重试", flush=True)
                continue
            if attempt == 3:
                raise
            delay = 5 * attempt
            print(f"图像模型连接中断，{delay} 秒后重试（{attempt}/2）", flush=True)
            time.sleep(delay)
        except (APITimeoutError, APIStatusError) as exc:
            retryable = not isinstance(exc, APIStatusError) or exc.status_code in (429, 500, 502, 503, 504)
            if attempt == 3 or not retryable:
                raise
            delay = 5 * attempt
            print(f"图像模型连接中断，{delay} 秒后重试（{attempt}/2）", flush=True)
            time.sleep(delay)
        except ValueError:
            if attempt == 3:
                raise
            print("图像模型返回了不合格贴图，正在重新生成", flush=True)
    raise RuntimeError("图像模型贴图生成失败")
