"""HTTP contract checks that do not need GPU access or model downloads."""
from pathlib import Path

import pytest

from web_demo.server import SceneCollection, create_app, encode_prompt


class FakeEngine:
    scene_path = Path("resources/scene_example/scene_example.ply")
    results = Path("output/demo")

    def metadata(self):
        return {"device": "test", "num_points": 2}

    def scene_preview(self):
        return {"positions": [[0, 0, 0], [1, 1, 1]], "colors": [[0, 0, 0], [255, 255, 255]]}

    def query(self, prompt, top_k):
        return {"query": prompt, "matches": [{"instance_id": 1}][:top_k]}

    def instance_preview(self, instance_id):
        if instance_id != 1:
            raise KeyError(instance_id)
        return {"instance_id": 1, "positions": [[1, 1, 1]]}

    def instance_ply(self, instance_id):
        if instance_id != 1:
            raise KeyError(instance_id)
        return b"ply\nformat binary_little_endian 1.0\nelement vertex 0\nend_header\n"


@pytest.fixture
def client():
    app = create_app(FakeEngine())
    app.config["TESTING"] = True
    return app.test_client()


@pytest.mark.parametrize("payload", [None, [], {}, {"query": " "}, {"query": 1},
    {"query": "x" * 257}, {"query": "chair", "top_k": True},
    {"query": "chair", "top_k": 0}, {"query": "chair", "top_k": 11},
    {"query": "chair", "top_k": "3"}])
def test_invalid_queries_do_not_reach_inference(client, payload):
    assert client.post("/api/query", json=payload).status_code == 400


def test_cross_origin_queries_are_rejected(client):
    response = client.post("/api/query", json={"query": "chair"}, headers={"Origin": "https://example.org"})
    assert response.status_code == 403


def test_query_and_preview_contract(client):
    assert client.get("/api/health").json["status"] == "ready"
    assert len(client.get("/api/scene").json["positions"]) == 2
    response = client.post("/api/query", json={"query": "  chair  ", "top_k": 1})
    assert response.json == {"query": "chair", "matches": [{"instance_id": 1}]}
    assert client.get("/api/instances/1/preview").json["instance_id"] == 1
    assert client.get("/api/instances/999/preview").status_code == 404


def test_instance_download_and_file_boundaries(client):
    response = client.get("/api/instances/1/download.ply")
    assert response.data.startswith(b"ply\n")
    assert "attachment" in response.headers["Content-Disposition"]
    assert client.get("/api/instances/999/download.ply").status_code == 404
    assert client.get("/api/crops/../../AGENTS.md").status_code == 404
    assert client.get("/api/crops/AGENTS.md").status_code == 404


def test_ui_and_local_plotly(client):
    assert "场景探索" in client.get("/").get_data(as_text=True)
    assert client.get("/static/app.js").status_code == 200
    assert client.get("/static/style.css").status_code == 200
    assert client.get("/static/plotly.min.js").mimetype == "application/javascript"


def test_supported_chinese_and_untranslated_prompts():
    assert encode_prompt("椅子") == ("a chair", True)
    assert encode_prompt("一把棕色的椅子") == ("a brown chair", True)
    assert encode_prompt("a dining table") == ("a dining table", False)
    assert encode_prompt("厨房里的红色椅子") == ("厨房里的红色椅子", False)
    assert encode_prompt("玩偶") == ("a toy doll", True)
    assert encode_prompt("娃娃") == ("a baby doll", True)
    assert encode_prompt("狮子浮雕") == ("a lion relief on a wall", True)


def test_scene_requests_remain_isolated(tmp_path):
    class NamedEngine(FakeEngine):
        def __init__(self, name):
            self.scene_id = name
            self.scene_path = tmp_path / name / "cloud.ply"
            self.results = tmp_path / name / "output"
            (self.scene_path.parent / "color").mkdir(parents=True)
            (self.results / "crops").mkdir(parents=True)
            (self.scene_path.parent / "color/0.jpg").write_bytes(name.encode())
            (self.results / "crops/crop1_0_0.png").write_bytes(name.encode())

        def query(self, prompt, top_k):
            return {"scene_id": self.scene_id, "query": prompt, "matches": [{"instance_id": 1}]}

        def instance_ply(self, instance_id):
            return self.scene_id.encode()

    app = create_app(SceneCollection({name: NamedEngine(name) for name in ["lion", "jackjack"]}, "jackjack"))
    client = app.test_client()
    assert client.get("/api/scenes").json["default_scene"] == "jackjack"
    assert [s["scene_id"] for s in client.get("/api/scenes").json["scenes"]] == ["lion", "jackjack"]
    for name in ["lion", "jackjack", "lion"]:
        assert client.post("/api/query", json={"query": "a toy doll", "scene_id": name}).json["scene_id"] == name
        for path in ["frames/0.jpg", "crops/crop1_0_0.png", "instances/1/download.ply"]:
            assert client.get(f"/api/{path}?scene={name}").data == name.encode()
    # The default remains stable after another tab queries a different scene.
    assert client.post("/api/query", json={"query": "chair"}).json["scene_id"] == "jackjack"
    for path in ["health", "scene", "frames/0.jpg", "crops/crop1_0_0.png", "instances/1/preview", "instances/1/download.ply"]:
        assert client.get(f"/api/{path}?scene=unknown").status_code == 404
    assert client.post("/api/query", json={"query": "chair", "scene_id": "unknown"}).status_code == 404
    assert client.post("/api/query", json={"query": "chair", "scene_id": []}).status_code == 400
