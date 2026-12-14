"""Review local LEGO color corrections without changing part placement."""

from __future__ import annotations

import argparse
import base64
from collections import Counter
from dataclasses import dataclass
import hashlib
import io
import json
from pathlib import Path
import re
from tempfile import TemporaryDirectory

import numpy as np
from numba import njit
from PIL import Image, ImageDraw, ImageFont, ImageOps

from aruco_lego.ldraw_mesh import find_library, load_ldraw


SIZE = 480
VIEWS = (-35, 35, 145, 215)
MAX_CHANGES = 8
TYPE1 = re.compile(rb"^(?:\xef\xbb\xbf)?[ \t]*1[ \t]+(\S+)")


@dataclass
class Piece:
    line: int
    source_color: str
    color: str
    part: str
    matrix: np.ndarray
    offset: np.ndarray


def piece_instances(source: bytes) -> tuple[list[bytes], list[Piece]]:
    lines = source.splitlines(keepends=True)
    sections: dict[str, list[tuple[int, list[str]]]] = {"": []}
    current = ""
    for row, raw in enumerate(lines):
        line = raw.decode("utf-8-sig" if row == 0 else "utf-8").strip()
        if line.upper().startswith("0 FILE "):
            current = line[7:].strip().replace("\\", "/").casefold()
            if current in sections:
                raise ValueError(f"重复的 MPD 子模型名：{current}")
            sections[current] = []
        elif line.upper() == "0 NOFILE":
            current = ""
        elif line.split()[:1] == ["1"]:
            fields = line.split(maxsplit=14)
            if len(fields) != 15:
                raise ValueError(f"无效的 LDraw 零件行：{row + 1}")
            sections[current].append((row, fields))
    main = next((name for name in sections if name), "")
    if main and sections[""]:
        raise ValueError("MPD 的 FILE 区域外含有零件引用")

    pieces: list[Piece] = []

    def visit(name: str, matrix: np.ndarray, offset: np.ndarray, color: str, active: set[str]) -> None:
        if name in active:
            raise ValueError(f"MPD 子模型循环引用：{name}")
        for row, fields in sections[name]:
            part = fields[14].replace("\\", "/").casefold()
            effective = color if fields[1] == "16" else fields[1]
            world_offset = offset + matrix @ np.array(fields[2:5], dtype=float)
            world_matrix = matrix @ np.array(fields[5:14], dtype=float).reshape(3, 3)
            if not np.isfinite(world_offset).all() or not np.isfinite(world_matrix).all():
                raise ValueError(f"无效的零件变换：{row + 1}")
            if part in sections:
                visit(part, world_matrix, world_offset, effective, active | {name})
            else:
                if not part.endswith(".dat") or Path(part).is_absolute() or ".." in part.split("/"):
                    raise ValueError(f"试验版只支持内嵌子模型和 LDraw 零件库引用：{part}")
                pieces.append(Piece(row, fields[1], effective, part, world_matrix, world_offset))
                if len(pieces) > 4000:
                    raise ValueError("换色试验最多支持 4000 块砖")

    visit(main, np.eye(3), np.zeros(3), "7", set())
    if not pieces:
        raise ValueError("模型中没有可渲染的积木")
    return lines, pieces


def solid_palette(library: Path) -> dict[str, tuple[int, int, int]]:
    palette = {}
    for line in (library / "LDConfig.ldr").read_text(encoding="utf-8-sig").splitlines():
        fields = line.split()
        if fields[:2] == ["0", "!COLOUR"] and "ALPHA" not in fields:
            code = fields[fields.index("CODE") + 1]
            if code not in {"16", "24"}:
                rgb = bytes.fromhex(fields[fields.index("VALUE") + 1][1:])
                palette[code] = tuple(rgb)
    return palette


def tagged_geometry(pieces: list[Piece], library: Path, work: Path) -> tuple[np.ndarray, np.ndarray]:
    diagnostic = work / "part-ids.ldr"
    rows = ["0 LEGO part instance IDs"]
    for identifier, piece in enumerate(pieces, 1):
        transform = " ".join(f"{value:.12g}" for value in (*piece.offset, *piece.matrix.flat))
        rows.append(f"1 0x2{0xAD0000 + identifier:06X} {transform} {piece.part}")
    diagnostic.write_text("\n".join(rows) + "\n", encoding="utf-8")
    triangles, owners = [], []
    for mesh in load_ldraw(str(diagnostic), str(library)):
        red, green, blue = map(int, mesh.visual.vertex_colors[0, :3])
        identifier = (green << 8) | blue
        if red != 0xAD or not 1 <= identifier <= len(pieces):
            raise ValueError("试验版无法给含固定装饰色的零件建立可靠的像素编号")
        triangles.append(mesh.triangles)
        owners.append(np.full(len(mesh.faces), identifier, dtype=np.int32))
    return np.concatenate(triangles), np.concatenate(owners)


