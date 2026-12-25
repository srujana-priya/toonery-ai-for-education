"""Strict validation for declarative Gemini video-plan proposals.

This module validates data only. In particular, CODE.lines is retained as
literal display text and is never interpreted or executed.
"""
from __future__ import annotations

import copy
import json
import math
import re
from typing import Any

from backend.utils.ids import generate_video_plan_id, generate_video_scene_id
from backend.video.render_profiles import (
    DEFAULT_PACING_PRESET,
    DEFAULT_RENDER_STYLE,
    PACING_PRESETS,
    RENDER_PROFILES,
)


class SceneValidationError(ValueError):
    """A plan validation failure with safe, location-aware diagnostics."""

    def __init__(self, errors: list[dict[str, Any]]):
        self.errors = errors
        super().__init__("Video plan failed validation")


_PRIMITIVE_TYPES = frozenset({
    "TEXT", "CODE", "ARRAY", "NODE", "LINKED_LIST", "STACK", "QUEUE",
    "TREE", "GRAPH", "TABLE", "NUMBER_LINE", "FLOWCHART", "VARIABLE",
    "POINTER", "ARROW", "HIGHLIGHT", "COMPARISON", "TRANSFORMATION",
    "LOOP", "MEMORY_BLOCK",
})
_PRIMITIVE_KEYS = {"type", "id", "data", "target", "position", "style", "animation", "duration"}
_COLOR_PATTERN = re.compile(r"^#[0-9A-Fa-f]{6}$")
_SCALAR_TYPES = (str, int, float, bool, type(None))


def _validate_stack_action(collector: _Collector, operation: dict[str, Any], live: dict[str, dict[str, Any]],
                           *, scene: int, operation_index: int, field: str) -> None:
    """Validate an explicit, state-checked stack push or pop."""
    keys = {"operation", "id", "action", "before_items", "item", "after_items"}
    if not collector.require_object(operation, keys, field, scene=scene, operation=operation_index):
        return
    visual_id = operation["id"]
    current = _validate_ref(collector, visual_id, live, scene=scene, operation=operation_index,
                            field=f"{field}.id")
    if current is None:
        return
    if current.get("type") != "STACK":
        collector.add("STACK_ACTION requires a live STACK primitive", scene=scene,
                      operation=operation_index, field=f"{field}.id")
        return
    before = operation["before_items"]
    after = operation["after_items"]
    item = operation["item"]
    valid_stack_scalar = lambda value: (
        _validate_scalar(value) and (not isinstance(value, str) or bool(value.strip()))
    )
    if not isinstance(before, list) or not all(valid_stack_scalar(value) for value in before):
        collector.add("before_items must be an array of finite JSON scalars", scene=scene,
                      operation=operation_index, field=f"{field}.before_items")
        return
    if not isinstance(after, list) or not all(valid_stack_scalar(value) for value in after):
        collector.add("after_items must be an array of finite JSON scalars", scene=scene,
                      operation=operation_index, field=f"{field}.after_items")
        return
    if not valid_stack_scalar(item):
        collector.add("item must be a finite JSON scalar", scene=scene,
                      operation=operation_index, field=f"{field}.item")
        return
    actual = current["data"]["items"]
    if before != actual:
        collector.add("before_items must equal the live stack state", scene=scene,
                      operation=operation_index, field=f"{field}.before_items")
        return
    if operation["action"] == "PUSH":
        expected = [*before, item]
    elif operation["action"] == "POP":
        if not before:
            collector.add("POP is invalid for an empty stack", scene=scene,
                          operation=operation_index, field=f"{field}.action")
            return
        if before[-1] != item:
            collector.add("POP item must equal the current top item", scene=scene,
                          operation=operation_index, field=f"{field}.item")
            return
        expected = before[:-1]
    else:
        collector.add("action must be PUSH or POP", scene=scene,
                      operation=operation_index, field=f"{field}.action")
        return
    if after != expected:
        collector.add("after_items does not match the declared stack action", scene=scene,
                      operation=operation_index, field=f"{field}.after_items")
        return
    live[visual_id]["data"]["items"] = copy.deepcopy(after)


class _Collector:
    def __init__(self) -> None:
        self.errors: list[dict[str, Any]] = []

    def add(self, message: str, *, scene: int | None = None,
            operation: int | None = None, field: str | None = None) -> None:
        item: dict[str, Any] = {"message": message}
        if scene is not None:
            item["scene_index"] = scene
        if operation is not None:
            item["operation_index"] = operation
        if field is not None:
            item["field"] = field
        self.errors.append(item)

    def require_object(self, value: Any, keys: set[str], path: str, *, scene: int | None = None,
                       operation: int | None = None, exact: bool = True) -> bool:
        if not isinstance(value, dict):
            self.add("must be an object", scene=scene, operation=operation, field=path)
            return False
        actual = set(value)
        missing = keys - actual
        extra = actual - keys
        if missing:
            self.add("missing required field(s): " + ", ".join(sorted(map(str, missing))), scene=scene,
                     operation=operation, field=path)
        if exact and extra:
            self.add("unsupported field(s): " + ", ".join(sorted(map(str, extra))), scene=scene,
                     operation=operation, field=path)
        return not missing and (not exact or not extra)


