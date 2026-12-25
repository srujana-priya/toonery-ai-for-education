"""Plan-scoped Manim renderer for validated WH scene data."""
from __future__ import annotations

import copy
import json
import logging
import os
import tempfile
from pathlib import Path
from typing import Any

from manim import (
    AnimationGroup,
    Arrow,
    Circle,
    FadeIn,
    FadeOut,
    GrowArrow,
    LaggedStart,
    ScaleInPlace,
    ReplacementTransform,
    Transform,
    Scene,
    Line,
    Rectangle,
    RIGHT,
    SurroundingRectangle,
    UpdateFromAlphaFunc,
    UP,
    config,
    linear,
    smooth,
    tempconfig,
)

from backend.video.scene_validator import (
    SceneValidationError,
    _Collector,
    _carry_dependencies,
    _finite_number,
    _nonempty_string,
    _validate_duration,
    _validate_primitive,
    _validate_position,
    _validate_ref,
    _validate_style,
    _validate_stack_action,
)
from backend.video.visual_primitives import (
    SUPPORTED_PRIMITIVES,
    UnsupportedVisualFeature,
    _literal_text,
    build_mobject,
)
from backend.video.render_profiles import (
    DEFAULT_PACING_PRESET,
    DEFAULT_RENDER_STYLE,
    PACING_PRESETS,
    RENDER_PROFILES,
    validate_render_selection,
)


_SCENE_KEYS = {
    "scene_id", "sequence_number", "purpose", "narration", "visuals",
    "target_duration", "transitions", "emphasis",
}
_BEAT_SCENE_KEYS = _SCENE_KEYS | {"beats"}
# The tested Manim partial-file-list suffix is 103 characters; 120 leaves
# 37 characters below the legacy 260-character Windows path limit.
_WINDOWS_MANIM_STAGING_PARENT_MAX = 120


class SceneRenderError(RuntimeError):
    """A scene could not be rendered or published successfully."""


_LOGGER = logging.getLogger(__name__)


def _staging_parent(target_parent: Path) -> Path:
    """Keep Manim's nested temporary paths below Windows' legacy path limit.

    Manim adds ``videos/<quality>/partial_movie_files/<scene>`` below its
    media directory. With Windows long paths disabled, placing that directory
    beside a deeply nested published asset can make ``combine_files`` fail
    while opening its file list. A shallow ancestor keeps the staging tree on
    the target's volume, so the completed MP4 can still be atomically renamed
    into place.
    """
    if os.name != "nt":
        return target_parent
    candidate = target_parent.resolve()
    while (len(str(candidate)) > _WINDOWS_MANIM_STAGING_PARENT_MAX
           and candidate.parent != candidate):
        candidate = candidate.parent
    return candidate


def _scene_error(collector: _Collector, scene: Any) -> None:
    if not isinstance(scene, dict) or (set(scene) != _SCENE_KEYS and set(scene) != _BEAT_SCENE_KEYS):
        collector.add("scene fields do not match the canonical scene shape", field="scene")
        raise SceneValidationError(collector.errors)
    if not _nonempty_string(scene["scene_id"]):
        collector.add("must be a non-empty string", field="scene.scene_id")
    if (isinstance(scene["sequence_number"], bool) or not isinstance(scene["sequence_number"], int)
            or scene["sequence_number"] < 1):
        collector.add("must be a positive integer", field="scene.sequence_number")
    for key in ("purpose", "narration"):
        if not _nonempty_string(scene[key]):
            collector.add("must be a non-empty string", field=f"scene.{key}")
    _validate_duration(collector, scene["target_duration"], scene=0, field="scene.target_duration")
    for key in ("visuals", "emphasis", "transitions"):
        if not isinstance(scene[key], list):
            collector.add("must be an array", field=f"scene.{key}")
    if isinstance(scene.get("visuals"), list) and not isinstance(scene.get("emphasis"), list):
        pass
    if collector.errors:
        raise SceneValidationError(collector.errors)
    if "beats" in scene:
        _validate_beat_ranges(collector, scene)
        if collector.errors:
            raise SceneValidationError(collector.errors)


def _validate_beat_ranges(collector: _Collector, scene: dict[str, Any]) -> None:
    beats = scene["beats"]
    if not isinstance(beats, list) or not beats:
        collector.add("must be a non-empty array", field="scene.beats")
        return
    visual_cursor = emphasis_cursor = 0
    for index, beat in enumerate(beats):
        field = f"scene.beats[{index}]"
        if not isinstance(beat, dict) or set(beat) != {
            "narration", "visual_start", "visual_end", "emphasis_start", "emphasis_end"
        }:
            collector.add("beat metadata fields are invalid", field=field)
            continue
        for key, cursor, limit in (
            ("visual_start", visual_cursor, len(scene["visuals"])),
            ("emphasis_start", emphasis_cursor, len(scene["emphasis"])),
        ):
            value = beat[key]
            if isinstance(value, bool) or not isinstance(value, int) or value != cursor or value > limit:
                collector.add("beat operation ranges must be ordered and contiguous", field=f"{field}.{key}")
        for key, start, limit in (
            ("visual_end", beat.get("visual_start"), len(scene["visuals"])),
            ("emphasis_end", beat.get("emphasis_start"), len(scene["emphasis"])),
        ):
            value = beat[key]
            if isinstance(value, bool) or not isinstance(value, int) or not isinstance(start, int) or not start <= value <= limit:
                collector.add("beat operation range end is invalid", field=f"{field}.{key}")
        if not _nonempty_string(beat["narration"]):
            collector.add("must be non-empty narration", field=f"{field}.narration")
        visual_cursor = beat["visual_end"] if isinstance(beat["visual_end"], int) and not isinstance(beat["visual_end"], bool) else visual_cursor
        emphasis_cursor = beat["emphasis_end"] if isinstance(beat["emphasis_end"], int) and not isinstance(beat["emphasis_end"], bool) else emphasis_cursor
    if visual_cursor != len(scene["visuals"]) or emphasis_cursor != len(scene["emphasis"]):
        collector.add("beat ranges must cover every scene operation exactly once", field="scene.beats")


