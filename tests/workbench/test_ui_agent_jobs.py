from __future__ import annotations

import base64
import hashlib
import io
import json
import sys
import tempfile
import unittest
from pathlib import Path
from types import SimpleNamespace
from unittest import mock

from PIL import Image

import workbench.agents.assistant_relay as assistant_relay
import workbench.agents.ui_agent_jobs as ui_agent_jobs
import workbench.agents.ui_assistant as ui_assistant
import workbench.web.ui_revisions as ui_revisions
from workbench.web.pipeline_ui import ROOT, artifact_groups
from test_ui_six_view import write_six_view, sheet_bytes


class _Response:
    def __init__(self, payload: bytes) -> None:
        self.payload = payload

    def __enter__(self):
        return self

    def __exit__(self, *args):
        return False

    def read(self, size: int = -1) -> bytes:
        return self.payload if size < 0 else self.payload[:size]


class DefaultAssistantTests(unittest.TestCase):
    @mock.patch.dict("os.environ", {}, clear=True)
    @mock.patch.object(assistant_relay, "read_project_config", return_value={})
    def test_unconfigured_and_stage_default_to_gpt(self, _read_config) -> None:
        self.assertEqual(ui_assistant.direct_models(), {"gpt-5.6-sol": "GPT-5.6 Sol"})
        self.assertFalse(ui_assistant.available())
        request = dict(run_dir=None, mode="stage", value="input", message="Test",
                       history=[], dispatch=mock.Mock())
        with self.assertRaisesRegex(RuntimeError, "ASSISTANT_RELAY_BASE_URL"):
            ui_assistant.chat(**request)
        with mock.patch.dict("os.environ", {
            "ASSISTANT_RELAY_BASE_URL": "https://example.test/v1",
            "ASSISTANT_RELAY_API_KEY": "test-key",
        }), mock.patch.object(ui_assistant, "_relay", return_value={"content": "OK"}) as relay:
            self.assertTrue(ui_assistant.available())
            self.assertEqual(ui_assistant.chat(**request)["model"], "gpt-5.6-sol")
            self.assertEqual(relay.call_args.args[0], "gpt-5.6-sol")

    @mock.patch.dict("os.environ", {}, clear=True)
    def test_model_name_and_stage_follow_local_config_while_running(self) -> None:
        request = dict(run_dir=None, mode="stage", value="input", message="Test",
                       history=[], dispatch=mock.Mock())
        with tempfile.TemporaryDirectory(dir=ROOT) as directory:
            root = Path(directory)
            config = root / "config.local.json"
            with mock.patch.object(assistant_relay, "ROOT", root), \
                 mock.patch.object(assistant_relay, "_last_file_model", assistant_relay.DEFAULT_CHAT_MODEL), \
                 mock.patch.object(ui_assistant, "_relay", return_value={"content": "OK"}) as relay:
                config.write_text(json.dumps({"ASSISTANT_RELAY_MODEL": "gpt-6-sol"}), encoding="utf-8")
                self.assertEqual(ui_assistant.direct_models(), {"gpt-6-sol": "GPT-6 Sol"})
                config.write_text(json.dumps({"ASSISTANT_RELAY_MODEL": "gpt-6.2-sol"}), encoding="utf-8")
                self.assertEqual(ui_assistant.direct_models(), {"gpt-6.2-sol": "GPT-6.2 Sol"})
                self.assertEqual(ui_assistant.chat(**request)["model"], "gpt-6.2-sol")
                self.assertEqual(relay.call_args.args[0], "gpt-6.2-sol")
                config.write_text("{", encoding="utf-8")
                self.assertEqual(ui_assistant.direct_models(), {"gpt-6.2-sol": "GPT-6.2 Sol"})
                with mock.patch.dict("os.environ", {"ASSISTANT_RELAY_MODEL": ""}):
                    self.assertEqual(ui_assistant.direct_models(), ui_assistant.QWEN_MODELS)