def _finite_number(value: Any) -> bool:
    if isinstance(value, bool) or not isinstance(value, (int, float)):
        return False
    return isinstance(value, int) or math.isfinite(value)


def _json_value(value: Any) -> bool:
    try:
        json.dumps(value, allow_nan=False)
    except (TypeError, ValueError, OverflowError, RecursionError):
        return False
    return True


def _nonempty_string(value: Any) -> bool:
    return isinstance(value, str) and bool(value.strip())


def _validate_strings(value: Any) -> bool:
    """Enforce the contract's non-empty-string rule recursively."""
    if isinstance(value, str):
        return bool(value.strip())
    if isinstance(value, list):
        return all(_validate_strings(item) for item in value)
    if isinstance(value, dict):
        return all(_validate_strings(item) for item in value.values())
    return True


def _validate_scalar(value: Any) -> bool:
    return isinstance(value, _SCALAR_TYPES) and (not isinstance(value, float) or math.isfinite(value))


def _validate_data(collector: _Collector, primitive_type: str, data: Any, *, scene: int,
                   operation: int, field: str) -> bool:
    schemas: dict[str, set[str]] = {
        "TEXT": {"text"}, "CODE": {"lines"}, "ARRAY": {"items"}, "NODE": {"label"},
        "LINKED_LIST": {"items"}, "STACK": {"items"}, "QUEUE": {"items"},
        "TREE": {"root_id", "nodes"}, "GRAPH": {"directed", "nodes", "edges"},
        "TABLE": {"columns", "rows"}, "NUMBER_LINE": {"minimum", "maximum", "step", "markers"},
        "FLOWCHART": {"nodes", "edges"}, "VARIABLE": {"name", "value"},
        "POINTER": {"label"}, "ARROW": {"label"}, "HIGHLIGHT": {"label"},
        "COMPARISON": {"left_label", "right_label"}, "TRANSFORMATION": {"before", "after"},
        "LOOP": {"variable", "start", "stop", "step"}, "MEMORY_BLOCK": {"address", "value"},
    }
    if not collector.require_object(data, schemas[primitive_type], field, scene=scene, operation=operation):
        return False

    def fail(path: str, message: str) -> None:
        collector.add(message, scene=scene, operation=operation, field=f"{field}.{path}")

    def string(name: str, value: Any, allow_null: bool = False) -> bool:
        if allow_null and value is None:
            return True
        if not _nonempty_string(value):
            fail(name, "must be a non-empty string" + (" or null" if allow_null else ""))
            return False
        return True

    def scalar(name: str, value: Any) -> bool:
        if not _validate_scalar(value):
            fail(name, "must be a finite JSON scalar")
            return False
        if isinstance(value, str) and not value.strip():
            fail(name, "string values must be non-empty after trimming")
            return False
        return True

    def string_list(name: str, value: Any, *, nonempty: bool = False) -> bool:
        if not isinstance(value, list) or (nonempty and not value) or not all(_nonempty_string(item) for item in value):
            fail(name, "must be " + ("a non-empty" if nonempty else "an") + " array of non-empty strings")
            return False
        return True

    if primitive_type in {"TEXT", "NODE", "POINTER", "COMPARISON", "TRANSFORMATION", "MEMORY_BLOCK"}:
        for key, val in data.items():
            if key == "value":
                scalar(key, val)
            elif key == "label" and primitive_type in {"POINTER"}:
                string(key, val)
            else:
                string(key, val)
    elif primitive_type == "CODE":
        string_list("lines", data["lines"], nonempty=True)
        # Deliberately do not classify or interpret these literal display strings.
    elif primitive_type in {"ARRAY", "LINKED_LIST", "STACK", "QUEUE"}:
        values = data["items"]
        if not isinstance(values, list):
            fail("items", "must be an array")
        else:
            for index, value in enumerate(values):
                scalar(f"items[{index}]", value)
    elif primitive_type == "TREE":
        string("root_id", data["root_id"])
        nodes = data["nodes"]
        if not isinstance(nodes, list) or not nodes:
            fail("nodes", "must be a non-empty array")
        else:
            node_ids: set[str] = set()
            roots: list[str] = []
            parents: dict[str, str] = {}
            occupied_sides: set[tuple[str, str]] = set()
            for index, node in enumerate(nodes):
                path = f"nodes[{index}]"
                if not collector.require_object(node, {"node_id", "label", "parent_id", "side"},
                                               f"{field}.{path}", scene=scene, operation=operation):
                    continue
                nid, label, parent, side = node["node_id"], node["label"], node["parent_id"], node["side"]
                if not _nonempty_string(nid): fail(f"{path}.node_id", "must be a non-empty string")
                elif nid in node_ids: fail(f"{path}.node_id", "must be unique within the tree")
                else: node_ids.add(nid)
                string(f"{path}.label", label)
                if parent is None:
                    roots.append(nid if isinstance(nid, str) else "")
                    if side is not None: fail(f"{path}.side", "root side must be null")
                else:
                    string(f"{path}.parent_id", parent)
                    if not isinstance(side, str) or side not in {"LEFT", "RIGHT"}: fail(f"{path}.side", "must be LEFT, RIGHT, or null for the root")
                    if isinstance(parent, str) and isinstance(side, str):
                        pair = (parent, side)
                        if pair in occupied_sides: fail(f"{path}.side", "parent may have at most one child per side")
                        occupied_sides.add(pair)
                    if isinstance(nid, str) and isinstance(parent, str): parents[nid] = parent
            if len(roots) != 1 or roots[0] != data["root_id"]:
                fail("root_id", "must identify the single root node")
            for nid, parent in parents.items():
                if parent not in node_ids: fail("nodes", "parent reference does not exist")
                visited: set[str] = set()
                current = nid
                while current in parents:
                    if current in visited:
                        fail("nodes", "tree must not contain cycles")
                        break
                    visited.add(current)
                    current = parents[current]
                if current not in roots:
                    fail("nodes", "tree nodes must be connected to the root")
    elif primitive_type == "GRAPH":
        if not isinstance(data["directed"], bool): fail("directed", "must be a boolean")
        nodes = data["nodes"]
        node_ids: set[str] = set()
        if not isinstance(nodes, list) or not nodes:
            fail("nodes", "must be a non-empty array")
        else:
            for index, node in enumerate(nodes):
                path = f"nodes[{index}]"
                if not collector.require_object(node, {"node_id", "label"}, f"{field}.{path}", scene=scene, operation=operation):
                    continue
                string(f"{path}.node_id", node["node_id"])
                string(f"{path}.label", node["label"])
                if isinstance(node["node_id"], str):
                    if node["node_id"] in node_ids: fail(f"{path}.node_id", "must be unique within the graph")
                    node_ids.add(node["node_id"])
        edges = data["edges"]
        if not isinstance(edges, list): fail("edges", "must be an array")
        else:
            for index, edge in enumerate(edges):
                path = f"edges[{index}]"
                if not collector.require_object(edge, {"from", "to", "label"}, f"{field}.{path}", scene=scene, operation=operation):
                    continue
                string(f"{path}.from", edge["from"])
                string(f"{path}.to", edge["to"])
                string(f"{path}.label", edge["label"], allow_null=True)
                if not isinstance(edge["from"], str) or not isinstance(edge["to"], str) or edge["from"] not in node_ids or edge["to"] not in node_ids:
                    fail(path, "edge endpoints must reference existing graph nodes")
    elif primitive_type == "TABLE":
        columns = data["columns"]
        rows = data["rows"]
        string_list("columns", columns, nonempty=True)
        if not isinstance(rows, list): fail("rows", "must be an array")
        else:
            for index, row in enumerate(rows):
                if not isinstance(row, list) or len(row) != (len(columns) if isinstance(columns, list) else -1):
                    fail(f"rows[{index}]", "must be an array with exactly the column count")
                    continue
                for cell_index, cell in enumerate(row): string(f"rows[{index}][{cell_index}]", cell)
    elif primitive_type == "NUMBER_LINE":
        minimum, maximum, step = data["minimum"], data["maximum"], data["step"]
        for key, val in (("minimum", minimum), ("maximum", maximum), ("step", step)):
            if not _finite_number(val): fail(key, "must be a finite number")
        if _finite_number(minimum) and _finite_number(maximum) and minimum >= maximum: fail("minimum", "must be less than maximum")
        if not _finite_number(step) or step <= 0: fail("step", "must be a finite positive number")
        elif _finite_number(minimum) and _finite_number(maximum) and minimum < maximum:
            try:
                tick_ratio = (maximum - minimum) / step
            except OverflowError:
                tick_ratio = math.inf
            if not math.isfinite(tick_ratio) or math.floor(tick_ratio + 1e-12) + 1 > 100:
                fail("step", "generated ticks must not exceed 100")
        markers = data["markers"]
        if not isinstance(markers, list): fail("markers", "must be an array")
        else:
            for index, marker in enumerate(markers):
                path = f"markers[{index}]"
                if not collector.require_object(marker, {"value", "label"}, f"{field}.{path}", scene=scene, operation=operation): continue
                value = marker["value"]
                if not _finite_number(value): fail(f"{path}.value", "must be a finite number")
                elif _finite_number(minimum) and _finite_number(maximum) and not minimum <= value <= maximum: fail(f"{path}.value", "must be within the number-line bounds")
                string(f"{path}.label", marker["label"])
    elif primitive_type == "FLOWCHART":
        nodes, edges = data["nodes"], data["edges"]
        node_ids: set[str] = set()
        if not isinstance(nodes, list) or not nodes: fail("nodes", "must be a non-empty array")
        else:
            for index, node in enumerate(nodes):
                path = f"nodes[{index}]"
                if not collector.require_object(node, {"node_id", "label", "shape"}, f"{field}.{path}", scene=scene, operation=operation): continue
                string(f"{path}.node_id", node["node_id"])
                string(f"{path}.label", node["label"])
                if not isinstance(node["shape"], str) or node["shape"] not in {"START", "PROCESS", "DECISION", "END"}: fail(f"{path}.shape", "unsupported flowchart shape")
                if isinstance(node["node_id"], str):
                    if node["node_id"] in node_ids: fail(f"{path}.node_id", "must be unique within the flowchart")
                    node_ids.add(node["node_id"])
        if not isinstance(edges, list): fail("edges", "must be an array")
        else:
            for index, edge in enumerate(edges):
                path = f"edges[{index}]"
                if not collector.require_object(edge, {"from", "to", "label"}, f"{field}.{path}", scene=scene, operation=operation): continue
                string(f"{path}.from", edge["from"])
                string(f"{path}.to", edge["to"])
                string(f"{path}.label", edge["label"], allow_null=True)
                if not isinstance(edge["from"], str) or not isinstance(edge["to"], str) or edge["from"] not in node_ids or edge["to"] not in node_ids: fail(path, "edge endpoints must reference existing flowchart nodes")
    elif primitive_type == "LOOP":
        string("variable", data["variable"])
        start, stop, step = data["start"], data["stop"], data["step"]
        for key, val in (("start", start), ("stop", stop), ("step", step)):
            if not _finite_number(val): fail(key, "must be a finite number")
        if _finite_number(step) and step == 0: fail("step", "must be non-zero")
        if all(_finite_number(v) for v in (start, stop, step)) and step != 0:
            try:
                count = (stop - start) / step
            except OverflowError:
                count = math.inf
            if not math.isfinite(count):
                fail("step", "displayed values must not exceed 100")
            elif count < 0 or not math.isclose(count, round(count), rel_tol=1e-9, abs_tol=1e-9):
                fail("step", "iteration direction must reach stop exactly")
            elif round(count) + 1 > 100:
                fail("step", "displayed values must not exceed 100")

    # This also catches unsupported Python-only values and nested blank strings.
    if not _json_value(data):
        fail("", "must contain only JSON-compatible values")
    if not _validate_strings(data):
        fail("", "strings must be non-empty after trimming")
    return not collector.errors