def _beat_action_keys(
    scene: dict[str, Any],
    initial_visual_state: dict[str, dict[str, Any]] | None = None,
) -> list[tuple[str, int]]:
    """Return the one declared timed action in each beat, in narration order."""
    actions: list[tuple[str, int]] = []
    definitions = copy.deepcopy(initial_visual_state or {})
    for beat in scene.get("beats", []):
        candidates: list[tuple[str, int]] = []
        for index in range(beat["visual_start"], beat["visual_end"]):
            operation = scene["visuals"][index]
            if not isinstance(operation, dict):
                continue
            kind = operation.get("operation")
            if kind in {"TRANSFORM", "STACK_ACTION"}:
                candidates.append(("visual", index))
                if kind == "TRANSFORM" and operation.get("id") in definitions:
                    definitions[operation["id"]].update(copy.deepcopy(operation.get("to", {})))
                elif kind == "STACK_ACTION" and operation.get("id") in definitions:
                    definitions[operation["id"]]["data"]["items"] = copy.deepcopy(
                        operation.get("after_items", [])
                    )
            elif kind == "UPDATE":
                changes = operation.get("set")
                current = definitions.get(operation.get("id"))
                if isinstance(changes, dict) and isinstance(current, dict):
                    updated = copy.deepcopy(current)
                    updated.update(copy.deepcopy(changes))
                    if any(key in changes and updated.get(key) != current.get(key)
                           for key in ("data", "target", "position", "style")):
                        candidates.append(("visual", index))
                    definitions[operation["id"]] = updated
            elif kind == "CREATE":
                primitive = operation.get("primitive")
                animation = primitive.get("animation") if isinstance(primitive, dict) else None
                if isinstance(animation, dict) and animation.get("kind", "NONE") != "NONE":
                    candidates.append(("visual", index))
                if isinstance(primitive, dict):
                    definitions[primitive["id"]] = copy.deepcopy(primitive)
            elif kind == "REMOVE":
                definitions.pop(operation.get("id"), None)
        for index in range(beat["emphasis_start"], beat["emphasis_end"]):
            operation = scene["emphasis"][index]
            if isinstance(operation, dict) and operation.get("operation") == "HIGHLIGHT":
                candidates.append(("emphasis", index))
        if len(candidates) != 1:
            raise SceneValidationError([{
                "message": "each beat must contain exactly one timed visual action",
                "scene_index": scene["sequence_number"] - 1,
                "field": "scene.beats",
            }])
        actions.append(candidates[0])
    return actions


def _frame_aligned_action_durations(
    scene: dict[str, Any],
    duration: float,
    frame_rate: float,
    beat_timing: list[dict[str, Any]] | None,
    pacing_preset: str = DEFAULT_PACING_PRESET,
    initial_visual_state: dict[str, dict[str, Any]] | None = None,
) -> dict[tuple[str, int], float]:
    """Map beat intervals to frame-aligned durations without cumulative drift."""
    actions = _beat_action_keys(scene, initial_visual_state)
    if not actions:
        return {}
    if not _finite_number(frame_rate) or frame_rate <= 0:
        raise SceneRenderError("renderer frame rate must be finite and positive")

    if beat_timing is None:
        interval = duration / len(actions)
        boundaries = [index * interval for index in range(len(actions))]
        boundaries.append(duration)
    else:
        boundaries = [float(beat_timing[0]["start_seconds"])]
        boundaries.extend(float(item["end_seconds"]) for item in beat_timing)

    # Quantize cumulative boundaries, rather than rounding each beat's length
    # independently. This limits total drift to at most one encoded frame.
    frame_boundaries = [int(value * frame_rate + 0.5) for value in boundaries]
    fraction = PACING_PRESETS[pacing_preset]
    durations: dict[tuple[str, int], float] = {}
    for index, action in enumerate(actions):
        interval_frames = frame_boundaries[index + 1] - frame_boundaries[index]
        frame_count = int(interval_frames * fraction + 0.5)
        if interval_frames <= 0 or frame_count <= 0:
            raise SceneRenderError("a beat interval is shorter than one renderable frame")
        durations[action] = frame_count / frame_rate
    return durations


def _beat_boundaries(
    scene: dict[str, Any], duration: float,
    beat_timing: list[dict[str, Any]] | None,
) -> list[float]:
    if beat_timing is None:
        count = len(scene.get("beats", []))
        return [duration * index / count for index in range(count + 1)] if count else []
    return [float(beat_timing[0]["start_seconds"]),
            *(float(item["end_seconds"]) for item in beat_timing)]


def _validate_beat_timing(
    scene: dict[str, Any], value: Any, duration: float,
    initial_visual_state: dict[str, dict[str, Any]] | None = None,
) -> list[float]:
    """Validate server-measured contiguous WAV intervals and return durations."""
    collector = _Collector()
    if not isinstance(value, list) or len(value) != len(scene["beats"]):
        collector.add("must contain one measured interval per beat", field="beat_timing")
        raise SceneValidationError(collector.errors)
    intervals: list[float] = []
    cursor = 0.0
    for index, interval in enumerate(value):
        field = f"beat_timing[{index}]"
        if not isinstance(interval, dict) or set(interval) != {
            "beat_index", "start_seconds", "end_seconds"
        }:
            collector.add("interval fields are invalid", field=field)
            continue
        start, end = interval["start_seconds"], interval["end_seconds"]
        if (isinstance(interval["beat_index"], bool)
                or not isinstance(interval["beat_index"], int)
                or interval["beat_index"] != index):
            collector.add("beat_index must match the narration order", field=f"{field}.beat_index")
        if (not _finite_number(start) or not _finite_number(end)
                or abs(float(start) - cursor) > 1e-9 or float(end) <= float(start)):
            collector.add("intervals must be positive, contiguous, and start at zero",
                          field=field)
            continue
        cursor = float(end)
        intervals.append(cursor - float(start))
    if len(intervals) == len(value) and abs(cursor - duration) > 0.05:
        collector.add("measured intervals do not match the verified scene audio duration",
                      field="beat_timing")
    if collector.errors:
        raise SceneValidationError(collector.errors)
    _beat_action_keys(scene, initial_visual_state)
    return intervals


