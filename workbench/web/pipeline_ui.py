"""Dependency-free local web UI for the 2D -> Hunyuan -> UniTEX -> LEGO pipeline."""

from __future__ import annotations

import argparse
import base64
import html
import json
import mimetypes
import os
import re
import secrets
import shutil
import subprocess
import sys
import threading
import time
import urllib.parse
import webbrowser
from collections import deque
from http import HTTPStatus
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path


if __package__ in (None, ""):
    sys.path.insert(0, str(Path(__file__).resolve().parents[2]))

from workbench.lego.staged_lego import draft_folder, pending_preview, read_preview

import workbench.agents.ui_assistant as ui_assistant
import workbench.agents.ui_agent_jobs as ui_agent_jobs
import workbench.web.ui_revisions as ui_revisions
import workbench.common.existing_runs as existing_runs
import workbench.agents.proxe_integration as proxe
import workbench.instructions.ui_lego_details as ui_lego_details
import workbench.instructions.ui_instructions as ui_instructions
import workbench.instructions.ui_parts_pdf as ui_parts_pdf
import workbench.web.ui_run_state as ui_run_state
import workbench.web.ui_result_folders as ui_result_folders
import workbench.pipeline.stage_console as stage_console
import workbench.agents.model_edit_bridge as model_edit_bridge
import workbench.agents.model_editing as model_editing
import workbench.model_inputs.ui_scene_explorer as ui_scene_explorer


from workbench.common.project_config import load_project_config, venv_executable, terminate_process_tree

ROOT = Path(__file__).resolve().parents[2]
load_project_config(ROOT)
import workbench.model_inputs.ui_3d_jobs as ui_3d_jobs
import workbench.interaction.ui_aruco as ui_aruco
PIPELINE = ROOT / "scripts" / "launchers" / "pipeline_2d_to_lego.py"
LEGO_ROOT = ROOT / "legolization"
LEGO_PYTHON = Path(os.environ.get("LEGO_PYTHON", str(venv_executable(LEGO_ROOT / ".venv", "python"))))
SCALE_RECOMMENDER = ROOT / 'workbench/lego/lego_scale_recommendation.py'
RECOMMENDATION_MIN_STUDS = 8
RECOMMENDATION_MAX_STUDS = 128
DEFAULT_IMAGE = ROOT / "models" / "chicken" / "7ken.png"
UPLOADS = ROOT / "ui_uploads"
STATIC_ROOT = ROOT / "web_assets"
LDRAW_ROOT = ui_3d_jobs.find_ldraw(ROOT)
INSTRUCTIONS = ui_instructions.InstructionService(ROOT)
THREE_D = ui_3d_jobs.ThreeDController(ROOT)
ARUCO = ui_aruco.ArucoService(ROOT)


def safe_name(name: str) -> str:
    stem = re.sub(r"[^A-Za-z0-9_.-]+", "-", Path(name).name).strip("-.")
    return stem or "upload.png"


def default_run_dir(image: Path) -> Path:
    return ROOT / "runs" / f"{image.stem}-hunyuan-unitex"


def display_form_values(run_dir: Path | None, image: Path | None) -> tuple[str, str]:
    """Keep the original upload and top-level folder in the visible form."""
    if run_dir is None:
        return (str(image) if image else "", "")
    main_dir = ui_revisions.root_run_dir(run_dir, ROOT)
    source = image
    report = main_dir / "input" / "preprocess.json"
    try:
        payload = json.loads(report.read_text(encoding="utf-8"))
        recorded = Path(payload["source"]).resolve()
        if recorded.is_file():
            source = recorded
    except (OSError, KeyError, TypeError, ValueError, json.JSONDecodeError):
        pass
    imported = ui_result_folders.imported_from(main_dir)
    if imported and source is None:
        source = next((path for path in (main_dir / "source.png", main_dir / "input/source.png") if path.is_file()), None)
    return (str(source) if source else "", imported or str(main_dir))


def within_root(path: Path) -> bool:
    try:
        path.resolve().relative_to(ROOT.resolve())
        return True
    except ValueError:
        return False


def bundle_comparison(run_dir: Path, studs: int, original: Path) -> dict[str, object] | None:
    """Expose the newest usable bundle report without changing any model files."""
    if not ui_result_folders.inside(original, run_dir):
        return None
    prefix = f"lego-{studs}-bundle"
    bundle_dirs: list[tuple[int, Path]] = []
    for directory in run_dir.glob(f"{prefix}*"):
        if not directory.is_dir():
            continue
        match = re.fullmatch(rf"{re.escape(prefix)}(?:-(\d+))?", directory.name)
        if match:
            bundle_dirs.append((int(match.group(1) or 1), directory))
    for _, directory in sorted(bundle_dirs, reverse=True):
        report_path = directory / "comparison" / "report.json"
        if not ui_result_folders.inside(report_path, run_dir) or not report_path.is_file():
            continue
        try:
            report = json.loads(report_path.read_text(encoding="utf-8"))
        except (OSError, json.JSONDecodeError):
            continue
        if not isinstance(report, dict) or not isinstance(report.get("candidates"), list):
            continue
        winner = report.get("winner") if isinstance(report.get("winner"), dict) else {}
        options: list[dict[str, object]] = [
            {
                "label": "原版（当前卡片）",
                "path": str(original),
                "url": "/file?path=" + urllib.parse.quote(str(original)),
                "format": "mpd",
                "mtime_ns": original.stat().st_mtime_ns,
                "available": True,
                "original": True,
                "winner": False,
            }
        ]
        for candidate in report["candidates"]:
            if not isinstance(candidate, dict):
                continue
            strategy, seed, variant = (candidate.get(key) for key in ("strategy", "seed", "variant"))
            if (
                not isinstance(strategy, str)
                or not re.fullmatch(r"[a-z][a-z0-9-]*", strategy)
                or not isinstance(seed, int)
                or seed < 0
                or not isinstance(variant, str)
                or not re.fullmatch(r"[a-z][a-z0-9-]*", variant)
            ):
                continue
            key = f"{strategy}-s{seed}-{variant}"
            path = directory / "work" / "pending" / key / "model.ldr"
            available = bool(ui_result_folders.inside(path, directory) and ui_result_folders.inside(path, run_dir) and path.is_file())
            metrics = candidate.get("metrics") if isinstance(candidate.get("metrics"), dict) else {}
            options.append(
                {
                    "label": f"{strategy} · seed {seed} · {variant}",
                    "path": str(path) if available else "",
                    "url": "/file?path=" + urllib.parse.quote(str(path)) if available else "",
                    "format": "ldr",
                    "mtime_ns": path.stat().st_mtime_ns if available else 0,
                    "available": available,
                    "original": False,
                    "winner": all(candidate.get(field) == winner.get(field) for field in ("strategy", "seed", "variant")),
                    "status": candidate.get("status", ""),
                    "selection_objective": candidate.get("selection_objective"),
                    "cross_colour_error": candidate.get("cross_colour_error"),
                    "metrics": {field: metrics.get(field) for field in ("brick_count", "stable", "max_score", "maximin_capacity")},
                }
            )
        return {
            "bundle": directory.name,
            "report_mtime_ns": report_path.stat().st_mtime_ns,
            "reason": str(report.get("reason", "")),
            "options": options,
        }
    return None


ARTIFACT_DEFINITIONS = (
    ("输入检查", "input/review.png", "image"),
    ("透明底输入", "input/foreground.png", "image"),
    ("几何轮廓检查", "hunyuan/qa/shape_qa_overlay.png", "image"),
    ("Hunyuan 无色模型", "hunyuan/mesh_shape_review_clean.glb", "model"),
    ("UniTEX 六视图", "unitex/mv_rgb.png", "image"),
    ("UniTEX 彩色模型", "unitex/textured_mesh.glb", "model"),
    ("方位校正模型", "oriented/mesh_upright.glb", "model"),
    ("LEGO 输入网格", "oriented/lego_input.ply", "model"),
)


def artifact_version(item: dict, path: Path) -> dict:
    stat = path.stat()
    return {**item, "url": "/file?path=" + urllib.parse.quote(str(path)),
            "size": stat.st_size, "mtime_ns": stat.st_mtime_ns}


def artifact_inventory(run_dir: Path | None) -> list[dict[str, object]]:
    if run_dir is None:
        return []
    result = []
    for label, relative, kind in ARTIFACT_DEFINITIONS:
        path = run_dir / relative
        if ui_result_folders.inside(path, run_dir) and path.is_file():
            item = artifact_version({"label": label, "relative": relative, "kind": kind}, path)
            if kind == "model" and path.suffix.lower() in {".glb", ".ply"}:
                item["preview_format"] = path.suffix.lower().removeprefix(".")
            result.append(item)
    ldraw_available = (LDRAW_ROOT / "parts").is_dir() and (LDRAW_ROOT / "LDConfig.ldr").is_file()
    for path in sorted((run_dir / "lego" / "uploads").glob("*/model-*.mpd")):
        if path.is_file() and ui_result_folders.inside(path, run_dir):
            result.append(artifact_version({
                "label": path.stem.removeprefix("model-"),
                "kind": "model",
                "relative": path.relative_to(run_dir).as_posix(),
                **({"preview_format": "mpd"} if ldraw_available else {}),
            }, path))
    for model_id, path, name in model_editing.saved_models(run_dir):
        result.append(artifact_version({"label": name, "kind": "model", "preview_format": "glb",
                                        "relative": path.relative_to(run_dir).as_posix(), "model_id": model_id}, path))
    lego_models = []
    for model_id, build_run, name in [("", run_dir, ""), *model_editing.lego_runs(run_dir)]:
        for folder in build_run.glob("lego-*"):
            match = re.fullmatch(r"lego-(\d+)", folder.name)
            if not match or not folder.resolve().is_relative_to(build_run.resolve()):
                continue
            state = read_preview(folder)
            try:
                path = (draft_folder(folder, state) / "preview.mpd"
                        if state and state["state"] == "pending" else folder / "model.mpd")
            except ValueError:
                continue
            if path.is_file() and path.resolve().is_relative_to(build_run.resolve()):
                lego_models.append((model_id, int(match.group(1)), name, build_run, path, state))
    for model_id, studs, name, build_run, path, state in sorted(lego_models):
        item = {
            "label": f"{name} · LEGO（{studs} studs）" if name else f"LEGO 模型（{studs} studs）",
            "studs": studs,
            "relative": (build_run / f"lego-{studs}/model.mpd").relative_to(run_dir).as_posix(),
            "kind": "model",
            "size": path.stat().st_size,
            "mtime_ns": path.stat().st_mtime_ns,
            "url": "/file?path=" + urllib.parse.quote(str(path)),
        }
        if model_id:
            item["lego_model_id"] = model_id
        if ldraw_available:
            item["preview_format"] = "mpd"
        if state:
            item["lego_validation"] = state["state"]
            item["brick_count"] = state["brick_count"]
            item["floating"] = state.get("floating")
            item["components"] = state.get("components")
        comparison = None
        if state is None or (state["state"] == "verified" and state.get("bundle")):
            comparison = bundle_comparison(build_run, studs, path)
        if comparison is not None and (state is None or comparison["report_mtime_ns"] >= path.stat().st_mtime_ns):
            item["comparison"] = {
                "bundle": comparison["bundle"],
                "report_mtime_ns": comparison["report_mtime_ns"],
            }
            item["comparison_url"] = "/compare?" + urllib.parse.urlencode(
                {"run_dir": str(build_run), "studs": studs}
            )
        result.append(item)
    for path in sorted((run_dir / 'ui_assistant' / "jobs").glob("*/bundle/model/model.mpd")):
        if not ui_result_folders.inside(path, run_dir) or not path.is_file():
            continue
        relative = path.relative_to(run_dir).as_posix()
        result.append({
            "label": "助手生成的 LEGO 模型",
            "relative": relative,
            "kind": "model",
            "size": path.stat().st_size,
            "mtime_ns": path.stat().st_mtime_ns,
            "url": "/file?path=" + urllib.parse.quote(str(path)),
            **({"preview_format": "mpd"} if ldraw_available else {}),
        })
    legacy = run_dir / "lego" / "model.mpd"
    lego_input = run_dir / "oriented" / "lego_input.ply"
    if ui_result_folders.inside(legacy, run_dir) and legacy.is_file() and (
        not lego_input.is_file() or legacy.stat().st_mtime >= lego_input.stat().st_mtime
    ):
        item = {
            "label": "LEGO 模型（旧版输出目录）",
            "relative": "lego/model.mpd",
            "kind": "model",
            "size": legacy.stat().st_size,
            "mtime_ns": legacy.stat().st_mtime_ns,
            "url": "/file?path=" + urllib.parse.quote(str(legacy)),
        }
        if ldraw_available:
            item["preview_format"] = "mpd"
        result.append(item)
    return result


def artifact_groups(
    run_dir: Path | None, *, folder: Path | None = None, old_folder: str = "",
) -> list[dict[str, object]]:
    if run_dir is None:
        return []
    scope = folder or ROOT
    parent = ui_revisions.branch_parent(run_dir, scope)
    branch_stage = ui_revisions.branch_start_stage(run_dir, scope)
    stage_order = {"input": 0, "geometry": 1, "texture": 2, "orientation": 3, "lego": 4}
    def artifact_stage(relative: str) -> str:
        if relative.startswith("input/"):
            return "input"
        if relative.startswith("hunyuan/"):
            return "geometry"
        if relative.startswith("unitex/"):
            return "texture"
        if relative.startswith("oriented/"):
            return "orientation"
        return "lego"
    old: dict[str, dict[str, object]] = {}
    if parent:
        lineage: list[Path] = []
        current_parent: Path | None = parent
        seen: set[Path] = set()
        while current_parent is not None and current_parent not in seen:
            lineage.append(current_parent)
            seen.add(current_parent)
            current_parent = ui_revisions.branch_parent(current_parent, scope)
        for ancestor in reversed(lineage):
            old.update({item["relative"]: item for item in artifact_inventory(ancestor)})
    current = {item["relative"]: item for item in artifact_inventory(run_dir)}
    explicitly_generated = stage_console.metadata(run_dir)
    console = stage_console.Console(run_dir, None, ROOT) if folder is None else None
    primary = {relative: (label, kind) for label, relative, kind in ARTIFACT_DEFINITIONS
               if relative in stage_console.VERSIONED_OUTPUTS.values()}
    groups = []
    for relative in dict.fromkeys([*old, *current, *(primary if console else ())]):
        previous, latest = old.get(relative), current.get(relative)
        if relative.startswith(("model_edits/", "lego_sources/", "lego/uploads/")):
            groups.append({"relative": relative, "stage": "", "original": latest or previous,
                           "candidate": None, "choice": None, "stale": False})
            continue
        record = ui_revisions.selected_pair(run_dir, relative, scope, read_only=folder is not None, old_folder=old_folder)
        if latest and latest.get("lego_validation") and (latest["lego_validation"] == "pending" or not record):
            # The draft and the validated model occupy the same card, even
            # if this run is an adopted image/texture branch.
            groups.append({"relative": relative, "stage": "lego", "original": latest,
                           "candidate": None, "choice": None, "stale": False})
            continue
        # Accepted inputs are copied into a branch at runtime. The local copy
        # is the selected version, not another pending candidate.
        accepted_branch_input = (
            (branch_stage == "texture" and relative == "unitex/mv_rgb.png")
            or (branch_stage == "input" and relative == "input/foreground.png")
        )
        # Orientation and LEGO input rebuilt after a UniTEX edit are derived
        # intermediates. Show the fresh result directly; only an explicit
        # upload/assistant edit of either artifact needs a comparison.
        auto_accepted_intermediate = (
            branch_stage == "texture"
            and relative in {"oriented/mesh_upright.glb", "oriented/lego_input.ply"}
        )
        historical = console and relative in primary and ui_revisions.selected_version(run_dir, relative, ROOT)
        skip_generated_pair = historical or accepted_branch_input or auto_accepted_intermediate or relative in explicitly_generated
        if skip_generated_pair and latest and record and record.get("origin") == "generated":
            record = None
        if previous and latest and ui_revisions.stage_for(relative):
            if folder is None and not skip_generated_pair:
                record = ui_revisions.register_generated_pair(
                    run_dir, relative,
                    ui_revisions.available_artifact(parent, relative, scope),
                    run_dir / relative, scope,
                )
        if record:
            template = latest or previous
            if template is None and relative in primary:
                label, kind = primary[relative]
                template = {"label": label, "kind": kind, "relative": relative}
                if kind == "model":
                    template["preview_format"] = "glb"
            assert template is not None
            def version_item(path_text: str) -> dict[str, object]:
                item = artifact_version(template, Path(path_text))
                if item["url"] != template.get("url"):
                    for key in ("comparison", "comparison_url", "lego_validation", "brick_count", "floating", "components"):
                        item.pop(key, None)
                return item
            groups.append({
                "relative": relative, "stage": ui_revisions.stage_for(relative),
                "original": version_item(str(record["original"])),
                "candidate": version_item(str(record["candidate"])),
                "choice": record["choice"], "stale": False,
            })
        else:
            active = console.asset(relative) if console and relative in primary else None
            item = latest or previous
            if active is not None:
                label, kind = primary[relative]
                item = artifact_version(item or {"label": label, "kind": kind, "relative": relative}, active.file)
                if kind == "model":
                    item["preview_format"] = "glb"
            if item is None:
                continue
            groups.append({
                "relative": relative, "stage": ui_revisions.stage_for(relative),
                "original": item, "candidate": None, "choice": None,
                "stale": bool(not (active and active.selected_at) and previous and not latest and branch_stage is not None
                              and stage_order[artifact_stage(relative)] >= stage_order[branch_stage]),
            })
    edit_state = (ui_result_folders.read_json(run_dir / proxe.STATE_NAME, scope)
                  if folder is not None else proxe.read_state(run_dir))
    def edit_file(value):
        if folder is None:
            return proxe.safe_run_file(run_dir, value)
        path = ui_result_folders.recorded_path(value, scope, old_folder)
        return path if path and ui_result_folders.downloadable(path, scope) else None

    edited = edit_file(edit_state.get("latest_result"))
    history = edit_state.get("history")
    last_source = history[-1].get("source") if isinstance(history, list) and history and isinstance(history[-1], dict) else None
    original_model = edit_file(last_source) or (proxe.original_model(run_dir) if folder is None else None)
    if edited and original_model and original_model.is_relative_to(run_dir):
        relative = original_model.relative_to(run_dir).as_posix()
        for index, group in enumerate(groups):
            if group["relative"] != relative:
                continue
            chosen = console.asset(stage_console.COLOR) if console else None
            if chosen and chosen.selected_at:
                break
            original = group["original"]
            if original is None:
                break
            candidate = dict(original)
            candidate.update({
                "label": "AI 修改版 3D 模型",
                "url": "/file?path=" + urllib.parse.quote(str(edited)),
                "size": edited.stat().st_size,
                "mtime_ns": edited.stat().st_mtime_ns,
                "preview_format": "glb",
            })
            groups[index] = {
                "relative": relative, "stage": "orientation", "original": original,
                "candidate": candidate, "choice": (
                    "candidate" if edit_file(edit_state.get("selected_model")) == edited
                    else "original" if edit_state.get("status") == "original" else None
                ),
                "stale": False, "ai_edit": True,
            }
            break
    return groups