def _validate_position(collector: _Collector, value: Any, *, scene: int, operation: int, field: str) -> bool:
    if not isinstance(value, dict):
        collector.add("must be an object", scene=scene, operation=operation, field=field)
        return False
    for key, coordinate in value.items():
        if key not in {"x", "y"}:
            collector.add("unsupported position field", scene=scene, operation=operation, field=f"{field}.{key}")
        elif not _finite_number(coordinate) or not -1 <= coordinate <= 1:
            collector.add("must be a finite number in [-1, 1]", scene=scene, operation=operation, field=f"{field}.{key}")
    return True


def _validate_style(collector: _Collector, value: Any, *, scene: int, operation: int, field: str) -> bool:
    allowed = {"color", "opacity", "stroke_width"}
    if not isinstance(value, dict):
        collector.add("must be an object", scene=scene, operation=operation, field=field)
        return False
    for key, item in value.items():
        if key not in allowed:
            collector.add("unsupported style field", scene=scene, operation=operation, field=f"{field}.{key}")
        elif key == "color" and (not isinstance(item, str) or not _COLOR_PATTERN.fullmatch(item)):
            collector.add("must be a #RRGGBB color", scene=scene, operation=operation, field=f"{field}.{key}")
        elif key == "opacity" and (not _finite_number(item) or not 0 <= item <= 1):
            collector.add("must be a finite number in [0, 1]", scene=scene, operation=operation, field=f"{field}.{key}")
        elif key == "stroke_width" and (not _finite_number(item) or not 0 <= item <= 0.05):
            collector.add("must be a finite number in [0, 0.05]", scene=scene, operation=operation, field=f"{field}.{key}")
    return True


