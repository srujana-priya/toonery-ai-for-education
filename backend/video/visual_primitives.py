"""Trusted Manim mappings for the initial WH visual primitive subset.

This module only turns validated declarative values into Manim objects. It
never evaluates provider content or constructs executable source from it.
"""
from __future__ import annotations

import html
import json
from typing import Any

from manim import (
    Arrow,
    DOWN,
    LEFT,
    Line,
    RIGHT,
    Rectangle,
    RoundedRectangle,
    SurroundingRectangle,
    Text,
    UP,
    VGroup,
    config,
)

from backend.video.render_profiles import DEFAULT_RENDER_STYLE, RENDER_PROFILES


RENDERABLE_PRIMITIVES = frozenset({
    "TEXT", "CODE", "ARRAY", "LINKED_LIST", "STACK", "NODE", "VARIABLE", "MEMORY_BLOCK",
    "POINTER", "ARROW", "HIGHLIGHT",
})
# Kept as the renderer's established import name; RENDERABLE_PRIMITIVES is the
# capability boundary shared with planning.
SUPPORTED_PRIMITIVES = RENDERABLE_PRIMITIVES


class UnsupportedVisualFeature(ValueError):
    """Raised when a valid contract feature is outside this renderer subset."""

    def __init__(self, message: str, *, scene_index: int | None = None,
                 beat_index: int | None = None, operation_index: int | None = None):
        self.scene_index = scene_index
        self.beat_index = beat_index
        self.operation_index = operation_index
        super().__init__(message)


def reject_unrenderable_plan(plan: dict[str, Any]) -> None:
    """Reject contract-valid content that this renderer cannot currently draw."""
    scenes = plan.get("scenes") if isinstance(plan, dict) else None
    if not isinstance(scenes, list):
        raise UnsupportedVisualFeature("video plan has no renderable scene list")
    for scene_index, scene in enumerate(scenes):
        if not isinstance(scene, dict):
            raise UnsupportedVisualFeature("scene is not renderable", scene_index=scene_index)
        operation_groups = []
        beats = scene.get("beats")
        if isinstance(beats, list) and all(isinstance(beat, dict) and "visuals" in beat for beat in beats):
            operation_groups.extend((beat_index, beat.get("visuals", [])) for beat_index, beat in enumerate(beats) if isinstance(beat, dict))
        else:
            operation_groups.append((None, scene.get("visuals", [])))
        for beat_index, group in operation_groups:
            if not isinstance(group, list):
                raise UnsupportedVisualFeature("scene has invalid visual operations", scene_index=scene_index, beat_index=beat_index)
            for operation_index, operation in enumerate(group):
                if not isinstance(operation, dict):
                    continue
                primitive = operation.get("primitive")
                if operation.get("operation") == "CREATE" and isinstance(primitive, dict):
                    kind = primitive.get("type")
                    if kind not in RENDERABLE_PRIMITIVES:
                        raise UnsupportedVisualFeature(
                            "scene uses a primitive unsupported by this renderer",
                            scene_index=scene_index, beat_index=beat_index, operation_index=operation_index,
                        )
                if operation.get("operation") == "STACK_ACTION" and "STACK" not in RENDERABLE_PRIMITIVES:
                    raise UnsupportedVisualFeature(
                        "STACK_ACTION is not supported by this renderer", scene_index=scene_index,
                        beat_index=beat_index, operation_index=operation_index,
                    )


def _display_scalar(value: Any) -> str:
    """Display string values naturally; use JSON spelling for other scalars."""
    if isinstance(value, str):
        return value
    return json.dumps(value, ensure_ascii=False, allow_nan=False, separators=(",", ":"))


def _literal_text(value: str, *, font_size: float = 32, font: str = "") -> Text:
    # Manim Text accepts Pango markup. Escape content so provider text remains
    # literal display data, including CODE.lines.
    return Text(html.escape(value, quote=False), font_size=font_size, font=font,
                disable_ligatures=True)


def _themed_text(value: str, theme: str, *, font_size: float = 32) -> Text:
    return _literal_text(value, font_size=font_size,
                         font=RENDER_PROFILES[theme].get("font_family", ""))


def _stroke_width(style: dict[str, Any]) -> float:
    return float(style.get("stroke_width", 0.005)) * float(config.pixel_width)


def _set_stroke_on_drawn_shapes(mobject: Any, *, color: str, width: float, opacity: float) -> None:
    """Apply the visual stroke to shapes/connectors, never to text glyphs.

    Manim Text is a group of outlined glyph paths. Applying a primitive's
    container stroke recursively to those paths produces visibly bold,
    clogged lettering, especially at 720p. The contract's stroke width is for
    stroked marks; glyph fill remains the text color.
    """
    if isinstance(mobject, Text):
        return
    mobject.set_stroke(color=color, width=width, opacity=opacity, family=False)
    for child in getattr(mobject, "submobjects", ()):
        _set_stroke_on_drawn_shapes(child, color=color, width=width, opacity=opacity)


