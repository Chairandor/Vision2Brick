"""Local scene names, suggested prompts and prepared input locations."""
import json
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
SCENES = [
    ("lion", "狮子壁画", "狮子浮雕与砖墙。当前三维候选会混入墙面，可结合高亮检查。",
     [("狮子浮雕", "a lion relief on a wall"), ("狮子雕像", "a lion sculpture"), ("墙壁", "a wall")]),
    ("jackjack", "JackJack · 早期版", "玩偶与地毯场景。玩偶候选覆盖头部、躯干和手臂，腿部不完整。",
     [("玩偶", "a toy doll"), ("娃娃", "a baby doll"), ("地毯", "a carpet")]),
    ("jackjack_dense", "JackJack · 密集版", "增加帧数的重建。建议先试 a baby doll；不同提示词的排名可能不同。",
     [("娃娃", "a baby doll"), ("玩偶", "a toy doll"), ("地毯", "a carpet")]),
    ("lounge", "Lounge · 室内场景", "室内休息区。椅子、单人沙发的候选覆盖较好。",
     [("椅子", "a chair"), ("沙发", "a sofa"), ("桌子", "a table")]),
    ("fountain", "Fountain · 喷泉", "石墙、水盆与水龙头。当前候选未完整分离喷泉，可查看各排名的三维高亮。",
     [("喷泉", "a fountain"), ("水槽", "a sink"), ("墙壁", "a wall")]),
    ("redwood", "Redwood · 椅子", "官方 RGB-D 重建样例。椅子的候选覆盖较完整。",
     [("椅子", "a chair"), ("桌子", "a table"), ("墙壁", "a wall")]),
]


def scene_catalog():
    entries = []
    for name, title, description, prompts in SCENES:
        manifest = json.loads((ROOT / "resources/custom_scenes" / name / "manifest.json").read_text())
        count = manifest["prepared_frames"]
        entries.append({"scene_id": name, "title": title, "description": description,
                        "kind": "CUSTOM RECONSTRUCTION", "frames": sorted({0, count // 2, count - 1}),
                        "prompts": [{"label": label, "query": query} for label, query in prompts],
                        "scene": Path(manifest["point_cloud"]),
                        "results": ROOT / "output/custom_scenes" / name})
    return entries
