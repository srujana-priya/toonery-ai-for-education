"""Closed, trusted rendering profiles for WH scenes.

Profile data is application-owned. Provider output may select only a declared
name; it cannot supply colors, camera commands, fonts, or rendering code.
"""
from __future__ import annotations

from typing import Any


RENDER_PROFILES: dict[str, dict[str, str]] = {
    # New plans use one coherent visual language based on the supplied
    # reference. The older named profiles remain readable for persisted plans.
    "REFERENCE_EDITORIAL": {
        "background": "#000000", "foreground": "#F7F4ED", "accent": "#55BED0",
        "secondary": "#F39A3E", "tertiary": "#86BD73", "muted": "#AEB8C5",
        "panel": "#17222B", "panel_border": "#566673", "box_shape": "ROUNDED",
        "background_motif": "REFERENCE_TOP_RULE", "font_family": "Georgia",
        "box_fill_opacity": "0.12",
    },
    "CLEAN_EDITORIAL": {
        "background": "#FFFFFF", "foreground": "#1D2939", "accent": "#2563EB",
        "secondary": "#0F766E", "tertiary": "#D97706", "muted": "#667085",
        "panel": "#F2F4F7", "panel_border": "#D0D5DD", "box_shape": "SQUARE",
        "background_motif": "NONE",
    },
    "MODERN_MOTION_GRAPHICS": {
        "background": "#0B1020", "foreground": "#F8FAFC", "accent": "#22D3EE",
        "secondary": "#FB7185", "tertiary": "#A3E635", "muted": "#94A3B8",
        "panel": "#151E31", "panel_border": "#334155", "box_shape": "ROUNDED",
        "background_motif": "CORNER_BARS",
    },
    "CODE_LABORATORY": {
        "background": "#0B1220", "foreground": "#E2E8F0", "accent": "#5EEAD4",
        "secondary": "#FBBF24", "tertiary": "#C4B5FD", "muted": "#94A3B8",
        "panel": "#111C2D", "panel_border": "#2A3A50", "box_shape": "ROUNDED",
        "background_motif": "TERMINAL_RAIL",
    },
    "WHITEBOARD_EXPLAINER": {
        "background": "#F7F5EE", "foreground": "#252A31", "accent": "#16835D",
        "secondary": "#2864B4", "tertiary": "#C44E32", "muted": "#686C70",
        "panel": "#EEECE3", "panel_border": "#C8C5BB", "box_shape": "SQUARE",
        "background_motif": "NONE",
    },
    "INFOGRAPHIC": {
        "background": "#F2F6FA", "foreground": "#182230", "accent": "#E4572E",
        "secondary": "#147D92", "tertiary": "#6B5DD3", "muted": "#596579",
        "panel": "#FFFFFF", "panel_border": "#CBD5E1", "box_shape": "ROUNDED",
        "background_motif": "COLOR_KEY",
    },
    "DARK_CINEMATIC": {
        "background": "#101018", "foreground": "#F3F0E8", "accent": "#B99CFF",
        "secondary": "#51D6C3", "tertiary": "#FFB86B", "muted": "#A7A3B8",
        "panel": "#1C1A29", "panel_border": "#49415F", "box_shape": "ROUNDED",
        "background_motif": "HALO_RINGS",
    },
    "TECHNICAL_SCHEMATIC": {
        "background": "#071923", "foreground": "#D8EDF2", "accent": "#38D6E8",
        "secondary": "#FFC857", "tertiary": "#70E1A1", "muted": "#83A5AD",
        "panel": "#102934", "panel_border": "#2A6772", "box_shape": "SQUARE",
        "background_motif": "SCHEMATIC_GRID",
    },
    "PROCESS_SIMULATION": {
        "background": "#101820", "foreground": "#F1F5F2", "accent": "#65D88A",
        "secondary": "#FFB454", "tertiary": "#62B7F5", "muted": "#A1ADB5",
        "panel": "#1B2931", "panel_border": "#3A535E", "box_shape": "ROUNDED",
        "background_motif": "PROCESS_TRACKS",
    },
}