def current_view(
    run_dir: Path | None, *, refresh: bool = False, folder: Path | None = None, kind: str = "image",
) -> dict:
    """Normal card/progress reads use the saved manifest, not directory discovery."""
    if run_dir is None or not run_dir.is_dir():
        return {"artifact_groups": [], "pipeline_state": {}}
    if kind == "3d":
        return ui_result_folders.native_view(run_dir, (LDRAW_ROOT / "parts").is_dir())
    if folder is not None:
        saved = ui_run_state.load_view(run_dir, folder, read_only=True)
        if saved is not None:
            return saved
        return {
            "artifact_groups": artifact_groups(run_dir, folder=folder, old_folder=ui_result_folders.legacy_origin(folder)),
            "pipeline_state": ui_result_folders.read_json(run_dir / "pipeline_state.json", folder),
        }
    # Use the same lock as revision mutations so a snapshot cannot overwrite
    # a selection that arrived while generated outputs were being reconciled.
    with ui_revisions._STATE_THREAD_LOCK:
        saved = ui_run_state.load_view(run_dir, ROOT)
        if saved is not None and not refresh:
            return saved
        groups = artifact_groups(run_dir)
        state_file = run_dir / "pipeline_state.json"
        state = json.loads(state_file.read_text(encoding="utf-8")) if state_file.is_file() else {}
        ui_run_state.save_view(run_dir, ROOT, groups, state)
        return {"artifact_groups": groups, "pipeline_state": state}


def build_command(
    payload: dict[str, object], *, active_run_dir: Path | None = None
) -> tuple[list[str], Path, Path]:
    image_text = str(payload.get("image_path", "")).strip()
    if not image_text:
        raise ValueError("请先选择或填写输入图片")
    image = Path(image_text).expanduser().resolve()
    if not image.is_file():
        raise ValueError(f"找不到输入图片：{image}")
    run_text = str(payload.get("output_dir", "")).strip()
    run_dir = Path(run_text).expanduser().resolve() if run_text else default_run_dir(image).resolve()
    if not within_root(run_dir):
        raise ValueError(f"输出目录必须位于项目目录内：{ROOT}")

    # Restore THIS folder's adopted branch even after visiting a different
    # project. The previous in-memory run is not the source of truth.
    if run_dir.is_dir():
        restored = ui_revisions.restore_active_run(run_dir, ROOT)
        if restored != run_dir:
            display_image, _ = display_form_values(restored, image)
            if image != Path(display_image):
                raise ValueError(
                    "此目录已有已采用的修改版。请使用该目录原始输入："
                    f"{display_image}；或为新图片指定新目录。"
                )
            active_run_dir = restored

    # The form always shows the original input and top-level folder. Resume
    # an adopted internal branch only when those two visible values still
    # match; changing either field starts a new top-level run as usual.
    if active_run_dir is not None:
        active_run_dir = active_run_dir.resolve()
        if ui_revisions.branch_parent(active_run_dir, ROOT) is not None:
            display_image, display_dir = display_form_values(active_run_dir, image)
            if image == Path(display_image) and run_dir == Path(display_dir):
                run_dir = active_run_dir
                texture = ui_revisions.branch_settings(run_dir, ROOT)
                if texture is not None:
                    image = Path(texture["source_image"])
                else:
                    branch_image = ui_revisions.branch_source_image(run_dir, ROOT)
                    if branch_image is None:
                        raise ValueError("修改分支缺少已确认的输入图片")
                    image = branch_image

    command = [sys.executable, str(PIPELINE), str(image), "--output-dir", str(run_dir)]
    texture_branch = ui_revisions.branch_settings(run_dir, ROOT)
    if texture_branch is not None:
        if image != Path(texture_branch["source_image"]):
            raise ValueError("六视图分支必须使用其原始透明底图片")
        command.extend([
            "--preprocess-mode", "off",
            "--from-shape", texture_branch["from_shape"],
            "--unitex-six-view", texture_branch["six_view"],
            "--unitex-cache-run-dir", texture_branch["unitex_cache_run_dir"],
        ])
    if payload.get("accept_preprocess"):
        command.append("--accept-preprocess")
    if payload.get("accept_geometry"):
        command.append("--accept-geometry")
    if payload.get("accept_unitex"):
        command.append("--accept-unitex")
    if payload.get("build_lego"):
        command.extend(("--build-lego", "--staged-lego"))
        if selected := proxe.selected_lego_input(run_dir):
            command.extend(["--lego-input", str(selected)])
    if payload.get("bundle"):
        command.append("--bundle")
    if payload.get("force"):
        command.append("--force")
    projection = str(payload.get("projection", "ltm"))
    if projection not in ("ltm", "direct"):
        raise ValueError("无效的 UniTEX 投影方式")
    command.extend(["--unitex-projection", projection])
    try:
        unitex_gpu = int(os.environ.get("UNITEX_GPU", "1"))
    except (TypeError, ValueError) as exc:
        raise ValueError("远端 GPU 编号必须是整数") from exc
    if unitex_gpu < 0:
        raise ValueError("远端 GPU 编号不能为负数")
    command.extend(["--unitex-gpu", str(unitex_gpu)])
    try:
        studs = int(payload.get("target_studs", 24))
    except (TypeError, ValueError) as exc:
        raise ValueError("积木宽度必须是整数") from exc
    if not 8 <= studs <= 128:
        raise ValueError("积木宽度建议设置为 8–128 Stud")
    command.extend(["--target-studs", str(studs)])
    return command, image, run_dir


class PipelineController:
    def __init__(self) -> None:
        self.lock = threading.Lock()
        self.process: subprocess.Popen[str] | None = None
        self.worker_active = False
        self.verifying_studs: int | None = None
        self.verifying_model_id = ""
        self.logs: deque[str] = deque(maxlen=2500)
        self._opened_view: tuple[Path, Path, str] | None = None
        self.command: list[str] = []
        self.image: Path | None = DEFAULT_IMAGE if DEFAULT_IMAGE.is_file() else None
        self.run_dir: Path | None = (
            ui_revisions.restore_active_run(default_run_dir(DEFAULT_IMAGE), ROOT)
            if DEFAULT_IMAGE.is_file() else None
        )
        self.returncode: int | None = None
        self.message = "就绪"
        self.started_at: float | None = None
        self.stop_requested = False
        self.last_output_at: float | None = None
        self.lego_started_at: float | None = None
        self.recommendation_job: Path | None = None
        self.recommendation_error: dict[Path, str] = {}

    def is_running(self) -> bool:
        with self.lock:
            return self.worker_active
    def opened_view(self) -> tuple[Path, Path, str] | None:
        selection = self._opened_view
        return selection if selection and self.run_dir == selection[1] else None

    def load_run(self, run_dir: Path) -> None:
        """Open the original folder and restore its saved branch and cards."""
        run_dir, kind = ui_result_folders.resolve_folder(run_dir.resolve())
        browse_only = kind == "3d"
        with self.lock:
            if self.worker_active:
                raise RuntimeError("流水线正在运行，不能切换成果文件夹")
            if kind == "image":
                old_folder = ui_result_folders.legacy_origin(run_dir)
                nested_project = any(((parent / "workbench/web/pipeline_ui.py").is_file()
                                      or (parent / "pipeline_ui.py").is_file()) for parent in run_dir.parents
                                     if parent != ROOT and parent.is_relative_to(ROOT))
                if not within_root(run_dir) or nested_project or (old_folder and Path(old_folder) != run_dir):
                    run_dir = ui_result_folders.import_image_folder(run_dir, ROOT)
            restored = run_dir
            image = None
            if kind == "image":
                restored = ui_revisions.restore_active_run(run_dir, ROOT)
                ui_revisions.remember_active_run(restored, ROOT)
                current_view(restored)
                display_image, _ = display_form_values(restored, None)
                if display_image and Path(display_image).is_file():
                    image = Path(display_image)
            else:
                current_view(restored, folder=run_dir, kind=kind)
            self._opened_view = (run_dir, restored, kind) if browse_only else None
            self.run_dir, self.image = restored, image
            self.message = "已打开成果文件夹"
            self.logs.clear()
            self.returncode = None
            self.started_at = None
            self.pipeline_run_dir = restored if not browse_only else None

    def start(self, payload: dict[str, object]) -> None:
        with self.lock:
            if self.opened_view() is not None:
                raise ValueError("当前成果以只读方式打开。上传输入图片可开始新任务。")
            active_run_dir = self.run_dir
        imported = (active_run_dir is not None and
                    (active_run_dir / "pipeline_state.json").is_file() and
                    json.loads((active_run_dir / "pipeline_state.json").read_text(encoding="utf-8")).get("pipeline") in {"direct-3d-import", "existing-run-import"})
        if imported:
            if not payload.get("build_lego"):
                raise ValueError("已上传 3D 模型，请勾选允许构建 LEGO")
            source = proxe.current_model(active_run_dir)
            if source is None:
                raise ValueError("当前没有可用的 GLB 模型")
            try:
                studs = int(payload.get("target_studs", 24))
            except (TypeError, ValueError) as exc:
                raise ValueError("积木宽度必须是整数") from exc
            if not 8 <= studs <= 128:
                raise ValueError("积木宽度建议设置为 8–128 Stud")
            run_dir = active_run_dir
            image = None
            command = [sys.executable, str(PIPELINE), "--from-textured", str(source),
                       "--output-dir", str(run_dir), "--build-lego", "--staged-lego", "--target-studs", str(studs)]
            if selected := proxe.selected_lego_input(run_dir):
                command.extend(["--lego-input", str(selected)])
            if payload.get("bundle"):
                command.append("--bundle")
        else:
            command, image, run_dir = build_command(payload, active_run_dir=active_run_dir)
        with self.lock:
            self._require_idle()
            if run_dir.is_dir():
                ui_revisions.remember_active_run(run_dir, ROOT)
            self.image, self.run_dir = image, run_dir
            self.pipeline_run_dir = run_dir
            self._launch(command)

    def start_stage(self, payload: dict[str, object]) -> None:
        action = str(payload.get("action", ""))
        if action not in stage_console.ACTIONS:
            raise ValueError("无效的阶段操作")
        with self.lock:
            self._require_idle()
            if self.opened_view() is not None:
                raise ValueError("当前成果以只读方式打开")
            text = str(payload.get("image_path", "")).strip()
            image = Path(text).expanduser().resolve() if text else None
            if image is not None and not image.is_file():
                raise ValueError(f"找不到输入图片：{image}")
            folder = str(payload.get("output_dir", "")).strip()
            if folder:
                public = ui_result_folders.parse_folder(folder)
                if self.run_dir is not None:
                    active = ui_revisions.root_run_dir(self.run_dir, ROOT)
                    if ui_result_folders.imported_from(active) == str(public):
                        public = active
            elif image is not None:
                public = default_run_dir(image).resolve()
            elif self.run_dir is not None:
                public = ui_revisions.root_run_dir(self.run_dir, ROOT)
            else:
                raise ValueError("请先上传图片或打开成果")
            if not within_root(public):
                raise ValueError("请在当前试验工作树下创建成果目录")
            original, _ = display_form_values(public, None)
            if original and image is not None and image != Path(original):
                raise ValueError(f"此成果使用的原图是 {original}。更换原图时请指定新成果文件夹。")
            image = image or (Path(original) if original else None)
            run_dir = ui_revisions.restore_active_run(public, ROOT) if public.is_dir() else public
            model_id = str(payload.get("model_id", "")) if action == "lego" else ""
            lego_run = None
            if model_id:
                model, name = model_editing.saved_model(public, model_id)
                inputs = {"glb": model}
                lego_run = model_editing.variant_dir(public, model_id, "lego_sources")
                lego_run.mkdir(parents=True, exist_ok=True)
                stage_console.atomic_json(lego_run / "source.json", {"name": name})
            else:
                inputs = stage_console.Console(run_dir, image, ROOT).inputs(action)
            projection = str(payload.get("projection", "ltm"))
            if projection not in {"ltm", "direct"}:
                raise ValueError("无效的 UniTEX 投影方式")
            studs = 24
            if action == "lego":
                studs = int(str(payload.get("studs", 24)))
                if not 8 <= studs <= 128:
                    raise ValueError("LEGO 宽度必须在 8–128 Stud")
            if action in stage_console.VERSIONED_OUTPUTS:
                products = [stage_console.VERSIONED_OUTPUTS[action]]
                if action == "texture":
                    products.extend([stage_console.UPRIGHT, stage_console.PLY])
                if action == "geometry" and inputs[stage_console.FOREGROUND] == image:
                    products.append(stage_console.FOREGROUND)
                if any((run_dir / relative).is_file() for relative in products):
                    run_dir = ui_revisions.create_generation_branch(run_dir)
            work = run_dir / ".stage-work" / secrets.token_hex(12)
            work.mkdir(parents=True)
            plan = work / "plan.json"
            stage_console.atomic_json(plan, {
                "run": str(run_dir), "action": action, "image": str(image) if image else "",
                "inputs": {key: str(value) for key, value in inputs.items()},
                "input_versions": {key: stage_console.identity(value) for key, value in inputs.items()
                                   if key != "cache_run"},
                "projection": projection, "studs": studs, "bundle": bool(payload.get("bundle")),
                "allow_cache_rebuild": bool(ui_result_folders.imported_from(public)),
                "lego_run": str(lego_run) if lego_run else "",
            })
            ui_revisions.remember_active_run(run_dir, ROOT)
            self.image, self.run_dir = image, run_dir
            self.pipeline_run_dir = run_dir
            self._launch([sys.executable, str(ROOT / 'workbench/pipeline/stage_console_worker.py'), str(plan)])

    def _require_revision_idle(self, run_dir: Path) -> None:
        self._require_idle()
        if AI_EDITOR.is_running():
            raise RuntimeError("3D 编辑正在运行，暂时不能切换版本")
        job = ASSISTANT_JOBS.status() or {}
        if job.get("run_dir") == str(run_dir) and job.get("state") in {"queued", "running"}:
            raise RuntimeError("阶段助手正在处理此成果，暂时不能切换版本")
        if self.opened_view() is not None or run_dir != self.run_dir or not run_dir.is_dir():
            raise ValueError("成果文件夹已切换，请刷新后重新选择")

    def upload_revision(self, run_dir: Path, relative: str, filename: str, content: bytes) -> dict:
        with self.lock:
            self._require_revision_idle(run_dir)
            result = ui_revisions.add_candidate(run_dir, relative, filename, content, ROOT, adopt=True)
            self.message = "已采用上传版本"
            return result

    def load_stage_version(self, run_dir: Path, relative: str, value: str) -> Path:
        with self.lock:
            self._require_revision_idle(run_dir)
            path = Path(value).resolve()
            record = stage_console.history(run_dir, ROOT).get(relative, {}).get(path)
            if record is None:
                raise ValueError("找不到该阶段的历史版本，请刷新后重新选择")
            ui_revisions.select_version(run_dir, relative, path, record["owner"])
            self.message = "已加载历史版本"
            return path

    def verify_lego(self, run_dir: Path, studs: int, model_id: str = "") -> None:
        with self.lock:
            self._require_idle()
            if self.opened_view() is not None or self.run_dir != run_dir or not within_root(run_dir):
                raise ValueError("请先打开这个试验版中的成果文件夹")
            if not 8 <= studs <= 128:
                raise ValueError("无效的 Stud 宽度")
            build_run = (model_editing.variant_dir(ui_revisions.root_run_dir(run_dir, ROOT), model_id, "lego_sources")
                         if model_id else run_dir)
            folder = build_run / f"lego-{studs}"
            if not folder.resolve().is_relative_to(build_run.resolve()):
                raise ValueError("LEGO 预览目录不在当前成果内")
            pending_preview(folder)
            visible_image, _ = display_form_values(run_dir, self.image)
            console = stage_console.Console(run_dir, Path(visible_image) if visible_image else None, ROOT)
            if not model_id and console.outdated(f"lego-{studs}/model.mpd", {}):
                raise ValueError("这张预览使用了旧模型，请先按当前模型生成 LEGO")
            self._launch([sys.executable, str(PIPELINE), "--output-dir", str(build_run),
                          "--verify-lego", str(studs)], verifying_studs=studs, verifying_model_id=model_id)

    def _require_idle(self) -> None:
        if self.worker_active:
            raise RuntimeError("已有任务运行，请等待或先停止当前任务")

    def _launch(self, command: list[str], verifying_studs: int | None = None, verifying_model_id: str = "") -> None:
        """Called with the controller lock held."""
        self.logs.clear()
        self.command = command
        self.returncode = None
        self.message = "正在启动"
        self.started_at = time.time()
        self.stop_requested = False
        self.last_output_at = self.started_at
        self.lego_started_at = None
        self.verifying_studs = verifying_studs
        self.verifying_model_id = verifying_model_id
        self.worker_active = True
        threading.Thread(target=self._run, daemon=True).start()

    def set_uploaded_image(self, image: Path, output_dir: Path) -> None:
        with self.lock:
            if self.worker_active:
                raise RuntimeError("流水线正在运行，暂时不能切换输入图片")
            self.image = image
            self.run_dir = output_dir
            self.pipeline_run_dir = None
            self.message = "图片已上传，等待运行"
            self.returncode = None
            self.started_at = None

    def import_existing(self, identifier: str) -> Path:
        if self.is_running() or AI_EDITOR.is_running():
            raise RuntimeError("当前任务正在运行，请等待完成")
        run_dir = existing_runs.copy_run(identifier, ROOT)
        model = proxe.original_model(run_dir)
        if model is None:
            raise ValueError("已有结果缺少可编辑的 GLB")
        (run_dir / "pipeline_state.json").write_text(json.dumps({
            "pipeline": "existing-run-import", "stage": "oriented_review",
            "textured": str(model), "source_run": identifier,
        }, ensure_ascii=False, indent=2), encoding="utf-8")
        with self.lock:
            self.run_dir = run_dir
            self.pipeline_run_dir = run_dir
            foreground = run_dir / "input/foreground.png"
            self.image = foreground if foreground.is_file() else None
            self.message = "已加载队友的已有结果"
            self.returncode = 0
            self.started_at = None
        return run_dir

    def import_model(self, name: str, raw: bytes) -> tuple[Path, Path]:
        with self.lock:
            if self.worker_active:
                raise RuntimeError("主流水线正在运行，暂时不能切换模型")
        if Path(name).suffix.lower() != ".glb":
            raise ValueError("目前只支持上传 .glb 3D 模型")
        if len(raw) < 12 or raw[:4] != b"glTF":
            raise ValueError("文件不是有效的 GLB 3D 模型")
        stamp = time.strftime("%Y%m%d-%H%M%S") + f"-{int(time.time_ns() % 1_000_000):06d}"
        run_dir = ROOT / "runs" / f"imported-{safe_name(Path(name).stem)}-{stamp}"
        model = run_dir / "oriented" / "mesh_upright.glb"
        model.parent.mkdir(parents=True, exist_ok=False)
        model.write_bytes(raw)
        (run_dir / "pipeline_state.json").write_text(
            json.dumps(
                {
                    "pipeline": "direct-3d-import",
                    "stage": "oriented_review",
                    "textured": str(model),
                    "imported_name": safe_name(name),
                },
                ensure_ascii=False,
                indent=2,
            ),
            encoding="utf-8",
        )
        with self.lock:
            self.run_dir = run_dir
            self.pipeline_run_dir = run_dir
            self.image = None
            self.message = "已导入 3D 模型"
            self.returncode = 0
            self.started_at = None
        return run_dir, model

    def import_mpd(self, name: str, raw: bytes) -> tuple[Path, Path]:
        contents = ui_aruco.ldraw_upload_text(raw)
        has_geometry = False
        for line in contents.splitlines():
            fields = line.split(maxsplit=14)
            if fields and fields[0] == "1" and len(fields) == 15:
                reference = fields[14].strip().replace("\\", "/")
                if reference.startswith("/") or ":" in reference or ".." in reference.split("/"):
                    raise ValueError("MPD 的零件引用须使用模型内名称或 LDraw 零件库路径")
                has_geometry = True
            elif fields and ((fields[0] == "3" and len(fields) == 11) or (fields[0] == "4" and len(fields) == 14)):
                has_geometry = True
        if not has_geometry:
            raise ValueError("MPD 文件没有可显示的 LDraw 零件或几何")

        stem = re.sub(r'[\\/:*?"<>|\x00-\x1f]', "_", Path(name).stem).strip(" .") or "LEGO 模型"
        upload_id = secrets.token_hex(8)
        with self.lock:
            if self.worker_active or self.opened_view() is not None:
                raise RuntimeError("请在可编辑的图片页成果中上传 MPD")
            run = self.run_dir
            new_run = run is None or not run.is_dir()
            if new_run:
                run = ROOT / "runs" / f"imported-mpd-{upload_id}"
            public = ui_revisions.root_run_dir(run, ROOT)
            model = public / "lego" / "uploads" / upload_id / f"model-{stem[:80].rstrip(' .')}.mpd"
            if not ui_result_folders.inside(model, public) or not within_root(model):
                raise ValueError("上传位置须位于当前成果的项目目录内")
            model.parent.mkdir(parents=True, exist_ok=False)
            temporary = model.with_suffix(".tmp")
            try:
                temporary.write_bytes(raw)
                temporary.replace(model)
                ui_run_state.mark_changed(run, ROOT)
                if new_run:
                    current_view(run)
                    self.run_dir = self.pipeline_run_dir = run
                    self.image = None
            except Exception:
                model.unlink(missing_ok=True)
                raise
            finally:
                temporary.unlink(missing_ok=True)
            self.message = "已上传 LEGO 模型"
        return run, model

    def select_generated_model(self) -> Path:
        with self.lock:
            if self.worker_active:
                raise RuntimeError("主流水线正在运行，暂时不能切换模型")
            run_dir = self.pipeline_run_dir
        model = proxe.current_model(run_dir)
        if run_dir is None or model is None:
            raise ValueError("还没有刚才生成的 3D 模型，请先上传 GLB 或完成 2D→3D")
        with self.lock:
            self.run_dir = run_dir
            self.message = "已选择刚才生成的模型"
        return model

    def _run(self) -> None:
        env = os.environ.copy()
        env["PYTHONUNBUFFERED"] = "1"
        env["PYTHONIOENCODING"] = "utf-8"
        try:
            process = subprocess.Popen(
                self.command,
                cwd=ROOT,
                env=env,
                stdout=subprocess.PIPE,
                stderr=subprocess.STDOUT,
                text=True,
                encoding="utf-8",
                errors="replace",
                bufsize=1,
                start_new_session=os.name != "nt",
            )
            with self.lock:
                self.process = process
                stop_requested = self.stop_requested
                self.message = "正在停止" if stop_requested else "运行中"
            if stop_requested:
                self._terminate(process)
            assert process.stdout is not None
            for line in process.stdout:
                with self.lock:
                    self.logs.append(line.rstrip())
                    self.last_output_at = time.time()
                    if "[5/5] legolization " in line:
                        self.lego_started_at = self.last_output_at
            code = process.wait()
            if self.run_dir is not None and self.run_dir.is_dir():
                current_view(self.run_dir, refresh=True)
            with self.lock:
                verification = self.verifying_studs is not None
                preview = any("LEGO 预览已生成" in line for line in self.logs)
                self.returncode = code
                self.message = (
                    "已停止"
                    if self.stop_requested
                    else "LEGO 不可构建"
                    if code == 2 and self.lego_started_at is not None
                    else "已到达验收点"
                    if code == 2
                    else "结果不确定或部分完成"
                    if code == 3
                    else "LEGO 精确求解超出限制"
                    if code == 4
                    else "LEGO 验证完成"
                    if code == 0 and verification
                    else "排砖预览已生成，等待验证"
                    if code == 0 and preview
                    else "运行完成"
                    if code == 0
                    else f"运行失败（退出码 {code}）"
                )
                self.process = None
                self.worker_active = False
                self.verifying_studs = None
                self.stop_requested = False
        except Exception as exc:  # noqa: BLE001
            with self.lock:
                self.logs.append(f"UI 启动流水线失败：{exc}")
                self.returncode = -1
                self.message = "启动失败"
                self.process = None
                self.worker_active = False
                self.verifying_studs = None
                self.stop_requested = False

    @staticmethod
    def _terminate(process: subprocess.Popen[str]) -> None:
        terminate_process_tree(process)

    def stop(self) -> None:
        with self.lock:
            process = self.process
            starting = process is None and self.message == "正在启动"
            running = process is not None and process.poll() is None
            if not (starting or running):
                return
            self.stop_requested = True
            self.logs.append("已请求停止当前任务")
            self.message = "正在停止"
        if process is not None:
            self._terminate(process)

    def activate_branch(self, branch: Path, image: Path) -> None:
        with self.lock:
            if self.worker_active:
                raise RuntimeError("流水线正在运行，不能切换到修改版")
            ui_revisions.remember_active_run(branch, ROOT)
            current_view(branch)
            self.run_dir = branch
            self.image = image
            self.message = "已采用修改版，等待运行到下一验收点"
            self.returncode = None
            self.logs.clear()
            self.started_at = None

    def status(self) -> dict[str, object]:
        with self.lock:
            running = self.worker_active
            run_dir = self.run_dir
            opened = self.opened_view()
            now = time.time()
            logs_text = "\n".join(self.logs)
            notices: list[dict[str, str]] = []
            if "Solution may be inaccurate" in logs_text:
                notices.append(
                    {
                        "level": "warning",
                        "text": (
                            "求解器报告数值精度警告。它不等于无解，但当前稳定性判断的可信度较低。"
                        ),
                    }
                )
            if running and self.lego_started_at is not None:
                silent_for = now - (self.last_output_at or self.lego_started_at)
                if silent_for >= 600:
                    notices.append(
                        {
                            "level": "warning",
                            "text": (
                                f"LEGO 求解已连续 {int(silent_for // 60)} 分钟没有新输出。"
                                "这通常表示困难实例或修复搜索，不代表已证明无解；可考虑降低 Studs 或停止任务。"
                            ),
                        }
                    )
            if not running and self.returncode == 2 and self.lego_started_at is not None:
                notices.append(
                    {
                        "level": "error",
                        "text": "Legolization 已明确返回不可构建或物理检查失败。",
                    }
                )
            elif not running and self.returncode == 3:
                notices.append(
                    {
                        "level": "warning",
                        "text": "Legolization 只得到部分结果，或无法确定最终可构建性。",
                    }
                )
            elif not running and self.returncode == 4:
                notices.append(
                    {
                        "level": "warning",
                        "text": "精确放置搜索超过规模或时间限制，当前没有完整结果。",
                    }
                )
            data = {
                "running": running,
                "verifying_studs": self.verifying_studs,
                "verifying_model_id": self.verifying_model_id,
                "message": self.message,
                "returncode": self.returncode,
                "logs": logs_text,
                "command": subprocess.list2cmdline(self.command) if self.command else "",
                "image": str(self.image) if self.image else "",
                "run_dir": str(run_dir) if run_dir else "",
                "elapsed": round(time.time() - self.started_at, 1) if self.started_at else 0,
                "notices": notices,
            }
        folder, _, kind = opened if opened else (None, None, "image")
        if folder is not None:
            display_image, display_dir = str(self.image or ""), str(folder)
            data["notices"].append({"level": "info", "text": "当前仅预览已有成果。上传输入图片可开始新任务。"})
        else:
            display_image, display_dir = display_form_values(run_dir, self.image)
            if run_dir is not None and display_dir and not display_image and not within_root(Path(display_dir)):
                data["notices"].append({"level": "info", "text": "成果未包含原始图片。可以从已保存的透明底图继续；重新抠图需要填写原始图片路径。"})
        data["read_only_run"] = opened is not None
        data["display_image"] = display_image
        data["display_output_dir"] = display_dir
        data["saved_models"] = [] if opened or run_dir is None else [
            {"id": model_id, "name": name} for model_id, _, name in
            model_editing.saved_models(ui_revisions.root_run_dir(run_dir, ROOT))
        ]
        try:
            view = current_view(run_dir, refresh=running, folder=folder, kind=kind)
            data["artifact_groups"] = view["artifact_groups"]
            data["artifacts"] = [group["candidate"] if group.get("choice") == "candidate" else group["original"]
                                 for group in view["artifact_groups"]]
            data["pipeline_state"] = view["pipeline_state"]
        except (OSError, ValueError, KeyError) as exc:
            data["artifact_groups"], data["artifacts"], data["pipeline_state"] = [], [], {}
            data["notices"].append({"level": "error", "text": str(exc)})
        if not opened and run_dir is not None:
            console = stage_console.Console(run_dir, Path(display_image) if display_image else None, ROOT)
            data["stage_blocked"] = console.buttons()
            for group in data["artifact_groups"]:
                try:
                    group["stale"] = group["stale"] or console.outdated(group["relative"], group)
                except (OSError, ValueError):
                    group["stale"] = True
            if run_dir.is_dir() and not running:
                try:
                    data["stage_versions"] = {}
                    for relative, versions in stage_console.history(run_dir, ROOT).items():
                        active = console.asset(relative)
                        data["stage_versions"][relative] = [
                            {"path": str(path), "origin": item["origin"], "active": bool(active and active.file == path)}
                            for path, item in sorted(versions.items(), key=lambda item: item[0].stat().st_mtime_ns, reverse=True)
                        ]
                except (OSError, ValueError) as exc:
                    data["notices"].append({"level": "error", "text": str(exc)})
        else:
            data["stage_blocked"] = {action: "先打开可编辑的成果或上传图片" for action in stage_console.ACTIONS}
        data["assistant_available"] = ui_assistant.available()
        data["assistant_models"] = ui_assistant.direct_models()
        data["lego_recommendation"] = self.lego_recommendation(None if opened else run_dir, running)
        return data

    def lego_recommendation(
        self,
        run_dir: Path | None,
        pipeline_running: bool,
    ) -> dict[str, object]:
        if run_dir is None:
            return {"status": "unavailable"}
        display_image, _ = display_form_values(run_dir, self.image)
        try:
            mesh = stage_console.Console(run_dir, Path(display_image) if display_image else None, ROOT).inputs("lego").get("ply")
        except (OSError, ValueError):
            return {"status": "unavailable"}
        if mesh is None:
            return {"status": "unavailable"}
        cache = run_dir / "oriented" / "lego_recommendation.json"
        if not mesh.is_file():
            return {"status": "unavailable"}
        try:
            payload = json.loads(cache.read_text(encoding="utf-8"))
            if (
                payload.get("source_mtime_ns") == mesh.stat().st_mtime_ns
                and payload.get("minimum") == RECOMMENDATION_MIN_STUDS
                and payload.get("maximum") == RECOMMENDATION_MAX_STUDS
            ):
                return {"status": "ready", **payload}
        except (OSError, json.JSONDecodeError):
            pass
        with self.lock:
            if self.recommendation_job == mesh:
                return {"status": "calculating", "minimum": RECOMMENDATION_MIN_STUDS, "maximum": RECOMMENDATION_MAX_STUDS}
            error = self.recommendation_error.get(mesh)
            if error:
                return {"status": "error", "error": error}
            if pipeline_running:
                return {"status": "waiting"}
            self.recommendation_job = mesh
        threading.Thread(
            target=self._calculate_lego_recommendation,
            args=(mesh, cache),
            daemon=True,
        ).start()
        return {"status": "calculating", "minimum": RECOMMENDATION_MIN_STUDS, "maximum": RECOMMENDATION_MAX_STUDS}

    def _calculate_lego_recommendation(self, mesh: Path, cache: Path) -> None:
        try:
            result = subprocess.run(
                [
                    str(LEGO_PYTHON),
                    str(SCALE_RECOMMENDER),
                    str(mesh),
                    "--minimum",
                    str(RECOMMENDATION_MIN_STUDS),
                    "--maximum",
                    str(RECOMMENDATION_MAX_STUDS),
                ],
                cwd=LEGO_ROOT,
                stdout=subprocess.PIPE,
                stderr=subprocess.PIPE,
                text=True,
                encoding="utf-8",
                errors="replace",
                timeout=900,
                check=False,
            )
            if result.returncode != 0:
                detail = result.stderr.strip() or result.stdout.strip() or "未知错误"
                raise RuntimeError(detail[-500:])
            payload = json.loads(result.stdout)
            cache.write_text(
                json.dumps(payload, ensure_ascii=False, indent=2),
                encoding="utf-8",
            )
            with self.lock:
                self.recommendation_error.pop(mesh, None)
        except Exception as exc:  # noqa: BLE001
            with self.lock:
                self.recommendation_error[mesh] = str(exc)
        finally:
            with self.lock:
                if self.recommendation_job == mesh:
                    self.recommendation_job = None