def _validate_animation(collector: _Collector, value: Any, *, scene: int, operation: int, field: str) -> bool:
    if not isinstance(value, dict):
        collector.add("must be an object", scene=scene, operation=operation, field=field)
        return False
    for key, item in value.items():
        if key != "kind": collector.add("unsupported animation field", scene=scene, operation=operation, field=f"{field}.{key}")
        elif not isinstance(item, str) or item not in {"NONE", "FADE_IN", "GROW"}: collector.add("unsupported animation kind", scene=scene, operation=operation, field=f"{field}.{key}")
    return True


def _validate_duration(collector: _Collector, value: Any, *, scene: int, operation: int | None = None, field: str) -> bool:
    if not _finite_number(value) or value <= 0:
        collector.add("must be a finite positive number of seconds", scene=scene, operation=operation, field=field)
        return False
    return True


def _validate_primitive(collector: _Collector, primitive: Any, *, scene: int, operation: int,
                        field: str = "primitive", prior_live: dict[str, dict[str, Any]] | None = None) -> dict[str, Any] | None:
    if not collector.require_object(primitive, _PRIMITIVE_KEYS, field, scene=scene, operation=operation): return None
    kind = primitive["type"]
    if not isinstance(kind, str) or kind not in _PRIMITIVE_TYPES:
        collector.add("unsupported primitive type", scene=scene, operation=operation, field=f"{field}.type")
        return None
    pid = primitive["id"]
    if not _nonempty_string(pid):
        collector.add("must be a non-empty plan-scoped visual ID", scene=scene, operation=operation, field=f"{field}.id")
    _validate_data(collector, kind, primitive["data"], scene=scene, operation=operation, field=f"{field}.data")
    target = primitive["target"]
    target_types = {"POINTER": {"NODE", "ARRAY", "MEMORY_BLOCK", "VARIABLE"}, "ARROW": None, "HIGHLIGHT": None}
    if kind in target_types:
        if not _nonempty_string(target):
            collector.add("must reference a live plan-scoped primitive", scene=scene, operation=operation, field=f"{field}.target")
        elif prior_live is None or target not in prior_live:
            collector.add("target must reference a live primitive", scene=scene, operation=operation, field=f"{field}.target")
        elif target_types[kind] is not None and prior_live[target]["type"] not in target_types[kind]:
            collector.add("target primitive type is not supported", scene=scene, operation=operation, field=f"{field}.target")
    elif target is not None:
        collector.add("must be null for this primitive type", scene=scene, operation=operation, field=f"{field}.target")
    _validate_position(collector, primitive["position"], scene=scene, operation=operation, field=f"{field}.position")
    _validate_style(collector, primitive["style"], scene=scene, operation=operation, field=f"{field}.style")
    _validate_animation(collector, primitive["animation"], scene=scene, operation=operation, field=f"{field}.animation")
    _validate_duration(collector, primitive["duration"], scene=scene, operation=operation, field=f"{field}.duration")
    if not _json_value(primitive): collector.add("must be JSON-compatible", scene=scene, operation=operation, field=field)
    return primitive


