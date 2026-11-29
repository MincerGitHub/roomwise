"""Complete room-goal clauses, translated without guessing a displacement."""
from copy import deepcopy
import re

from .room_goals import evaluate_room_goals, existing_center_clearance
from .schemas import Scene


def interpret_room_goal(scene, text, selected_id=None):
    from .commands import ALIASES, _references
    value = text.strip().rstrip("。！!？?")
    value = re.sub(r"^(?:你自己决定|你来决定|你看着安排)[，,\s]*(?:总之)?", "", value).strip()
    value = re.sub(r"^(?:我想要|我想|我希望|希望|请帮我|帮我|请)", "", value)
    goal = None
    if re.fullmatch(r"(?:把|让)?(?:房间|屋子|卧室)?(?:的)?(?:中间|中央|中心)(?:的)?(?:空间|空地)?(?:留出|留|腾出|腾|空出|扩大)(?:空间|空地)?(?:更?大|宽敞|宽|多)(?:一?点|一些)?", value):
        clearance = round(max(1., existing_center_clearance(scene) + .4), 1)
        current = next((g for g in scene.get("roomGoals", []) if g["kind"] == "open_center"), None)
        if current:
            clearance = round(max(clearance, current.get("clearance", 1.) + .2), 1)
        goal = {"kind": "open_center", "clearance": clearance}
    elif re.fullmatch(r"(?:(?:门|房门)(?:正对|前方|前面|前)|正对(?:房)?门)(?:的)?(?:空间|区域|通道)?(?:不要有|不要放|不放|不摆|不能有|没有|别放)(?:任何)?家具", value):
        if not scene["room"].get("door"):
            return {"action": "clarify", "message": "请先设置房门位置，才能核对正对门的通道。"}
        goal = {"kind": "clear_door", "clearance": 1.}
    else:
        moved = re.fullmatch(r"(?:把|将|让)?(?P<subject>[^，,;；。]+?)(?:移到|挪到|搬到|放到|放在|摆到|摆在)(?:房间|屋子|卧室)?(?:的)?(?:中间|中央|中心)(?:去)?"
                            r"(?:[，,](?:如果|要是)(?:被)?(?:某个|其他|别的)?家具挡住(?:了)?[，,](?:就)?把(?:那个|挡路的|挡住的)家具(?:移开|挪开))?", value)
        if moved:
            subjects = _references(moved["subject"], scene["items"], selected_id)
            if len(subjects) != 1:
                return {"action": "clarify", "message": "请明确要居中的是哪件家具；本次没有修改。"}
            item = subjects[0]
            names = {item["id"], item["label"], *ALIASES.get(item["category"], [])}
            if moved["subject"].strip() not in names:
                return None
            if item.get("locked"):
                return {"action": "clarify", "message": f"{item['label']}已锁定，请先明确解锁，再进行居中布局。"}
            goal = {"kind": "center_item", "itemId": item["id"], "clearance": 1.}
    if goal is None:
        return None
    proposed = deepcopy(scene)
    goals = [g for g in proposed.get("roomGoals", []) if g["kind"] != goal["kind"]]
    if goal["kind"] in {"center_item", "open_center"} and any(g["kind"] in {"center_item", "open_center"} for g in goals):
        return {"action": "clarify", "message": "家具居中与中间留空要求相冲突，请先移除之前的房间目标。"}
    proposed["roomGoals"] = [*goals, goal]
    try:
        Scene.model_validate(proposed)
    except ValueError:
        return {"action": "clarify", "message": "当前家具或房门设置不支持这个空间目标，本次未修改。"}
    check = next(c for c in evaluate_room_goals(proposed) if c["kind"] == goal["kind"])
    return {"baseVersion": scene.get("version", 0), "action": "generate", "scene": proposed,
            "parser": "room_goal_constraints",
            "message": "已识别：" + check["message"] + "将自动选择并调整需要让位的未锁定家具，全部家具和尺寸保留；请预览通过检查的候选后再应用。"}