class AIEditController:
    def __init__(self) -> None:
        self.lock = threading.Lock()
        self.process: subprocess.Popen[str] | None = None
        self.logs: deque[str] = deque(maxlen=1800)
        self.run_dir: Path | None = None
        self.edit_folder: Path | None = None
        self.source: Path | None = None
        self.instruction = ""
        self.message = "等待编辑"
        self.returncode: int | None = None
        self.started_at: float | None = None
        self.stop_requested = False
        self.active = False

    def is_running(self) -> bool:
        with self.lock:
            return self.active

    def start(self, run_dir: Path | None, payload: dict[str, object], *, source: Path | None = None,
              prepare_lego: bool = True) -> None:
        if run_dir is None or not run_dir.is_dir():
            raise ValueError("请先运行流水线并生成 3D 模型")
        source = source or proxe.current_model(run_dir)
        if source is None:
            raise ValueError("请先完成贴图与朝向校正，再进行 AI 编辑")
        instruction = str(payload.get("instruction", "")).strip()
        if not instruction:
            raise ValueError("请输入希望如何修改 3D 模型")
        install = proxe.installation(ROOT)
        if not install["available"]:
            raise ValueError("Prox-E 尚未配置：" + "、".join(install["missing"]))
        category = ""
        try:
            gpu = int(os.environ.get("PROXE_GPU", "1"))
        except (TypeError, ValueError) as exc:
            raise ValueError("GPU 编号必须是整数") from exc
        with self.lock:
            if self.active:
                raise RuntimeError("AI 编辑正在运行，请等待或先停止当前任务")
        edit_folder = proxe.create_edit_folder(run_dir)
        (edit_folder / "instruction.txt").write_text(instruction + "\n", encoding="utf-8")
        (edit_folder / "request.json").write_text(
            json.dumps(
                {
                    "source": str(source),
                    "category_override": proxe.clean_category(category) if category else "",
                    "gpu": gpu,
                    "created_at": time.strftime("%Y-%m-%dT%H:%M:%S%z"),
                },
                ensure_ascii=False,
                indent=2,
            ),
            encoding="utf-8",
        )
        with self.lock:
            self.logs.clear()
            self.logs.append(f"输入模型：{source.name}")
            self.logs.append(f"修改要求：{instruction}")
            self.run_dir = run_dir
            self.edit_folder = edit_folder
            self.source = source
            self.instruction = instruction
            self.message = "正在启动 AI 编辑"
            self.returncode = None
            self.started_at = time.time()
            self.stop_requested = False
            self.active = True
        threading.Thread(
            target=self._run,
            args=(edit_folder, source, instruction, category, gpu, prepare_lego),
            daemon=True,
        ).start()

    def resumable_edit(self, run_dir: Path | None) -> Path | None:
        if run_dir is None or not run_dir.is_dir():
            return None
        edits = run_dir / "ai_edit"
        if not edits.is_dir():
            return None
        state = proxe.read_state(run_dir)
        completed = {str(item.get("edit_plan", "")) for item in state.get("history", []) if isinstance(item, dict)}
        for folder in sorted(edits.glob("edit-*"), reverse=True):
            if not (folder / "instruction.txt").is_file() or not (folder / "request.json").is_file():
                continue
            if str(folder / "edit_plan.json") not in completed:
                return folder
        return None

    def resume(self, run_dir: Path | None) -> None:
        with self.lock:
            if self.active:
                raise RuntimeError("AI 编辑正在运行")
        folder = self.resumable_edit(run_dir)
        if folder is None or run_dir is None:
            raise ValueError("当前没有可续跑的编辑任务")
        request = json.loads((folder / "request.json").read_text(encoding="utf-8"))
        source = proxe.safe_run_file(run_dir, request.get("source"))
        if source is None or not source.is_file():
            raise ValueError("原始 GLB 已不存在，无法续跑")
        instruction = (folder / "instruction.txt").read_text(encoding="utf-8").strip()
        category = str(request.get("category_override", ""))
        gpu = int(request.get("gpu", 1))
        with self.lock:
            self.logs.clear()
            self.logs.append(f"从断点继续：{folder.name}")
            self.run_dir = run_dir
            self.edit_folder = folder
            self.source = source
            self.instruction = instruction
            self.message = "正在从断点继续"
            self.returncode = None
            self.started_at = time.time()
            self.stop_requested = False
            self.active = True
        threading.Thread(target=self._run, args=(folder, source, instruction, category, gpu), daemon=True).start()

    def _execute(self, command: list[str], cwd: Path, stage: str) -> None:
        env = os.environ.copy()
        env["PYTHONUNBUFFERED"] = "1"
        with self.lock:
            if self.stop_requested:
                raise RuntimeError("编辑已停止")
        process = subprocess.Popen(
            command,
            cwd=cwd,
            env=env,
            stdout=subprocess.PIPE,
            stderr=subprocess.STDOUT,
            text=True,
            encoding="utf-8",
            errors="replace",
            bufsize=1,
        )
        with self.lock:
            self.process = process
            should_stop = self.stop_requested
            self.message = "正在停止" if should_stop else "编辑中"
        if should_stop:
            process.terminate()
        assert process.stdout is not None
        for line in process.stdout:
            text = line.strip()
            if text:
                with self.lock:
                    self.logs.append(text[-2000:])
        code = process.wait()
        with self.lock:
            self.process = None
        if code != 0:
            raise RuntimeError(f"{stage}失败（退出码 {code}）；请查看上方具体错误")

    def _run(
        self, edit_folder: Path, source: Path, instruction: str,
        category_override: str, gpu: int, prepare_lego: bool = True,
    ) -> None:
        try:
            plan_path = edit_folder / "edit_plan.json"
            with self.lock:
                self.logs.append("阶段 1/5：看原模型四面截图，理解指令")
            plan_command, plan_cwd = proxe.build_plan_command(
                ROOT, source=source, instruction=instruction,
                plan_path=plan_path, category=category_override, gpu=gpu,
            )
            if plan_path.is_file():
                with self.lock:
                    self.logs.append("复用已完成的截图与编辑计划")
            else:
                self._execute(plan_command, plan_cwd, "截图与指令分析")
            plan = json.loads(plan_path.read_text(encoding="utf-8"))
            category = str(plan["category"])
            route = str(plan["route"])
            with self.lock:
                self.logs.append(f"编辑路线：{route}；模型类别：{category}")
                self.logs.append("阶段 2/5：生成代理并检查修改范围")
            command, cwd = proxe.build_command(
                ROOT, source=source, output_folder=edit_folder / "proxe_output",
                instruction=instruction, category=category, gpu=gpu,
                edit_plan_path=plan_path, stop_after_proxy=route == "proxy_addition",
            )
            self._execute(command, cwd, "Prox-E 模型编辑")
            sample = edit_folder / "proxe_output" / category / source.stem
            if route == "proxy_addition":
                with self.lock:
                    self.logs.append("阶段 3/5：只把新部件接到原 GLB，保留原网格和贴图")
                compose_command, compose_cwd = proxe.build_compose_command(
                    ROOT, source=source, sample=sample, plan_path=plan_path, gpu=gpu,
                )
                self._execute(compose_command, compose_cwd, "新增部件合成")
            with self.lock:
                if self.stop_requested:
                    raise RuntimeError("编辑已停止")
            output = proxe.find_output(edit_folder)
            if output is None:
                raise RuntimeError("Prox-E 已结束，但没有找到可用的 GLB")
            preserve_texture = bool(plan.get("preserve_existing_texture"))
            if not prepare_lego:
                proxe.load_preview_meshes(output)
                with self.lock:
                    if self.stop_requested:
                        raise RuntimeError("编辑已停止")
                    proxe.write_state(edit_folder.parent.parent, {
                        "status": "review", "latest_result": str(output),
                        "latest_edit": {
                            "source": str(source), "route": route,
                            "preserve_existing_texture": preserve_texture,
                        },
                    })
                    self.returncode = 0
                    self.message = "修改完成，可以预览或另存"
                return
            if route != "proxy_addition" and preserve_texture:
                with self.lock:
                    self.logs.append("保留外观：校准生成贴图的整体亮度和饱和度")
                preserved_output = output.with_name("output_preserved.glb")
                preserve_command, preserve_cwd = proxe.build_preserve_appearance_command(
                    ROOT, source=source, generated=output, sample=sample,
                    output=preserved_output, gpu=gpu,
                )
                self._execute(preserve_command, preserve_cwd, "生成贴图颜色校准")
                output = preserved_output
            with self.lock:
                self.logs.append("阶段 4/5：检查最终网格")
            quality = proxe.validate_mesh(output)
            if route == "proxy_addition":
                preservation = proxe.validate_exact_source_preservation(source, output)
            elif preserve_texture:
                preservation = proxe.validate_appearance_preservation(source, output)
            else:
                preservation = {"appearance_change_requested": True}
            (edit_folder / "quality_report.json").write_text(
                json.dumps(
                    {"mesh": quality, "preservation": preservation},
                    ensure_ascii=False, indent=2,
                ) + "\n",
                encoding="utf-8",
            )
            with self.lock:
                self.logs.append(
                    "网格验收通过："
                    f"{quality['vertices']} 顶点，{quality['faces']} 面，"
                    "无孔洞、无非流形边"
                )
                if route == "proxy_addition":
                    self.logs.append("原模型几何、UV 和贴图像素完全一致")
                elif preserve_texture:
                    self.logs.append("生成网格未改动，贴图亮度与饱和度验收通过")
            with self.lock:
                self.logs.append("阶段 5/5：生成 LEGO 输入")
            output_strategy = route
            lego_input = edit_folder / "lego_input.ply"
            def convert(palette: str) -> subprocess.CompletedProcess[str]:
                return subprocess.run(
                    [
                    str(LEGO_PYTHON),
                    str(PIPELINE),
                    "--stage",
                    "convert",
                    "--glb",
                    str(output),
                    "--ply",
                    str(lego_input),
                    "--orient",
                    "keep",
                    "--colour",
                    "lit",
                    "--lego-palette",
                    palette,
                    ],
                    cwd=ROOT,
                    stdout=subprocess.PIPE,
                    stderr=subprocess.STDOUT,
                    text=True,
                    encoding="utf-8",
                    errors="replace",
                    timeout=600,
                    check=False,
                )

            conversion = convert("common")
            with self.lock:
                for line in conversion.stdout.splitlines():
                    if not line.lstrip().startswith("("):
                        self.logs.append(line[-2000:])
            if conversion.returncode != 0 or not lego_input.is_file():
                with self.lock:
                    self.logs.append("调色板转换不可用，保留模型原色重新转换")
                conversion = convert("off")
                with self.lock:
                    for line in conversion.stdout.splitlines():
                        if not line.lstrip().startswith("("):
                            self.logs.append(line[-2000:])
            if conversion.returncode != 0 or not lego_input.is_file():
                raise RuntimeError(
                    "编辑模型已生成，但转换 LEGO 输入失败："
                    + (conversion.stdout.strip()[-500:] or f"退出码 {conversion.returncode}")
                )
            run_dir = edit_folder.parent.parent
            state = proxe.read_state(run_dir)
            history = state.get("history")
            if not isinstance(history, list):
                history = []
            history.append(
                {
                    "instruction": self.instruction,
                    "source": str(self.source),
                    "output": str(output),
                    "lego_input": str(lego_input),
                    "preview": str(proxe.output_preview(output) or ""),
                    "output_strategy": output_strategy,
                    "edit_plan": str(plan_path),
                    "created_at": time.strftime("%Y-%m-%dT%H:%M:%S%z"),
                }
            )
            state.update(
                {
                    "status": "review",
                    "latest_result": str(output),
                    "latest_lego_input": str(lego_input),
                    "latest_instruction": self.instruction,
                    "latest_output_strategy": output_strategy,
                    "latest_edit_plan": str(plan_path),
                    "history": history,
                }
            )
            proxe.write_state(run_dir, state)
            with self.lock:
                self.returncode = 0
                self.message = "编辑完成，等待验收"
        except Exception as exc:  # noqa: BLE001
            with self.lock:
                self.logs.append(f"AI 编辑失败：{exc}")
                self.returncode = -1
                self.message = "已停止" if self.stop_requested else "编辑失败"
        finally:
            with self.lock:
                self.process = None
                self.stop_requested = False
                self.active = False

    def stop(self) -> None:
        with self.lock:
            process = self.process
            if not self.active:
                return
            self.stop_requested = True
            self.message = "正在停止"
            self.logs.append("已请求停止 AI 编辑")
        if process is not None and process.poll() is None:
            process.terminate()

    def accept(self, run_dir: Path | None) -> None:
        if run_dir is None:
            raise ValueError("当前没有流水线任务")
        if self.is_running():
            raise RuntimeError("AI 编辑仍在运行")
        state = proxe.read_state(run_dir)
        model = proxe.safe_run_file(run_dir, state.get("latest_result"))
        lego_input = proxe.safe_run_file(run_dir, state.get("latest_lego_input"))
        if model is None or lego_input is None:
            raise ValueError("当前没有可以采用的完整 AI 编辑结果")
        state.update(
            {
                "status": "accepted",
                "selected_model": str(model),
                "selected_lego_input": str(lego_input),
            }
        )
        proxe.write_state(run_dir, state)

    def reset(self, run_dir: Path | None) -> None:
        if run_dir is None:
            raise ValueError("当前没有流水线任务")
        if self.is_running():
            raise RuntimeError("AI 编辑仍在运行")
        state = proxe.read_state(run_dir)
        state.pop("selected_model", None)
        state.pop("selected_lego_input", None)
        state.pop("source_model", None)
        state["status"] = "original"
        proxe.write_state(run_dir, state)

    def status(self, run_dir: Path | None) -> dict[str, object]:
        install = proxe.installation(ROOT)
        state = proxe.read_state(run_dir)
        latest = proxe.safe_run_file(run_dir, state.get("latest_result")) if run_dir else None
        selected = proxe.safe_run_file(run_dir, state.get("selected_model")) if run_dir else None
        source = proxe.current_model(run_dir)
        resume_folder = self.resumable_edit(run_dir)
        with self.lock:
            running = self.active
            same_run = run_dir is not None and self.run_dir == run_dir
            message = self.message if same_run else str(state.get("status", "等待编辑"))
            # Keep status responses small enough for frequent browser polling.
            # The full in-memory log can grow very large during VoxHammer.
            logs = "\n".join(list(self.logs)[-400:]) if same_run else ""
            elapsed = round(time.time() - self.started_at, 1) if same_run and self.started_at else 0
        return {
            "configured": bool(install["available"]),
            "missing": install["missing"],
            "running": running and same_run,
            "can_resume": bool(resume_folder) and not running,
            "resume_folder": str(resume_folder) if resume_folder else "",
            "message": message,
            "logs": logs,
            "elapsed": elapsed,
            "source": str(source) if source else "",
            "source_url": "/file?path=" + urllib.parse.quote(str(source)) if source else "",
            "latest_result": str(latest) if latest else "",
            "latest_url": "/file?path=" + urllib.parse.quote(str(latest)) if latest else "",
            "latest_preview_url": (
                "/file?path=" + urllib.parse.quote(str(proxe.output_preview(latest)))
                if latest and proxe.output_preview(latest)
                else ""
            ),
            "selected": bool(selected),
            "adoption_status": str(state.get("status", "")),
            "selected_model": str(selected) if selected else "",
            "latest_instruction": str(state.get("latest_instruction", "")),
            "history": state.get("history", []),
        }