def _ordered_initial_state(
    collector: _Collector,
    initial_state: Any,
    *,
    scene_index: int,
) -> dict[str, dict[str, Any]]:
    if not isinstance(initial_state, dict):
        collector.add("must be an object mapping primitive IDs to definitions", scene=scene_index,
                      field="initial_visual_state")
        return {}
    if not _json_compatible(initial_state):
        collector.add("must contain only JSON-compatible values", scene=scene_index,
                      field="initial_visual_state")
        return {}
    for visual_id, definition in initial_state.items():
        if not _nonempty_string(visual_id):
            collector.add("state keys must be non-empty primitive IDs", scene=scene_index,
                          field="initial_visual_state")
        if not isinstance(definition, dict) or definition.get("id") != visual_id:
            collector.add("mapping key must match the primitive id", scene=scene_index,
                          field=f"initial_visual_state.{visual_id}")

    pending = copy.deepcopy(initial_state)
    ordered: dict[str, dict[str, Any]] = {}
    while pending:
        ready = []
        for visual_id, definition in pending.items():
            target = definition.get("target") if isinstance(definition, dict) else None
            if target is None or (isinstance(target, str) and target in ordered):
                ready.append(visual_id)
            elif not isinstance(target, str) or target not in pending:
                collector.add("initial state contains a missing target dependency", scene=scene_index,
                              field=f"initial_visual_state.{visual_id}.target")
                ready.append(visual_id)
        if not ready:
            collector.add("initial state contains a cyclic target dependency", scene=scene_index,
                          field="initial_visual_state")
            break
        for visual_id in ready:
            definition = pending.pop(visual_id)
            before = len(collector.errors)
            validated = _validate_primitive(
                collector, definition, scene=scene_index, operation=0,
                field=f"initial_visual_state.{visual_id}", prior_live=ordered,
            )
            if (validated is not None and len(collector.errors) == before
                    and validated["type"] in SUPPORTED_PRIMITIVES):
                ordered[visual_id] = copy.deepcopy(validated)
            elif validated is not None and validated["type"] not in SUPPORTED_PRIMITIVES:
                collector.add("renderer does not support this primitive type", scene=scene_index,
                              field=f"initial_visual_state.{visual_id}.type")
    return ordered


def _json_compatible(value: Any) -> bool:
    try:
        json.dumps(value, allow_nan=False)
        return True
    except (TypeError, ValueError, OverflowError, RecursionError):
        return False


