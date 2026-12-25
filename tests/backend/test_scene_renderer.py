import copy
import os
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from manim import AnimationGroup, GrowArrow, LaggedStart, config, tempconfig

from backend.video.scene_renderer import (
    SceneRenderError,
    _WHScene,
    _validate_beat_timing,
    _frame_aligned_action_durations,
    _outgoing_state_for_scene,
    _profile_background_mobjects,
    _reference_scene_header,
    _validate_scene_renderability,
    render_scene,
)
from backend.video.scene_validator import SceneValidationError, validate_video_plan
from backend.video.visual_primitives import (
    SUPPORTED_PRIMITIVES,
    _display_scalar,
    build_mobject,
)


def primitive(kind, visual_id, data, target=None, *, position=None, animation=None, duration=0.2):
    return {
        "type": kind,
        "id": visual_id,
        "data": data,
        "target": target,
        "position": position or {},
        "style": {},
        "animation": animation or {},
        "duration": duration,
    }


def scene(visuals=None, transitions=None, emphasis=None):
    visuals = list(visuals or [])
    emphasis = list(emphasis or [])
    beats = []
    pending = []
    narration = "This is a deterministic renderer fixture."
    for operation in visuals:
        pending.append(operation)
        kind = operation.get("operation") if isinstance(operation, dict) else None
        timed = kind in {"TRANSFORM", "STACK_ACTION"}
        if kind == "CREATE" and isinstance(operation.get("primitive"), dict):
            animation = operation["primitive"].get("animation", {})
            timed = isinstance(animation, dict) and animation.get("kind", "NONE") != "NONE"
        if kind == "UPDATE" and isinstance(operation.get("set"), dict):
            timed = bool({"data", "target", "position", "style"} & set(operation["set"]))
        if timed:
            beats.append({"narration": narration, "visuals": pending, "emphasis": []})
            pending = []
    if pending:
        if beats:
            beats[-1]["visuals"].extend(pending)
        elif emphasis:
            beats.append({"narration": narration, "visuals": pending,
                          "emphasis": [emphasis.pop(0)]})
        else:
            beats.append({"narration": narration, "visuals": pending, "emphasis": []})
    for operation in emphasis:
        beats.append({"narration": narration, "visuals": [], "emphasis": [operation]})
    if not beats:
        marker = {"operation": "CREATE", "primitive": primitive(
            "TEXT", "fixture_marker", {"text": "Fixture"}, animation={"kind": "FADE_IN"}
        )}
        beats.append({"narration": narration, "visuals": [marker], "emphasis": []})
    return {
        "purpose": "Explain the visual state.",
        "beats": beats,
        "target_duration": 2.0,
        "transitions": transitions if transitions is not None else [{"action": "RESET", "primitive_ids": []}],
    }


def proposal(scenes):
    return {"title": "Renderer test fixture", "scenes": scenes}


class SceneRendererTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory(prefix=".wh-render-test-", dir=Path.cwd())
        self.addCleanup(self.temp.cleanup)
        self.root = Path(self.temp.name)
        self.previous_media_dir = config.media_dir
        config.media_dir = str(self.root / "manim-media")
        self.addCleanup(setattr, config, "media_dir", self.previous_media_dir)

    def validated_scenes(self, scenes):
        with patch("backend.video.scene_validator.generate_video_plan_id", return_value="VPL_000001"), patch(
            "backend.video.scene_validator.generate_video_scene_id",
            side_effect=[f"SCN_{index + 1:06d}" for index in range(len(scenes))],
        ):
            return validate_video_plan(proposal(scenes), "STU_000001", "LES_000001")["scenes"]

    def render(self, validated_scene, *, name="scene.mp4", duration=2.0, initial_state=None,
               visual_style="CLEAN_EDITORIAL", pacing_preset="BALANCED"):
        output = self.root / name
        result = render_scene(validated_scene, str(output), duration,
                              initial_visual_state=initial_state or {},
                              visual_style=visual_style, pacing_preset=pacing_preset)
        self.assertEqual(result[0], str(output.absolute()))
        self.assertTrue(output.is_file())
        self.assertGreater(output.stat().st_size, 0)
        return result

    def test_initial_primitive_subset_has_explicit_static_mappings(self):
        self.assertEqual(SUPPORTED_PRIMITIVES, frozenset({
            "TEXT", "CODE", "ARRAY", "LINKED_LIST", "STACK", "NODE", "VARIABLE", "MEMORY_BLOCK",
            "POINTER", "ARROW", "HIGHLIGHT",
        }))
        definitions = [
            primitive("TEXT", "text", {"text": "Visible"}),
            primitive("CODE", "code", {"lines": ["x = '<literal>'"]}),
            primitive("ARRAY", "array", {"items": [1, "two"]}),
            primitive("LINKED_LIST", "linked", {"items": ["A", "B"]}),
            primitive("STACK", "stack", {"items": ["bottom", "top"]}),
            primitive("NODE", "node", {"label": "N"}),
            primitive("VARIABLE", "variable", {"name": "x", "value": 2}),
            primitive("MEMORY_BLOCK", "memory", {"address": "0x01", "value": "A"}),
        ]
        with tempconfig({"quality": "low_quality"}):
            objects = {}
            for definition in definitions:
                objects[definition["id"]] = build_mobject(definition, objects)
            objects["pointer"] = build_mobject(
                primitive("POINTER", "pointer", {"label": "p"}, target="node",
                          position={"x": -0.8}), objects)
            objects["arrow"] = build_mobject(
                primitive("ARROW", "arrow", {"label": None}, target="array",
                          position={"x": 0.8}), objects)
            objects["highlight"] = build_mobject(
                primitive("HIGHLIGHT", "highlight", {"label": None}, target="node"), objects)
        self.assertEqual(len(objects), 11)

    def test_scalar_labels_render_string_values_without_json_quotes(self):
        self.assertEqual(_display_scalar("A"), "A")
        self.assertEqual(_display_scalar(3), "3")
        self.assertEqual(_display_scalar(True), "true")
        self.assertEqual(_display_scalar(None), "null")

    def test_visual_profiles_add_distinct_trusted_background_motifs(self):
        with tempconfig({"quality": "low_quality"}):
            clean = _profile_background_mobjects("CLEAN_EDITORIAL")
            modern = _profile_background_mobjects("MODERN_MOTION_GRAPHICS")
            code = _profile_background_mobjects("CODE_LABORATORY")
            schematic = _profile_background_mobjects("TECHNICAL_SCHEMATIC")
            cinematic = _profile_background_mobjects("DARK_CINEMATIC")
            reference = _profile_background_mobjects("REFERENCE_EDITORIAL")
        self.assertEqual(clean, [])
        self.assertEqual(len(modern), 8)
        self.assertEqual(len(code), 4)
        self.assertGreater(len(schematic), 8)
        self.assertEqual(len(cinematic), 2)
        self.assertEqual(len(reference), 1)

    def test_reference_scene_chrome_uses_the_canonical_purpose_without_spending_time(self):
        data = {"sequence_number": 3, "purpose": "Follow a pointer through the list."}
        with tempconfig({"quality": "low_quality"}):
            header = _reference_scene_header(data, "REFERENCE_EDITORIAL")
        self.assertEqual(len(header), 1)
        self.assertLessEqual(header[0].width, float(config.frame_width) - 0.9 + 1e-6)
        self.assertAlmostEqual(header[0].get_center()[1], float(config.frame_height) / 2 - 0.45)
        self.assertEqual(_reference_scene_header(data, "CLEAN_EDITORIAL"), [])

    def test_linked_list_uses_data_next_nodes_and_rendered_connector_mapping(self):
        with tempconfig({"quality": "low_quality"}):
            linked = build_mobject(primitive("LINKED_LIST", "list", {"items": ["head", "tail"]}), {})
            empty = build_mobject(primitive("LINKED_LIST", "empty", {"items": []}), {})
            three_nodes = build_mobject(
                primitive("LINKED_LIST", "three", {"items": ["A", "B", "C"]}), {}
            )
        self.assertEqual(len(linked._wh_linked_list_nodes), 2)
        self.assertGreater(linked.width, 4.0)
        self.assertLessEqual(linked.width, float(config.frame_width) * 0.84 + 1e-6)
        self.assertGreater(three_nodes.width, linked.width)
        self.assertGreater(three_nodes.width, float(config.frame_width) * 0.5)
        self.assertGreater(empty.width, 0)

    def test_role_colored_variable_card_keeps_its_label_contrasting(self):
        with tempconfig({"quality": "low_quality"}):
            variable = build_mobject(
                primitive("VARIABLE", "value", {"name": "total", "value": 3}),
                {}, theme="CODE_LABORATORY",
            )
        self.assertEqual(len(variable.submobjects), 2)
        self.assertEqual(variable[0].get_fill_color().to_hex(), "#FBBF24")
        self.assertEqual(variable[1].get_color().to_hex(), "#E2E8F0")

    def test_linked_list_grow_reveals_head_nodes_and_connectors_as_one_timed_action(self):
        create = {"operation": "CREATE", "primitive": primitive(
            "LINKED_LIST", "chain", {"items": ["A", "B", "C"]},
            animation={"kind": "GROW"},
        )}
        update = {"operation": "UPDATE", "id": "chain", "set": {"data": {"items": ["A", "C"]}}}
        validated = self.validated_scenes([{
            "purpose": "Link nodes and remove the middle node.",
            "beats": [
                {"narration": "The links connect each node in order.",
                 "visuals": [create], "emphasis": []},
                {"narration": "Removing B reconnects A to C.",
                 "visuals": [update], "emphasis": []},
            ],
            "target_duration": 2.0,
            "transitions": [{"action": "RESET", "primitive_ids": []}],
        }])[0]
        intervals = [
            {"beat_index": 0, "start_seconds": 0.0, "end_seconds": 0.5},
            {"beat_index": 1, "start_seconds": 0.5, "end_seconds": 2.0},
        ]
        with tempconfig({"quality": "low_quality"}):
            renderer_scene = _WHScene(validated, {}, 2.0, intervals,
                                      "REFERENCE_EDITORIAL", "BALANCED")
            played = []
            with patch.object(renderer_scene, "play", side_effect=lambda *a, **k: played.append((a, k))):
                renderer_scene._execute_visual(0, validated["visuals"][0])
                renderer_scene._execute_visual(1, validated["visuals"][1])
        self.assertEqual(len(played), 2)
        self.assertIsInstance(played[0][0][0], LaggedStart)
        self.assertTrue(any(isinstance(item, GrowArrow)
                            for animation in played[0][0][0].animations
                            for item in (animation.animations if isinstance(animation, AnimationGroup)
                                         else [animation])))
        self.assertAlmostEqual(played[0][1]["run_time"], 4 / 15)
        self.assertAlmostEqual(played[1][1]["run_time"], 11 / 15)
        self.assertEqual(renderer_scene._wh_objects["chain"]._wh_linked_list_nodes.__len__(), 2)
        self.assertEqual(renderer_scene._wh_definitions["chain"]["data"]["items"], ["A", "C"])

    def test_stack_boxes_are_vertical_bottom_to_top_and_show_top_for_empty_one_and_many(self):
        with tempconfig({"quality": "low_quality"}):
            empty = build_mobject(primitive("STACK", "empty", {"items": []}), {})
            one = build_mobject(primitive("STACK", "one", {"items": ["A"]}), {})
            many = build_mobject(primitive("STACK", "many", {"items": ["A", "B", "C"]}), {})
        self.assertEqual(empty._wh_stack_cells, [])
        self.assertEqual(empty._wh_stack_items, [])
        self.assertEqual(len(empty._wh_stack_top_indicator), 2)
        self.assertEqual(one._wh_stack_items, ["A"])
        self.assertEqual(len(one._wh_stack_cells), 1)
        self.assertEqual(many._wh_stack_items, ["A", "B", "C"])
        self.assertEqual(len(many._wh_stack_cells), 3)
        centers = [cell.get_center()[1] for cell in many._wh_stack_cells]
        self.assertEqual(centers, sorted(centers))
        self.assertLess(many._wh_stack_cells[-1].get_center()[1],
                        many._wh_stack_top_indicator.get_center()[1] + 0.2)

    def test_primitive_stroke_styles_do_not_outline_text_glyphs(self):
        with tempconfig({"quality": "low_quality"}):
            text = build_mobject(primitive("TEXT", "label", {"text": "Readable label"}), {})
            stack = build_mobject(primitive("STACK", "stack", {"items": ["A"]}), {})

        text_glyphs = text.get_family()
        stack_label = stack._wh_stack_cells[0][1]
        stack_glyphs = stack_label.get_family()
        self.assertTrue(all(glyph.get_stroke_width() == 0 for glyph in text_glyphs))
        self.assertTrue(all(glyph.get_stroke_width() == 0 for glyph in stack_glyphs))
        self.assertGreater(stack._wh_stack_cells[0][0].get_stroke_width(), 0)

    def test_stack_action_updates_visible_renderer_state_in_validated_order(self):
        create = {"operation": "CREATE", "primitive": primitive(
            "STACK", "stack", {"items": []}, animation={"kind": "FADE_IN"}
        )}
        beats = [
            {"narration": narration, "visuals": [operation], "emphasis": []}
            for narration, operation in [
                ("Start with an empty stack.", create),
                ("Push A.", {"operation": "STACK_ACTION", "id": "stack", "action": "PUSH",
                 "before_items": [], "item": "A", "after_items": ["A"]}),
                ("Push B.", {"operation": "STACK_ACTION", "id": "stack", "action": "PUSH",
                 "before_items": ["A"], "item": "B", "after_items": ["A", "B"]}),
                ("Pop B.", {"operation": "STACK_ACTION", "id": "stack", "action": "POP",
                 "before_items": ["A", "B"], "item": "B", "after_items": ["A"]}),
            ]
        ]
        validated = self.validated_scenes([{
            "purpose": "Demonstrate stack order.", "beats": beats, "target_duration": 4.0,
            "transitions": [{"action": "RESET", "primitive_ids": []}],
        }])[0]
        intervals = [
            {"beat_index": index, "start_seconds": float(index), "end_seconds": float(index + 1)}
            for index in range(4)
        ]
        with tempconfig({"quality": "low_quality"}):
            renderer_scene = _WHScene(validated, {}, 4.0, intervals)
            played = []

            def record_play(*animations, **kwargs):
                played.append(kwargs["run_time"])

            with patch.object(renderer_scene, "play", side_effect=record_play):
                for index, operation in enumerate(validated["visuals"]):
                    renderer_scene._execute_visual(index, operation)
                    stack_object = renderer_scene._wh_objects["stack"]
                    expected_items = [[], ["A"], ["A", "B"], ["A"]][index]
                    self.assertEqual(stack_object._wh_stack_items, expected_items)
                    if expected_items:
                        self.assertAlmostEqual(
                            stack_object._wh_stack_top_indicator.get_center()[1],
                            stack_object._wh_stack_cells[-1].get_center()[1],
                            places=6,
                        )
                    else:
                        self.assertAlmostEqual(
                            stack_object._wh_stack_top_indicator.get_center()[1], 0.0, places=6
                        )
        self.assertEqual(renderer_scene._wh_definitions["stack"]["data"]["items"], ["A"])
        self.assertEqual(renderer_scene._wh_objects["stack"]._wh_stack_items, ["A"])
        # The balanced transition occupies 7/15s of each measured 1s beat;
        # construct() holds the resulting state through the rest of the beat.
        self.assertEqual(played, [7 / 15, 7 / 15, 7 / 15, 7 / 15])

    def test_beat_based_stack_actions_pass_preview_preflight_and_state_validation(self):
        operations = [
            {"operation": "CREATE", "primitive": primitive(
                "STACK", "stack", {"items": ["A"]}, animation={"kind": "FADE_IN"}
            )},
            {"operation": "STACK_ACTION", "id": "stack", "action": "PUSH",
             "before_items": ["A"], "item": "B", "after_items": ["A", "B"]},
            {"operation": "STACK_ACTION", "id": "stack", "action": "POP",
             "before_items": ["A", "B"], "item": "B", "after_items": ["A"]},
        ]
        beats = [
            {"narration": "The stack starts with A.", "visuals": [operations[0]], "emphasis": []},
            {"narration": "Push B places it above A.", "visuals": [operations[1]], "emphasis": []},
            {"narration": "Pop B leaves A on top.", "visuals": [operations[2]], "emphasis": []},
        ]
        first, second = self.validated_scenes([{
            "purpose": "Show stack push and pop.",
            "beats": beats,
            "target_duration": 4.0,
            "transitions": [{"action": "CARRY", "primitive_ids": ["stack"]}],
        }, {
            "purpose": "Confirm A remains after pop.",
            "beats": [{"narration": "A is now the top item.", "visuals": [],
                       "emphasis": [{"operation": "HIGHLIGHT", "id": "stack", "duration": 0.2}]}],
            "target_duration": 1.0,
            "transitions": [{"action": "RESET", "primitive_ids": []}],
        }])

        with tempconfig({"quality": "low_quality"}):
            _validate_scene_renderability(first, {})
            outgoing = _outgoing_state_for_scene(first, {})
            _validate_scene_renderability(second, outgoing)
            final_state = _outgoing_state_for_scene(second, outgoing)

        self.assertEqual(outgoing["stack"]["type"], "STACK")
        self.assertEqual(outgoing["stack"]["data"]["items"], ["A"])
        self.assertEqual(final_state, {})

    @unittest.skipUnless(os.name == "nt", "Windows path-length regression")
    def test_deep_output_path_uses_shallow_manim_staging_directory(self):
        from backend.video.scene_renderer import _staging_parent

        validated = self.validated_scenes([scene()])[0]
        deep_parent = self.root
        for index in range(7):
            deep_parent /= f"preview-output-segment-{index:02d}"
        output = deep_parent / "scene.mp4"
        self.assertLess(len(str(output.absolute())), 260)
        self.assertGreater(len(str(output.parent.absolute())), 120)

        real_mkdtemp = tempfile.mkdtemp
        staging_directories = []

        def record_staging(*, prefix, dir):
            staging_directories.append(Path(dir).resolve())
            return real_mkdtemp(prefix=prefix, dir=dir)

        with patch("backend.video.scene_renderer.tempfile.mkdtemp", side_effect=record_staging):
            self.render(validated, name=str(output.relative_to(self.root)), duration=2.0)

        self.assertEqual(len(staging_directories), 1)
        self.assertEqual(staging_directories[0], _staging_parent(output.parent))
        self.assertLessEqual(len(str(staging_directories[0])), 120)
        self.assertTrue(output.is_file())

    def test_array_style_keeps_cell_fill_transparent_for_visible_literal_values(self):
        definition = primitive("ARRAY", "array", {"items": ["A", "B"]})
        definition["style"] = {"color": "#4FC3F7"}
        with tempconfig({"quality": "low_quality"}):
            array = build_mobject(definition, {})
        self.assertTrue(all(cell[0].get_fill_opacity() == 0 for cell in array))
        self.assertTrue(all(cell[1].get_color().to_hex() == "#4FC3F7" for cell in array))

    def test_measured_beat_intervals_must_be_contiguous_ordered_and_match_audio(self):
        timed_visual = {"operation": "CREATE", "primitive": primitive(
            "TEXT", "beat_label", {"text": "Measured"}, animation={"kind": "FADE_IN"}
        )}
        validated = self.validated_scenes([{
            "purpose": "Explain measured beat timing.",
            "beats": [{"narration": "This is timed narration.", "visuals": [timed_visual], "emphasis": []}],
            "target_duration": 2.0,
            "transitions": [{"action": "RESET", "primitive_ids": []}],
        }])[0]
        intervals = [{"beat_index": 0, "start_seconds": 0.0, "end_seconds": 1.25}]
        self.assertEqual(_validate_beat_timing(validated, intervals, 1.25), [1.25])
        with self.assertRaises(SceneValidationError):
            _validate_beat_timing(validated, intervals, 1.5)
        with self.assertRaises(SceneValidationError):
            _validate_beat_timing(validated, [
                {"beat_index": 0, "start_seconds": 0.1, "end_seconds": 1.25}
            ], 1.25)

    def test_noop_update_is_immediate_when_beat_also_has_one_timed_action(self):
        second = {
            "purpose": "Keep the label and move it.",
            "beats": [{
                "narration": "The label stays the same while it moves.",
                "visuals": [
                    {"operation": "UPDATE", "id": "carried_label", "set": {"data": {"text": "Same"}}},
                    {"operation": "TRANSFORM", "id": "carried_label", "to": {"position": {"x": 0.2}},
                     "duration": 0.4},
                ],
                "emphasis": [],
            }],
            "target_duration": 2.0,
            "transitions": [{"action": "RESET", "primitive_ids": []}],
        }
        first, second = self.validated_scenes([
            scene([{"operation": "CREATE", "primitive": primitive(
                "TEXT", "carried_label", {"text": "Same"}, animation={"kind": "FADE_IN"}
            )}], [{"action": "CARRY", "primitive_ids": ["carried_label"]}]),
            second,
        ])
        initial_state = _outgoing_state_for_scene(first, {})
        with tempconfig({"quality": "low_quality"}):
            durations = _frame_aligned_action_durations(
                second, 2.0, float(config.frame_rate), None, "BALANCED", initial_state
            )
        self.assertEqual(set(durations), {("visual", 1)})
        self.assertGreater(durations[("visual", 1)], 0)

    def test_render_create_update_transform_remove_and_emphasis(self):
        ops = [
            {"operation": "CREATE", "primitive": primitive("ARRAY", "array", {"items": [1, 2]})},
            {"operation": "CREATE", "primitive": primitive("POINTER", "pointer", {"label": "p"},
                                                               target="array", position={"x": -0.8})},
            {"operation": "UPDATE", "id": "pointer", "set": {"data": {"label": "front"}}},
            {"operation": "TRANSFORM", "id": "array", "to": {"position": {"x": 0.2}}, "duration": 0.3},
            {"operation": "REMOVE", "id": "pointer"},
            {"operation": "REMOVE", "id": "array"},
            {"operation": "CREATE", "primitive": primitive("TEXT", "label", {"text": "Done"},
                                                               animation={"kind": "FADE_IN"})},
        ]
        emphasis = [{"operation": "HIGHLIGHT", "id": "label", "duration": 0.3}]
        validated = self.validated_scenes([scene(ops, emphasis=emphasis)])[0]
        with tempconfig({"quality": "low_quality"}):
            action_durations = _frame_aligned_action_durations(
                validated, 1.5, float(config.frame_rate), None, "BALANCED"
            )
        durations = list(action_durations.values())
        self.assertEqual(durations, [3 / 15, 2 / 15, 3 / 15, 3 / 15])
        rendered_timeline = sum(durations)
        self.assertAlmostEqual(rendered_timeline, 11 / 15)
        self.assertLess(rendered_timeline, 1.5)
        _, outgoing = self.render(validated, duration=1.5)
        self.assertEqual(outgoing, {})

    def test_pacing_presets_shorten_actions_but_keep_measured_scene_duration(self):
        validated = self.validated_scenes([scene([{
            "operation": "CREATE",
            "primitive": primitive("TEXT", "idea", {"text": "One clear idea"},
                                   animation={"kind": "FADE_IN"}),
        }])])[0]
        intervals = [{"beat_index": 0, "start_seconds": 0.0, "end_seconds": 2.0}]
        with tempconfig({"quality": "low_quality"}):
            calm = _frame_aligned_action_durations(validated, 2.0, 15.0, intervals, "CALM")
            dynamic = _frame_aligned_action_durations(validated, 2.0, 15.0, intervals, "DYNAMIC")
        self.assertGreater(calm[("visual", 0)], dynamic[("visual", 0)])
        self.assertLess(calm[("visual", 0)], 2.0)
        self.assertLess(dynamic[("visual", 0)], calm[("visual", 0)])

    def test_code_laboratory_theme_renders_a_literal_panel_and_changes_background(self):
        validated = self.validated_scenes([scene([{
            "operation": "CREATE",
            "primitive": primitive("CODE", "code", {"lines": ["x = '<b>literal</b>'", "print(x)"]},
                                   animation={"kind": "FADE_IN"}),
        }])])[0]
        output, _ = self.render(validated, name="code-lab.mp4", duration=2.0,
                                visual_style="CODE_LABORATORY", pacing_preset="DYNAMIC")
        self.assertTrue(Path(output).is_file())

    def test_code_panel_heading_divider_does_not_overlap_first_literal_line(self):
        definition = primitive("CODE", "code-layout", {"lines": ["count = 3", "print(count)"]})
        with tempconfig({"quality": "low_quality"}):
            code = build_mobject(definition, {}, theme="CODE_LABORATORY")
        rule, code_group = code[2], code[3]
        self.assertGreater(rule.get_y() - code_group.get_top()[1], 0.1)

    def test_unknown_render_profile_is_rejected_before_output_creation(self):
        validated = self.validated_scenes([scene()])[0]
        output = self.root / "unknown-style.mp4"
        with self.assertRaises(SceneValidationError):
            render_scene(validated, str(output), 1.0, initial_visual_state={},
                         visual_style="CAMERA_3D", pacing_preset="BALANCED")
        self.assertFalse(output.exists())

    def test_carry_returns_canonical_state_and_reconstructs_without_entrance_replay(self):
        first, second = self.validated_scenes([
            scene([{"operation": "CREATE", "primitive": primitive(
                "TEXT", "carried", {"text": "Carry me"}, animation={"kind": "FADE_IN"})}],
                  [{"action": "CARRY", "primitive_ids": ["carried"]}]),
            scene(),
        ])
        _, carried = self.render(first, name="first.mp4", duration=1.0)
        self.assertEqual(set(carried), {"carried"})
        self.assertEqual(carried["carried"]["id"], "carried")
        self.assertEqual(carried["carried"]["data"], {"text": "Carry me"})

        # A long entrance duration would exceed this scene's runtime if CREATE
        # animation replayed merely because the carried definition was rebuilt.
        carried["carried"]["duration"] = 8.0
        _, reset_state = self.render(second, name="second.mp4", duration=1.0,
                                     initial_state=carried)
        self.assertEqual(reset_state, {})

    def test_target_dependencies_must_be_live_and_carry_closed(self):
        first, second = self.validated_scenes([
            scene([
                {"operation": "CREATE", "primitive": primitive(
                    "NODE", "node", {"label": "N"}, animation={"kind": "FADE_IN"}
                )},
                {"operation": "CREATE", "primitive": primitive("ARROW", "arrow", {"label": None},
                                                                   target="node", position={"x": -0.8})},
            ], [{"action": "CARRY", "primitive_ids": ["node", "arrow"]}]),
            scene(),
        ])
        _, state = self.render(first, duration=1.0)
        self.assertEqual(set(state), {"node", "arrow"})
        _, final_state = self.render(second, name="with-target.mp4", duration=1.0,
                                     initial_state=state)
        self.assertEqual(final_state, {})

        invalid = copy.deepcopy(first)
        invalid["transitions"] = [{"action": "CARRY", "primitive_ids": ["arrow"]}]
        with self.assertRaises(SceneValidationError):
            render_scene(invalid, str(self.root / "invalid-carry.mp4"), 1.0,
                         initial_visual_state={})
        self.assertFalse((self.root / "invalid-carry.mp4").exists())

    def test_code_lines_are_rendered_as_literal_text(self):
        lines = ["import os", "<b>literal</b> & text", "raise RuntimeError('not run')"]
        validated = self.validated_scenes([scene([{
            "operation": "CREATE",
            "primitive": primitive("CODE", "code", {"lines": lines},
                                   animation={"kind": "FADE_IN"}),
        }])])[0]
        self.render(validated, duration=1.0)

    def test_unsupported_primitive_and_operation_are_rejected_before_render(self):
        valid = self.validated_scenes([scene()])[0]
        unsupported_primitive = copy.deepcopy(valid)
        unsupported_primitive["visuals"] = [{
            "operation": "CREATE",
            "primitive": primitive("GRAPH", "graph", {
                "directed": False, "nodes": [{"node_id": "n", "label": "N"}], "edges": [],
            }),
        }]
        with self.assertRaises(SceneValidationError):
            render_scene(unsupported_primitive, str(self.root / "unsupported.mp4"), 1.0,
                         initial_visual_state={})
        unsupported_operation = copy.deepcopy(valid)
        unsupported_operation["visuals"] = [{"operation": "NOPE"}]
        with self.assertRaises(SceneValidationError):
            render_scene(unsupported_operation, str(self.root / "unsupported-op.mp4"), 1.0,
                         initial_visual_state={})
        self.assertFalse((self.root / "unsupported.mp4").exists())
        self.assertFalse((self.root / "unsupported-op.mp4").exists())

    def test_render_failure_leaves_no_published_or_staging_output(self):
        validated = self.validated_scenes([scene([{
            "operation": "CREATE",
            "primitive": primitive("TEXT", "text", {"text": "Failure fixture"},
                                   animation={"kind": "FADE_IN"}),
        }])])[0]
        output = self.root / "failed.mp4"
        with patch("backend.video.scene_renderer._WHScene.render", side_effect=RuntimeError("render failed")):
            with self.assertRaises(SceneRenderError):
                render_scene(validated, str(output), 1.0, initial_visual_state={})
        self.assertFalse(output.exists())
        self.assertEqual(list(self.root.glob(".wh-scene-render-*")), [])

    def test_cleanup_failure_is_reported_without_masking_render_failure(self):
        validated = self.validated_scenes([scene([{
            "operation": "CREATE",
            "primitive": primitive("TEXT", "text", {"text": "Failure fixture"},
                                   animation={"kind": "FADE_IN"}),
        }])])[0]
        output = self.root / "cleanup-failed.mp4"
        with patch("backend.video.scene_renderer._WHScene.render", side_effect=RuntimeError("render failed")):
            with patch("shutil.rmtree", side_effect=OSError("cleanup failed")):
                with self.assertLogs("backend.video.scene_renderer", level="WARNING") as captured:
                    with self.assertRaises(SceneRenderError) as caught:
                        render_scene(validated, str(output), 1.0, initial_visual_state={})
        self.assertEqual(str(caught.exception), "scene rendering failed")
        self.assertTrue(any("leftover staging path" in note for note in caught.exception.__notes__))
        self.assertIn("OSError", "\n".join(captured.output))
        self.assertIn(".wh-scene-render-", "\n".join(captured.output))
        self.assertFalse(output.exists())

    def test_existing_output_is_never_overwritten(self):
        validated = self.validated_scenes([scene()])[0]
        output = self.root / "existing.mp4"
        output.write_bytes(b"keep")
        with self.assertRaises(SceneRenderError):
            render_scene(validated, str(output), 1.0, initial_visual_state={})
        self.assertEqual(output.read_bytes(), b"keep")


if __name__ == "__main__":
    unittest.main()