CONTROLLER = PipelineController()
AI_EDITOR = AIEditController()
MODEL_EDITS = model_editing.Sessions(ROOT, AI_EDITOR, model_edit_bridge.Client.from_environment())
ASSISTANT_JOBS = ui_agent_jobs.AgentJobManager(ROOT, Path(os.environ.get("LEGO_CLI", str(venv_executable(LEGO_ROOT / ".venv", "legolization")))), LEGO_ROOT, LDRAW_ROOT)


HTML = r"""<!doctype html>
<html lang="zh-CN">
<head>
<meta charset="utf-8"><meta name="viewport" content="width=device-width,initial-scale=1">
<title>Vision2Brick</title>
<style>
:root{--bg:#f4f1e8;--panel:#fffdf7;--ink:#23251f;--muted:#6d7166;--line:#d9d4c7;--yellow:#f2c94c;--red:#c84b3a;--green:#397a58;--blue:#345995}
*{box-sizing:border-box}body{margin:0;background:linear-gradient(135deg,#ece8dc,#f8f6ef 55%,#e7ecdf);color:var(--ink);font-family:"Segoe UI","Microsoft YaHei",sans-serif}
.shell{max-width:1380px;margin:auto;padding:28px}.hero{display:flex;justify-content:space-between;gap:20px;align-items:end;margin-bottom:20px}.hero h1{font-size:32px;margin:0 0 5px;letter-spacing:-1px}.hero p{margin:0;color:var(--muted)}
.badge{padding:9px 14px;border:1px solid var(--line);border-radius:999px;background:var(--panel);font-weight:700}.grid{display:grid;grid-template-columns:420px 1fr;gap:18px}.panel{background:rgba(255,253,247,.96);border:1px solid var(--line);border-radius:18px;box-shadow:0 12px 35px rgba(45,42,34,.08);padding:20px}.panel h2{font-size:18px;margin:0 0 15px}
label{display:block;font-size:13px;font-weight:700;margin:13px 0 6px}input[type=text],input[type=number],select{width:100%;border:1px solid #cfc9bb;background:white;border-radius:10px;padding:10px 11px;font:inherit}.fileline{display:flex;gap:8px}.fileline input{min-width:0}.fileline button{white-space:nowrap}
.checks{display:grid;grid-template-columns:1fr 1fr;gap:8px;margin:15px 0}.check{display:flex;gap:8px;align-items:flex-start;background:#f3f0e7;border:1px solid #dfd9ca;border-radius:10px;padding:9px;font-size:13px}.check input{margin-top:2px}
.actions{display:grid;grid-template-columns:1fr 1fr;gap:9px;margin-top:15px}button{border:0;border-radius:11px;padding:11px 14px;font:inherit;font-weight:750;cursor:pointer;background:#e6e1d4;color:var(--ink)}button.primary{background:var(--yellow)}button.danger{background:#f3d4cf;color:#852c20}button:hover{filter:brightness(.97)}button:disabled{opacity:.5;cursor:not-allowed}
.hint{color:var(--muted);font-size:12px;line-height:1.55}.recommendation{margin-top:8px;padding:10px 11px;border:1px solid #cbd8c7;border-radius:10px;background:#edf5e9;color:#31593d;font-size:13px;line-height:1.45}.recommendation button{padding:5px 9px;margin-left:7px;background:#d5e8cf}.steps{display:grid;grid-template-columns:repeat(5,minmax(0,1fr));gap:7px;margin-bottom:16px}.step{font-size:12px;padding:9px 7px;border-radius:9px;text-align:center;background:#ece8dd;color:#73766c}.step.active{background:#dfeade;color:#285a3f;font-weight:750}.step.wait{background:#f4e5b2;color:#755b00;font-weight:750}.notices{display:grid;gap:8px;margin:10px 0}.notice{border-radius:10px;padding:10px 12px;font-size:13px;line-height:1.5}.notice.warning{background:#fff1c7;color:#715300;border:1px solid #e2c56c}.notice.error{background:#f7d7d2;color:#842f23;border:1px solid #dc9d94}
.log{height:310px;overflow:auto;white-space:pre-wrap;background:#20231f;color:#dce8d5;border-radius:13px;padding:14px;font:12px/1.5 Consolas,monospace}.meta{display:flex;flex-wrap:wrap;gap:8px;color:var(--muted);font-size:12px;margin:10px 0}.meta span{background:#f0ede5;padding:5px 8px;border-radius:7px}.artifacts{display:grid;grid-template-columns:repeat(3,minmax(0,1fr));gap:12px;margin-top:14px}.artifact{border:1px solid var(--line);border-radius:13px;overflow:hidden;background:white}.artifact img{display:block;width:100%;height:190px;object-fit:contain;background:repeating-conic-gradient(#eee 0 25%,#ddd 0 50%) 50%/20px 20px}.model-preview{height:190px;display:flex;align-items:center;justify-content:center;padding:8px;background:repeating-conic-gradient(#eee 0 25%,#ddd 0 50%) 50%/20px 20px;color:#5e625a;font-size:12px;text-align:center;touch-action:none}.model-preview canvas{display:block;width:100%;height:100%;cursor:grab}.model-preview canvas:active{cursor:grabbing}.artifact .info{padding:10px;display:flex;flex-direction:column;align-items:flex-start;gap:4px}.artifact b{display:block;font-size:13px}.artifact a{font-size:12px;color:var(--blue);text-decoration:none}.empty{color:var(--muted);padding:35px 10px;text-align:center;border:1px dashed var(--line);border-radius:12px}
.model-preview{position:relative}.preview-loading{position:absolute;inset:0;display:flex;align-items:center;justify-content:center;pointer-events:none;background:#ffffffb8}.model-preview-missing{height:190px;display:flex;align-items:center;justify-content:center;padding:8px;background:repeating-conic-gradient(#eee 0 25%,#ddd 0 50%) 50%/20px 20px;color:#5e625a;font-size:12px;text-align:center}.artifact .credit{display:block;color:var(--muted);font-size:10px;margin-top:4px}
.artifact-disclosure{grid-column:1/-1;border-top:1px solid var(--line);padding-top:10px}.artifact-disclosure summary{display:inline-flex;align-items:center;gap:7px;cursor:pointer;color:var(--blue);font-size:13px;font-weight:700;list-style:none}.artifact-disclosure summary::-webkit-details-marker{display:none}.artifact-disclosure summary::after{content:"⌄";font-size:17px;line-height:1;transition:transform .2s}.artifact-disclosure[open] summary::after{transform:rotate(180deg)}.artifact-disclosure .artifacts{margin-top:12px}
.artifact .title-link{display:block;color:var(--blue);font-size:13px;font-weight:700;text-decoration:underline;text-underline-offset:2px}
.assistant-launch{position:fixed;right:18px;bottom:18px;z-index:20;background:#293b38;color:white;box-shadow:0 8px 28px #0003}.assistant-panel{position:fixed;right:0;top:0;bottom:0;width:390px;max-width:100vw;z-index:30;background:#fbfaf6;border-left:1px solid var(--line);box-shadow:-12px 0 35px #0002;display:flex;flex-direction:column}.assistant-panel[hidden],.assistant-launch[hidden],.picker[hidden]{display:none}.assistant-head{display:flex;align-items:center;justify-content:space-between;padding:16px;border-bottom:1px solid var(--line)}.assistant-head h2{margin:0;font-size:17px}.assistant-head button{padding:7px 10px}.chat-history{flex:1;overflow:auto;padding:16px;display:flex;flex-direction:column;gap:10px}.chat-line{max-width:95%;padding:10px 12px;border-radius:12px;background:#ece9df;white-space:pre-wrap;line-height:1.5;font-size:13px}.chat-line.user{align-self:flex-end;background:#dceadc}.chat-compose{position:relative;border-top:1px solid var(--line);padding:12px}.chat-compose textarea{width:100%;min-height:78px;resize:vertical;border:1px solid var(--line);border-radius:11px;padding:10px;font:inherit}.chat-actions{display:flex;gap:8px;justify-content:space-between;margin-top:7px}.chat-actions button{font-size:12px;padding:8px 11px}.picker{position:absolute;left:12px;right:12px;bottom:115px;max-height:min(65vh,500px);overflow:auto;background:#292a29;color:#f7f7f5;border:1px solid #555;border-radius:15px;box-shadow:0 12px 30px #0005;padding:10px;z-index:2}.picker-title{font-size:12px;color:#aaa;padding:8px 10px 4px}.picker-option{display:flex;justify-content:space-between;align-items:center;width:100%;text-align:left;color:inherit;background:transparent;font-weight:500;padding:10px;border-radius:8px}.picker-option:hover,.picker-option[aria-checked=true]{background:#414541}.picker-option[aria-checked=true]::after{content:'✓'}.picker-divider{height:1px;background:#555;margin:8px 4px}.artifact-pair{grid-column:span 2;border:2px solid #b3c8b2;border-radius:16px;padding:10px;background:#edf4eb}.artifact-pair .pair-title{font-size:12px;color:#42644d;font-weight:750;margin:0 0 8px}.pair-cards{display:grid;grid-template-columns:1fr 1fr;gap:10px}.artifact.choice-card{cursor:pointer;border-color:#aec3ae}.artifact.choice-card:hover{box-shadow:0 0 0 2px #a8c6a7}.version-tag{display:inline-block;font-size:11px;color:#42644d;background:#e5f1e1;border-radius:6px;padding:3px 6px;margin-bottom:5px}.stale-tag{color:#765f21;background:#fff0bf}.choice-confirm{display:flex;gap:6px;align-items:center;margin-top:8px;font-size:12px;flex-wrap:wrap}.choice-confirm button{padding:5px 9px;font-size:12px}.artifact-actions{display:flex;align-items:center;flex-wrap:wrap;width:100%;min-width:0;gap:5px}.artifact-actions>a{white-space:nowrap}.artifact .upload-revision{flex:none;margin-left:auto;padding:3px 5px;font-size:10px;line-height:1.1;border-radius:6px;background:#e9e6db;white-space:nowrap}.assistant-open .shell{margin-right:390px;max-width:none}
.artifact-actions{justify-content:space-between}.artifact .upload-revision{margin-left:0}
.artifact.choice-card{position:relative}.choice-confirm{position:absolute;inset:0;z-index:5;margin:0;padding:16px;display:flex;flex-direction:column;align-items:center;justify-content:center;gap:12px;border-radius:12px;background:rgba(245,248,242,.76);-webkit-backdrop-filter:blur(6px) saturate(.75);backdrop-filter:blur(6px) saturate(.75);box-shadow:inset 0 0 0 1px rgba(70,110,78,.2);text-align:center;animation:choice-fog-in .18s ease-out}.choice-prompt{font-size:14px;font-weight:750;line-height:1.5;color:#233d2c;text-shadow:0 1px 3px #fff}.choice-options{display:flex;gap:9px;justify-content:center}.choice-options button{min-width:54px;padding:7px 13px;border-radius:999px;font-size:12px;box-shadow:0 2px 8px #263a2a1f}.choice-options [data-confirm=yes]{background:#397a58;color:white}.choice-options [data-confirm=no]{background:#fff;color:#47584b;border:1px solid #b9cabb}@keyframes choice-fog-in{from{opacity:0}to{opacity:1}}@media(prefers-reduced-motion:reduce){.choice-confirm{animation:none}}
.artifact{position:relative}.artifact.choice-card>.version-tag{position:absolute;top:10px;right:10px;z-index:2;margin:0;padding:5px 8px;border:1px solid #b8d8bb;border-radius:999px;background:rgba(230,246,231,.92);box-shadow:0 2px 8px #17342122;pointer-events:none}.artifact>.stale-tag{position:absolute;top:10px;right:10px;z-index:2;margin:0;padding:5px 8px;border:1px solid #e3c96f;border-radius:999px;color:#765f21;background:rgba(255,240,191,.94);box-shadow:0 2px 8px #43350c22;pointer-events:none;font-size:11px;line-height:normal}
@media(max-width:900px){.grid{grid-template-columns:1fr}.artifacts{grid-template-columns:1fr 1fr}.hero{align-items:start;flex-direction:column}}@media(max-width:560px){.shell{padding:14px}.artifacts,.checks{grid-template-columns:1fr}.steps{grid-template-columns:1fr 1fr}.hero h1{font-size:25px}}
.upload-preview{display:flex;align-items:center;gap:10px;margin-top:9px;padding:8px;border:1px solid var(--line);border-radius:10px;background:#f7f5ee;font-size:12px}.upload-preview[hidden]{display:none}.upload-preview img{width:72px;height:72px;object-fit:contain}.existing-run{margin-top:10px;padding:10px;border:1px solid var(--line);border-radius:10px}.artifact-heading{display:flex;justify-content:space-between;align-items:center;gap:10px}.artifact-heading button{font-size:12px;padding:7px 10px}
@media(max-width:1100px){.assistant-open .shell{margin-right:0}.assistant-panel{width:min(390px,100vw)}}@media(max-width:560px){.artifact-pair{grid-column:1}.pair-cards{grid-template-columns:1fr}}
.lego-dialog{width:calc(100vw - 48px);height:calc(100dvh - 48px);max-width:none;max-height:none;padding:0;border:1px solid #dadbce;border-radius:24px;background:#f5f3ec;overflow:hidden;box-shadow:0 28px 100px #17251f50}.lego-dialog::backdrop{background:#23302773;backdrop-filter:blur(6px)}.lego-dialog iframe{border:0;width:100%;height:100%;display:block}.lego-dialog-close{position:absolute;right:22px;top:22px;z-index:2;width:36px;height:36px;padding:0;border:1px solid #dedfd2;border-radius:50%;background:#fffdf7;color:#687268;font-size:23px;font-weight:400}.lego-dialog-close:hover{background:#e9e7dc}@media(max-width:600px){.lego-dialog{width:100vw;height:100dvh;margin:0;border:0;border-radius:0}.lego-dialog-close{right:16px;top:20px}}
.stage-console .stage-controls{display:grid;gap:8px;margin-top:16px}
.stage-console .stage-divider{width:100%;margin:1px 0;border:0;border-top:1px solid var(--line)}
.stage-console .stage-controls .primary:not([data-stage-action="lego"],[data-run-stage="lego"]){background:transparent;box-shadow:inset 0 0 0 1px #bdb4a4,0 2px 5px #362a241a}
.stage-console .stage-controls .primary:not([data-stage-action="lego"],[data-run-stage="lego"]):hover:not(:disabled){box-shadow:inset 0 0 0 1px #a59b87,0 3px 6px #362a2424}
.stage-console .stage-setting label{margin:4px 0 6px}
.stage-console .version-row select{min-width:0;text-overflow:ellipsis}
.stage-console .stop-actions{margin-top:14px;padding-top:12px;border-top:1px solid var(--line)}
.stage-console .stop-actions button{width:100%;background:#efc8c0;color:#742e24}
.stage-console .stop-actions button:disabled{opacity:1;background:#f3e4df;color:#7e554b}
.stage-console .fileline button{flex:none}
.stage-console #uploadStatus{min-width:0;overflow-wrap:anywhere}
.stage-console :is(button,input,select):focus-visible{outline:2px solid #72642f;outline-offset:2px}
.model-edit-dialog{width:min(1280px,calc(100vw - 40px));height:calc(100dvh - 40px);max-height:none;padding:0;border:1px solid var(--line);border-radius:18px;background:var(--panel);color:var(--ink);overflow:hidden;box-shadow:0 22px 75px #23251f45}
.model-edit-dialog[open]{display:grid;grid-template-rows:auto minmax(0,1fr)}.model-edit-dialog::backdrop{background:#23251f75}.model-edit-head{display:flex;align-items:center;justify-content:space-between;gap:12px;padding:12px 18px;border-bottom:1px solid var(--line)}.model-edit-head h2{margin:0;font-size:18px;overflow-wrap:anywhere}.model-edit-actions{display:flex;flex:none;gap:8px}.model-edit-body{display:grid;grid-template-columns:minmax(0,1fr) minmax(280px,32%);min-height:0}.model-edit-view{min-width:0;min-height:0;padding:15px}.model-edit-view .model-preview{height:100%;border:1px solid var(--line);border-radius:12px}.model-edit-chat{display:flex;flex-direction:column;min-height:0;border-left:1px solid var(--line);background:#fbfaf6}.model-edit-chat h3{margin:0;padding:14px 16px;font-size:15px;border-bottom:1px solid var(--line)}.model-edit-chat form{display:grid;gap:8px;padding:12px;border-top:1px solid var(--line)}.model-edit-chat textarea{width:100%;min-height:74px;resize:vertical;padding:9px;border:1px solid var(--line);border-radius:10px;font:inherit}.model-edit-chat form button{justify-self:end}.model-card-heading{display:flex;align-items:center;justify-content:space-between;gap:8px;width:100%;min-width:0}.model-card-heading .title-link{overflow-wrap:anywhere;font-weight:750;font-size:13px}.model-card-heading .delete-model{padding:4px 8px;font-size:13px;color:#852c20;background:#f3e4df}
@media(max-width:720px){.model-edit-body{grid-template-columns:1fr;grid-template-rows:minmax(160px,1fr) minmax(195px,1fr)}.model-edit-chat{border-left:0;border-top:1px solid var(--line)}.model-edit-view{padding:8px}.model-edit-dialog{width:calc(100vw - 16px);height:calc(100dvh - 16px)}}
.log-toggle{display:flex;margin-bottom:9px}
.log-toggle button{padding:6px 12px;font-size:12px}
.log-toggle button[aria-expanded=true]{background:#dfeade;color:#285a3f}
</style>
<link rel="stylesheet" href="/static/workbench.css">
</head>
<body><div class="shell">
<header class="hero">
  <h1><a class="home-link" href="/" aria-label="Vision2Brick 首页"><canvas id="logo" width="960" height="132">Vision2Brick</canvas></a></h1>
  <a class="return-home" href="/">← 首页</a>
  <div id="badge" class="badge">就绪</div>
</header>
<div class="grid"><section class="panel stage-console"><h2>输入与运行设置</h2>
__IMAGE_EXAMPLE_BUTTON__
<label for="imagePath">输入图片</label>
<div class="fileline"><input id="imagePath" type="text" value="__DEFAULT_IMAGE__" placeholder="上传图片，或填写服务器上的绝对路径"><button type="button" onclick="document.getElementById('file').click()">上传图片</button></div>
<input id="file" type="file" accept=".png,.jpg,.jpeg,.webp" hidden onchange="uploadFile(this)">
<div id="inputUploadPreview" class="upload-preview" hidden><img id="inputPreview" alt="上传的输入图片"><span id="uploadStatus"></span></div>
<label for="outputDir">成果主文件夹（新任务可留空）</label>
<div class="fileline"><input id="outputDir" type="text" placeholder="填写成果主文件夹路径" onkeydown="if(event.key==='Enter')loadExistingRun()"><button type="button" onclick="loadExistingRun()">打开成果</button></div>
<details id="imageStageSettings" open>
<summary>重新运行阶段</summary>
<div class="stage-controls" role="group" aria-label="阶段操作">
  <button class="primary" type="button" data-stage-action="foreground">抠图</button>
  <div class="fileline version-row" data-version-for="input/foreground.png"><select aria-label="抠图历史版本" disabled><option>暂无历史版本</option></select><button type="button" disabled>加载版本</button></div>
  <hr class="stage-divider">
  <button class="primary" type="button" data-stage-action="geometry">生成无色模型</button>
  <div class="fileline version-row" data-version-for="hunyuan/mesh_shape_review_clean.glb"><select aria-label="无色模型历史版本" disabled><option>暂无历史版本</option></select><button type="button" disabled>加载版本</button></div>
  <hr class="stage-divider">
  <button class="primary" type="button" data-stage-action="views">生成六视图</button>
  <div class="fileline version-row" data-version-for="unitex/mv_rgb.png"><select aria-label="六视图历史版本" disabled><option>暂无历史版本</option></select><button type="button" disabled>加载版本</button></div>
  <hr class="stage-divider">
  <div class="stage-setting">
    <label for="projection">UniTEX 投影</label>
    <select id="projection"><option value="ltm">LTM（推荐，补全不可见面）</option><option value="direct">Direct（快速诊断）</option></select>
  </div>
  <button class="primary" type="button" data-stage-action="texture">贴图</button>
  <div class="fileline version-row" data-version-for="unitex/textured_mesh.glb"><select aria-label="彩色模型历史版本" disabled><option>暂无历史版本</option></select><button type="button" disabled>加载版本</button></div>
  <hr class="stage-divider">
  <div class="stage-setting">
    <label for="legoSource">LEGO 输入模型</label>
    <select id="legoSource"><option value="">原彩色模型</option></select>
  </div>
  <div class="stage-setting">
    <label for="studs">LEGO 宽度（Stud）</label>
    <input id="studs" type="number" min="8" max="128" value="24">
    <div id="legoRecommendation" class="recommendation" hidden></div>
  </div>
  <div class="stage-setting">
    <label for="bundle">生成完整 Bundle</label>
    <select id="bundle"><option value="off">关闭</option><option value="on">开启</option></select>
  </div>
  <button class="primary" type="button" data-stage-action="lego">生成 LEGO</button>
</div>
</details>
<div class="stop-actions"><button id="stageStopButton" class="danger" type="button" onclick="stopRun()" disabled>停止当前任务</button></div>
</section>
<section class="panel"><div class="steps" id="steps"><div class="step">输入</div><div class="step">Hunyuan 几何</div><div class="step">UniTEX 六视图</div><div class="step">贴图与校正</div><div class="step">LEGO</div></div>
<div class="meta"><span id="runDir">尚未运行</span><span id="elapsed">0 秒</span><div class="log-toggle"><button type="button" id="imageShowLog" data-log-toggle aria-controls="log" aria-expanded="false">日志</button></div></div><div id="notices" class="notices"></div>

<pre id="log" class="log" hidden>等待任务……</pre>
<div class="artifact-heading"><h2>产物与预览</h2><button type="button" onclick="$('modelFile').click()">上传 GLB / MPD</button><input id="modelFile" type="file" accept=".glb,.mpd,model/gltf-binary" hidden onchange="upload3D(this)"></div><div id="artifacts" class="empty">运行后会在这里显示检查图和模型下载链接</div>
</section></div></div>
<button id="assistantLaunch" class="assistant-launch" onclick="toggleAssistant(true)">
  <svg width="20" height="20" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.8" aria-hidden="true">
    <path d="M7 5V3h10v2M4 6h16a2 2 0 0 1 2 2v9a2 2 0 0 1-2 2h-9l-5 3v-3H4a2 2 0 0 1-2-2V8a2 2 0 0 1 2-2Z"/>
    <path d="M8 11v3m8-3v3" stroke-width="2.8" stroke-linecap="round"/>
  </svg>
  打开阶段助手
</button>
<aside id="assistantPanel" class="assistant-panel" hidden aria-label="阶段助手">
  <div class="assistant-head"><h2>阶段助手</h2><button onclick="toggleAssistant(false)" aria-label="收起助手">收起 ×</button></div>
  <div id="chatHistory" class="chat-history"><div class="chat-line">选择阶段或对话模型，然后描述想检查或修改的内容。修改会先生成候选，原版不会覆盖。__ASSISTANT_HINT__</div></div>
  <div class="chat-compose"><textarea id="chatInput" placeholder="描述你想调整的地方……"></textarea>
    <div id="modelPicker" class="picker" role="menu" hidden>
      <div class="picker-title">按阶段 · 自动选择对话模型</div>
      <button class="picker-option" role="menuitemradio" data-mode="stage" data-value="input" onclick="selectAssistant(this)">输入图片与抠图</button>
      <button class="picker-option" role="menuitemradio" data-mode="stage" data-value="geometry" onclick="selectAssistant(this)">3D 几何讨论</button>
      <button class="picker-option" role="menuitemradio" data-mode="stage" data-value="geometry_edit" onclick="selectAssistant(this)">修改 3D 模型</button>
      <button class="picker-option" role="menuitemradio" data-mode="stage" data-value="texture" onclick="selectAssistant(this)">六视图与着色</button>
      <button class="picker-option" role="menuitemradio" data-mode="stage" data-value="orientation" onclick="selectAssistant(this)">方位校正</button>
      <button class="picker-option" role="menuitemradio" data-mode="stage" data-value="lego" onclick="selectAssistant(this)">LEGO 拼搭</button>
      <div class="picker-divider"></div><div class="picker-title">直接选对话模型 · 不指定阶段</div>
      <div id="assistantModelOptions">__ASSISTANT_MODELS__</div>
    </div>
    <div class="chat-actions"><button id="selectionButton" onclick="togglePicker()" aria-haspopup="menu" aria-expanded="false">__ASSISTANT_DEFAULT__ ▾</button><button id="stopAssistantJob" type="button" hidden onclick="stopAssistantJob()">停止任务</button><button id="resume3D" type="button" hidden onclick="resume3DResult()">继续编辑</button><button id="stop3D" type="button" hidden onclick="stop3DResult()">停止编辑</button><button id="sendChat" class="primary" onclick="sendChat()">发送 ↑</button></div>
  </div>
</aside><input id="revisionFile" type="file" hidden onchange="uploadRevision(this)">
<dialog id="legoDetailDialog" class="lego-dialog" aria-label="LEGO 模型详情"><button id="closeLegoDetail" class="lego-dialog-close" aria-label="关闭模型详情">×</button><iframe id="legoDetailFrame" title="LEGO 模型详情"></iframe></dialog>
<dialog id="modelEditDialog" class="model-edit-dialog" aria-labelledby="modelEditName">
  <header class="model-edit-head"><h2 id="modelEditName">彩色模型</h2><div class="model-edit-actions"><button id="checkModelEdit" type="button" disabled>检查</button><button id="saveModelEdit" type="button" class="primary" disabled>保存修改成果</button><button id="closeModelEdit" type="button" aria-label="关闭模型编辑">关闭 ×</button></div></header>
  <div class="model-edit-body"><div id="modelEditView" class="model-edit-view"></div><section class="model-edit-chat"><h3>3D 修改助手</h3><div id="modelEditHistory" class="chat-history" aria-live="polite"></div><form id="modelEditForm"><textarea id="modelEditInput" aria-label="修改要求" placeholder="描述想修改的地方……" required></textarea><button id="sendModelEdit" type="submit" class="primary">发送 ↑</button></form></section></div>
</dialog>
<script type="importmap">{"imports":{"three":"/static/three/three.module.js","three/addons/":"/static/three/addons/"}}</script>
<script type="module" src="/static/home.js"></script>
<script type="module" src="/static/model-preview.js"></script>
<script src="/static/model-edit.js"></script>
<script>
const $=id=>document.getElementById(id); let polling=false, artifactSignature=null, currentRunDir='', formInitialized=false, assistantSelection=null, chatTurns=[], pendingChoice=null, revisionRelative='', pointerStart=null, assistantJobId='', assistantJobLine=null;
for(const button of document.querySelectorAll('[data-log-toggle]')){
  const log=$(button.getAttribute('aria-controls'));
  button.addEventListener('click',()=>{
    log.hidden=!log.hidden;
    button.setAttribute('aria-expanded',String(!log.hidden));
    if(!log.hidden) log.scrollTop=log.scrollHeight;
  });
}
async function api(path,body){const r=await fetch(path,{method:'POST',headers:{'Content-Type':'application/json'},body:JSON.stringify(body||{})});const d=await r.json();if(!r.ok)throw new Error(d.error||'请求失败');return d}
function showInputPreview(url,text){$('inputPreview').src=url;$('uploadStatus').textContent=text;$('inputUploadPreview').hidden=false}
async function uploadFile(input){const f=input.files[0];if(!f)return;try{showInputPreview(URL.createObjectURL(f),'正在上传 '+f.name+'…');const data=await new Promise((resolve,reject)=>{const reader=new FileReader();reader.onload=()=>resolve(String(reader.result).split(',')[1]);reader.onerror=()=>reject(new Error('无法读取所选图片'));reader.readAsDataURL(f)});const d=await api('/api/upload',{name:f.name,data});$('imagePath').value=d.path;$('outputDir').value=d.output_dir;showInputPreview(d.url,'已上传 '+f.name+'，可以开始运行');formInitialized=true;artifactSignature=null;refresh()}catch(e){$('uploadStatus').textContent='上传失败：'+e.message;alert('图片上传失败：'+e.message)}finally{input.value=''}}
let consoleStatus={};
let completedRun='';
const versionRows=document.querySelectorAll('[data-version-for]');
function versionRowState(row, busy){
  const select=row.querySelector('select');
  select.disabled=busy||!select.value;
  select.title=select.value;
  row.querySelector('button').disabled=select.disabled;
}
function renderStageVersions(d,busy){
  for(const row of versionRows){
    const select=row.querySelector('select');
    if(d.stage_versions||row.dataset.run!==d.run_dir){
      const versions=d.stage_versions?.[row.dataset.versionFor]||[];
      const signature=JSON.stringify([d.run_dir,versions]);
      if(row.dataset.signature!==signature){
        const labels={upload:'上传',assistant:'修改','3D 助手':'修改'};
        select.replaceChildren(...versions.map(v=>new Option(`【${labels[v.origin]||v.origin}】 ${v.path}`,v.path,false,v.active)));
        if(!versions.length) select.add(new Option('暂无历史版本',''));
        row.dataset.signature=signature;
        row.dataset.run=d.run_dir||'';
      }
    }
    versionRowState(row,!!busy||row.dataset.loading==='1');
  }
}
for(const row of versionRows){
  const select=row.querySelector('select');
  select.addEventListener('change',()=>{select.title=select.value});
  row.querySelector('button').addEventListener('click',async()=>{
    row.dataset.loading='1';
    versionRowState(row,true);
    try{
      await api('/api/revision/load-version',{run_dir:currentRunDir,relative:row.dataset.versionFor,path:select.value});
      pendingChoice=null;
      artifactSignature=null;
      await refresh();
    }catch(err){alert(err.message)}
    finally{row.dataset.loading='';renderStageVersions(consoleStatus,consoleStatus.running||consoleStatus.ai_editor?.running||consoleStatus.read_only_run)}
  });
}
function renderConsole(d){
  consoleStatus=d;
  $('stageStopButton').disabled=!d.running||d.message==='正在停止';
  const input=$('imagePath').value.trim();
  const change=input&&input!==d.display_image;
  const busy=d.running||d.ai_editor?.running||d.read_only_run;
  const complete=!busy&&!change&&d.pipeline_state?.stage==='complete'&&d.artifact_groups?.some(
    group=>!group.stale&&group.relative.endsWith('/model.mpd')
  );
  const settings=$('imageStageSettings');
  settings.firstElementChild.textContent=complete?'重新运行阶段':'阶段设置';
  if(complete){
    $('badge').textContent='流程已完成';
    if(completedRun!==d.run_dir){
      completedRun=d.run_dir;
      settings.open=false;
      if(d.pipeline_state.target_studs) $('studs').value=d.pipeline_state.target_studs;
    }
  }else{
    completedRun='';
    settings.open=true;
  }
  renderStageVersions(d,busy);
  renderLegoModelChoices(d);
  document.querySelectorAll('[data-stage-action]').forEach(button=>{
    const action=button.dataset.stageAction;
    const missing=d.stage_blocked?.[action]||'';
    const requiresView=action!=='foreground'&&!(action==='geometry'&&change);
    const disabledByInput=action==='lego'&&$('legoSource').value?false:(requiresView?!!missing:!input);
    button.disabled=!!busy||disabledByInput;
    button.title=disabledByInput?missing:'';
  });
}
async function runStage(button){
  button.disabled=true;
  try{
    await api('/api/stage-action',{
      action:button.dataset.stageAction,
      image_path:$('imagePath').value,output_dir:$('outputDir').value,
      projection:$('projection').value,studs:$('studs').value,bundle:$('bundle').value==='on',model_id:$('legoSource').value,
    });
    polling=true;
    await refresh();
  }catch(err){
    renderConsole(consoleStatus);
    alert(err.message);
  }
}
document.querySelectorAll('[data-stage-action]').forEach(button=>button.addEventListener('click',()=>runStage(button)));
$('imagePath').addEventListener('input',()=>renderConsole(consoleStatus));
$('legoSource').addEventListener('change',()=>renderConsole(consoleStatus));
async function loadExistingRun(runDir=$('outputDir').value){try{await api('/api/load-run',{run_dir:runDir});formInitialized=false;pendingChoice=null;artifactSignature=null;await refresh()}catch(e){alert(e.message)}}
$('imageExample')?.addEventListener('click', async event => {
  const button=event.currentTarget;
  button.disabled=true;
  try{await loadExistingRun(button.dataset.runDir)}finally{button.disabled=false}
});
async function stopRun(){try{await api('/api/stop',{})}catch(e){alert(e.message)}}
function esc(s){return String(s).replace(/[&<>"']/g,c=>({'&':'&amp;','<':'&lt;','>':'&gt;','"':'&quot;',"'":'&#39;'}[c]))}
function stageIndex(state,arts){const s=state.stage||'';if(s==='complete'||s==='lego_preview'||s==='lego_unbuildable')return 5;if(s==='oriented_review')return 4;if(s==='foreground_review')return 0;if(s==='geometry_review')return 1;if(s==='unitex_review')return 2;if(arts.some(a=>a.relative==='oriented/mesh_upright.glb'||a.relative==='unitex/textured_mesh.glb'))return 4;if(arts.some(a=>a.relative.includes('hunyuan/')))return 1;return 0}
function renderSteps(state,arts){const idx=stageIndex(state,arts);[...$('steps').children].forEach((node,i)=>{node.className='step '+(i<idx?'active':i===idx?'wait':'')})}
function showRecommendation(r){const box=$('legoRecommendation');if(!r||r.status==='unavailable'){box.hidden=true;return}box.hidden=false;if(r.status==='ready'){box.innerHTML=`Legolization 推荐：<b>${r.target_studs} Stud</b><button type="button" onclick="$('studs').value=${r.target_studs}">使用推荐值</button><br><small>在 ${r.minimum}–${r.maximum} Stud 范围内按模型体素化质量自动选择；不保证最终一定可构建。</small>`}else if(r.status==='calculating'){box.textContent=`正在计算 Legolization 推荐宽度（${r.minimum}–${r.maximum} Stud）……`}else if(r.status==='waiting'){box.textContent='当前任务完成后计算 Legolization 推荐宽度……'}else{box.textContent='推荐宽度计算失败：'+(r.error||'未知错误')}}
const intermediatePaths=new Set(['input/review.png','hunyuan/qa/shape_qa_overlay.png','unitex/mv_rgb.png','oriented/mesh_upright.glb','oriented/lego_input.ply']);
function artifactPath(a){return new URL(a.url,location.href).searchParams.get('path')||a.relative}
function renderArtifacts(groups, readOnly=false){
  const signature=JSON.stringify([readOnly,groups.map(g=>[g.relative,g.original?.url,g.original?.mtime_ns,g.candidate?.url,g.candidate?.mtime_ns,g.choice,g.stale,g.original?.comparison?.bundle,g.original?.lego_validation])]);
  if(signature===artifactSignature)return;
  const expanded=$('intermediateArtifacts')?.open||false;
  $('artifacts').querySelectorAll('.model-preview').forEach(node=>window.unmountModelPreview?.(node));
  artifactSignature=signature;
  const visual=a=>a.kind==='image'
    ?`<img src="${esc(a.url)}&v=${a.mtime_ns}" alt="${esc(a.label)}">`
    :a.preview_format
      ?`<div class="model-preview" data-model-format="${esc(a.preview_format)}" data-model-url="${esc(a.url)}&v=${a.mtime_ns}">等待加载 3D 预览…</div>`
      :a.relative.endsWith('.mpd')
        ?'<div class="model-preview-missing">未找到本机 LDraw 零件库；仍可下载 MPD</div>'
        :'';
  const title=a=>/\.(mpd|ldr)$/i.test(artifactPath(a))?`<a class="title-link" data-lego-detail data-lego-relative="${esc(a.relative)}" href="/lego?${esc(new URLSearchParams({path:artifactPath(a),label:a.label}).toString())}" title="${esc(artifactPath(a))}">${esc(a.label)}</a>`:`<b title="${esc(artifactPath(a))}">${esc(a.label)}</b>`;

  const modelCardTitle=(a,g,selectable)=>{
    if(readOnly||selectable||g.ai_edit||(g.relative!=='unitex/textured_mesh.glb'&&!a.model_id)) return title(a);
    const name=esc(a.label);
    const remove=a.model_id?`<button type="button" class="delete-model" data-delete-model="${a.model_id}" data-name="${name}" title="删除模型" aria-label="删除模型">🗑</button>`:'';
    return `<div class="model-card-heading"><a class="title-link" href="#modelEditDialog" data-model-edit="${a.model_id||''}" title="${esc(artifactPath(a))}">${name}</a>${remove}</div>`;
  };
  const card=(a,g,version,selectable=false)=>`<div class="artifact ${(selectable&&!readOnly)?'choice-card':''}" ${selectable?`data-relative="${esc(g.relative)}" data-version="${version}" data-ai-edit="${g.ai_edit?'1':'0'}"`:''}>${visual(a)}${selectable?`<span class="version-tag">${version==='original'?'原版':'修改版'}</span>`:''}${g.stale?'<span class="stale-tag">旧结果</span>':''}<div class="info">${modelCardTitle(a,g,selectable)}${a.preview_format==='mpd'?'<span class="credit">零件几何：<a href="https://www.ldraw.org/" target="_blank" rel="noopener">LDraw Parts Library</a></span>':''}<div class="artifact-actions"><a href="${esc(a.url)}" target="_blank" rel="noopener" title="打开 / 下载 · ${(a.size/1048576).toFixed(2)} MB">打开 / 下载 · ${(a.size/1048576).toFixed(2)} MB</a>${!readOnly&&g.ai_edit&&g.choice==='candidate'?`<button type="button" data-ai-reset="1">恢复原模型</button>`:''}${g.stage&&!g.stale&&!readOnly&&!g.ai_edit&&!a.lego_validation?`<button class="upload-revision" type="button" data-upload="${esc(g.relative)}">上传修改版</button>`:''}</div>${!readOnly&&selectable&&pendingChoice?.relative===g.relative&&pendingChoice?.version===version?`<div class="choice-confirm" role="group" aria-label="确认选择这版卡片"><div class="choice-prompt">确认选这版吗？</div><div class="choice-options"><button data-confirm="yes">是</button><button data-confirm="no">否</button></div></div>`:''}</div></div>`;
  const group=g=>g.candidate&&!g.choice?`<div class="artifact-pair"><div class="pair-title">${esc(g.original.label)}${readOnly?' · 待确认':' · 选择一版'}</div><div class="pair-cards">${card(g.original,g,'original',true)}${card(g.candidate,g,'candidate',true)}</div></div>`:card(g.choice==='candidate'?g.candidate:g.original,g,g.choice||'',false);
  const isIntermediate=g=>intermediatePaths.has(g.relative)&&!g.ai_edit;
  const main=groups.filter(g=>!isIntermediate(g));
  const intermediate=groups.filter(isIntermediate);
  $('artifacts').className=groups.length?'artifacts':'empty';
  $('artifacts').innerHTML=groups.length
    ?main.map(group).join('')+(intermediate.length?`<details id="intermediateArtifacts" class="artifact-disclosure" ${expanded?'open':''}><summary>查看中间产物</summary><div class="artifacts">${intermediate.map(group).join('')}</div></details>`:'')
    :'运行后会在这里显示检查图和模型下载链接';
  window.mountModelPreviews?.();
}
function toggleAssistant(open){$('assistantPanel').hidden=!open;$('assistantLaunch').hidden=open;document.body.classList.toggle('assistant-open',open)}
let legoDetailTarget=null;
const legoDetailDialog=$('legoDetailDialog');
const legoDetailFrame=$('legoDetailFrame');
function verificationForDetail(status){
  const target=legoDetailTarget;
  if(!target?.relative||target.run!==status.run_dir) return {};
  const group=status.artifact_groups?.find(item=>item.relative===target.relative);
  const asset=group?.original;
  if(!asset?.lego_validation) return {};
  if(group.candidate&&target.path===artifactPath(group.candidate)) return {};
  const model_id=asset.lego_model_id||'';
  const running=status.running&&status.verifying_studs===asset.studs&&(status.verifying_model_id||'')===model_id;
  const state=asset.lego_validation;
  const path=artifactPath(asset);
  if(state==='pending'&&path!==target.path) return {state,message:'排砖预览已更新，请重新打开卡片。'};
  const available=!status.read_only_run&&!group.stale;
  const busy=status.running||status.ai_editor?.running;
  const message=state==='pending'&&!running ? (target.attempted&&!status.running ? status.message :
    !available ? '请打开当前有效的排砖成果后再验证。' : busy ? '请等待当前任务完成。' : '') : '';
  return {path,state,running,canStart:available&&state==='pending'&&!busy,
    message,studs:asset.studs,model_id};
}
function sendDetailVerification(){
  if(legoDetailDialog.open) legoDetailFrame.contentWindow.postMessage({type:'lego-verification-state',verification:verificationForDetail(consoleStatus)},location.origin);
}
document.addEventListener('click',e=>{
  const link=e.target.closest('[data-lego-detail]');
  if(!link)return;
  e.preventDefault();
  legoDetailTarget={relative:link.dataset.legoRelative,run:currentRunDir,path:new URL(link.href).searchParams.get('path'),attempted:false};
  legoDetailFrame.src=link.href;
  legoDetailDialog.showModal();
});
$('closeLegoDetail').addEventListener('click',()=>legoDetailDialog.close());
legoDetailDialog.addEventListener('close',()=>{legoDetailTarget=null;legoDetailFrame.src='about:blank'});
legoDetailFrame.addEventListener('load',sendDetailVerification);
window.addEventListener('message',async e=>{
  if(e.origin!==location.origin||e.source!==legoDetailFrame.contentWindow||!legoDetailDialog.open)return;
  if(e.data?.type==='lego-detail-close'){legoDetailDialog.close();return;}
  if(e.data?.type!=='lego-verify-start')return;
  const target=legoDetailTarget;
  const verification=verificationForDetail(consoleStatus);
  if(!verification.canStart){sendDetailVerification();return;}
  try{
    await api('/api/lego-verify',{run_dir:target.run,studs:verification.studs,model_id:verification.model_id});
    target.attempted=true;
    await refresh();
  }catch(error){
    if(target===legoDetailTarget) legoDetailFrame.contentWindow.postMessage({type:'lego-verification-error',message:error.message},location.origin);
  }
});
function togglePicker(){const p=$('modelPicker');p.hidden=!p.hidden;$('selectionButton').setAttribute('aria-expanded',String(!p.hidden))}
function selectAssistant(button, closePicker=true){
  assistantSelection={mode:button.dataset.mode,value:button.dataset.value};
  $('selectionButton').textContent=button.textContent.trim()+' ▾';
  if(closePicker){
    $('modelPicker').hidden=true;
    $('selectionButton').setAttribute('aria-expanded','false');
  }
  document.querySelectorAll('.picker-option').forEach(b=>b.setAttribute('aria-checked',String(b===button)));
}
function updateAssistantModels(models){
  const entries=Object.entries(models||{});
  if(!entries.length)return;
  const options=$('assistantModelOptions');
  const current=[...options.children];
  if(current.length===entries.length&&entries.every(([model,label],index)=>
      current[index].dataset.value===model&&current[index].textContent===label))return;
  const buttons=entries.map(([model,label])=>{
    const button=document.createElement('button');
    button.type='button';
    button.className='picker-option';
    button.dataset.mode='model';
    button.dataset.value=model;
    button.textContent=label;
    button.setAttribute('role','menuitemradio');
    button.setAttribute('aria-checked','false');
    button.addEventListener('click',()=>selectAssistant(button));
    return button;
  });
  options.replaceChildren(...buttons);
  if(assistantSelection?.mode==='model'){
    const selected=buttons.find(button=>button.dataset.value===assistantSelection.value)||buttons[0];
    selectAssistant(selected,false);
  }
}
selectAssistant(document.querySelector('.picker-option[data-mode="model"]'));
function chatLine(role,text){const el=document.createElement('div');el.className='chat-line '+role;el.textContent=text;$('chatHistory').append(el);$('chatHistory').scrollTop=$('chatHistory').scrollHeight;return el}
async function sendChat(){const message=$('chatInput').value.trim();if(!message)return;$('chatInput').value='';chatLine('user',message);const wait=chatLine('assistant','思考中……');$('sendChat').disabled=true;try{if(assistantSelection.value==='geometry_edit'){await api('/api/ai-edit/start',{instruction:message});wait.textContent='已提交 3D 模型修改，正在分析模型与指令……';poll3DEdit(wait);return}const d=await api('/api/assistant/chat',{run_dir:currentRunDir,mode:assistantSelection.mode,value:assistantSelection.value,message,history:chatTurns});wait.textContent=d.answer;chatTurns.push({role:'user',content:message},{role:'assistant',content:d.answer});if(d.job){assistantJobId=d.job.id;assistantJobLine=chatLine('assistant','任务已排队……');$('stopAssistantJob').hidden=false;pollAssistantJob()}}catch(e){wait.textContent=e.message}finally{$('sendChat').disabled=false}}
async function upload3D(input){
  const file=input.files[0];
  if(!file)return;
  const isMpd=/\.mpd$/i.test(file.name);
  try{
    if(!isMpd&&!/\.glb$/i.test(file.name))throw new Error('请上传 GLB 或 MPD 文件');
    const data=await new Promise((resolve,reject)=>{
      const reader=new FileReader();
      reader.onload=()=>resolve(String(reader.result).split(',')[1]);
      reader.onerror=()=>reject(reader.error);
      reader.readAsDataURL(file);
    });
    const response=await api(isMpd?'/api/lego/upload':'/api/ai-edit/upload',{name:file.name,data});
    if(!isMpd||response.run_dir!==currentRunDir)formInitialized=false;
    currentRunDir=response.run_dir;
    artifactSignature=null;
    await refresh();
    if(!isMpd)chatLine('assistant','3D 模型已加载。在右侧阶段助手选择“修改 3D 模型”，然后输入修改要求。');
  }catch(e){alert('上传模型失败：'+e.message)}finally{input.value=''}
}
async function accept3DResult(){try{await api('/api/ai-edit/accept',{});chatLine('assistant','已采用最新模型，后续乐高化将使用它。');artifactSignature=null;refresh()}catch(e){chatLine('assistant',e.message)}}
async function reset3DResult(){try{await api('/api/ai-edit/reset',{});artifactSignature=null;refresh();chatLine('assistant','已恢复原模型。')}catch(e){chatLine('assistant',e.message)}}
async function stop3DResult(){try{await api('/api/ai-edit/stop',{});refresh()}catch(e){chatLine('assistant',e.message)}}
async function resume3DResult(){try{await api('/api/ai-edit/resume',{});chatLine('assistant','已从上次中断处继续。');refresh()}catch(e){chatLine('assistant',e.message)}}
async function poll3DEdit(line){try{const r=await fetch('/api/status');const d=await r.json();const edit=d.ai_editor||{};line.textContent=edit.message||'编辑中';$('stop3D').hidden=!edit.running;if(edit.running){setTimeout(()=>poll3DEdit(line),2000);return}if(edit.latest_result){line.textContent+=' · 修改版已放到中间模型卡片，请选择原版或修改版。';artifactSignature=null}refresh()}catch(e){line.textContent='编辑状态读取失败：'+e.message}}
async function pollAssistantJob(){if(!assistantJobId)return;try{const r=await fetch('/api/assistant/job');const d=await r.json();if(d.id!==assistantJobId)return;if(assistantJobLine)assistantJobLine.textContent=d.summary||d.state;if(['queued','running'].includes(d.state)){setTimeout(pollAssistantJob,2000)}else{$('stopAssistantJob').hidden=true;assistantJobId='';artifactSignature=null;refresh();if(d.result_path&&assistantJobLine){const a=document.createElement('a');a.href='/file?path='+encodeURIComponent(d.result_path);a.target='_blank';a.rel='noopener';a.textContent=' 打开结果';assistantJobLine.append(a)}}}catch(e){if(assistantJobLine)assistantJobLine.textContent='任务状态读取失败：'+e.message;$('stopAssistantJob').hidden=true;assistantJobId=''}}
async function stopAssistantJob(){try{await api('/api/assistant/stop',{})}catch(e){alert(e.message)}}
function openRevisionUpload(relative){revisionRelative=relative;const f=$('revisionFile');f.accept='.'+relative.split('.').pop();f.value='';f.click()}
async function uploadRevision(input){const f=input.files[0];if(!f)return;const run=currentRunDir,relative=revisionRelative;try{const data=await new Promise((resolve,reject)=>{const r=new FileReader();r.onload=()=>resolve(String(r.result).split(',')[1]);r.onerror=reject;r.readAsDataURL(f)});await api('/api/revision/upload',{run_dir:run,relative,name:f.name,data});pendingChoice=null;artifactSignature=null;refresh()}catch(e){alert(e.message)}}
$('artifacts').addEventListener('pointerdown',e=>{pointerStart={x:e.clientX,y:e.clientY}});
$('artifacts').addEventListener('click',async e=>{const aiReset=e.target.closest('[data-ai-reset]');if(aiReset){await reset3DResult();return}const upload=e.target.closest('[data-upload]');if(upload){openRevisionUpload(upload.dataset.upload);return}const confirm=e.target.closest('[data-confirm]');if(confirm){const choice=pendingChoice;if(!choice)return;if(confirm.dataset.confirm==='no'){pendingChoice=null;artifactSignature=null;refresh();return}try{if(choice.ai_edit){await api(choice.version==='candidate'?'/api/ai-edit/accept':'/api/ai-edit/reset',{})}else{await api('/api/revision/choose',{run_dir:currentRunDir,relative:choice.relative,choice:choice.version})}pendingChoice=null;artifactSignature=null;refresh()}catch(err){alert(err.message)}return}if(e.target.closest('a,button'))return;const card=e.target.closest('.choice-card');if(!card)return;if(pointerStart&&Math.hypot(e.clientX-pointerStart.x,e.clientY-pointerStart.y)>6)return;pendingChoice={relative:card.dataset.relative,version:card.dataset.version,ai_edit:card.dataset.aiEdit==='1'};artifactSignature=null;refresh()});
async function refresh(){if(window.uiMode&&window.uiMode!=='image')return;try{const r=await fetch('/api/status');const d=await r.json();updateAssistantModels(d.assistant_models);currentRunDir=d.run_dir||'';const edit=d.ai_editor||{};$("resume3D").hidden=!edit.can_resume;$("stop3D").hidden=!edit.running;if(!formInitialized){$('imagePath').value=d.display_image||'';$('outputDir').value=d.display_output_dir||'';$('inputUploadPreview').hidden=true;if(d.display_image&&d.display_image.replaceAll('\\','/').includes('/ui_uploads/'))showInputPreview('/file?path='+encodeURIComponent(d.display_image),'已上传的输入图片');formInitialized=true}$('badge').textContent=(edit.running?edit.message:d.message)+((d.running||edit.running)?' · '+(edit.running?edit.elapsed:d.elapsed)+'s':'');renderConsole(d);showRecommendation(d.lego_recommendation);const notices=d.notices||[];$('notices').innerHTML=notices.map(n=>`<div class="notice ${n.level==='error'?'error':'warning'}">${esc(n.text)}</div>`).join('');$('log').textContent=(edit.running||edit.logs?edit.logs:d.logs)||'等待任务……';$('log').scrollTop=$('log').scrollHeight;$('runDir').textContent=d.display_output_dir||'尚未运行';$('elapsed').textContent=d.elapsed+' 秒';renderSteps(d.pipeline_state||{},d.artifacts||[]);renderArtifacts(d.artifact_groups||[], !!d.read_only_run);sendDetailVerification();polling=!!(d.running||edit.running);if(polling)setTimeout(refresh,1200)}catch(e){polling=false;$('badge').textContent='连接失败'}}
refresh();setInterval(()=>{if(!polling)refresh()},5000);
</script></body></html>"""