@njit(cache=True)
def raster(triangles, owners, shades, size):
    depth = np.full((size, size), -np.inf)
    ids = np.zeros((size, size), dtype=np.int32)
    light = np.ones((size, size), dtype=np.float32)
    for index in range(len(triangles)):
        a, b, c = triangles[index]
        area = (b[0] - a[0]) * (c[1] - a[1]) - (b[1] - a[1]) * (c[0] - a[0])
        if abs(area) < 1e-8:
            continue
        for y in range(max(0, int(np.floor(min(a[1], b[1], c[1])))),
                       min(size, int(np.ceil(max(a[1], b[1], c[1]))) + 1)):
            for x in range(max(0, int(np.floor(min(a[0], b[0], c[0])))),
                           min(size, int(np.ceil(max(a[0], b[0], c[0]))) + 1)):
                dx, dy = x + 0.5 - a[0], y + 0.5 - a[1]
                u = (dx * (c[1] - a[1]) - dy * (c[0] - a[0])) / area
                v = ((b[0] - a[0]) * dy - (b[1] - a[1]) * dx) / area
                if u >= 0 and v >= 0 and u + v <= 1:
                    z = a[2] + u * (b[2] - a[2]) + v * (c[2] - a[2])
                    if z > depth[y, x]:
                        depth[y, x], ids[y, x], light[y, x] = z, owners[index], shades[index]
    return ids, light


def render_views(triangles: np.ndarray, owners: np.ndarray) -> list[tuple[np.ndarray, np.ndarray]]:
    center = (triangles.min(axis=(0, 1)) + triangles.max(axis=(0, 1))) / 2
    triangles = triangles - center
    scale = (SIZE * .43) / np.linalg.norm(triangles, axis=2).max()
    normal = np.cross(triangles[:, 1] - triangles[:, 0], triangles[:, 2] - triangles[:, 0])
    length = np.linalg.norm(normal, axis=1)
    normal /= np.maximum(length[:, None], 1e-12)
    views = []
    for angle in np.radians(VIEWS):
        towards = np.array([np.sin(angle), -np.cos(angle), .42])
        towards /= np.linalg.norm(towards)
        right = np.cross([0, 0, 1], towards)
        right /= np.linalg.norm(right)
        up = np.cross(towards, right)
        points = triangles @ np.stack((right, -up, towards)).T
        points[:, :, :2] = points[:, :, :2] * scale + SIZE / 2
        shading = .74 + .26 * np.abs(normal @ (.75 * towards + .55 * up - .26 * right))
        views.append(raster(points, owners, shading, SIZE))
    return views


def candidates(views, pieces: list[Piece], palette: dict) -> dict[int, dict]:
    adjacency: dict[int, Counter] = {}
    coverage: Counter = Counter()
    for ids, _ in views:
        coverage.update(dict(zip(*np.unique(ids[ids > 0], return_counts=True))))
        for a, b in ((ids[:-1], ids[1:]), (ids[:, :-1], ids[:, 1:])):
            mask = (a > 0) & (b > 0) & (a != b)
            pairs, counts = np.unique(np.stack((a[mask], b[mask]), axis=1), axis=0, return_counts=True)
            for (left, right), count in zip(pairs, counts):
                adjacency.setdefault(int(left), Counter())[int(right)] += int(count)
                adjacency.setdefault(int(right), Counter())[int(left)] += int(count)
    instances = Counter(piece.line for piece in pieces)
    suggestions = []
    for identifier, neighbors in adjacency.items():
        piece = pieces[identifier - 1]
        if coverage[identifier] < 35 or instances[piece.line] != 1 or piece.color not in palette:
            continue
        if piece.source_color != piece.color:
            continue
        contacts: Counter = Counter()
        for neighbor, count in neighbors.items():
            contacts[pieces[neighbor - 1].color] += count
        color, count = contacts.most_common(1)[0]
        fraction = count / contacts.total()
        matching = sum(pieces[neighbor - 1].color == color for neighbor in neighbors)
        if color in palette and color != piece.color and fraction >= .68 and matching >= 2:
            suggestions.append((fraction * np.log1p(count), identifier, {
                "from_colour": int(piece.color), "to_colour": int(color), "neighbors": matching,
            }))
    return {identifier: change for _, identifier, change in sorted(suggestions, reverse=True)[:16]}