def _apply_style(mobject: Any, primitive: dict[str, Any], theme: str, *, preserve_subcolors: bool = False) -> Any:
    style = primitive["style"]
    palette = RENDER_PROFILES[theme]
    role = {
        "TEXT": "foreground", "CODE": "foreground", "ARRAY": "accent",
        "LINKED_LIST": "accent", "STACK": "accent", "NODE": "accent",
        "VARIABLE": "secondary", "MEMORY_BLOCK": "secondary",
        "POINTER": "tertiary", "ARROW": "secondary", "HIGHLIGHT": "tertiary",
    }.get(primitive["type"], "foreground")
    color = style.get("color", palette[role])
    opacity = float(style.get("opacity", 1.0))
    if not preserve_subcolors or "color" in style:
        mobject.set_color(color)
    mobject.set_opacity(opacity)
    width = _stroke_width(style)
    _set_stroke_on_drawn_shapes(mobject, color=color, width=width, opacity=opacity)
    return mobject


def _box(content: Any, primitive: dict[str, Any], *, padding: float = 0.18,
         theme: str = DEFAULT_RENDER_STYLE) -> Any:
    palette = RENDER_PROFILES[theme]
    if palette["box_shape"] == "ROUNDED":
        shape = RoundedRectangle(width=content.width + padding * 2,
                                 height=content.height + padding * 2,
                                 corner_radius=0.12)
        shape.move_to(content)
    else:
        shape = SurroundingRectangle(content, buff=padding, corner_radius=0.0)
    # Manim's rounded rectangles are filled by default. Set this explicitly so
    # profiles without a requested card fill do not obscure their own labels.
    shape.set_fill(palette["panel"], opacity=float(palette.get("box_fill_opacity", "0")))
    return VGroup(shape, content)


def normalized_point(position: dict[str, Any]) -> tuple[float, float, float]:
    """Map canonical normalized coordinates to the active Manim frame."""
    return (
        float(position.get("x", 0.0)) * float(config.frame_width) / 2,
        float(position.get("y", 0.0)) * float(config.frame_height) / 2,
        0.0,
    )