# 三维面板复用同一工作台的 CSS、Three.js、本地文件服务与 LEGO 页面。
THREE_D_HTML = (STATIC_ROOT / "three-pipeline.html").read_text(encoding="utf-8")
HTML = HTML.replace('<body>', '<body data-default-mode="__DEFAULT_MODE__">', 1)
HTML = HTML.replace('<div class="grid"><section class="panel stage-console">',
    '<div class="mode-switch" role="navigation" aria-label="切换工作台">'
    '<button id="mode2dButton" type="button">图片 → 3D → LEGO</button><button id="mode3dButton" type="button">3D 文件 → LEGO</button></div>'
    + THREE_D_HTML + '<div id="imageWorkflow" class="grid"><section class="panel stage-console">', 1)
HTML = HTML.replace('</body></html>', '<script type="module" src="/static/three-pipeline.js"></script></body></html>', 1)
HTML = HTML.replace('<button id="mode3dButton" type="button">3D 文件 → LEGO</button>',
                    '<button id="mode3dButton" type="button">3D 文件 → LEGO</button>'
                    '<button id="modeSceneButton" type="button">场景分割 → LEGO</button>'
                    '<button id="modeArButton" type="button">ArUco 预览</button>', 1)
HTML = HTML.replace('<div id="imageWorkflow"', (STATIC_ROOT / 'scene-lego.html').read_text(encoding='utf-8')
                    + (STATIC_ROOT / 'aruco-panel.html').read_text(encoding='utf-8') + '<div id="imageWorkflow"', 1)