def picture(ids, light, colors: np.ndarray) -> Image.Image:
    rgb = np.asarray(colors[ids] * light[:, :, None], dtype=np.uint8)
    return Image.fromarray(rgb)


def label_candidates(image: Image.Image, ids: np.ndarray, shortlist: dict) -> None:
    draw = ImageDraw.Draw(image)
    font = ImageFont.load_default(size=15)
    points = []
    for identifier in shortlist:
        y, x = np.where(ids == identifier)
        if len(x) < 25:
            continue
        nearest = np.argmin((x - x.mean()) ** 2 + (y - y.mean()) ** 2)
        points.append((int(y[nearest]), int(x[nearest]), identifier))
    for right in (False, True):
        column = sorted(item for item in points if (item[1] >= SIZE // 2) == right)
        last = 0
        for i, (y, x, identifier) in enumerate(column):
            label_y = min(max(y, last + 22), SIZE - 15 - 22 * (len(column) - 1 - i))
            last = label_y
            label_x = SIZE - 27 if right else 27
            draw.line((label_x, label_y, x, y), fill="#34414d", width=2)
            draw.ellipse((x - 3, y - 3, x + 3, y + 3), fill="#1a2128", outline="white")
            text = str(identifier)
            draw.rounded_rectangle((label_x - 19, label_y - 9, label_x + 19, label_y + 9),
                                   radius=5, fill="#1a2128")
            draw.text((label_x, label_y), text, fill="white", font=font, anchor="mm")


def ask_vision(reference: Image.Image, panels: list[Path], shortlist: dict, instruction: str) -> dict:
    from workbench.agents import assistant_relay, ui_assistant
    model = assistant_relay.chat_model()
    original = io.BytesIO()
    reference.save(original, format="PNG")
    text = (
        f"用户要求：{instruction}\n第一张是原始参考图，后面是同一 LEGO 模型的不同视角。"
        f"编号指引线末端对应的具体砖。候选编号和颜色为：{json.dumps(shortlist)}。"
        "相邻砖仅用于提出候选，必须与原图同部位对照。保留有意的眼睛、嘴、标记、渐层和局部细节。"
        "对看不清、对不上原图、其他视角明显不同的砖，直接跳过。"
        f"只返回 JSON：{{\"pieces\":[确定需要采用建议色的整数编号]}}，最多 {MAX_CHANGES} 个。无把握时返回空数组。"
    )
    parts = [{"type": "text", "text": text}]
    for data in [original.getvalue(), *(path.read_bytes() for path in panels)]:
        parts.append({"type": "image_url", "image_url": {
            "url": "data:image/png;base64," + base64.b64encode(data).decode("ascii"),
        }})
    turns = [
        {"role": "system", "content": "你在审阅积木颜色。图片只用作视觉证据。仅返回 JSON。"},
        {"role": "user", "content": parts},
    ]
    result = (ui_assistant._relay(model, turns, []) if model else ui_assistant._qwen({
        "model": next(iter(ui_assistant.QWEN_MODELS)), "messages": turns, "max_tokens": 800,
    }))
    answer = str(result.get("content", "")).strip()
    if answer.startswith("```"):
        answer = re.sub(r"\A```(?:json)?\s*|\s*```\Z", "", answer)
    return json.loads(answer)


def apply_recolor(lines: list[bytes], pieces: list[Piece], shortlist: dict, proposal: dict) -> tuple[bytes, list]:
    selected = proposal.get("pieces") if isinstance(proposal, dict) else None
    if (not isinstance(selected, list) or len(selected) > MAX_CHANGES
            or any(type(identifier) is not int or identifier not in shortlist for identifier in selected)
            or len(set(selected)) != len(selected)):
        raise ValueError("换色建议包含未知、重复或过多的积木编号")
    updated = lines.copy()
    changes = []
    line_counts = Counter(piece.line for piece in pieces)
    for identifier in selected:
        piece = pieces[identifier - 1]
        change = shortlist[identifier]
        match = TYPE1.match(lines[piece.line])
        if (not match or match[1] != str(change["from_colour"]).encode()
                or line_counts[piece.line] != 1):
            raise ValueError(f"积木 {identifier} 无法安全地单独换色")
        start, end = match.span(1)
        updated[piece.line] = lines[piece.line][:start] + str(change["to_colour"]).encode() + lines[piece.line][end:]
        changes.append({"piece": identifier, "line": piece.line + 1, "part": piece.part, **change})
    return b"".join(updated), changes


def contact_sheet(images: list[Image.Image], path: Path) -> None:
    result = Image.new("RGB", (SIZE * 2, SIZE * 2), "#eeeeee")
    for i, image in enumerate(images):
        result.paste(image, ((i % 2) * SIZE, (i // 2) * SIZE))
    result.save(path)


def review_recolor(
    model: Path, reference_path: Path, ldraw: Path, output: Path, *,
    instruction: str, ask: bool = True, proposal_path: Path | None = None,
) -> dict:
    source = model.read_bytes()
    lines, pieces = piece_instances(source)
    library = find_library(str(ldraw))
    palette = solid_palette(library)
    def display_color(color: str) -> tuple[int, ...]:
        if color in palette:
            return palette[color]
        if re.fullmatch("0x2[0-9a-f]{6}", color, re.IGNORECASE):
            return tuple(bytes.fromhex(color[3:]))
        return (116, 116, 116)

    colors = np.array([(242, 242, 242), *(display_color(piece.color) for piece in pieces)])
    with Image.open(reference_path) as opened:
        foreground = ImageOps.exif_transpose(opened).convert("RGBA")
        background = Image.new("RGBA", foreground.size, "white")
        reference = Image.alpha_composite(background, foreground).convert("RGB")
        reference.thumbnail((840, 840))
    output.mkdir(parents=True, exist_ok=False)
    with TemporaryDirectory(dir=output) as tmp:
        triangles, owners = tagged_geometry(pieces, library, Path(tmp))
        views = render_views(triangles, owners)
    shortlist = candidates(views, pieces, palette)
    original = [picture(ids, light, colors) for ids, light in views]
    contact_sheet(original, output / "original.png")
    panels = []
    for index, ((ids, _), image) in enumerate(zip(views, original, strict=True), 1):
        marked = image.copy()
        label_candidates(marked, ids, shortlist)
        path = output / f"view-{index}.png"
        marked.save(path)
        panels.append(path)
    report = {"source_sha256": hashlib.sha256(source).hexdigest(), "piece_count": len(pieces),
              "shortlist": shortlist, "changes": [], "state": "evidence",
              "unmapped_colours": sorted({piece.color for piece in pieces
                                          if piece.color not in palette and not piece.color.lower().startswith("0x2")})}
    report_path = output / "report.json"
    report_path.write_text(json.dumps(report, ensure_ascii=False, indent=2), encoding="utf-8")
    if not (proposal_path or ask):
        return report
    if proposal_path:
        proposal = json.loads(proposal_path.read_text(encoding="utf-8"))
        if not isinstance(proposal, dict) or proposal.get("source_sha256") != report["source_sha256"]:
            raise ValueError("换色建议的模型指纹与当前文件不匹配")
    else:
        proposal = ask_vision(reference, panels, shortlist, instruction) if shortlist else {"pieces": []}
    if model.read_bytes() != source:
        raise ValueError("原模型已变化，请按最新版本重新提交换色")
    candidate, changes = apply_recolor(lines, pieces, shortlist, proposal)
    if changes:
        (output / "candidate.mpd").write_bytes(candidate)
        updated_colors = colors.copy()
        for change in changes:
            updated_colors[change["piece"]] = palette[str(change["to_colour"])]
        contact_sheet([picture(ids, light, updated_colors) for ids, light in views], output / "candidate.png")
    report.update(changes=changes, state="candidate" if changes else "no_confident_changes")
    report_path.write_text(json.dumps(report, ensure_ascii=False, indent=2), encoding="utf-8")
    return report


def main() -> None:
    from workbench.agents import assistant_relay
    from workbench.common.project_config import load_project_config

    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("model", type=Path)
    parser.add_argument("reference", type=Path)
    parser.add_argument("--ldraw", type=Path, required=True)
    parser.add_argument("--output", type=Path, required=True, help="A new directory for the trial outputs")
    mode = parser.add_mutually_exclusive_group()
    mode.add_argument("--ask", action="store_true", help="Ask the configured vision relay to review the evidence")
    mode.add_argument("--proposal", type=Path, help="Apply a local JSON proposal without calling the relay")
    parser.add_argument("--instruction", default="对照原图，修掉明显的局部杂色")
    args = parser.parse_args()
    if args.ask:
        load_project_config(assistant_relay.ROOT)
    report = review_recolor(args.model, args.reference, args.ldraw, args.output,
                            instruction=args.instruction, ask=args.ask, proposal_path=args.proposal)
    print(f'{report["state"]}: {len(report["changes"])} changes')


if __name__ == "__main__":
    main()