# Prompt guidance describes only the trusted palette and card treatment each
# profile actually changes. It deliberately does not promise new composition,
# camera, or animation capabilities.
RENDER_PROFILE_GUIDANCE = {
    "REFERENCE_EDITORIAL": "the supplied reference's shared presentation: black stage, Georgia serif chapter headings and labels, thin cyan top rule, and compact rounded diagrams with cyan, amber, and green semantic accents",
    "CLEAN_EDITORIAL": "bright neutral background, restrained blue/teal accents, square cards, no background motif",
    "MODERN_MOTION_GRAPHICS": "deep navy background, vivid cyan/lime/coral contrast, rounded cards, subtle corner bars",
    "CODE_LABORATORY": "dark code-panel palette, teal/gold/purple accents, rounded cards, terminal-style left rail",
    "WHITEBOARD_EXPLAINER": "warm paper palette with green/blue/red accents and square cards, no faux handwriting",
    "INFOGRAPHIC": "light background with distinct orange/teal/violet category accents, rounded cards, small color key",
    "DARK_CINEMATIC": "charcoal-purple background with lavender/teal/amber contrast, rounded cards, faint halo rings",
    "TECHNICAL_SCHEMATIC": "dark teal palette with cyan/amber/green diagram accents, square cards, subtle schematic grid",
    "PROCESS_SIMULATION": "dark slate palette with green/amber/blue state accents, rounded cards, restrained process tracks",
}

PACING_PRESETS = {"CALM": 0.72, "BALANCED": 0.48, "DYNAMIC": 0.32}
DEFAULT_RENDER_STYLE = "CLEAN_EDITORIAL"
DEFAULT_GENERATION_RENDER_STYLE = "REFERENCE_EDITORIAL"
GENERATED_RENDER_STYLES = tuple(RENDER_PROFILES)
DEFAULT_PACING_PRESET = "BALANCED"


def validate_render_selection(style: Any, pacing: Any) -> tuple[str, str]:
    if not isinstance(style, str) or style not in RENDER_PROFILES:
        raise ValueError("visual_style is not a supported WH rendering profile")
    if not isinstance(pacing, str) or pacing not in PACING_PRESETS:
        raise ValueError("pacing_preset is not a supported WH pacing preset")
    return style, pacing


def render_selection_from_plan(plan: dict[str, Any]) -> tuple[str, str]:
    """Resolve both explicit profile fields or the documented legacy defaults."""
    has_style = "visual_style" in plan
    has_pacing = "pacing_preset" in plan
    if has_style != has_pacing:
        raise ValueError("persisted plan has an incomplete visual rendering selection")
    if not has_style:
        return DEFAULT_RENDER_STYLE, DEFAULT_PACING_PRESET
    return validate_render_selection(plan["visual_style"], plan["pacing_preset"])


def persisted_plan_envelope_valid(
    value: Any, *, allow_beat_timing: bool,
) -> bool:
    """Exact envelope check shared by the persisted-plan pipeline stages."""
    base = {"video_plan_id", "lesson_id", "student_id", "title", "scenes", "status", "input_snapshot"}
    if not isinstance(value, dict):
        return False
    actual = set(value)
    if not base <= actual:
        return False
    style_fields = {"visual_style", "pacing_preset"}
    present_style_fields = actual & style_fields
    if present_style_fields not in (set(), style_fields):
        return False
    if present_style_fields and (
        not isinstance(value.get("visual_style"), str)
        or value["visual_style"] not in RENDER_PROFILES
        or not isinstance(value.get("pacing_preset"), str)
        or value["pacing_preset"] not in PACING_PRESETS
    ):
        return False
    allowed = base | present_style_fields
    if allow_beat_timing and "beat_timing" in actual:
        allowed.add("beat_timing")
    return actual == allowed
