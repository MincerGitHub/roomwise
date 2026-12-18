"""Replay synthetic Chinese furniture edits without a database or network calls.

Run from the app directory with python backend/scripts/evaluate_edit_commands.py.
The report covers command handling and state, excluding layout generation.
"""

from copy import deepcopy
from pathlib import Path
import json
import sys

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from roomwise.commands import apply_command
from roomwise.schemas import Scene

names = {"bed": "双人床", "wardrobe": "衣柜", "desk": "书桌", "chair": "椅子"}


# A fixed rectangular diagnostic scene, with one window and two similar nightstands.
def fixture():
    furniture = [
        ("bed", "双人床", "double_bed", 1.50, 2.0, 0.62),
        ("nightstand-left", "合成床头柜 A", "nightstand", 0.46, 0.42, 0.52),
        ("nightstand-right", "合成床头柜 B", "nightstand", 0.46, 0.42, 0.52),
        ("wardrobe", "衣柜", "wardrobe", 1.50, 0.62, 2.1),
        ("desk", "书桌", "desk", 1.20, 0.60, 0.75),
        ("chair", "椅子", "chair", 0.46, 0.46, 0.88),
    ]
    s = dict(
        id="offline-edits",
        name="离线指令测试",
        items=[
            dict(id=k, label=label, category=category, width=w, depth=d, height=h)
            for k, label, category, w, d, h in furniture
        ],
    )
    s["room"] = dict(
        width=6.0,
        depth=5.0,
        height=2.7,
        windows=[dict(id="w", wall="north", width=1.4, offset=1.0)],
    )
    s["preferences"] = []
    for i, (x, z) in zip(
        s["items"],
        [(1.65, 1.25), (0.45, 0.45), (2.85, 0.45), (4.8, 0.45), (4.6, 4.4), (4.6, 3.5)],
    ):
        i.update(
            x=x,
            z=z,
            rotation=0,
            locked=False,
            keep=False,
            label=names.get(i["id"], i["label"]),
        )
    return Scene.model_validate(s).model_dump()


# One operation per input, plus absent objects and ambiguous targets.
templates = [
    ("锁定{}", "lock", 1),
    ("{}不要动", "lock", 1),
    ("请让{}保持原位", "lock", 1),
    ("{}别挪位置", "lock", 1),
    ("解锁{}", "lock", 0),
    ("允许移动{}", "lock", 0),
    ("{}位置可以变", "lock", 0),
    ("保留{}", "keep", 1),
    ("{}不能替换", "keep", 1),
    ("{}留着", "keep", 1),
    ("{}向左移动10厘米", "x", -0.1),
    ("{}向右挪动20cm", "x", 0.2),
    ("把{}向前挪0.15米", "z", -0.15),
    ("{}向后移动0.1m", "z", 0.1),
    ("{}往右挪十厘米", "x", 0.1),
    ("{}左移10厘米", "x", -0.1),
    ("{}旋转90度", "turn", 90),
    ("{}转动180°", "turn", 180),
    ("{}转-90度", "turn", -90),
    ("把{}转半圈", "turn", 180),
    ("{}靠窗", "near_window", 1),
    ("{}尽量靠近窗", "near_window", 0),
    ("{}放窗边", "near_window", 1),
    ("{}靠墙", "near_wall", 1),
    ("{}尽量贴墙", "near_wall", 0),
    ("{}面朝窗户", "face_window", 1),
    ("只移动{}", "only", 1),
    ("仅调整{}，其他家具不动", "only", 1),
    ("{}向右挪动10厘米", "blocked", 1),
    ("不要旋转{}", "refuse", 1),
]
single = [(t.format(v), k, op, x) for k, v in names.items() for t, op, x in templates]
single += [
    (s, "", "refuse", 1)
    for s in [
        "锁定床头柜",
        "床头柜向右挪10厘米",
        "把床头柜转90度",
        "保留床头柜",
        "锁定冰箱",
        "解锁沙发",
        "台灯靠窗",
        "茶几向左移动10厘米",
    ]
]
seq = []
keys = list(names)
for i, k in enumerate(keys):
    a = names[k]
    bkey = keys[(i + 1) % 4]
    b = names[bkey]
    seq.extend(
        [
            [
                (f"锁定{a}", k, "lock", 1),
                (f"{b}向左移动10厘米", bkey, "x", -0.1),
                (f"{a}旋转90度", k, "blocked", 1),
                (f"解锁{a}", k, "lock", 0),
                (f"{a}旋转90度", k, "turn", 90),
            ],
            [
                (f"保留{a}", k, "keep", 1),
                (f"{b}靠窗", bkey, "near_window", 1),
                (f"{a}贴墙", k, "near_wall", 1),
                (f"锁定{b}", bkey, "lock", 1),
                (f"{a}向前移动10厘米", k, "z", -0.1),
            ],
            [
                (f"只调整{a}", k, "only", 1),
                (f"{a}向右移动10cm", k, "x", 0.1),
                (f"{b}向左移动10厘米", bkey, "blocked", 1),
                (f"解锁{b}", bkey, "lock", 0),
                (f"{b}向左移动10厘米", bkey, "x", -0.1),
            ],
            [
                (f"{a}向左挪0.2米", k, "x", -0.2),
                (f"{a}转动90度", k, "turn", 90),
                (f"{a}向右挪20厘米", k, "x", 0.2),
                (f"{a}旋转-90度", k, "turn", -90),
                (f"保留{b}", bkey, "keep", 1),
            ],
            [
                (f"{a}尽量靠窗", k, "near_window", 0),
                (f"保留{b}", bkey, "keep", 1),
                (f"{b}靠墙", bkey, "near_wall", 1),
                (f"{a}面朝窗户", k, "face_window", 1),
                (f"{a}锁定", k, "lock", 1),
            ],
        ]
    )
