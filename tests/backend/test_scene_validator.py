import copy
import unittest
from unittest.mock import patch

from backend.video.scene_validator import SceneValidationError, validate_video_plan


def primitive(kind, visual_id, data, target=None):
    return {
        "type": kind,
        "id": visual_id,
        "data": data,
        "target": target,
        "position": {},
        "style": {},
        "animation": {"kind": "FADE_IN"},
        "duration": 1.0,
    }


def scene(visuals=None, transitions=None, emphasis=None):
    # Fixtures express the canonical one-narrated-action-per-beat contract.
    # Immediate operations are grouped with the next timed visual action;
    # trailing state cleanup follows the last action in that beat.
    operations = list(visuals or [])
    beats = []
    pending = []
    for operation in operations:
        pending.append(operation)
        kind = operation.get("operation") if isinstance(operation, dict) else None
        timed = kind in {"TRANSFORM", "STACK_ACTION"}
        if kind == "CREATE" and isinstance(operation.get("primitive"), dict):
            timed = operation["primitive"].get("animation", {}).get("kind", "NONE") != "NONE"
        if kind == "UPDATE" and isinstance(operation.get("set"), dict):
            timed = bool({"data", "target", "position", "style"} & set(operation["set"]))
        if timed:
            beats.append({"narration": "This object represents the idea.",
                          "visuals": pending, "emphasis": []})
            pending = []
    if pending:
        if beats:
            beats[-1]["visuals"].extend(pending)
        else:
            beats.append({"narration": "This object represents the idea.",
                          "visuals": pending, "emphasis": []})
    for operation in emphasis or []:
        beats.append({"narration": "This object represents the idea.",
                      "visuals": [], "emphasis": [operation]})
    if not beats:
        beats.append({"narration": "This object represents the idea.",
                      "visuals": [], "emphasis": []})
    return {
        "purpose": "Explain the visual state.",
        "beats": beats,
        "target_duration": 4.0,
        "transitions": transitions if transitions is not None else [{"action": "RESET", "primitive_ids": []}],
    }


def plan(scenes, **extra):
    value = {"title": "A validated plan", "scenes": scenes}
    value.update(extra)
    return value