def _validate_ref(collector: _Collector, visual_id: Any, live: dict[str, dict[str, Any]], *, scene: int,
                  operation: int | None, field: str = "id") -> dict[str, Any] | None:
    if not _nonempty_string(visual_id):
        collector.add("must be a non-empty plan-scoped visual ID", scene=scene, operation=operation, field=field)
        return None
    if visual_id not in live:
        collector.add("reference must identify a live primitive", scene=scene, operation=operation, field=field)
        return None
    return live[visual_id]


def _carry_dependencies(primitive_id: str, live: dict[str, dict[str, Any]]) -> set[str]:
    """Return the transitive live target dependencies of a carried primitive."""
    dependencies: set[str] = set()
    pending = [primitive_id]
    visited: set[str] = set()
    while pending:
        current_id = pending.pop()
        if current_id in visited:
            continue
        visited.add(current_id)
        primitive = live.get(current_id)
        target = primitive.get("target") if primitive is not None else None
        if isinstance(target, str) and target in live and target not in visited:
            dependencies.add(target)
            pending.append(target)
    return dependencies


def _validate_plan_input(video_plan: Any, student_id: Any, lesson_id: Any) -> tuple[dict[str, Any], list[dict[str, Any]]]:
    collector = _Collector()
    if not collector.require_object(
        video_plan, {"title", "scenes"}, "video_plan", exact=False
    ):
        raise SceneValidationError(collector.errors)
    extras = set(video_plan) - {"title", "scenes", "visual_style", "pacing_preset"}
    if extras:
        collector.add("unsupported field(s): " + ", ".join(sorted(extras)), field="video_plan")
    if not _nonempty_string(video_plan["title"]): collector.add("must be a non-empty string", field="title")
    if "visual_style" in video_plan and (
        not isinstance(video_plan["visual_style"], str)
        or video_plan["visual_style"] not in RENDER_PROFILES
    ):
        collector.add("must name a supported visual style", field="visual_style")
    if "pacing_preset" in video_plan and (
        not isinstance(video_plan["pacing_preset"], str)
        or video_plan["pacing_preset"] not in PACING_PRESETS
    ):
        collector.add("must be CALM, BALANCED, or DYNAMIC", field="pacing_preset")
    if ("visual_style" in video_plan) != ("pacing_preset" in video_plan):
        collector.add("visual_style and pacing_preset must be supplied together", field="video_plan")
    scenes = video_plan["scenes"]
    if not isinstance(scenes, list) or not scenes: collector.add("must be a non-empty array", field="scenes")
    if not _nonempty_string(student_id): collector.add("must be a non-empty string", field="student_id")
    if not _nonempty_string(lesson_id): collector.add("must be a non-empty string", field="lesson_id")
    if collector.errors: raise SceneValidationError(collector.errors)
    return video_plan, scenes