assert len(set(v[0] for v in single)) == len(single) == 128 and len(seq) == 20


def items(scene):
    return {item["id"]: item for item in scene["items"]}


def score(cmd, s, expected, goals, n, r):
    text, k, op, x = cmd
    reply = apply_command(deepcopy(s), text)
    nxt = reply.get("scene") or s
    targets = items(expected)
    action = "edit"
    if op == "lock":
        targets[k]["locked"] = bool(x)
    elif op == "keep":
        targets[k]["keep"] = True
    elif op == "turn":
        targets[k]["rotation"] = (targets[k]["rotation"] + x) % 360
    elif op in ("x", "z"):
        targets[k][op] += x
    elif op == "only":
        action = "generate"
        for j in targets:
            targets[j]["locked"] = j != k
    elif op in ("blocked", "refuse"):
        action = "refuse"
    else:
        action = "generate"
        goals.add((k, op, bool(x), "w" if op != "near_wall" else None))
    actual = reply["action"]
    act = (
        actual == action
        if action != "refuse"
        else actual in ("clarify", "unsupported") and nxt == s
    )
    got = {
        (p["itemId"], p["kind"], p["required"], p.get("targetId"))
        for p in nxt.get("preferences", [])
    }
    same = items(nxt) == targets and {
        k: v for k, v in nxt.items() if k not in ("preferences", "items")
    } == {k: v for k, v in expected.items() if k not in ("preferences", "items")}
    passed = (
        act and same and goals == got and len(got) == len(nxt.get("preferences", []))
    )
    return nxt, dict(
        group=n,
        step=r,
        text=text,
        op=op,
        desired=action,
        actual=actual,
        itemsOK=int(same),
        preferencesOK=int(goals == got),
        passed=int(passed),
        message=reply["message"][:90],
    )


def evaluate():
    s = fixture()
    sr = []
    mr = []

    for i, c in enumerate(single):
        a = deepcopy(s)
        if (c[2] == "lock" and not c[3]) or c[2] == "blocked":
            items(a)[c[1]]["locked"] = True
        sr.append(score(c, a, deepcopy(a), set(), i + 1, 1)[1])
    for i, sq in enumerate(seq):
        a = deepcopy(s)
        ref = deepcopy(s)
        goals = set()
        for r, c in enumerate(sq, 1):
            a, d = score(c, a, ref, goals, i + 1, r)
            mr.append(d)

    out = dict(
        single=sum(x["passed"] for x in sr),
        steps=sum(x["passed"] for x in mr),
        chains=sum(
            all(x["passed"] for x in mr if x["group"] == n) for n in range(1, 21)
        ),
        byAction={
            k: [
                sum(x["passed"] for x in sr if x["desired"] == k),
                sum(x["desired"] == k for x in sr),
            ]
            for k in ("edit", "generate", "refuse")
        },
    )
    out["singleCount"] = len(sr)
    out["stepCount"] = len(mr)
    out["chainCount"] = len(seq)
    out["failures"] = [
        dict(test=kind, **x)
        for kind, logs in [("single", sr), ("multi", mr)]
        for x in logs
        if not x["passed"]
    ]
    return out


if __name__ == "__main__":
    print(json.dumps(evaluate(), ensure_ascii=False, indent=2))