class SceneValidatorTests(unittest.TestCase):
    def validate(self, value):
        with patch("backend.video.scene_validator.generate_video_plan_id", return_value="VPL_000001"), patch(
            "backend.video.scene_validator.generate_video_scene_id",
            side_effect=[f"SCN_{index:06d}" for index in range(1, len(value["scenes"]) + 1)],
        ):
            return validate_video_plan(value, "STU_000001", "LES_000001")

    def assert_invalid(self, value, field_part=None):
        with self.assertRaises(SceneValidationError) as caught:
            self.validate(value)
        self.assertTrue(caught.exception.errors)
        if field_part:
            self.assertTrue(any(field_part in item.get("field", "") or field_part in item.get("message", "")
                                for item in caught.exception.errors), caught.exception.errors)
        return caught.exception.errors

    def test_documented_two_scene_example_and_python_owned_ids(self):
        proposed = plan([
            scene(
                [{"operation": "CREATE", "primitive": primitive("TEXT", "label_1", {"text": "Sorted"})}],
                [{"action": "CARRY", "primitive_ids": ["label_1"]}],
            ),
            scene(
                transitions=[{"action": "RESET", "primitive_ids": []}],
                emphasis=[{"operation": "HIGHLIGHT", "id": "label_1", "duration": 1.5}],
            ),
        ])
        original = copy.deepcopy(proposed)
        result = self.validate(proposed)
        self.assertEqual(proposed, original)
        self.assertEqual(result["status"], "VALIDATED")
        self.assertEqual([item["scene_id"] for item in result["scenes"]], ["SCN_000001", "SCN_000002"])
        self.assertEqual([item["sequence_number"] for item in result["scenes"]], [1, 2])
        self.assertEqual(result["video_plan_id"], "VPL_000001")
        self.assertEqual(result["visual_style"], "CLEAN_EDITORIAL")
        self.assertEqual(result["pacing_preset"], "BALANCED")

    def test_plan_render_selection_is_closed_and_backward_compatible(self):
        candidate = plan([scene([{"operation": "CREATE", "primitive": primitive(
            "TEXT", "label", {"text": "A"}
        )}])])
        candidate["visual_style"] = "TECHNICAL_SCHEMATIC"
        candidate["pacing_preset"] = "DYNAMIC"
        result = self.validate(candidate)
        self.assertEqual(result["visual_style"], "TECHNICAL_SCHEMATIC")
        self.assertEqual(result["pacing_preset"], "DYNAMIC")

        invalid = copy.deepcopy(candidate)
        invalid["visual_style"] = "CAMERA_3D"
        self.assert_invalid(invalid, "visual_style")
        invalid = copy.deepcopy(candidate)
        del invalid["pacing_preset"]
        self.assert_invalid(invalid, "visual_style")

    def test_all_twenty_documented_primitive_data_schemas(self):
        definitions = [
            primitive("TEXT", "text", {"text": "Text"}),
            primitive("CODE", "code", {"lines": ["for i in range(3):", "    print(i)"]}),
            primitive("ARRAY", "array", {"items": [1, "two", None]}),
            primitive("NODE", "node", {"label": "N"}),
            primitive("LINKED_LIST", "list", {"items": ["a", "b"]}),
            primitive("STACK", "stack", {"items": ["bottom", "top"]}),
            primitive("QUEUE", "queue", {"items": ["front", "back"]}),
            primitive("TREE", "tree", {"root_id": "r", "nodes": [
                {"node_id": "r", "label": "root", "parent_id": None, "side": None},
                {"node_id": "l", "label": "left", "parent_id": "r", "side": "LEFT"},
            ]}),
            primitive("GRAPH", "graph", {"directed": False, "nodes": [
                {"node_id": "a", "label": "A"}, {"node_id": "b", "label": "B"}],
                "edges": [{"from": "a", "to": "b", "label": None}]}),
            primitive("TABLE", "table", {"columns": ["Name", "Value"], "rows": [["x", "1"]]}),
            primitive("NUMBER_LINE", "numberline", {"minimum": 0, "maximum": 4, "step": 1,
                "markers": [{"value": 2, "label": "middle"}]}),
            primitive("FLOWCHART", "flow", {"nodes": [
                {"node_id": "s", "label": "Start", "shape": "START"},
                {"node_id": "e", "label": "End", "shape": "END"}],
                "edges": [{"from": "s", "to": "e", "label": None}]}),
            primitive("VARIABLE", "variable", {"name": "x", "value": 3}),
            primitive("POINTER", "pointer", {"label": "p"}, target="node"),
            primitive("ARROW", "arrow", {"label": None}, target="array"),
            primitive("HIGHLIGHT", "outline", {"label": None}, target="stack"),
            primitive("COMPARISON", "comparison", {"left_label": "A", "right_label": "B"}),
            primitive("TRANSFORMATION", "transformation", {"before": "A", "after": "B"}),
            primitive("LOOP", "loop", {"variable": "i", "start": 0, "stop": 4, "step": 2}),
            primitive("MEMORY_BLOCK", "memory", {"address": "0x01", "value": "A"}),
        ]
        operations = [{"operation": "CREATE", "primitive": item} for item in definitions]
        result = self.validate(plan([
            scene(operations, [{"action": "CARRY", "primitive_ids": ["stack"]}]),
            scene(transitions=[{"action": "RESET", "primitive_ids": []}],
                  emphasis=[{"operation": "HIGHLIGHT", "id": "stack", "duration": 0.5}]),
        ]))
        self.assertEqual(len(result["scenes"][0]["visuals"]), 20)

    def test_stack_push_pop_state_and_explicit_action_order(self):
        operations = [
            {"operation": "CREATE", "primitive": primitive("STACK", "stack", {"items": []})},
            {"operation": "STACK_ACTION", "id": "stack", "action": "PUSH",
             "before_items": [], "item": "A", "after_items": ["A"]},
            {"operation": "STACK_ACTION", "id": "stack", "action": "PUSH",
             "before_items": ["A"], "item": "B", "after_items": ["A", "B"]},
            {"operation": "STACK_ACTION", "id": "stack", "action": "POP",
             "before_items": ["A", "B"], "item": "B", "after_items": ["A"]},
        ]
        result = self.validate(plan([
            scene(operations, [{"action": "CARRY", "primitive_ids": ["stack"]}]),
            scene(transitions=[{"action": "RESET", "primitive_ids": []}],
                  emphasis=[{"operation": "HIGHLIGHT", "id": "stack", "duration": 0.5}]),
        ]))
        validated = result["scenes"][0]
        self.assertEqual(len(validated["beats"]), 4)
        self.assertEqual([op["after_items"] for op in validated["visuals"] if op["operation"] == "STACK_ACTION"],
                         [["A"], ["A", "B"], ["A"]])
        from backend.video.scene_renderer import _outgoing_state_for_scene
        outgoing = _outgoing_state_for_scene(validated, {})
        self.assertEqual(outgoing["stack"]["data"]["items"], ["A"])

    def test_teaching_beats_are_subject_neutral_for_non_stack_state_changes(self):
        proposal_data = plan([{
            "purpose": "Build and update a generic array example.",
            "beats": [
                {"narration": "Start with an empty array.", "visuals": [{
                    "operation": "CREATE", "primitive": primitive("ARRAY", "array", {"items": []})
                }], "emphasis": []},
                {"narration": "Add A to the array.", "visuals": [
                    {"operation": "UPDATE", "id": "array", "set": {"data": {"items": ["A"]}}},
                ], "emphasis": []},
                {"narration": "Move the array to make room for the next example.", "visuals": [
                    {"operation": "TRANSFORM", "id": "array", "to": {"position": {"x": 0.2}},
                     "duration": 0.4},
                ], "emphasis": []},
            ],
            "target_duration": 4.0,
            "transitions": [{"action": "RESET", "primitive_ids": []}],
        }])
        result = self.validate(proposal_data)
        validated = result["scenes"][0]
        self.assertEqual(validated["narration"],
                         "Start with an empty array. Add A to the array. "
                         "Move the array to make room for the next example.")
        self.assertEqual(len(validated["beats"]), 3)
        self.assertEqual(validated["beats"][1]["visual_start"], 1)
        self.assertEqual(validated["beats"][1]["visual_end"], 2)
        self.assertEqual(validated["visuals"][1]["operation"], "UPDATE")
        self.assertEqual(validated["beats"][2]["visual_start"], 2)
        self.assertEqual(validated["beats"][2]["visual_end"], 3)
        self.assertEqual(validated["visuals"][2]["operation"], "TRANSFORM")

    def test_empty_pop_wrong_before_state_and_direct_stack_data_update_are_rejected(self):
        create = {"operation": "CREATE", "primitive": primitive("STACK", "stack", {"items": []})}
        empty_pop = {"operation": "STACK_ACTION", "id": "stack", "action": "POP",
                     "before_items": [], "item": "A", "after_items": []}
        self.assert_invalid(plan([scene([create, empty_pop])]), "empty stack")

        wrong_before = {"operation": "STACK_ACTION", "id": "stack", "action": "PUSH",
                        "before_items": ["old"], "item": "A", "after_items": ["old", "A"]}
        self.assert_invalid(plan([scene([create, wrong_before])]), "live stack state")

        direct_update = {"operation": "UPDATE", "id": "stack", "set": {"data": {"items": ["A"]}}}
        self.assert_invalid(plan([scene([create, direct_update])]), "STACK_ACTION")

        blank_item = {"operation": "STACK_ACTION", "id": "stack", "action": "PUSH",
                      "before_items": [], "item": " ", "after_items": [" "]}
        self.assert_invalid(plan([scene([create, blank_item])]), "item")

        blank_before = {"operation": "STACK_ACTION", "id": "stack", "action": "PUSH",
                        "before_items": ["  "], "item": "A", "after_items": ["  ", "A"]}
        self.assert_invalid(plan([scene([create, blank_before])]), "before_items")

        blank_after = {"operation": "STACK_ACTION", "id": "stack", "action": "PUSH",
                       "before_items": [], "item": "A", "after_items": ["\t"]}
        self.assert_invalid(plan([scene([create, blank_after])]), "after_items")

    def test_update_transform_remove_and_emphasis_operations(self):
        first = scene(
            [{"operation": "CREATE", "primitive": primitive("TEXT", "label", {"text": "Before"})}],
            [{"action": "CARRY", "primitive_ids": ["label"]}],
        )
        second = scene(
            [
                {"operation": "UPDATE", "id": "label", "set": {"data": {"text": "After"}}},
                {"operation": "TRANSFORM", "id": "label", "to": {"position": {"x": 0.5}, "style": {"opacity": 0.8}}, "duration": 0.5},
            ],
            [{"action": "RESET", "primitive_ids": []}],
            [{"operation": "HIGHLIGHT", "id": "label", "duration": 1.0}],
        )
        self.validate(plan([first, second]))
        self.validate(plan([scene([
            {"operation": "CREATE", "primitive": primitive("TEXT", "gone", {"text": "Temporary"})},
            {"operation": "REMOVE", "id": "gone"},
        ])]))

    def test_code_lines_are_literal_json_data_and_not_classified(self):
        lines = ["import os", "<b>display literally</b>", "raise RuntimeError('not run')"]
        result = self.validate(plan([scene([
            {"operation": "CREATE", "primitive": primitive("CODE", "sample", {"lines": lines})}
        ])]))
        self.assertEqual(result["scenes"][0]["visuals"][0]["primitive"]["data"]["lines"], lines)

    def test_rejects_extra_fields_missing_fields_and_non_json_values(self):
        self.assert_invalid(plan([scene()], unexpected=True), "video_plan")
        bad_scene = scene()
        bad_scene["scene_id"] = "SCN_000099"
        self.assert_invalid(plan([bad_scene]), "scene_id")
        bad = scene([{"operation": "CREATE", "primitive": primitive("TEXT", "x", {"text": "ok"})}])
        bad["beats"][0]["visuals"][0]["primitive"]["animation"] = {"kind": "WIGGLE"}
        self.assert_invalid(plan([bad]), "animation.kind")
        self.assert_invalid(plan([scene([{"operation": "NOPE"}])]), "operation")
        self.assert_invalid(plan([scene([{"operation": "CREATE", "primitive": primitive("TEXT", "x", {"text": float("nan")})}])]), "JSON-compatible")

    def test_rejects_invalid_primitive_payloads_and_properties(self):
        for kind, data in [
            ("UNKNOWN", {}), ("CODE", {"lines": []}),
            ("TREE", {"root_id": "r", "nodes": [{"node_id": "r", "label": "r", "parent_id": None, "side": "LEFT"}]}),
            ("GRAPH", {"directed": True, "nodes": [{"node_id": "a", "label": "A"}], "edges": [{"from": "a", "to": "missing", "label": None}]}),
            ("TABLE", {"columns": ["A"], "rows": [["x", "y"]]}),
            ("NUMBER_LINE", {"minimum": 0, "maximum": 1000, "step": 1, "markers": []}),
            ("LOOP", {"variable": "i", "start": 0, "stop": 5, "step": 2}),
        ]:
            with self.subTest(kind=kind):
                self.assert_invalid(plan([scene([{"operation": "CREATE", "primitive": primitive(kind, "p", data)}])]))
        wrong_target = primitive("POINTER", "p", {"label": "p"}, target="text")
        self.assert_invalid(plan([scene([
            {"operation": "CREATE", "primitive": primitive("TEXT", "text", {"text": "t"})},
            {"operation": "CREATE", "primitive": wrong_target},
        ])]), "target")
        bad_style = primitive("TEXT", "bad-style", {"text": "x"})
        bad_style["style"] = {"color": "red", "shadow": True}
        self.assert_invalid(plan([scene([{"operation": "CREATE", "primitive": bad_style}])]), "style")
        bad_position = primitive("TEXT", "bad-position", {"text": "x"})
        bad_position["position"] = {"x": 1.1}
        self.assert_invalid(plan([scene([{"operation": "CREATE", "primitive": bad_position}])]), "position.x")

    def test_rejects_bad_operation_order_and_reference_lifecycles(self):
        self.assert_invalid(plan([scene([{"operation": "UPDATE", "id": "missing", "set": {"data": {"text": "x"}}}])]), "id")
        self.assert_invalid(plan([scene([{"operation": "REMOVE", "id": "missing"}])]), "id")
        self.assert_invalid(plan([scene([{"operation": "CREATE", "primitive": primitive("TEXT", "x", {"text": "x"})},
                                         {"operation": "CREATE", "primitive": primitive("TEXT", "x", {"text": "x"})}])]), "primitive.id")
        self.assert_invalid(plan([scene([{"operation": "CREATE", "primitive": primitive("TEXT", "x", {"text": "x"})},
                                         {"operation": "REMOVE", "id": "x"},
                                         {"operation": "CREATE", "primitive": primitive("TEXT", "x", {"text": "again"})}])]), "primitive.id")

    def test_target_dependencies_are_checked_on_create_and_update(self):
        missing_on_create = primitive("POINTER", "p", {"label": "p"}, target="absent")
        self.assert_invalid(plan([scene([{"operation": "CREATE", "primitive": missing_on_create}])]), "target")

        incompatible_on_create = primitive("POINTER", "p", {"label": "p"}, target="text")
        self.assert_invalid(plan([scene([
            {"operation": "CREATE", "primitive": primitive("TEXT", "text", {"text": "label"})},
            {"operation": "CREATE", "primitive": incompatible_on_create},
        ])]), "target")

        missing_on_update = plan([scene([
            {"operation": "CREATE", "primitive": primitive("NODE", "node", {"label": "N"})},
            {"operation": "CREATE", "primitive": primitive("POINTER", "p", {"label": "p"}, target="node")},
            {"operation": "UPDATE", "id": "p", "set": {"target": "absent"}},
        ])])
        self.assert_invalid(missing_on_update, "set.target")

        incompatible_on_update = plan([scene([
            {"operation": "CREATE", "primitive": primitive("NODE", "node", {"label": "N"})},
            {"operation": "CREATE", "primitive": primitive("TEXT", "text", {"text": "T"})},
            {"operation": "CREATE", "primitive": primitive("POINTER", "p", {"label": "p"}, target="node")},
            {"operation": "UPDATE", "id": "p", "set": {"target": "text"}},
        ])])
        self.assert_invalid(incompatible_on_update, "set.target")

    def test_cannot_remove_target_while_dependent_is_live(self):
        self.assert_invalid(plan([scene([
            {"operation": "CREATE", "primitive": primitive("NODE", "node", {"label": "N"})},
            {"operation": "CREATE", "primitive": primitive("POINTER", "pointer", {"label": "p"}, target="node")},
            {"operation": "REMOVE", "id": "node"},
        ])]), "depend")

    def test_remove_dependent_before_target_is_valid(self):
        self.validate(plan([scene([
            {"operation": "CREATE", "primitive": primitive("NODE", "node", {"label": "N"})},
            {"operation": "CREATE", "primitive": primitive("POINTER", "pointer", {"label": "p"}, target="node")},
            {"operation": "REMOVE", "id": "pointer"},
            {"operation": "REMOVE", "id": "node"},
        ])]))

    def test_retarget_dependent_before_removing_former_target_is_valid(self):
        self.validate(plan([scene([
            {"operation": "CREATE", "primitive": primitive("NODE", "node_a", {"label": "A"})},
            {"operation": "CREATE", "primitive": primitive("ARRAY", "array", {"items": []})},
            {"operation": "CREATE", "primitive": primitive("POINTER", "pointer", {"label": "p"}, target="node_a")},
            {"operation": "UPDATE", "id": "pointer", "set": {"target": "array"}},
            {"operation": "REMOVE", "id": "node_a"},
        ])]))

    def test_carry_requires_direct_target_and_accepts_dependency_closure(self):
        operations = [
            {"operation": "CREATE", "primitive": primitive("NODE", "node", {"label": "N"})},
            {"operation": "CREATE", "primitive": primitive("POINTER", "pointer", {"label": "p"}, target="node")},
        ]
        missing_target = plan([
            scene(operations, [{"action": "CARRY", "primitive_ids": ["pointer"]}]),
            scene(),
        ])
        self.assert_invalid(missing_target, "dependency")

        complete = plan([
            scene(operations, [{"action": "CARRY", "primitive_ids": ["pointer", "node"]}]),
            scene(emphasis=[{"operation": "HIGHLIGHT", "id": "pointer", "duration": 0.5}]),
        ])
        self.validate(complete)

    def test_carry_requires_transitive_target_closure(self):
        operations = [
            {"operation": "CREATE", "primitive": primitive("NODE", "node", {"label": "N"})},
            {"operation": "CREATE", "primitive": primitive("ARROW", "arrow_1", {"label": None}, target="node")},
            {"operation": "CREATE", "primitive": primitive("ARROW", "arrow_2", {"label": None}, target="arrow_1")},
        ]
        self.assert_invalid(plan([
            scene(operations, [{"action": "CARRY", "primitive_ids": ["arrow_2", "arrow_1"]}]),
            scene(),
        ]), "dependency")
        self.validate(plan([
            scene(operations, [{"action": "CARRY", "primitive_ids": ["arrow_2", "arrow_1", "node"]}]),
            scene(emphasis=[{"operation": "HIGHLIGHT", "id": "arrow_2", "duration": 0.5}]),
        ]))

    def test_reset_clears_live_state_without_carry_closure(self):
        self.validate(plan([scene([
            {"operation": "CREATE", "primitive": primitive("NODE", "node", {"label": "N"})},
            {"operation": "CREATE", "primitive": primitive("POINTER", "pointer", {"label": "p"}, target="node")},
        ], [{"action": "RESET", "primitive_ids": []}])]))

    def test_target_removal_check_uses_exact_operation_state(self):
        self.validate(plan([scene([
            {"operation": "CREATE", "primitive": primitive("NODE", "node", {"label": "N"})},
            {"operation": "CREATE", "primitive": primitive("POINTER", "pointer", {"label": "p"}, target="node")},
            {"operation": "REMOVE", "id": "pointer"},
            {"operation": "REMOVE", "id": "node"},
        ])]))

    def test_enforces_carry_reset_and_final_reset_rules(self):
        self.assert_invalid(plan([scene(transitions=[{"action": "CARRY", "primitive_ids": ["absent"]}])]), "primitive_ids")
        self.assert_invalid(plan([scene(transitions=[{"action": "CARRY", "primitive_ids": []}])]), "transitions")
        self.assert_invalid(plan([scene(transitions=[{"action": "RESET", "primitive_ids": ["x"]}])]), "primitive_ids")
        self.assert_invalid(plan([scene(transitions=[{"action": "CARRY", "primitive_ids": ["x"]}])]), "final scene")
        self.assert_invalid(plan([
            scene([{"operation": "CREATE", "primitive": primitive("TEXT", "x", {"text": "x"})}],
                  [{"action": "CARRY", "primitive_ids": ["x"]}]),
            scene([{"operation": "UPDATE", "id": "x", "set": {"type": "CODE"}}]),
        ]), "type")

    def test_malformed_nested_values_are_rejected_as_validation_errors(self):
        bad_graph = primitive("GRAPH", "graph", {
            "directed": True,
            "nodes": [{"node_id": "n", "label": "Node"}],
            "edges": [{"from": [], "to": "n", "label": None}],
        })
        self.assert_invalid(plan([scene([{"operation": "CREATE", "primitive": bad_graph}])]), "edges")
        self.assert_invalid(plan([scene(transitions=[{"action": [], "primitive_ids": []}])]), "action")


if __name__ == "__main__":
    unittest.main()