def build_mobject(
    primitive: dict[str, Any],
    live_objects: dict[str, Any],
    *,
    theme: str = DEFAULT_RENDER_STYLE,
) -> Any:
    """Build one supported primitive using trusted, static mappings only."""
    kind = primitive.get("type")
    if kind not in SUPPORTED_PRIMITIVES:
        raise UnsupportedVisualFeature(f"renderer does not support primitive type {kind!r}")
    data = primitive["data"]
    target_id = primitive["target"]
    target = live_objects.get(target_id) if isinstance(target_id, str) else None

    if kind == "TEXT":
        result = _themed_text(data["text"], theme)
    elif kind == "CODE":
        palette = RENDER_PROFILES[theme]
        lines = data["lines"]
        line_number_width = max(1, len(str(len(lines))))
        rendered_lines = []
        for number, line in enumerate(lines, start=1):
            number_text = _literal_text(f"{number:>{line_number_width}}", font_size=20, font="Consolas")
            code_text = _literal_text(line, font_size=23, font="Consolas")
            number_text.set_color(palette["muted"])
            number_text.align_to(code_text, DOWN)
            rendered_lines.append(VGroup(number_text, code_text).arrange(RIGHT, buff=0.22, aligned_edge=DOWN))
        code_group = VGroup(*rendered_lines).arrange(DOWN, aligned_edge=LEFT, buff=0.12)
        panel = RoundedRectangle(
            width=max(3.4, code_group.width + 0.62), height=code_group.height + 1.05,
            corner_radius=0.12, stroke_color=palette["panel_border"],
            fill_color=palette["panel"], fill_opacity=1.0,
        )
        # Keep the first line below the title divider with enough clearance at
        # the 854x480 intermediate profile; the previous 0.32-unit inset let
        # the first code baseline intersect the rule.
        code_group.next_to(panel.get_top(), DOWN, buff=0.62).align_to(panel, LEFT).shift(RIGHT * 0.30)
        title = _literal_text("CODE", font_size=17, font="Consolas").set_color(palette["muted"])
        title.move_to(panel.get_top() + DOWN * 0.16).align_to(panel, LEFT).shift(RIGHT * 0.30)
        rule_y = panel.get_top()[1] - 0.38
        rule = Line([panel.get_left()[0] + 0.24, rule_y, 0], [panel.get_right()[0] - 0.24, rule_y, 0],
                    color=palette["panel_border"])
        result = VGroup(panel, title, rule, code_group)
    elif kind == "ARRAY":
        if not data["items"]:
            result = _themed_text("[]", theme, font_size=30)
        else:
            cells = []
            for value in data["items"]:
                label = _themed_text(_display_scalar(value), theme, font_size=28)
                cell = Rectangle(width=max(1.15, label.width + 0.32), height=0.9)
                cell.set_fill(opacity=0)
                cells.append(VGroup(cell, label))
            result = VGroup(*cells).arrange(RIGHT, buff=0.08)
    elif kind == "LINKED_LIST":
        palette = RENDER_PROFILES[theme]
        if not data["items"]:
            result = _themed_text("HEAD  →  NULL", theme, font_size=29)
        else:
            nodes = []
            for value in data["items"]:
                data_text = _themed_text(_display_scalar(value), theme, font_size=23)
                data_caption = _themed_text("DATA", theme, font_size=13).set_color(palette["muted"])
                next_caption = _themed_text("NEXT", theme, font_size=13).set_color(palette["muted"])
                next_text = _themed_text("•", theme, font_size=25).set_color(palette["secondary"])
                left_content = VGroup(data_caption, data_text).arrange(DOWN, buff=0.05)
                right_content = VGroup(next_caption, next_text).arrange(DOWN, buff=0.05)
                left_cell = Rectangle(width=max(1.12, left_content.width + 0.18), height=0.92)
                right_cell = Rectangle(width=0.82, height=0.92)
                left_cell.set_fill(palette["panel"], opacity=0.30)
                right_cell.set_fill(palette["panel"], opacity=0.55)
                left_cell.set_stroke(color=palette["accent"], width=float(config.pixel_width) * 0.003)
                right_cell.set_stroke(color=palette["secondary"], width=float(config.pixel_width) * 0.003)
                left_group = VGroup(left_cell, left_content)
                right_group = VGroup(right_cell, right_content)
                right_group.next_to(left_group, RIGHT, buff=0)
                node = VGroup(left_group, right_group)
                nodes.append(node)
            node_row = VGroup(*nodes).arrange(RIGHT, buff=1.0)
            connectors = []
            for left, right in zip(nodes, nodes[1:]):
                connectors.append(Arrow(left.get_right(), right.get_left(), buff=0.1,
                                        color=palette["secondary"], stroke_width=4))
            head = _themed_text("HEAD", theme, font_size=18).set_color(palette["tertiary"])
            head.next_to(nodes[0], DOWN, buff=0.18)
            null = _themed_text("NULL", theme, font_size=19).set_color(palette["muted"])
            null.next_to(nodes[-1], RIGHT, buff=0.18)
            null_arrow = Arrow(nodes[-1].get_right(), null.get_left(), buff=0.08,
                               color=palette["secondary"], stroke_width=4)
            result = VGroup(*connectors, node_row, head, null, null_arrow)
            result._wh_linked_list_nodes = nodes
            result._wh_linked_list_connectors = connectors
            result._wh_linked_list_head = head
            result._wh_linked_list_null = null
            result._wh_linked_list_null_arrow = null_arrow
            max_width = float(config.frame_width) * 0.84
            max_height = float(config.frame_height) * 0.60
            # The natural node layout is deliberately compact to keep several
            # nodes on screen. Enlarge short chains to use more of the available
            # frame while retaining a strict width/height safety bound.
            factor = min(1.45, max_width / result.width, max_height / result.height)
            if abs(factor - 1.0) > 1e-9:
                result.scale(factor)
    elif kind == "STACK":
        labels = [_display_scalar(value) for value in data["items"]]
        text_objects = [_themed_text(label, theme, font_size=32) for label in labels]
        cell_width = max([2.0, *(label.width + 0.50 for label in text_objects)])
        cell_height = 0.88
        cells = []
        for index, label in enumerate(text_objects):
            box = Rectangle(width=cell_width, height=cell_height)
            box.set_fill(opacity=0)
            cell = VGroup(box, label)
            # Item zero is the bottom. Keeping its center at y=0 means PUSH
            # extends upward and POP contracts from the top without moving the base.
            cell.move_to(index * cell_height * UP)
            cells.append(cell)

        top_y = (len(cells) - 1) * cell_height if cells else 0.0
        top_label = _themed_text("TOP", theme, font_size=26)
        top_label.move_to([cell_width / 2 + 1.15, top_y, 0])
        top_arrow = Arrow(
            [cell_width / 2 + 0.67, top_y, 0],
            [cell_width / 2 + 0.12, top_y, 0],
            buff=0,
        )
        top_indicator = VGroup(top_arrow, top_label)
        result = VGroup(*cells, top_indicator)
        result._wh_stack_cells = cells
        result._wh_stack_top_indicator = top_indicator
        result._wh_stack_items = list(data["items"])
        # Keep unusually tall stacks in-frame while preserving the box/label layout.
        if result.height > float(config.frame_height) * 0.72:
            result.scale(float(config.frame_height) * 0.72 / result.height)
        else:
            result.scale(1.35)
            if result.height > float(config.frame_height) * 0.72:
                result.scale(float(config.frame_height) * 0.72 / result.height)
    elif kind == "NODE":
        result = _box(_themed_text(data["label"], theme, font_size=30), primitive, theme=theme)
    elif kind == "VARIABLE":
        label = _themed_text(f"{data['name']} = {_display_scalar(data['value'])}", theme, font_size=29)
        result = _box(label, primitive, theme=theme)
    elif kind == "MEMORY_BLOCK":
        label = _themed_text(f"{data['address']}: {_display_scalar(data['value'])}", theme, font_size=27)
        result = _box(label, primitive, theme=theme)
    elif kind in {"POINTER", "ARROW"}:
        if target is None:
            raise ValueError(f"primitive {primitive['id']!r} has no live target object")
        start = normalized_point(primitive["position"])
        end = target.get_center()
        if sum((start[index] - end[index]) ** 2 for index in range(3)) < 1e-8:
            raise ValueError(f"primitive {primitive['id']!r} has coincident arrow anchors")
        arrow = Arrow(start, end, buff=0.08)
        label_text = data["label"]
        if label_text:
            label = _themed_text(label_text, theme, font_size=24)
            label.next_to(arrow, UP, buff=0.08)
            result = VGroup(arrow, label)
        else:
            result = arrow
    elif kind == "HIGHLIGHT":
        if target is None:
            raise ValueError(f"primitive {primitive['id']!r} has no live target object")
        result = SurroundingRectangle(target, buff=0.12, corner_radius=0.0)
        result.shift(normalized_point(primitive["position"]))
    else:  # Defensive even if SUPPORTED_PRIMITIVES and this mapping drift.
        raise UnsupportedVisualFeature(f"renderer does not support primitive type {kind!r}")

    if kind not in {"POINTER", "ARROW", "HIGHLIGHT"}:
        result.move_to(normalized_point(primitive["position"]))
    _apply_style(result, primitive, theme,
                 preserve_subcolors=kind in {"CODE", "LINKED_LIST"})
    if kind in {"ARRAY", "STACK"} and data["items"]:
        # Applying the shared style color to the array group also colors each
        # cell's fill. Restore transparent legacy interiors; the reference
        # profile uses a restrained semantic tint like the supplied examples.
        cell_groups = result._wh_stack_cells if kind == "STACK" else result
        palette = RENDER_PROFILES[theme]
        fill_opacity = float(palette.get("box_fill_opacity", "0"))
        for index, cell_group in enumerate(cell_groups):
            if kind == "STACK" and index == len(cell_groups) - 1:
                cell_color = palette["tertiary"]
            else:
                cell_color = palette["accent"] if index % 2 == 0 else palette["secondary"]
            cell_group[0].set_fill(color=cell_color, opacity=fill_opacity)
            cell_group[0].set_stroke(color=cell_color, width=_stroke_width(primitive["style"]))
            if len(cell_group) > 1:
                cell_group[1].set_color(primitive["style"].get("color", palette["foreground"]))
    if kind in {"NODE", "VARIABLE", "MEMORY_BLOCK"}:
        palette = RENDER_PROFILES[theme]
        fill_opacity = float(palette.get("box_fill_opacity", "0"))
        if fill_opacity > 0:
            role = {"NODE": "accent", "VARIABLE": "secondary", "MEMORY_BLOCK": "secondary"}[kind]
            result[0].set_fill(color=primitive["style"].get("color", palette[role]),
                               opacity=fill_opacity)
        # Keep labels legible against the card fill or the background.
        result[1].set_color(palette["foreground"])
    _reject_clipping(result, primitive["id"])
    return result


def _reject_clipping(mobject: Any, visual_id: str) -> None:
    half_width = float(config.frame_width) / 2
    half_height = float(config.frame_height) / 2
    eps = 1e-6
    if (mobject.get_left()[0] < -half_width - eps or mobject.get_right()[0] > half_width + eps
            or mobject.get_bottom()[1] < -half_height - eps or mobject.get_top()[1] > half_height + eps):
        raise ValueError(f"primitive {visual_id!r} would clip outside the render frame")