def _validate_operations(
    scene: dict[str, Any],
    initial_state: dict[str, dict[str, Any]],
    *,
    use_declared_timing: bool = True,
) -> tuple[dict[str, dict[str, Any]], float]:
    scene_index = scene["sequence_number"] - 1
    collector = _Collector()
    live = copy.deepcopy(initial_state)
    seen = set(live)
    elapsed = 0.0
    emphasis_live: dict[int, dict[str, dict[str, Any]]] = {}
    beats = scene.get("beats")
    beat_cursor = 0

    for operation_index in range(len(scene["visuals"]) + 1):
        if isinstance(beats, list):
            while (beat_cursor < len(beats)
                   and beats[beat_cursor]["visual_end"] == operation_index):
                beat = beats[beat_cursor]
                for emphasis_index in range(beat["emphasis_start"], beat["emphasis_end"]):
                    emphasis_live[emphasis_index] = copy.deepcopy(live)
                beat_cursor += 1
        if operation_index == len(scene["visuals"]):
            break
        operation = scene["visuals"][operation_index]
        field = f"scene.visuals[{operation_index}]"
        if not isinstance(operation, dict) or not isinstance(operation.get("operation"), str):
            collector.add("operation must be an object with an operation name", scene=scene_index,
                          operation=operation_index, field=field)
            continue
        kind = operation["operation"]
        if kind == "CREATE":
            if not collector.require_object(operation, {"operation", "primitive"}, field,
                                            scene=scene_index, operation=operation_index):
                continue
            primitive = operation["primitive"]
            before = len(collector.errors)
            result = _validate_primitive(collector, primitive, scene=scene_index,
                                         operation=operation_index, field=f"{field}.primitive",
                                         prior_live=live)
            if result is None:
                continue
            visual_id = result["id"]
            if not isinstance(visual_id, str):
                continue
            if visual_id in seen:
                collector.add("visual ID must not be reused in this renderer state", scene=scene_index,
                              operation=operation_index, field=f"{field}.primitive.id")
            if result["type"] not in SUPPORTED_PRIMITIVES:
                collector.add("renderer does not support this primitive type", scene=scene_index,
                              operation=operation_index, field=f"{field}.primitive.type")
            if len(collector.errors) == before and visual_id not in seen:
                live[visual_id] = copy.deepcopy(result)
                seen.add(visual_id)
                animation = result["animation"].get("kind", "NONE")
                if use_declared_timing and animation != "NONE":
                    elapsed += float(result["duration"])
        elif kind == "UPDATE":
            if not collector.require_object(operation, {"operation", "id", "set"}, field,
                                            scene=scene_index, operation=operation_index):
                continue
            current = _validate_ref(collector, operation["id"], live, scene=scene_index,
                                    operation=operation_index, field=f"{field}.id")
            changes = operation["set"]
            allowed = {"data", "target", "position", "style", "animation", "duration"}
            if not isinstance(changes, dict) or not changes or set(changes) - allowed:
                collector.add("set must contain supported replacement properties", scene=scene_index,
                              operation=operation_index, field=f"{field}.set")
                continue
            if current is None:
                continue
            if current.get("type") == "STACK" and "data" in changes:
                collector.add("STACK item changes must use STACK_ACTION", scene=scene_index,
                              operation=operation_index, field=f"{field}.set.data")
                continue
            updated = copy.deepcopy(current)
            updated.update(copy.deepcopy(changes))
            before = len(collector.errors)
            _validate_primitive(collector, updated, scene=scene_index, operation=operation_index,
                                field=f"{field}.set", prior_live=live)
            if len(collector.errors) == before:
                live[operation["id"]] = updated
        elif kind == "TRANSFORM":
            if not collector.require_object(operation, {"operation", "id", "to", "duration"}, field,
                                            scene=scene_index, operation=operation_index):
                continue
            current = _validate_ref(collector, operation["id"], live, scene=scene_index,
                                    operation=operation_index, field=f"{field}.id")
            changes = operation["to"]
            if not isinstance(changes, dict) or not changes or set(changes) - {"position", "style"}:
                collector.add("to must contain position and/or style only", scene=scene_index,
                              operation=operation_index, field=f"{field}.to")
                continue
            before = len(collector.errors)
            _validate_duration(collector, operation["duration"], scene=scene_index,
                               operation=operation_index, field=f"{field}.duration")
            if "position" in changes:
                _validate_position(collector, changes["position"], scene=scene_index,
                                   operation=operation_index, field=f"{field}.to.position")
            if "style" in changes:
                _validate_style(collector, changes["style"], scene=scene_index,
                                operation=operation_index, field=f"{field}.to.style")
            if current is not None and len(collector.errors) == before:
                live[operation["id"]].update(copy.deepcopy(changes))
                if use_declared_timing:
                    elapsed += float(operation["duration"])
        elif kind == "STACK_ACTION":
            _validate_stack_action(collector, operation, live, scene=scene_index,
                                   operation_index=operation_index, field=field)
        elif kind == "REMOVE":
            if not collector.require_object(operation, {"operation", "id"}, field,
                                            scene=scene_index, operation=operation_index):
                continue
            if _validate_ref(collector, operation["id"], live, scene=scene_index,
                             operation=operation_index, field=f"{field}.id") is None:
                continue
            dependents = [pid for pid, primitive in live.items()
                          if pid != operation["id"] and primitive.get("target") == operation["id"]]
            if dependents:
                collector.add("cannot remove a target while live primitives depend on it",
                              scene=scene_index, operation=operation_index, field=f"{field}.id")
            else:
                del live[operation["id"]]
        else:
            collector.add("unsupported visual operation", scene=scene_index,
                          operation=operation_index, field=f"{field}.operation")

    if not isinstance(beats, list):
        emphasis_live = {index: copy.deepcopy(live) for index in range(len(scene["emphasis"]))}
    for operation_index, operation in enumerate(scene["emphasis"]):
        field = f"scene.emphasis[{operation_index}]"
        if not collector.require_object(operation, {"operation", "id", "duration"}, field,
                                        scene=scene_index, operation=operation_index):
            continue
        if operation["operation"] != "HIGHLIGHT":
            collector.add("emphasis operation must be HIGHLIGHT", scene=scene_index,
                          operation=operation_index, field=f"{field}.operation")
        if _validate_ref(collector, operation["id"], emphasis_live.get(operation_index, live), scene=scene_index,
                         operation=operation_index, field=f"{field}.id") is not None:
            before = len(collector.errors)
            _validate_duration(collector, operation["duration"], scene=scene_index,
                               operation=operation_index, field=f"{field}.duration")
            if len(collector.errors) == before:
                if use_declared_timing:
                    elapsed += float(operation["duration"])

    transitions = scene["transitions"]
    if len(transitions) != 1:
        collector.add("must contain exactly one boundary declaration", scene=scene_index,
                      field="scene.transitions")
    else:
        transition = transitions[0]
        if not collector.require_object(transition, {"action", "primitive_ids"}, "scene.transitions[0]",
                                        scene=scene_index):
            transition = None
        elif not isinstance(transition["action"], str) or transition["action"] not in {"CARRY", "RESET"}:
            collector.add("action must be CARRY or RESET", scene=scene_index,
                          field="scene.transitions[0].action")
            transition = None
        elif not isinstance(transition["primitive_ids"], list):
            collector.add("primitive_ids must be an array", scene=scene_index,
                          field="scene.transitions[0].primitive_ids")
            transition = None
        elif transition["action"] == "RESET" and transition["primitive_ids"]:
            collector.add("RESET requires an empty primitive_ids array", scene=scene_index,
                          field="scene.transitions[0].primitive_ids")
            transition = None
        elif transition["action"] == "CARRY" and not transition["primitive_ids"]:
            collector.add("empty carry must use RESET", scene=scene_index,
                          field="scene.transitions[0]")
            transition = None
        if transition is not None:
            ids = transition["primitive_ids"]
            if any(not _nonempty_string(item) for item in ids):
                collector.add("all primitive_ids must be non-empty strings", scene=scene_index,
                              field="scene.transitions[0].primitive_ids")
            if len(ids) != len({item for item in ids if isinstance(item, str)}):
                collector.add("primitive_ids must be unique", scene=scene_index,
                              field="scene.transitions[0].primitive_ids")
            for index, visual_id in enumerate(ids):
                if isinstance(visual_id, str):
                    _validate_ref(collector, visual_id, live, scene=scene_index, operation=None,
                                  field=f"scene.transitions[0].primitive_ids[{index}]")
            if transition["action"] == "CARRY":
                listed = {visual_id for visual_id in ids if isinstance(visual_id, str)}
                missing = {dependency for visual_id in listed
                           for dependency in _carry_dependencies(visual_id, live)
                           if dependency not in listed}
                for dependency in sorted(missing):
                    collector.add(f"CARRY must explicitly include target dependency {dependency!r}",
                                  scene=scene_index,
                                  field="scene.transitions[0].primitive_ids")
                live = {visual_id: live[visual_id] for visual_id in ids
                        if isinstance(visual_id, str) and visual_id in live}
            else:
                live = {}

    if collector.errors:
        raise SceneValidationError(collector.errors)
    return live, elapsed