def validate_video_plan(video_plan: dict, student_id: str, lesson_id: str) -> dict:
    """Validate beat-based proposals and return Python-owned scene metadata."""
    source, scenes = _validate_plan_input(video_plan, student_id, lesson_id)
    source = copy.deepcopy(source)
    source.setdefault("visual_style", DEFAULT_RENDER_STYLE)
    source.setdefault("pacing_preset", DEFAULT_PACING_PRESET)
    collector = _Collector()
    live: dict[str, dict[str, Any]] = {}
    seen_ids: set[str] = set()
    validated_scenes: list[dict[str, Any]] = []

    for scene_index, scene in enumerate(source["scenes"], start=1):
        scene_field = f"scenes[{scene_index - 1}]"
        required = {"purpose", "beats", "target_duration", "transitions"}
        if not collector.require_object(scene, required, scene_field, scene=scene_index - 1):
            continue
        if not _nonempty_string(scene["purpose"]):
            collector.add("must be a non-empty string", scene=scene_index - 1, field=f"{scene_field}.purpose")
        _validate_duration(collector, scene["target_duration"], scene=scene_index - 1,
                           field=f"{scene_field}.target_duration")
        proposed_beats = scene["beats"]
        if not isinstance(proposed_beats, list) or not proposed_beats:
            collector.add("must be a non-empty array", scene=scene_index - 1, field=f"{scene_field}.beats")
            proposed_beats = []

        narration_parts: list[str] = []
        visuals: list[dict[str, Any]] = []
        emphasis: list[dict[str, Any]] = []
        beats: list[dict[str, Any]] = []
        for beat_index, beat in enumerate(proposed_beats):
            beat_field = f"{scene_field}.beats[{beat_index}]"
            if not collector.require_object(beat, {"narration", "visuals", "emphasis"}, beat_field,
                                            scene=scene_index - 1):
                continue
            narration = beat["narration"]
            if not _nonempty_string(narration):
                collector.add("must be a non-empty string", scene=scene_index - 1,
                              field=f"{beat_field}.narration")
            else:
                narration_parts.append(narration.strip())
            beat_visuals = beat["visuals"]
            beat_emphasis = beat["emphasis"]
            if not isinstance(beat_visuals, list):
                collector.add("must be an array", scene=scene_index - 1,
                              field=f"{beat_field}.visuals")
                beat_visuals = []
            if not isinstance(beat_emphasis, list):
                collector.add("must be an array", scene=scene_index - 1,
                              field=f"{beat_field}.emphasis")
                beat_emphasis = []
            if not beat_visuals and not beat_emphasis:
                collector.add("each beat must declare at least one visual action", scene=scene_index - 1,
                              field=beat_field)
            visual_start = len(visuals)
            emphasis_start = len(emphasis)
            timed_actions = 0

            for operation_index, operation in enumerate(beat_visuals):
                field = f"{beat_field}.visuals[{operation_index}]"
                if not isinstance(operation, dict) or not isinstance(operation.get("operation"), str):
                    collector.add("operation object must include an operation name", scene=scene_index - 1,
                                  operation=operation_index, field=field)
                    continue
                op = operation["operation"]
                if op == "CREATE":
                    if not collector.require_object(operation, {"operation", "primitive"}, field,
                                                    scene=scene_index - 1, operation=operation_index):
                        continue
                    primitive = _validate_primitive(collector, operation["primitive"],
                        scene=scene_index - 1, operation=operation_index, prior_live=live)
                    if primitive is not None and isinstance(primitive.get("id"), str):
                        pid = primitive["id"]
                        if pid in seen_ids:
                            collector.add("visual ID must not be reused anywhere in the plan", scene=scene_index - 1,
                                          operation=operation_index, field=f"{field}.primitive.id")
                        elif _nonempty_string(pid):
                            seen_ids.add(pid)
                            live[pid] = copy.deepcopy(primitive)
                            if primitive["animation"].get("kind", "NONE") != "NONE":
                                timed_actions += 1
                elif op == "UPDATE":
                    if not collector.require_object(operation, {"operation", "id", "set"}, field,
                                                    scene=scene_index - 1, operation=operation_index):
                        continue
                    current = _validate_ref(collector, operation["id"], live, scene=scene_index - 1,
                                            operation=operation_index, field=f"{field}.id")
                    changes = operation["set"]
                    allowed = {"data", "target", "position", "style", "animation", "duration"}
                    if not isinstance(changes, dict) or not changes or set(changes) - allowed:
                        collector.add("set must contain supported replacement properties; type and id cannot be updated", scene=scene_index - 1,
                                      operation=operation_index, field=f"{field}.set")
                        continue
                    if current is not None and current.get("type") == "STACK" and "data" in changes:
                        collector.add("STACK item changes must use STACK_ACTION", scene=scene_index - 1,
                                      operation=operation_index, field=f"{field}.set.data")
                        continue
                    if current is not None:
                        updated = copy.deepcopy(current)
                        updated.update(copy.deepcopy(changes))
                        before_errors = len(collector.errors)
                        _validate_primitive(collector, updated, scene=scene_index - 1,
                                            operation=operation_index, field=f"{field}.set", prior_live=live)
                        if len(collector.errors) == before_errors:
                            if any(key in changes and updated.get(key) != current.get(key)
                                   for key in ("data", "target", "position", "style")):
                                timed_actions += 1
                            live[operation["id"]] = updated
                elif op == "TRANSFORM":
                    if not collector.require_object(operation, {"operation", "id", "to", "duration"}, field,
                                                    scene=scene_index - 1, operation=operation_index):
                        continue
                    current = _validate_ref(collector, operation["id"], live, scene=scene_index - 1,
                                            operation=operation_index, field=f"{field}.id")
                    changes = operation["to"]
                    if not isinstance(changes, dict) or not changes or set(changes) - {"position", "style"}:
                        collector.add("to must contain position and/or style only", scene=scene_index - 1,
                                      operation=operation_index, field=f"{field}.to")
                        continue
                    _validate_duration(collector, operation["duration"], scene=scene_index - 1,
                                       operation=operation_index, field=f"{field}.duration")
                    if "position" in changes:
                        _validate_position(collector, changes["position"], scene=scene_index - 1,
                                           operation=operation_index, field=f"{field}.to.position")
                    if "style" in changes:
                        _validate_style(collector, changes["style"], scene=scene_index - 1,
                                        operation=operation_index, field=f"{field}.to.style")
                    if current is not None:
                        live[operation["id"]].update(copy.deepcopy(changes))
                        timed_actions += 1
                elif op == "STACK_ACTION":
                    before_errors = len(collector.errors)
                    _validate_stack_action(collector, operation, live, scene=scene_index - 1,
                                           operation_index=operation_index, field=field)
                    if len(collector.errors) == before_errors:
                        timed_actions += 1
                elif op == "REMOVE":
                    if not collector.require_object(operation, {"operation", "id"}, field,
                                                    scene=scene_index - 1, operation=operation_index):
                        continue
                    if _validate_ref(collector, operation["id"], live, scene=scene_index - 1,
                                     operation=operation_index, field=f"{field}.id") is not None:
                        dependents = [pid for pid, primitive in live.items()
                                      if pid != operation["id"] and primitive.get("target") == operation["id"]]
                        if dependents:
                            collector.add("cannot remove a target while live primitives depend on it",
                                          scene=scene_index - 1, operation=operation_index,
                                          field=f"{field}.id")
                        else:
                            del live[operation["id"]]
                else:
                    collector.add("unknown visual operation", scene=scene_index - 1,
                                  operation=operation_index, field=f"{field}.operation")
                visuals.append(copy.deepcopy(operation))

            for operation_index, operation in enumerate(beat_emphasis):
                field = f"{beat_field}.emphasis[{operation_index}]"
                if not collector.require_object(operation, {"operation", "id", "duration"}, field,
                                                scene=scene_index - 1, operation=operation_index):
                    continue
                if operation["operation"] != "HIGHLIGHT":
                    collector.add("emphasis operation must be HIGHLIGHT", scene=scene_index - 1,
                                  operation=operation_index, field=f"{field}.operation")
                _validate_ref(collector, operation["id"], live, scene=scene_index - 1,
                              operation=operation_index, field=f"{field}.id")
                _validate_duration(collector, operation["duration"], scene=scene_index - 1,
                                   operation=operation_index, field=f"{field}.duration")
                timed_actions += 1
                emphasis.append(copy.deepcopy(operation))

            if timed_actions != 1:
                collector.add("each beat must contain exactly one timed visual action", scene=scene_index - 1,
                              field=beat_field)
            beats.append({
                "narration": narration.strip() if isinstance(narration, str) else narration,
                "visual_start": visual_start,
                "visual_end": len(visuals),
                "emphasis_start": emphasis_start,
                "emphasis_end": len(emphasis),
            })

        transitions = scene["transitions"]
        if not isinstance(transitions, list) or len(transitions) != 1:
            collector.add("must contain exactly one boundary declaration", scene=scene_index - 1,
                          field=f"{scene_field}.transitions")
            transition = None
        else:
            transition = transitions[0]
            if not collector.require_object(transition, {"action", "primitive_ids"},
                                            f"{scene_field}.transitions[0]", scene=scene_index - 1):
                transition = None
            elif not isinstance(transition["action"], str) or transition["action"] not in {"CARRY", "RESET"}:
                collector.add("action must be CARRY or RESET", scene=scene_index - 1,
                              field=f"{scene_field}.transitions[0].action")
                transition = None
            elif not isinstance(transition["primitive_ids"], list):
                collector.add("primitive_ids must be an array", scene=scene_index - 1,
                              field=f"{scene_field}.transitions[0].primitive_ids")
                transition = None
            elif transition["action"] == "RESET" and transition["primitive_ids"]:
                collector.add("RESET requires an empty primitive_ids array", scene=scene_index - 1,
                              field=f"{scene_field}.transitions[0].primitive_ids")
                transition = None
            elif transition["action"] == "CARRY" and not transition["primitive_ids"]:
                collector.add("empty carry must use RESET", scene=scene_index - 1,
                              field=f"{scene_field}.transitions[0]")
                transition = None
        if transition is not None:
            ids = transition["primitive_ids"]
            if any(not _nonempty_string(item) for item in ids):
                collector.add("all primitive_ids must be non-empty strings", scene=scene_index - 1,
                              field=f"{scene_field}.transitions[0].primitive_ids")
            if len(ids) != len(set(item for item in ids if isinstance(item, str))):
                collector.add("primitive_ids must be unique", scene=scene_index - 1,
                              field=f"{scene_field}.transitions[0].primitive_ids")
            for index, pid in enumerate(ids):
                if isinstance(pid, str):
                    _validate_ref(collector, pid, live, scene=scene_index - 1, operation=None,
                                  field=f"{scene_field}.transitions[0].primitive_ids[{index}]")
            if transition["action"] == "CARRY":
                listed = {pid for pid in ids if isinstance(pid, str)}
                missing = {dependency for pid in listed for dependency in _carry_dependencies(pid, live)
                           if dependency not in listed}
                for dependency in sorted(missing):
                    collector.add(f"CARRY must explicitly include target dependency {dependency!r}",
                                  scene=scene_index - 1, field=f"{scene_field}.transitions[0].primitive_ids")
            if scene_index == len(scenes) and transition["action"] != "RESET":
                collector.add("final scene must use RESET", scene=scene_index - 1,
                              field=f"{scene_field}.transitions[0]")
            live = {} if transition["action"] == "RESET" else {
                pid: live[pid] for pid in ids if isinstance(pid, str) and pid in live
            }

        validated_scenes.append({
            "scene_id": None,
            "sequence_number": scene_index,
            "purpose": scene["purpose"],
            "narration": " ".join(narration_parts),
            "visuals": visuals,
            "beats": beats,
            "target_duration": scene["target_duration"],
            "transitions": transitions,
            "emphasis": emphasis,
        })

    if collector.errors:
        raise SceneValidationError(collector.errors)

    plan_id = generate_video_plan_id()
    for scene in validated_scenes:
        scene["scene_id"] = generate_video_scene_id()
    return {
        "video_plan_id": plan_id,
        "lesson_id": lesson_id,
        "student_id": student_id,
        "title": source["title"],
        "scenes": validated_scenes,
        "visual_style": source["visual_style"],
        "pacing_preset": source["pacing_preset"],
        "status": "VALIDATED",
    }