HTML = HTML.replace('</body></html>', '<script type="module" src="/static/scene-lego.js"></script></body></html>', 1)
HTML = HTML.replace('</body></html>', '<script type="module" src="/static/aruco-panel.js"></script></body></html>', 1)


def opened_folder_for(path: Path) -> Path | None:
    selection = CONTROLLER.opened_view()
    if selection and ui_result_folders.inside(path, selection[0]) is not None:
        return selection[0]
    return None


def downloadable_file(path: Path) -> bool:
    folder = opened_folder_for(path)
    if folder is not None:
        return ui_result_folders.downloadable(path, folder)
    if not path.is_file() or not within_root(path):
        return False
    relative = path.resolve().relative_to(ROOT.resolve())
    return (
        not any(part.startswith(".") and part != ".ui-details" for part in relative.parts)
        and path.name not in {"config.local.json", "local.json"}
        and path.suffix.lower() not in {".pem", ".key"}
    )


def lego_model_path(value: str) -> Path:
    path = Path(value).resolve()
    folder = opened_folder_for(path)
    if folder is not None and not ui_result_folders.downloadable(path, folder):
        raise ValueError("该文件不属于当前成果的 LEGO 产物")
    return ui_lego_details.model_path(value, folder if folder is not None else ROOT)


def board_model(url: str) -> tuple[Path, str]:
    for group in CONTROLLER.status()["artifact_groups"]:
        choice = group.get("choice")
        assets = [group.get(choice)] if choice else [group["original"], group.get("candidate")]
        for asset in assets:
            if asset and asset.get("url") == url:
                parsed = urllib.parse.urlsplit(url)
                value = urllib.parse.parse_qs(parsed.query).get("path", [""])[0]
                path = Path(value).resolve()
                if parsed.path == "/file" and path.suffix.lower() in {".mpd", ".ldr"} and downloadable_file(path):
                    return path, str(asset["label"])
    raise ValueError("请选择当前成果中的 LEGO 模型卡片。")