def _outgoing_state_for_scene(
    scene: dict[str, Any], initial_visual_state: dict[str, dict[str, Any]],
) -> dict[str, dict[str, Any]]:
    """Apply canonical scene operations without rendering, for preview recovery.

    This is used only to reconstruct serialized CARRY state when a prior preview
    artifact is already verified and must not be overwritten. It performs the
    same structural, operation, dependency, and duration checks as render_scene.
    """
    collector = _Collector()
    _scene_error(collector, scene)
    if not isinstance(initial_visual_state, dict) or not _json_compatible(initial_visual_state):
        collector.add("must contain only JSON-compatible values", field="initial_visual_state")
    if collector.errors:
        raise SceneValidationError(collector.errors)
    scene_copy = copy.deepcopy(scene)
    if "beats" in scene_copy:
        _beat_action_keys(scene_copy)
    initial_state = _ordered_initial_state(
        collector, initial_visual_state, scene_index=scene_copy["sequence_number"] - 1
    )
    if collector.errors:
        raise SceneValidationError(collector.errors)
    outgoing, elapsed = _validate_operations(scene_copy, initial_state)
    if elapsed > float(scene_copy["target_duration"]) + 1e-9:
        raise SceneValidationError([{
            "message": "visual operation durations exceed the supplied scene duration",
            "scene_index": scene_copy["sequence_number"] - 1,
            "field": "scene.target_duration",
        }])
    return outgoing


def _validate_scene_renderability(
    scene: dict[str, Any], initial_visual_state: dict[str, dict[str, Any]],
    theme: str = DEFAULT_RENDER_STYLE,
) -> None:
    """Reject valid-contract features outside this renderer subset before rendering."""
    collector = _Collector()
    initial_state = _ordered_initial_state(
        collector, initial_visual_state, scene_index=scene["sequence_number"] - 1
    )
    if collector.errors:
        raise SceneValidationError(collector.errors)
    try:
        live_defs = copy.deepcopy(initial_state)
        objects = _build_probe_state(live_defs, theme)
        for operation_index, operation in enumerate(scene["visuals"]):
            kind = operation["operation"]
            if kind == "CREATE":
                primitive = copy.deepcopy(operation["primitive"])
                # Build once for geometry/property validation, then add to the
                # ordered object map so later target references resolve.
                objects[primitive["id"]] = build_mobject(primitive, objects, theme=theme)
                live_defs[primitive["id"]] = primitive
            elif kind == "UPDATE":
                if live_defs[operation["id"]].get("type") == "STACK" and "data" in operation["set"]:
                    raise UnsupportedVisualFeature("STACK item changes must use STACK_ACTION")
                live_defs[operation["id"]].update(copy.deepcopy(operation["set"]))
                objects = _build_probe_state(live_defs, theme)
            elif kind == "TRANSFORM":
                live_defs[operation["id"]].update(copy.deepcopy(operation["to"]))
                objects = _build_probe_state(live_defs, theme)
            elif kind == "STACK_ACTION":
                action = copy.deepcopy(operation)
                _validate_stack_action(collector, action, live_defs, scene=scene["sequence_number"] - 1,
                                       operation_index=operation_index,
                                       field=f"scene.visuals[{operation_index}]")
                if collector.errors:
                    raise ValueError("invalid stack action")
                objects = _build_probe_state(live_defs, theme)
            elif kind == "REMOVE":
                live_defs.pop(operation["id"])
                objects.pop(operation["id"])
            else:
                raise UnsupportedVisualFeature("unsupported visual operation")
        for operation in scene["emphasis"]:
            target = objects[operation["id"]]
            if target.width <= 0 or target.height <= 0:
                raise ValueError("highlight target has no measurable bounds")
    except (UnsupportedVisualFeature, ValueError, KeyError, TypeError, OverflowError) as exc:
        raise SceneRenderError("scene contains unsupported or unrenderable visual data") from exc


def _profile_background_mobjects(visual_style: str) -> list[Any]:
    """Build a restrained, trusted motif layer behind educational content."""
    profile = RENDER_PROFILES[visual_style]
    motif = profile["background_motif"]
    width, height = float(config.frame_width), float(config.frame_height)
    left, right = -width / 2 + 0.12, width / 2 - 0.12
    bottom, top = -height / 2 + 0.12, height / 2 - 0.12

    if motif == "NONE":
        return []
    if motif == "REFERENCE_TOP_RULE":
        rule = Rectangle(width=width, height=0.12, stroke_width=0,
                         fill_color=profile["accent"], fill_opacity=0.9)
        rule.move_to([0.0, top - 0.06, 0.0])
        return [rule]
    if motif == "CORNER_BARS":
        marks = []
        for x_sign in (-1, 1):
            for y_sign in (-1, 1):
                x = left if x_sign < 0 else right
                y = bottom if y_sign < 0 else top
                for start, end in (([x, y, 0], [x + x_sign * 0.42, y, 0]),
                                   ([x, y, 0], [x, y + y_sign * 0.42, 0])):
                    mark = Line(start, end, color=profile["accent"], stroke_width=5)
                    mark.set_opacity(0.25)
                    marks.append(mark)
        return marks
    if motif == "TERMINAL_RAIL":
        rail = Line([left + 0.20, bottom + 0.28, 0], [left + 0.20, top - 0.28, 0],
                    color=profile["accent"], stroke_width=3).set_opacity(0.42)
        indicators = []
        for index, color in enumerate((profile["accent"], profile["secondary"], profile["tertiary"])):
            dot = Circle(radius=0.065, stroke_width=0, fill_color=color, fill_opacity=0.75)
            dot.move_to([left + 0.20, top - 0.48 - index * 0.23, 0])
            indicators.append(dot)
        return [rail, *indicators]
    if motif == "COLOR_KEY":
        bars = []
        for index, color in enumerate((profile["accent"], profile["secondary"], profile["tertiary"])):
            bar = Rectangle(width=0.52, height=0.07, stroke_width=0,
                            fill_color=color, fill_opacity=0.72)
            bar.move_to([right - 0.42 - index * 0.66, top - 0.24, 0])
            bars.append(bar)
        return bars
    if motif == "HALO_RINGS":
        rings = []
        for radius, color, opacity in ((2.9, profile["accent"], 0.075),
                                       (3.35, profile["secondary"], 0.045)):
            ring = Circle(radius=radius, stroke_color=color, stroke_width=2, fill_opacity=0)
            ring.move_to([0.7, -0.2, 0]).set_opacity(opacity)
            rings.append(ring)
        return rings
    if motif == "SCHEMATIC_GRID":
        grid = []
        coordinate = left + 0.8
        while coordinate < right:
            grid.append(Line([coordinate, bottom, 0], [coordinate, top, 0],
                             color=profile["accent"], stroke_width=0.65).set_opacity(0.11))
            coordinate += 0.8
        coordinate = bottom + 0.8
        while coordinate < top:
            grid.append(Line([left, coordinate, 0], [right, coordinate, 0],
                             color=profile["accent"], stroke_width=0.65).set_opacity(0.11))
            coordinate += 0.8
        return grid
    if motif == "PROCESS_TRACKS":
        return [
            Line([left + 0.4, y, 0], [right - 0.4, y, 0],
                 color=profile["secondary"], stroke_width=2).set_opacity(0.14)
            for y in (-height * 0.34, height * 0.34)
        ]
    raise SceneRenderError("render profile contains an unsupported trusted background motif")