@mock.patch.dict("os.environ", {"ASSISTANT_RELAY_MODEL": "", "ASSISTANT_IMAGE_RELAY_MODEL": ""})
class AssistantTests(unittest.TestCase):
    def test_image_output_size_follows_api_rounding(self) -> None:
        self.assertEqual(ui_agent_jobs._image_output_size((312, 312)), (512, 512))
        self.assertEqual(ui_agent_jobs._image_output_size((1033, 1032)), (1040, 1024))
        self.assertEqual(ui_agent_jobs._image_output_size((3000, 3000)), (2048, 2048))

    def test_image_edit_uses_native_dashscope_and_preserves_dimensions(self) -> None:
        with tempfile.TemporaryDirectory(dir=ROOT) as temporary:
            source = Path(temporary) / "foreground.png"
            image = Image.new("RGBA", (512, 512), (255, 100, 0, 0))
            image.putpixel((256, 256), (255, 100, 0, 255))
            image.save(source)
            generated = io.BytesIO()
            edited_image = Image.new("RGBA", (512, 512), (255, 120, 0, 0))
            edited_image.putpixel((256, 256), (255, 120, 0, 255))
            edited_image.save(generated, "PNG")
            calls = []

            def fake_open(request, timeout):
                calls.append(request)
                if len(calls) == 1:
                    body = json.loads(request.data)
                    self.assertIn("/multimodal-generation/generation", request.full_url)
                    self.assertEqual(body["input"]["messages"][0]["role"], "user")
                    return _Response(json.dumps({"output": {"choices": [{"message": {"content": [
                        {"image": "https://example.aliyuncs.com/generated.png"}
                    ]}}]}}).encode())
                return _Response(generated.getvalue())

            with mock.patch.object(ui_agent_jobs, "_safe_key", return_value="test"), \
                 mock.patch.object(ui_agent_jobs.urllib.request, "urlopen", side_effect=fake_open):
                result = ui_agent_jobs._image_edit(source, "不改变形状", "input/foreground.png")
            self.assertEqual(len(calls), 2)
            with Image.open(io.BytesIO(result)) as edited:
                self.assertEqual(edited.size, (512, 512))

    def test_small_image_is_sent_unchanged_and_result_returns_to_original_size(self) -> None:
        with tempfile.TemporaryDirectory(dir=ROOT) as temporary:
            source = Path(temporary) / "foreground.png"
            Image.new("RGBA", (312, 312), (255, 100, 0, 255)).save(source)
            generated = io.BytesIO()
            Image.new("RGBA", (512, 512), (255, 120, 0, 255)).save(generated, "PNG")
            calls = []

            def fake_open(request, timeout):
                calls.append(request)
                if len(calls) == 1:
                    body = json.loads(request.data)
                    self.assertEqual(body["parameters"]["size"], "512*512")
                    encoded = body["input"]["messages"][0]["content"][0]["image"].split(",", 1)[1]
                    with Image.open(io.BytesIO(base64.b64decode(encoded))) as sent:
                        self.assertEqual(sent.size, (312, 312))
                    return _Response(json.dumps({"output": {"choices": [{"message": {"content": [
                        {"image": "https://example.aliyuncs.com/generated.png"}
                    ]}}]}}).encode())
                return _Response(generated.getvalue())

            with mock.patch.object(ui_agent_jobs, "_safe_key", return_value="test"), \
                 mock.patch.object(ui_agent_jobs.urllib.request, "urlopen", side_effect=fake_open):
                result = ui_agent_jobs._image_edit(source, "去掉叶子", "input/foreground.png")
            self.assertEqual(len(calls), 2)
            with Image.open(io.BytesIO(result)) as edited:
                self.assertEqual(edited.size, (312, 312))

    def test_chat_tool_call_dispatches_once(self) -> None:
        with tempfile.TemporaryDirectory(dir=ROOT) as temporary:
            calls = []
            answer = {"tool_calls": [{"function": {
                "name": "run_lego_skill",
                "arguments": json.dumps({"skill": "analyze-lego-assembly"}),
            }}]}
            with (
                mock.patch.object(ui_assistant, "relay_model", return_value=""),
                mock.patch.object(ui_assistant, "_qwen", return_value=answer),
            ):
                result = ui_assistant.chat(
                    run_dir=Path(temporary), mode="stage", value="lego",
                    message="检查稳定性", history=[],
                    dispatch=lambda name, args: calls.append((name, args)) or {"id": "test"},
                )
            self.assertEqual(calls, [("run_lego_skill", {"skill": "analyze-lego-assembly"})])
            self.assertIn("报告或产物", result["answer"])

    def test_assistant_candidate_preserves_original(self) -> None:
        with tempfile.TemporaryDirectory(dir=ROOT) as temporary:
            root = Path(temporary)
            run = root / "run"
            original = run / "unitex" / "mv_rgb.png"
            write_six_view(run)
            original_bytes = original.read_bytes()
            result = ui_revisions.add_candidate(
                run, "unitex/mv_rgb.png", "assistant.png", sheet_bytes(), root,
                origin="assistant",
            )
            self.assertEqual(original.read_bytes(), original_bytes)
            with Image.open(result["candidate"]) as candidate:
                self.assertEqual(candidate.size, (96, 64))
            self.assertIsNone(ui_revisions.selected_pair(run, "unitex/mv_rgb.png", root)["choice"])

    def test_recolor_command_creates_pair_for_verified_card(self) -> None:
        with tempfile.TemporaryDirectory(dir=ROOT) as temporary:
            run = Path(temporary).resolve()
            relative = "lego-8/model.mpd"
            model = run / relative
            model.parent.mkdir()
            original = b"1 4 0 0 0 1 0 0 0 1 0 0 0 1 3005.dat\n"
            changed = original.replace(b"1 4 ", b"1 14 ", 1)
            model.write_bytes(original)
            (model.parent / ".preview-state.json").write_text(json.dumps({
                "version": 1, "token": "0" * 32, "state": "verified", "brick_count": 1,
            }), encoding="utf-8")
            reference = run / "input" / "foreground.png"
            reference.parent.mkdir()
            Image.new("RGB", (32, 32), "yellow").save(reference)
            manager = ui_agent_jobs.AgentJobManager(ROOT, ROOT / "legolization.exe", ROOT, ROOT)
            answer = {"tool_calls": [{"function": {"name": "recolor_lego", "arguments": json.dumps({
                "instruction": "修复局部杂色", "studs": 8,
            })}}]}

            def review(path, image, library, out, *, instruction):
                self.assertEqual((path, image, instruction), (model, reference, "修复局部杂色"))
                out.mkdir(parents=True)
                (out / "candidate.mpd").write_bytes(changed)
                return {"source_sha256": hashlib.sha256(original).hexdigest(), "changes": [{"piece": 1}]}

            def run_inline(*, target, args, daemon):
                return SimpleNamespace(start=lambda: target(*args))

            with (
                mock.patch.object(ui_assistant, "relay_model", return_value="gpt-test"),
                mock.patch.object(ui_assistant, "_relay", return_value=answer) as relay,
                mock.patch.dict(sys.modules, {"workbench.lego.recolor": SimpleNamespace(review_recolor=review)}),
                mock.patch.object(ui_agent_jobs.threading, "Thread", side_effect=run_inline),
            ):
                result = ui_assistant.chat(
                    run_dir=run, mode="stage", value="lego", message="帮我修掉 8 studs 的杂色",
                    history=[], dispatch=lambda name, args: manager.submit(run, name, args),
                )
            self.assertIn("recolor_lego", [tool["function"]["name"] for tool in relay.call_args.args[2]])
            self.assertEqual(result["job"]["state"], "complete", result["job"])
            group = next(item for item in artifact_groups(run) if item["relative"] == relative)
            self.assertIsNone(group["choice"])
            self.assertEqual(group["original"]["lego_validation"], "verified")
            self.assertNotIn("lego_validation", group["candidate"])
            candidate = Path(result["job"]["result_path"])
            self.assertEqual(candidate.read_bytes(), changed)
            ui_revisions.choose(run, relative, "candidate", ROOT)
            self.assertEqual(ui_revisions.available_artifact(run, relative, ROOT, adopted=True), candidate)
            self.assertEqual(model.read_bytes(), original)

    def test_new_lego_job_stays_in_isolated_path_and_can_be_analyzed(self) -> None:
        with tempfile.TemporaryDirectory(dir=ROOT) as temporary:
            root = Path(temporary)
            run = root / "run"
            model = run / 'ui_assistant' / "jobs" / "20261023-120000-abcdef01" / "bundle" / "model" / "model.mpd"
            model.parent.mkdir(parents=True)
            model.write_text("0 FILE model.mpd", encoding="utf-8")
            (model.parents[2] / "request.json").write_text(
                json.dumps({"skill": "legolize-model", "studs": 16,
                            "source_relative": "lego-16/model.mpd"}), encoding="utf-8",
            )
            manager = ui_agent_jobs.AgentJobManager(root, root / "legolization.exe", root, root)
            self.assertEqual(manager._lego_model(run, 16)[0], model)
            self.assertEqual(ui_revisions.stage_for(model.relative_to(run).as_posix()), "lego")
            self.assertFalse((run / "lego-16" / "model.mpd").exists())
            second = run / "lego-8" / "model.mpd"
            second.parent.mkdir()
            second.write_text("0 FILE model.mpd", encoding="utf-8")
            with self.assertRaisesRegex(ValueError, "多个 LEGO 模型"):
                manager._lego_model(run, None)


if __name__ == "__main__":
    unittest.main()