class Handler(BaseHTTPRequestHandler):
    server_version = "PipelineUI/1.0"

    def log_message(self, format: str, *args) -> None:
        return

    def send_json(self, data: object, status: int = 200) -> None:
        body = json.dumps(data, ensure_ascii=False).encode("utf-8")
        self.send_response(status)
        self.send_header("Content-Type", "application/json; charset=utf-8")
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        self.wfile.write(body)

    def read_json(self) -> dict[str, object]:
        length = int(self.headers.get("Content-Length", "0"))
        if length > 172 * 1024 * 1024:  # 包含 128 MiB 文件的 Base64 与 JSON 开销
            raise ValueError("请求体超过 172 MiB；几何文件限 128 MiB")
        return json.loads(self.rfile.read(length).decode("utf-8")) if length else {}

    def serve_scene_explorer(self, parsed: urllib.parse.ParseResult, data: dict | None = None) -> None:
        path = parsed.path.removeprefix(ui_scene_explorer.PREFIX)
        assets = {"/": ("index.html", "text/html; charset=utf-8"),
                  "/style.css": ("style.css", "text/css; charset=utf-8"),
                  "/app.js": ("app.js", "text/javascript; charset=utf-8")}
        try:
            if data is None and path in assets:
                name, content_type = assets[path]
                body = (STATIC_ROOT / "scene-explorer" / name).read_bytes()
                status, disposition = 200, None
            else:
                status, content_type, disposition, body = ui_scene_explorer.fetch(path, parsed.query, data)
        except (OSError, RuntimeError, ValueError) as exc:
            self.send_json({"error": str(exc)}, status=400 if isinstance(exc, ValueError) else 502)
            return
        self.send_response(status)
        self.send_header("Content-Type", content_type)
        self.send_header("Content-Length", str(len(body)))
        self.send_header("X-Content-Type-Options", "nosniff")
        self.send_header("X-Frame-Options", "SAMEORIGIN")
        self.send_header("Cache-Control", "public, max-age=3600" if path == "/static/plotly.min.js" and status == 200 else "no-store")
        if disposition:
            self.send_header("Content-Disposition", disposition)
        self.end_headers()
        self.wfile.write(body)

    def do_GET(self) -> None:  # noqa: N802
        parsed = urllib.parse.urlparse(self.path)
        if parsed.path.startswith(ui_scene_explorer.PREFIX + "/"):
            self.serve_scene_explorer(parsed)
        elif parsed.path.startswith('/api/ar/'):
            self.serve_aruco(parsed)
        elif parsed.path.startswith("/api/3d/"):
            query = urllib.parse.parse_qs(parsed.query)
            flow = query.get("flow", ["stl"])[0]
            try:
                if parsed.path == "/api/3d/bootstrap":
                    self.send_json(THREE_D.bootstrap())
                elif parsed.path == "/api/3d/status":
                    self.send_json(THREE_D.status(flow, query.get("output", [None])[0]))
                else:
                    self.send_error(HTTPStatus.NOT_FOUND)
            except (ValueError, OSError) as exc:
                self.send_json({"error": str(exc)}, status=400)
        elif parsed.path == "/" and parsed.query:
            mode = os.environ.get('PIPELINE_UI_DEFAULT_MODE', 'image')
            if mode not in {'image', '3d', 'scene', 'ar', 'architecture'}:
                mode = 'image'
            models = ui_assistant.direct_models()
            model_buttons = "\n".join(
                '<button class="picker-option" role="menuitemradio" data-mode="model" '
                f'data-value="{html.escape(model, quote=True)}" onclick="selectAssistant(this)">'
                f'{html.escape(label)}</button>'
                for model, label in models.items()
            )
            assistant_hint = ""
            if ui_assistant.relay_model():
                if not ui_assistant.available():
                    assistant_hint = "使用阶段助手前，请配置 API 地址和密钥。"
                elif not ui_agent_jobs.image_relay_available():
                    assistant_hint = "当前可看图分析；需要自动改图时请先配置图像编辑模型。"
            image_example = os.environ.get("PIPELINE_UI_IMAGE_EXAMPLE")
            example_button = (
                '<button id="imageExample" type="button" data-run-dir="'
                + html.escape(image_example, quote=True) + '">载入小鸡示例</button>'
                if image_example else ""
            )
            body = (
                HTML.replace("__DEFAULT_IMAGE__", html.escape(str(DEFAULT_IMAGE), quote=True))
                .replace("__IMAGE_EXAMPLE_BUTTON__", example_button)
                .replace("__ASSISTANT_DEFAULT__", html.escape(next(iter(models.values()))))
                .replace("__ASSISTANT_HINT__", assistant_hint)
                .replace("__ASSISTANT_MODELS__", model_buttons)
                .replace("__DEFAULT_MODE__", mode)
                .encode("utf-8")
            )
            self.send_response(200)
            self.send_header("Content-Type", "text/html; charset=utf-8")
            self.send_header("Content-Length", str(len(body)))
            self.end_headers()
            self.wfile.write(body)
        elif parsed.path in {"/", "/compare", "/lego"}:
            pages = {"/": "home.html", "/compare": "comparison.html", "/lego": "lego-detail.html"}
            body = (STATIC_ROOT / pages[parsed.path]).read_bytes()
            self.send_response(200)
            self.send_header("Content-Type", "text/html; charset=utf-8")
            self.send_header("Content-Length", str(len(body)))
            self.send_header("Cache-Control", "no-cache")
            self.end_headers()
            self.wfile.write(body)
        elif parsed.path == "/api/status":
            self.send_json({**CONTROLLER.status(), "ai_editor": AI_EDITOR.status(None if CONTROLLER.opened_view() else CONTROLLER.run_dir)})
        elif parsed.path == "/api/model-edit/preview":
            query = urllib.parse.parse_qs(parsed.query)
            try:
                path = MODEL_EDITS.preview(query.get("session", [""])[0])
                stream = path.open("rb")
            except (ValueError, OSError):
                self.send_error(HTTPStatus.NOT_FOUND)
                return
            with stream:
                self.send_response(200)
                self.send_header("Content-Type", "model/gltf-binary")
                self.send_header("Cache-Control", "no-store")
                self.send_header("Content-Length", str(os.fstat(stream.fileno()).st_size))
                self.end_headers()
                shutil.copyfileobj(stream, self.wfile, 1024 * 1024)
        elif parsed.path == "/api/examples":
            self.send_json({"runs": existing_runs.list_runs()})
        elif parsed.path == "/api/assistant/job":
            self.send_json(ASSISTANT_JOBS.status() or {"state": "idle"})
        elif parsed.path == "/api/lego-detail":
            try:
                query = urllib.parse.parse_qs(parsed.query)
                model = lego_model_path(query.get("path", [""])[0])
                self.send_json(ui_lego_details.describe(model, ldraw_available=(LDRAW_ROOT / "parts").is_dir() and (LDRAW_ROOT / "LDConfig.ldr").is_file()))
            except (ValueError, OSError) as exc:
                self.send_json({"error": str(exc)}, status=400)
        elif parsed.path == "/api/lego-instructions":
            try:
                query = urllib.parse.parse_qs(parsed.query)
                model = lego_model_path(query.get("path", [""])[0])
                self.send_json(INSTRUCTIONS.status(model))
            except (ValueError, OSError) as exc:
                self.send_json({"error": str(exc)}, status=400)
        elif parsed.path == "/api/comparison":
            query = urllib.parse.parse_qs(parsed.query)
            try:
                run_dir = Path(query["run_dir"][0]).resolve()
                studs = int(query["studs"][0])
            except (KeyError, IndexError, ValueError):
                self.send_json({"error": "缺少有效的运行目录或 Stud 尺寸"}, status=400)
                return
            folder = opened_folder_for(run_dir)
            permitted = (run_dir == folder or ui_result_folders.branch_parent(run_dir, folder) is not None
                         if folder is not None else within_root(run_dir))
            if not permitted or not run_dir.is_dir() or studs < 1 or studs > 10000:
                self.send_json({"error": "无效的运行目录或 Stud 尺寸"}, status=400)
                return
            original = run_dir / f"lego-{studs}" / "model.mpd"
            comparison = bundle_comparison(run_dir, studs, original) if original.is_file() else None
            if comparison is None:
                self.send_json({"error": "此尺寸尚无可用的 Bundle 比较报告"}, status=404)
                return
            self.send_json({
                "studs": studs,
                "run_dir": str(run_dir),
                "ldraw_available": (LDRAW_ROOT / "parts").is_dir() and (LDRAW_ROOT / "LDConfig.ldr").is_file(),
                "comparison": comparison,
            })
        elif parsed.path.startswith("/static/"):
            path = (STATIC_ROOT / parsed.path.removeprefix("/static/")).resolve()
            if not path.is_file() or path.suffix not in {".js", ".css"} or not path.is_relative_to(STATIC_ROOT.resolve()):
                self.send_error(HTTPStatus.NOT_FOUND)
                return
            self.send_response(200)
            content_type = "text/css" if path.suffix == ".css" else "text/javascript"
            self.send_header("Content-Type", content_type + "; charset=utf-8")
            self.send_header("Content-Length", str(path.stat().st_size))
            self.send_header("Cache-Control", "no-cache")
            self.end_headers()
            with path.open("rb") as stream:
                while chunk := stream.read(1024 * 1024):
                    self.wfile.write(chunk)
        elif parsed.path.startswith("/ldraw/"):
            relative = urllib.parse.unquote(parsed.path.removeprefix("/ldraw/"))
            path = (LDRAW_ROOT / relative).resolve()
            if (
                not path.is_file()
                or not path.is_relative_to(LDRAW_ROOT.resolve())
                or path.suffix.lower() not in {".dat", ".ldr", ".png"}
            ):
                self.send_error(HTTPStatus.NOT_FOUND)
                return
            content_type = "image/png" if path.suffix.lower() == ".png" else "text/plain; charset=utf-8"
            self.send_response(200)
            self.send_header("Content-Type", content_type)
            self.send_header("Content-Length", str(path.stat().st_size))
            self.send_header("Cache-Control", "private, max-age=3600")
            self.end_headers()
            with path.open("rb") as stream:
                while chunk := stream.read(1024 * 1024):
                    self.wfile.write(chunk)
        elif parsed.path == "/file":
            query = urllib.parse.parse_qs(parsed.query)
            path = Path(query.get("path", [""])[0]).resolve()
            if not downloadable_file(path):
                self.send_error(HTTPStatus.NOT_FOUND)
                return
            content_type = mimetypes.guess_type(path.name)[0] or "application/octet-stream"
            self.send_response(200)
            self.send_header("Content-Type", content_type)
            self.send_header("Content-Length", str(path.stat().st_size))
            disposition = "attachment" if path.suffix.lower() in {".html", ".svg", ".js"} else "inline"
            self.send_header("Content-Disposition", f"{disposition}; filename*=UTF-8''{urllib.parse.quote(path.name)}")
            self.send_header("X-Content-Type-Options", "nosniff")
            if disposition == "attachment":
                self.send_header("Content-Security-Policy", "default-src 'none'; sandbox")
            self.end_headers()
            with path.open("rb") as stream:
                while chunk := stream.read(1024 * 1024):
                    self.wfile.write(chunk)
        else:
            self.send_error(HTTPStatus.NOT_FOUND)

    def do_POST(self) -> None:  # noqa: N802
        try:
            if self.path == "/api/model-edit/bridge-open":
                try:
                    model_edit_bridge.authorize_upload(self.headers.get("Authorization", ""))
                except PermissionError as exc:
                    self.send_json({"error": str(exc)}, status=HTTPStatus.FORBIDDEN)
                    return
                if self.headers.get_content_type() != "model/gltf-binary":
                    raise ValueError("请上传二进制 GLB")
                self.connection.settimeout(60)
                length = int(self.headers.get("Content-Length", "0"))
                self.send_json(MODEL_EDITS.open_uploaded(self.rfile, length))
                return
            if self.path == ui_scene_explorer.PREFIX + "/api/query":
                origin = self.headers.get("Origin")
                if origin and urllib.parse.urlparse(origin).netloc != self.headers.get("Host"):
                    self.send_json({"error": "仅允许当前工作台发起场景查询"}, status=403)
                    return
                if not 0 < int(self.headers.get("Content-Length", "0")) <= 4096:
                    raise ValueError("请输入有效的场景查询内容")
                payload = self.read_json()
                if not isinstance(payload, dict):
                    raise ValueError("场景查询需要 JSON 对象")
                self.serve_scene_explorer(urllib.parse.urlparse(self.path), payload)
                return
            data = self.read_json()
            if CONTROLLER.opened_view() is not None and self.path in {
                "/api/revision/upload", "/api/revision/choose", "/api/revision/load-version", "/api/assistant/chat",
                "/api/ai-edit/start", "/api/ai-edit/accept", "/api/ai-edit/reset", "/api/ai-edit/resume",
                "/api/ai-edit/select-generated",
            }:
                raise ValueError("当前成果以只读方式打开")
            if THREE_D.is_running() and self.path in {"/api/start", "/api/stage-action", "/api/ai-edit/start", "/api/assistant/chat"}:
                raise RuntimeError("3D 文件流水线正在运行，请先等待或停止")
            if self.path.startswith('/api/ar/'):
                origin = self.headers.get('Origin')
                if origin and urllib.parse.urlparse(origin).netloc != self.headers.get('Host'):
                    raise ValueError('AR 控制仅允许来自当前本机页面的请求。')
                if self.path == '/api/ar/upload':
                    raw = base64.b64decode(str(data.get('data', '')), validate=True)
                    self.send_json(ARUCO.upload(str(data.get('name', '')), raw))
                elif self.path == '/api/ar/select':
                    self.send_json(ARUCO.select(str(data.get('path', ''))))
                elif self.path == '/api/ar/easter':
                    self.send_json(ARUCO.select_easter())
                elif self.path == '/api/ar/easter/exit':
                    self.send_json(ARUCO.exit_easter())
                elif self.path == '/api/ar/start':
                    self.send_json(ARUCO.start(data))
                elif self.path == '/api/ar/board/start':
                    self.send_json(ARUCO.start_board(data))
                elif self.path == '/api/ar/board/place':
                    path, label = board_model(str(data.get('model', '')))
                    self.send_json(ARUCO.place_on_board(path, label, data))
                elif self.path == '/api/ar/board/stop':
                    ARUCO.stop(board_only=True)
                    self.send_json(ARUCO.status())
                elif self.path == '/api/ar/reset-rotation':
                    self.send_json(ARUCO.reset_rotation())
                elif self.path == '/api/ar/stop':
                    ARUCO.stop()
                    self.send_json(ARUCO.status())
                else:
                    self.send_error(HTTPStatus.NOT_FOUND)
            elif self.path.startswith("/api/3d/"):
                if self.path == "/api/3d/stop":
                    THREE_D.stop(str(data["output"]) if data.get("output") else None)
                    self.send_json({"ok": True})
                else:
                    importing_instance = self.path == "/api/3d/scene-instance" or (
                        self.path == "/api/3d/openmask/upload" and data.get("kind") == "instance"
                    )
                    if not importing_instance and (CONTROLLER.is_running() or AI_EDITOR.is_running()):
                        raise RuntimeError("其他流水线正在运行，请先等待或停止")
                    if self.path == "/api/3d/start":
                        self.send_json(THREE_D.start(data))
                    elif self.path == "/api/3d/upload":
                        raw = base64.b64decode(str(data.get("data", "")), validate=True)
                        self.send_json({"path": THREE_D.upload(str(data.get("name", "")), raw, str(data.get("flow", "")))})
                    elif self.path == "/api/3d/load":
                        self.send_json(THREE_D.load(str(data.get("flow", "")), str(data.get("output", ""))))
                    elif self.path == "/api/3d/demo":
                        example_id = data.get("example_id")
                        self.send_json(THREE_D.load_example(str(example_id), str(data.get('workflow', '3d'))) if example_id
                                       else THREE_D.load_demo(str(data.get("flow", ""))))
                    elif self.path == "/api/3d/openmask/upload":
                        raw = base64.b64decode(str(data.get("data", "")), validate=True)
                        self.send_json(THREE_D.upload_openmask(str(data.get("name", "")), raw, str(data.get("kind", ""))))
                    elif self.path == "/api/3d/scene-instance":
                        scene = str(data.get("scene", ""))
                        instance = data.get("instance")
                        name, ply = ui_scene_explorer.download_instance(scene, instance)
                        uploaded = THREE_D.upload_openmask(name, ply, "instance")
                        ui_3d_jobs._write(Path(uploaded["path"]).with_suffix(".json"), {
                            "method": "openmask3d", "dataset": scene, "instance": instance,
                            "points": uploaded["scene_points"], "path": uploaded["path"],
                        })
                        self.send_json(dict(uploaded, name=name))
                    elif self.path == "/api/3d/openmask/dataset":
                        self.send_json(THREE_D.load_openmask_scene(str(data.get("id", ""))))
                    elif self.path == "/api/3d/openmask/query":
                        point = data.get("point")
                        if point is not None and (type(point) is not int or point < 0):
                            raise ValueError("请选择有效的场景顶点")
                        self.send_json(THREE_D.query_openmask_scene(str(data.get("token", "")), str(data.get("query", "")), point))
                    elif self.path == "/api/3d/openmask/instances":
                        instance = data.get("instance")
                        point = data.get("point")
                        if instance is not None and (type(instance) is not int or instance < 0):
                            raise ValueError("请选择有效的实例编号")
                        if point is not None and (type(point) is not int or point < 0):
                            raise ValueError("请选择有效的场景顶点")
                        self.send_json(THREE_D.openmask_instances(str(data.get("scene", "")),
                                                                 str(data.get("masks", "")), instance, point))
                    elif self.path == "/api/3d/openmask/run":
                        point = data.get("point")
                        if type(point) is not int or point < 0:
                            raise ValueError("请先选择场景中的一个点")
                        self.send_json(THREE_D.generate_openmask(str(data.get("scene", "")), point))
                    else:
                        self.send_error(HTTPStatus.NOT_FOUND)
            elif self.path == "/api/start":
                if AI_EDITOR.is_running():
                    raise RuntimeError("3D 模型编辑正在运行")
                CONTROLLER.start(data)
                self.send_json({"ok": True})
            elif self.path == "/api/stage-action":
                if AI_EDITOR.is_running():
                    raise RuntimeError("3D 模型编辑正在运行")
                origin = self.headers.get("Origin")
                if origin and urllib.parse.urlparse(origin).netloc != self.headers.get("Host"):
                    raise ValueError("请从当前工作台执行阶段操作")
                CONTROLLER.start_stage(data)
                self.send_json({"ok": True})
            elif self.path == "/api/lego-verify":
                if THREE_D.is_running():
                    raise RuntimeError("3D 文件流水线正在运行，请先等待或停止")
                if AI_EDITOR.is_running():
                    raise RuntimeError("3D 模型编辑正在运行")
                origin = self.headers.get("Origin")
                if origin and urllib.parse.urlparse(origin).netloc != self.headers.get("Host"):
                    raise ValueError("请从当前 UI 验证模型")
                run_dir = Path(str(data.get("run_dir", ""))).expanduser().resolve()
                CONTROLLER.verify_lego(run_dir, int(str(data.get("studs", ""))), str(data.get("model_id", "")))
                self.send_json({"ok": True})
            elif self.path.startswith("/api/model-edit/"):
                self.handle_model_edit(self.path.rsplit("/", 1)[-1], data)
            elif self.path == "/api/load-run":
                origin = self.headers.get("Origin")
                if origin and urllib.parse.urlparse(origin).netloc != self.headers.get("Host"):
                    raise ValueError("请从当前 UI 打开成果文件夹")
                if AI_EDITOR.is_running():
                    raise RuntimeError("3D 编辑正在运行，不能切换成果文件夹")
                CONTROLLER.load_run(ui_result_folders.parse_folder(str(data.get("run_dir", ""))))
                self.send_json({"ok": True})
            elif self.path == "/api/stop":
                CONTROLLER.stop()
                self.send_json({"ok": True})
            elif self.path == "/api/assistant/stop":
                ASSISTANT_JOBS.stop()
                self.send_json({"ok": True})
            elif self.path == "/api/import-run":
                run_dir = CONTROLLER.import_existing(str(data.get("id", "")))
                self.send_json({"ok": True, "run_dir": str(run_dir)})
            elif self.path == "/api/ai-edit/start":
                if CONTROLLER.is_running():
                    raise RuntimeError("主流水线正在运行，请先等待它到达验收点")
                AI_EDITOR.start(CONTROLLER.run_dir, {"instruction": data.get("instruction", "")})
                self.send_json({"ok": True})
            elif self.path == "/api/lego/upload":
                name = str(data.get("name", ""))
                if Path(name).suffix.lower() != ".mpd":
                    raise ValueError("请上传 MPD 文件")
                raw = base64.b64decode(str(data.get("data", "")), validate=True)
                run_dir, model = CONTROLLER.import_mpd(name, raw)
                self.send_json({"ok": True, "run_dir": str(run_dir), "model": str(model)})
            elif self.path == "/api/ai-edit/upload":
                if CONTROLLER.is_running() or AI_EDITOR.is_running():
                    raise RuntimeError("当前任务正在运行，请等待完成")
                raw = base64.b64decode(str(data.get("data", "")), validate=True)
                if not raw or len(raw) > 120 * 1024 * 1024:
                    raise ValueError("3D 模型为空或超过 120 MB")
                run_dir, model = CONTROLLER.import_model(str(data.get("name", "model.glb")), raw)
                self.send_json({"ok": True, "run_dir": str(run_dir), "model": str(model)})
            elif self.path == "/api/ai-edit/select-generated":
                model = CONTROLLER.select_generated_model()
                self.send_json({"ok": True, "model": str(model)})
            elif self.path == "/api/ai-edit/stop":
                AI_EDITOR.stop()
                self.send_json({"ok": True})
            elif self.path == "/api/ai-edit/accept":
                AI_EDITOR.accept(CONTROLLER.run_dir)
                self.send_json({"ok": True})
            elif self.path == "/api/ai-edit/reset":
                AI_EDITOR.reset(CONTROLLER.run_dir)
                self.send_json({"ok": True})
            elif self.path == "/api/ai-edit/resume":
                AI_EDITOR.resume(CONTROLLER.run_dir)
                self.send_json({"ok": True})
            elif self.path == "/api/lego-bom":
                model = lego_model_path(str(data.get("path", "")))
                bom = ui_lego_details.generate_bom(model, LEGO_PYTHON, LDRAW_ROOT)
                self.send_json({"bom": bom})
            elif self.path == "/api/lego-bom-export":
                model = lego_model_path(str(data.get("path", "")))
                pdf = ui_parts_pdf.export_pdf(model, LEGO_PYTHON, LDRAW_ROOT, ROOT,
                                              str(data.get("source_sha256", "")), data.get("thumbnails", {}),
                                              str(data.get("title", "LEGO 模型")))
                self.send_json({"url": "/file?" + urllib.parse.urlencode({"path": str(pdf)})})
            elif self.path == "/api/lego-instructions":
                model = lego_model_path(str(data.get("path", "")))
                self.send_json(INSTRUCTIONS.start(model, str(data.get("title", "LEGO 模型"))))
            elif self.path == "/api/upload":
                if CONTROLLER.is_running() or AI_EDITOR.is_running():
                    raise RuntimeError("当前任务正在运行，请稍后上传图片")
                raw = base64.b64decode(str(data.get("data", "")), validate=True)
                if not raw or len(raw) > 50 * 1024 * 1024:
                    raise ValueError("图片为空或超过 50 MB")
                name = str(data.get("name", "upload.png"))
                if Path(name).suffix.lower() not in {".png", ".jpg", ".jpeg", ".webp"}:
                    raise ValueError("请上传 PNG、JPEG 或 WebP；HEIC 请先导出为 JPEG")
                try:
                    from io import BytesIO
                    from PIL import Image
                    with Image.open(BytesIO(raw)) as image:
                        image.verify()
                except Exception as exc:
                    raise ValueError("图片无法解码，请重新导出为 PNG 或 JPEG") from exc
                UPLOADS.mkdir(parents=True, exist_ok=True)
                stamp = time.strftime("%Y%m%d-%H%M%S") + f"-{int(time.time_ns() % 1_000_000):06d}"
                path = UPLOADS / f"{stamp}-{safe_name(str(data.get('name', 'upload.png')))}"
                path.write_bytes(raw)
                output_dir = default_run_dir(path)
                CONTROLLER.set_uploaded_image(path, output_dir)
                self.send_json({"path": str(path), "output_dir": str(output_dir),
                                "url": "/file?path=" + urllib.parse.quote(str(path))})
            elif self.path == "/api/revision/upload":
                run_dir = Path(str(data.get("run_dir", ""))).resolve()
                if not run_dir.is_dir() or not within_root(run_dir):
                    raise ValueError("无效的运行目录")
                relative = str(data.get("relative", ""))
                raw = base64.b64decode(str(data.get("data", "")), validate=True)
                if len(raw) > 20 * 1024 * 1024:
                    raise ValueError("修改版文件不能超过 20 MB")
                result = CONTROLLER.upload_revision(run_dir, relative, str(data.get("name", "")), raw)
                self.send_json({"ok": True, **result})
            elif self.path == "/api/revision/load-version":
                run_dir = Path(str(data.get("run_dir", ""))).resolve()
                selected = CONTROLLER.load_stage_version(run_dir, str(data.get("relative", "")), str(data.get("path", "")))
                self.send_json({"ok": True, "selected_path": str(selected)})
            elif self.path == "/api/revision/choose":
                run_dir = Path(str(data.get("run_dir", ""))).resolve()
                relative = str(data.get("relative", ""))
                choice = str(data.get("choice", ""))
                if not run_dir.is_dir() or not within_root(run_dir):
                    raise ValueError("无效的运行目录")
                with CONTROLLER.lock:
                    if CONTROLLER.worker_active:
                        raise RuntimeError("阶段任务正在运行，不能切换采用的版本")
                texture_input = None
                texture_shape = None
                historical_sheet = None
                if relative == "unitex/mv_rgb.png" and choice == "candidate":
                    try:
                        console = stage_console.Console(run_dir, CONTROLLER.image, ROOT)
                        historical_sheet = console.asset(stage_console.SHEET)
                        if historical_sheet and historical_sheet.version_owner:
                            inputs = console.inputs("texture")
                            texture_input, texture_shape = inputs[stage_console.FOREGROUND], inputs[stage_console.SHAPE]
                        else:
                            texture_input = ui_revisions.available_artifact(run_dir, stage_console.FOREGROUND, ROOT, adopted=True)
                            texture_shape = ui_revisions.available_artifact(run_dir, stage_console.SHAPE, ROOT, adopted=True)
                    except ValueError as exc:
                        raise ValueError("要继续六视图修改版，原运行目录须有透明底输入和无色模型")
                record = ui_revisions.choose(run_dir, relative, choice, ROOT)
                response: dict[str, object] = {"ok": True, "selected_path": record[choice]}
                if relative == "input/foreground.png" and choice == "candidate":
                    image = Path(str(record["candidate"]))
                    branch = ui_revisions.create_input_branch(run_dir, image, ROOT)
                    ui_revisions.register_generated_pair(
                        branch, relative, Path(str(record["original"])), image, ROOT
                    )
                    ui_revisions.choose(branch, relative, "candidate", ROOT)
                    CONTROLLER.activate_branch(branch, image)
                elif relative == "unitex/mv_rgb.png" and choice == "candidate":
                    assert texture_input is not None and texture_shape is not None
                    image = texture_input
                    shape = texture_shape
                    sheet = Path(str(record["candidate"]))
                    branch = ui_revisions.create_texture_branch(run_dir, sheet, image, shape, ROOT)
                    if historical_sheet and historical_sheet.version_owner:
                        ui_revisions.select_version(branch, relative, sheet, historical_sheet.version_owner)
                    else:
                        ui_revisions.register_generated_pair(
                            branch, relative, Path(str(record["original"])), sheet, ROOT
                        )
                        ui_revisions.choose(branch, relative, "candidate", ROOT)
                    CONTROLLER.activate_branch(branch, image)
                self.send_json(response)
            elif self.path == "/api/assistant/chat":
                run_text = str(data.get("run_dir", ""))
                run_dir = Path(run_text).resolve() if run_text else None
                if run_dir is not None and (not run_dir.is_dir() or not within_root(run_dir)):
                    raise ValueError("无效的运行目录")
                history = data.get("history", [])
                if not isinstance(history, list):
                    raise ValueError("无效的对话记录")
                result = ui_assistant.chat(
                    run_dir=run_dir, mode=str(data.get("mode", "")),
                    value=str(data.get("value", "")), message=str(data.get("message", "")),
                    history=history,
                    dispatch=lambda tool, args: self.dispatch_assistant(run_dir, tool, args),
                )
                self.send_json(result)
            else:
                self.send_error(HTTPStatus.NOT_FOUND)
        except ui_lego_details.ModelImportError as exc:
            self.send_json({"error": str(exc), "error_code": ui_lego_details.MODEL_IMPORT_ERROR}, status=422)
        except (ValueError, RuntimeError, json.JSONDecodeError) as exc:
            self.send_json({"error": str(exc)}, status=400)
        except Exception as exc:  # noqa: BLE001
            self.send_json({"error": f"服务器错误：{exc}"}, status=500)

    def serve_aruco(self, parsed: urllib.parse.ParseResult) -> None:
        """读取 AR 状态或本次任务产物，不暴露任意磁盘路径。"""
        try:
            if parsed.path == '/api/ar/bootstrap':
                self.send_json(ARUCO.bootstrap())
            elif parsed.path == '/api/ar/status':
                self.send_json(ARUCO.status())
            elif parsed.path == '/api/ar/file':
                kind = urllib.parse.parse_qs(parsed.query).get('kind', [''])[0]
                path = ARUCO.asset(kind)
                if path is None:
                    self.send_error(HTTPStatus.NOT_FOUND)
                    return
                body = path.read_bytes()
                content_type = {'preview': 'model/gltf-binary',
                                'model': 'model/gltf-binary' if path.suffix.lower() == '.glb' else 'text/plain; charset=utf-8',
                                'frame': 'image/jpeg', 'snapshot': 'image/png',
                                'easter-reference': 'image/png'}[kind]
                self.send_response(200)
                self.send_header('Content-Type', content_type)
                self.send_header('Content-Length', str(len(body)))
                self.send_header('Cache-Control', 'no-store')
                self.send_header('Cross-Origin-Resource-Policy', 'same-origin')
                self.end_headers()
                self.wfile.write(body)
            else:
                self.send_error(HTTPStatus.NOT_FOUND)
        except (ValueError, OSError) as exc:
            if not isinstance(exc, (BrokenPipeError, ConnectionResetError)):
                self.send_json({'error': str(exc)}, status=400)

    @staticmethod
    def dispatch_assistant(run_dir: Path | None, tool: str, args: dict[str, object]) -> dict[str, object]:
        if run_dir is None:
            raise ValueError("请先选择一个已有运行目录")
        with CONTROLLER.lock:
            if CONTROLLER.worker_active:
                raise RuntimeError("流水线正在运行，请在当前阶段结束后修改")
            input_image = CONTROLLER.image if run_dir == CONTROLLER.run_dir else None
        if tool != "recolor_lego":
            return ASSISTANT_JOBS.submit(run_dir, tool, args)
        source, _ = display_form_values(run_dir, None)
        reference = Path(source).resolve() if source else None
        if (reference is None or reference.suffix.lower() not in {".png", ".jpg", ".jpeg", ".webp", ".bmp", ".tif", ".tiff"}
                or not (within_root(reference) or input_image and reference == input_image.resolve())):
            reference = None
        return ASSISTANT_JOBS.submit(run_dir, tool, args, reference=reference)

    def handle_model_edit(self, action: str, data: dict) -> None:
        origin = self.headers.get("Origin")
        if origin and urllib.parse.urlparse(origin).netloc != self.headers.get("Host"):
            raise ValueError("请从当前工作台修改模型")
        token = str(data.get("session", ""))
        if action == "status":
            result = MODEL_EDITS.status(token)
        elif action == "close":
            MODEL_EDITS.close(token)
            result = {"ok": True}
        elif action == "edit":
            if THREE_D.is_running() or CONTROLLER.is_running():
                raise RuntimeError("请先等待当前生成任务完成")
            result = MODEL_EDITS.edit(token, str(data.get("instruction", "")))
        elif action == "check":
            result = MODEL_EDITS.check(token)
        elif action == "save":
            with MODEL_EDITS.lock:
                result = MODEL_EDITS.save(token, str(data.get("name", "")))
                ui_run_state.mark_changed(MODEL_EDITS.get(token).run, ROOT)
        elif action in {"open", "delete"}:
            with CONTROLLER.lock:
                run = CONTROLLER.run_dir
                if run is None or not within_root(run) or CONTROLLER.opened_view() or str(run) != data.get("run_dir"):
                    raise ValueError("请在当前成果中打开彩色模型")
                model_id = str(data.get("model_id", ""))
                public = ui_revisions.root_run_dir(run, ROOT)
                if action == "delete":
                    CONTROLLER._require_idle()
                    model, _ = model_editing.saved_model(public, model_id)
                    shutil.rmtree(model.parent)
                    ui_run_state.mark_changed(public, ROOT)
                    result = {"ok": True}
                else:
                    if model_id:
                        model, name = model_editing.saved_model(public, model_id)
                    else:
                        asset = stage_console.Console(run, CONTROLLER.image, ROOT).asset(stage_console.COLOR)
                        if asset is None:
                            raise ValueError("找不到彩色模型")
                        model, name = asset.file, "UniTEX 彩色模型"
                    result = MODEL_EDITS.open(public, model, name)
        else:
            raise ValueError("未知的模型编辑操作")
        self.send_json(result)


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--port", type=int, default=7865)
    parser.add_argument("--no-browser", action="store_true")
    parser.add_argument('--mode', choices=['image', '3d', 'scene', 'ar', 'architecture'], help='初始工作台标签')
    parser.add_argument("--run-dir", type=Path, help="载入已有运行目录，仅用于显示产物")
    parser.add_argument("--image-example", type=Path, help="图片工作台的可选示例成果目录")
    args = parser.parse_args()
    if args.image_example is not None:
        os.environ["PIPELINE_UI_IMAGE_EXAMPLE"] = str(args.image_example.resolve())
    if args.mode:
        os.environ['PIPELINE_UI_DEFAULT_MODE'] = args.mode
    if args.run_dir is not None:
        run_dir = args.run_dir.resolve()
        try:
            CONTROLLER.load_run(run_dir)
        except (OSError, ValueError) as exc:
            parser.error(str(exc))
    elif CONTROLLER.run_dir is not None and CONTROLLER.run_dir.is_dir():
        try:
            CONTROLLER.load_run(ui_revisions.root_run_dir(CONTROLLER.run_dir, ROOT))
        except (OSError, ValueError) as exc:
            CONTROLLER.run_dir = None
            CONTROLLER.message = str(exc)
    from parametric_web.server import mount

    with mount(sys.modules[__name__]) as handler:
        with ThreadingHTTPServer(("127.0.0.1", args.port), handler) as server:
            url = f"http://127.0.0.1:{server.server_port}"
            if args.mode:
                url += '?mode=' + args.mode
            elif args.run_dir is not None:
                url += '?mode=image'
            print(f"Pipeline UI: {url}", flush=True)
            print("Press Ctrl+C to stop the local server.", flush=True)
            if not args.no_browser:
                threading.Timer(0.8, lambda: webbrowser.open(url)).start()
            try:
                server.serve_forever()
            except KeyboardInterrupt:
                pass
            finally:
                THREE_D.stop()
                ARUCO.stop()


if __name__ == "__main__":
    main()