def _reference_scene_header(scene_data: dict[str, Any], visual_style: str) -> list[Any]:
    """Add reference-like chapter context without consuming beat time."""
    if visual_style != "REFERENCE_EDITORIAL":
        return []
    profile = RENDER_PROFILES[visual_style]
    chapter = f"{scene_data['sequence_number']:02d}  {scene_data['purpose']}"
    title = _literal_text(chapter, font_size=30, font=profile["font_family"])
    title.set_max_width(float(config.frame_width) - 0.9)
    title.move_to([0.0, float(config.frame_height) / 2 - 0.45, 0.0])
    return [title]


class _WHScene(Scene):
    """One isolated Manim scene instance; all mutable state is instance-local."""

    def __init__(self, scene_data: dict[str, Any], initial_state: dict[str, dict[str, Any]],
                 duration: float, beat_timing: list[dict[str, Any]] | None = None,
                 visual_style: str = DEFAULT_RENDER_STYLE,
                 pacing_preset: str = DEFAULT_PACING_PRESET) -> None:
        super().__init__()
        self._wh_scene_data = scene_data
        self._wh_initial_state = initial_state
        self._wh_duration = duration
        self._wh_visual_style = visual_style
        self._wh_pacing_preset = pacing_preset
        self._wh_beat_timing = beat_timing
        self.camera.background_color = RENDER_PROFILES[visual_style]["background"]
        self._wh_action_durations: dict[tuple[str, int], float] = {}
        if scene_data.get("beats"):
            # Silent previews have no measured narration and divide their
            # provisional duration evenly; final clips use measured intervals.
            self._wh_action_durations = _frame_aligned_action_durations(
                scene_data, duration, float(config.frame_rate), beat_timing, pacing_preset,
                self._wh_initial_state,
            )
        self._wh_objects: dict[str, Any] = {}
        self._wh_definitions = copy.deepcopy(initial_state)

    def _build_all(self) -> dict[str, Any]:
        result: dict[str, Any] = {}
        pending = copy.deepcopy(self._wh_definitions)
        while pending:
            ready = [pid for pid, primitive in pending.items()
                     if primitive["target"] is None or primitive["target"] in result]
            if not ready:
                raise SceneRenderError("visual state has unresolved target dependencies")
            for pid in ready:
                primitive = pending.pop(pid)
                result[pid] = build_mobject(primitive, result, theme=self._wh_visual_style)
        return result

    def _replace_all(self, *, animate: bool, duration: float = 0.0,
                     rate_func: Any = linear) -> None:
        old_objects = self._wh_objects
        new_objects = self._build_all()
        if animate and old_objects:
            transforms = [ReplacementTransform(old_objects[pid], new_objects[pid])
                          for pid in old_objects if pid in new_objects]
            if transforms:
                self.play(*transforms, run_time=duration, rate_func=rate_func)
        else:
            if old_objects:
                self.remove(*old_objects.values())
            if new_objects:
                self.add(*new_objects.values())
        self._wh_objects = new_objects

    def _emphasize(self, visual_id: str, duration: float) -> None:
        target = self._wh_objects[visual_id]
        if target.width <= 0 or target.height <= 0:
            raise SceneRenderError("highlight target has no measurable bounds")
        style = self._wh_definitions[visual_id]["style"]
        highlight_color = RENDER_PROFILES[self._wh_visual_style]["tertiary"]
        base_width = max(float(style.get("stroke_width", 0.005)), 0.005) * float(config.pixel_width)
        outline = SurroundingRectangle(target, color=highlight_color, buff=0.1, corner_radius=0.0)
        outline.set_stroke(color=highlight_color, width=base_width * 0.7, opacity=1.0)
        self.add(outline)

        def pulse(mobject: Any, alpha: float) -> None:
            scale = 0.7 + 1.2 * alpha if alpha <= 0.5 else 1.3 - 1.2 * (alpha - 0.5)
            mobject.set_stroke(color=highlight_color, width=base_width * scale, opacity=1.0)

        self.play(UpdateFromAlphaFunc(outline, pulse), run_time=duration, rate_func=linear)
        self.remove(outline)

    def _stack_action(self, operation: dict[str, Any], duration: float) -> None:
        visual_id = operation["id"]
        old_stack = self._wh_objects[visual_id]
        old_cells = list(old_stack._wh_stack_cells)
        old_top = old_stack._wh_stack_top_indicator
        updated = copy.deepcopy(self._wh_definitions[visual_id])
        updated["data"]["items"] = copy.deepcopy(operation["after_items"])
        new_stack = build_mobject(updated, self._wh_objects, theme=self._wh_visual_style)
        new_cells = list(new_stack._wh_stack_cells)
        new_top = new_stack._wh_stack_top_indicator

        # Animate individual boxes so the pushed/popped item is visibly added
        # at or removed from the top; the bottom item remains anchored.
        self.remove(old_stack)
        existing_parts = [*old_cells, old_top]
        if existing_parts:
            self.add(*existing_parts)
        animations = [Transform(old_cells[index], new_cells[index])
                      for index in range(min(len(old_cells), len(new_cells)))]
        animations.append(Transform(old_top, new_top))
        if operation["action"] == "PUSH":
            animations.append(FadeIn(new_cells[-1], shift=0.2 * UP))
        else:
            animations.append(FadeOut(old_cells[-1], shift=0.2 * UP))
        self.play(*animations, run_time=duration, rate_func=smooth)
        self.remove(*existing_parts)
        self.add(new_stack)
        self._wh_objects[visual_id] = new_stack
        self._wh_definitions[visual_id] = updated

    def _execute_visual(self, operation_index: int, operation: dict[str, Any]) -> None:
        name = operation["operation"]
        if name == "CREATE":
            primitive = copy.deepcopy(operation["primitive"])
            self._wh_definitions[primitive["id"]] = primitive
            mobject = build_mobject(primitive, self._wh_objects, theme=self._wh_visual_style)
            animation = primitive["animation"].get("kind", "NONE")
            duration = self._wh_action_durations.get(
                ("visual", operation_index), float(primitive["duration"])
            )
            if animation == "FADE_IN":
                self.play(FadeIn(mobject), run_time=duration, rate_func=linear)
            elif animation == "GROW":
                if primitive["type"] == "LINKED_LIST" and hasattr(mobject, "_wh_linked_list_nodes"):
                    nodes = mobject._wh_linked_list_nodes
                    connectors = mobject._wh_linked_list_connectors
                    reveal = [FadeIn(mobject._wh_linked_list_head, shift=0.12 * UP)]
                    if nodes:
                        reveal.append(FadeIn(nodes[0], shift=0.12 * UP))
                    for connector, node in zip(connectors, nodes[1:]):
                        reveal.append(AnimationGroup(
                            GrowArrow(connector), FadeIn(node, shift=0.12 * UP),
                        ))
                    reveal.append(AnimationGroup(
                        GrowArrow(mobject._wh_linked_list_null_arrow),
                        FadeIn(mobject._wh_linked_list_null, shift=0.10 * RIGHT),
                    ))
                    self.play(LaggedStart(*reveal, lag_ratio=0.12),
                              run_time=duration, rate_func=linear)
                    # Register the full parent group after its parts have been
                    # revealed, so later update/remove operations own one object.
                    self.add(mobject)
                elif primitive["type"] == "ARROW":
                    if isinstance(mobject, Arrow):
                        self.play(GrowArrow(mobject), run_time=duration, rate_func=linear)
                    else:
                        self.play(GrowArrow(mobject[0]), FadeIn(mobject[1]),
                                  run_time=duration, rate_func=linear)
                        self.add(mobject)
                else:
                    mobject.scale(0.9)
                    self.play(ScaleInPlace(mobject, scale_factor=1 / 0.9),
                              run_time=duration, rate_func=linear)
            else:
                self.add(mobject)
            self._wh_objects[primitive["id"]] = mobject
        elif name == "UPDATE":
            self._wh_definitions[operation["id"]].update(copy.deepcopy(operation["set"]))
            duration = self._wh_action_durations.get(("visual", operation_index))
            if duration is not None:
                self._replace_all(animate=True, duration=duration, rate_func=linear)
            else:
                self._replace_all(animate=False)
        elif name == "TRANSFORM":
            self._wh_definitions[operation["id"]].update(copy.deepcopy(operation["to"]))
            duration = self._wh_action_durations.get(
                ("visual", operation_index), float(operation["duration"])
            )
            self._replace_all(animate=True, duration=duration)
        elif name == "STACK_ACTION":
            duration = self._wh_action_durations.get(
                ("visual", operation_index),
                self._wh_duration / max(1, len(self._wh_scene_data.get("beats", []))),
            )
            self._stack_action(operation, duration)
        elif name == "REMOVE":
            visual_id = operation["id"]
            self.remove(self._wh_objects.pop(visual_id))
            self._wh_definitions.pop(visual_id)
        else:
            raise UnsupportedVisualFeature(f"renderer does not support operation {name!r}")

    def _execute_emphasis(self, operation_index: int, operation: dict[str, Any]) -> None:
        duration = self._wh_action_durations.get(
            ("emphasis", operation_index), float(operation["duration"])
        )
        self._emphasize(operation["id"], duration)

    def construct(self) -> None:
        # Reconstructed carried objects are added directly: CREATE entrance
        # animations are intentionally not replayed at a scene boundary.
        background_motifs = _profile_background_mobjects(self._wh_visual_style)
        if background_motifs:
            self.add(*background_motifs)
        header = _reference_scene_header(self._wh_scene_data, self._wh_visual_style)
        if header:
            self.add(*header)
        self._wh_objects = self._build_all()
        if self._wh_objects:
            self.add(*self._wh_objects.values())

        scene_data = self._wh_scene_data
        if "beats" in scene_data:
            boundaries = _beat_boundaries(scene_data, self._wh_duration,
                                          getattr(self, "_wh_beat_timing", None))
            for beat_index, beat in enumerate(scene_data["beats"]):
                before = boundaries[beat_index] - self.time
                if before > 1e-8:
                    self.wait(before)
                for index in range(beat["visual_start"], beat["visual_end"]):
                    self._execute_visual(index, scene_data["visuals"][index])
                for index in range(beat["emphasis_start"], beat["emphasis_end"]):
                    self._execute_emphasis(index, scene_data["emphasis"][index])
                hold = boundaries[beat_index + 1] - self.time
                if hold > 1e-8:
                    self.wait(hold)
        else:
            for index, operation in enumerate(scene_data["visuals"]):
                self._execute_visual(index, operation)
            for index, operation in enumerate(scene_data["emphasis"]):
                self._execute_emphasis(index, operation)

        remaining = self._wh_duration - self.time
        frame_tolerance = (1.0 / float(config.frame_rate)) + 0.001
        if remaining < -frame_tolerance:
            raise SceneRenderError("rendered visual timeline exceeded the requested duration")
        if remaining > 1e-8:
            self.wait(remaining)


def render_scene(
    scene: dict,
    output_path: str,
    duration: float,
    *,
    initial_visual_state: dict[str, dict],
    beat_timing: list[dict] | None = None,
    visual_style: str = DEFAULT_RENDER_STYLE,
    pacing_preset: str = DEFAULT_PACING_PRESET,
) -> tuple[str, dict[str, dict]]:
    """Render one validated WH scene into an MP4 and return outgoing JSON state."""
    collector = _Collector()
    _scene_error(collector, scene)
    if not _finite_number(duration) or duration <= 0:
        collector.add("must be a finite positive number of seconds", field="duration")
    if not isinstance(output_path, str) or not output_path.strip() or Path(output_path).suffix.lower() != ".mp4":
        collector.add("output_path must name an MP4 file", field="output_path")
    if collector.errors:
        raise SceneValidationError(collector.errors)

    scene_copy = copy.deepcopy(scene)
    try:
        visual_style, pacing_preset = validate_render_selection(visual_style, pacing_preset)
    except ValueError as exc:
        raise SceneValidationError([{
            "message": str(exc), "scene_index": scene_copy["sequence_number"] - 1,
            "field": "render_profile",
        }]) from None
    if "beats" in scene_copy:
        _beat_action_keys(scene_copy)
    initial_state = _ordered_initial_state(collector, initial_visual_state,
                                           scene_index=scene_copy["sequence_number"] - 1)
    if initial_state and not _json_compatible(initial_state):
        collector.add("must contain only JSON-compatible values", field="initial_visual_state")
    if collector.errors:
        raise SceneValidationError(collector.errors)

    if beat_timing is not None and "beats" not in scene_copy:
        raise SceneValidationError([{
            "message": "measured beat timing requires a beat-based scene",
            "scene_index": scene_copy["sequence_number"] - 1,
            "field": "beat_timing",
        }])
    if "beats" in scene_copy and beat_timing is not None:
        _validate_beat_timing(scene_copy, beat_timing, float(duration), initial_visual_state)
    outgoing_state, elapsed = _validate_operations(
        scene_copy, initial_state, use_declared_timing=beat_timing is None
    )
    if elapsed > duration + 1e-9:
        raise SceneValidationError([{
            "message": "visual operation durations exceed the supplied scene duration",
            "scene_index": scene_copy["sequence_number"] - 1,
            "field": "duration",
        }])

    # Build every definition before starting Manim so unsupported features and
    # geometry errors cannot produce a partial render artifact.
    _validate_scene_renderability(scene_copy, initial_state, visual_style)

    target_path = Path(output_path).expanduser().absolute()
    parent = target_path.parent
    parent.mkdir(parents=True, exist_ok=True)
    if target_path.exists():
        raise SceneRenderError("refusing to overwrite an existing scene output")

    staging_parent = _staging_parent(parent)
    staging = Path(tempfile.mkdtemp(prefix=".wh-scene-render-", dir=staging_parent))
    primary_error: Exception | None = None
    try:
        with tempconfig({
            "media_dir": str(staging),
            "output_file": "rendered_scene",
            "format": "mp4",
            "quality": "low_quality",
            "background_color": RENDER_PROFILES[visual_style]["background"],
            "write_to_movie": True,
            "save_last_frame": False,
            "disable_caching": True,
        }):
            renderer_scene = _WHScene(scene_copy, initial_state, float(duration), beat_timing,
                                      visual_style, pacing_preset)
            renderer_scene.render()
            generated = Path(renderer_scene.renderer.file_writer.movie_file_path)
        if not generated.is_file() or generated.stat().st_size == 0:
            raise SceneRenderError("Manim completed without producing a non-empty MP4")
        if target_path.exists():
            raise SceneRenderError("scene output path appeared during rendering; refusing to overwrite it")
        os.rename(generated, target_path)
        return str(target_path), copy.deepcopy(outgoing_state)
    except Exception as exc:
        primary_error = exc
        if isinstance(exc, SceneRenderError):
            raise
        primary_error = SceneRenderError("scene rendering failed")
        raise primary_error from exc
    finally:
        import shutil
        try:
            shutil.rmtree(staging)
        except Exception as cleanup_exc:
            diagnostic = (
                "staging cleanup failed; leftover staging path: "
                f"{staging} (cleanup error type: {type(cleanup_exc).__name__})"
            )
            if primary_error is not None and hasattr(primary_error, "add_note"):
                primary_error.add_note(diagnostic)
            _LOGGER.warning("Scene renderer %s", diagnostic)


def _build_probe_state(definitions: dict[str, dict[str, Any]], theme: str = DEFAULT_RENDER_STYLE) -> dict[str, Any]:
    result: dict[str, Any] = {}
    pending = copy.deepcopy(definitions)
    while pending:
        ready = [pid for pid, primitive in pending.items()
                 if primitive["target"] is None or primitive["target"] in result]
        if not ready:
            raise ValueError("unresolved primitive target")
        for pid in ready:
            primitive = pending.pop(pid)
            result[pid] = build_mobject(primitive, result, theme=theme)
    return result
