"""In-memory extension registry tests; no Service, files, network or cleanup.

Run: python -X utf8 -B -m unittest discover -s tests -p test_metadata_extensions.py -v
"""
import copy
import json
import unittest
from unittest.mock import patch

from agent_knowledge.records.metadata_extensions import ExtensionRegistry
from agent_knowledge.storage.safeio import KBError


REVIEW = "personal.review.v1"
CUSTOM = "example.metadata.v1"


def schema(fields=None):
    return {"description": "Synthetic extension schema.", "fields": {} if fields is None else fields}


def field(kind="string", **overrides):
    result = {"type": kind, "required": False}
    if kind == "string":
        result["max_length"] = 8
    elif kind == "string_list":
        result["max_items"] = 2
    result.update(overrides)
    return result


def json_size(value):
    return len(json.dumps(value, ensure_ascii=False, allow_nan=False,
                          separators=(",", ":")).encode("utf-8"))


class HookObject:
    def __deepcopy__(self, memo):
        raise AssertionError("A data object executed a copy hook")

    def __call__(self, *args):
        raise AssertionError("A callback was executed")


class HookDict(dict):
    def items(self):
        raise AssertionError("A custom mapping was read")

    def __deepcopy__(self, memo):
        raise AssertionError("A mapping executed a copy hook")


class HookList(list):
    def __iter__(self):
        raise AssertionError("A custom list was read")


class HookString(str):
    def __str__(self):
        raise AssertionError("A custom string was read")


class HookInteger(int):
    def __int__(self):
        raise AssertionError("A custom integer was read")


class HookMeta(type):
    def __eq__(cls, other):
        raise AssertionError("A metaclass comparison was executed")


class HookTypedObject(metaclass=HookMeta):
    pass


class MetadataExtensionTests(unittest.TestCase):
    def setUp(self):
        self.registry = ExtensionRegistry()

    def assertCode(self, code, function, *args, **kwargs):
        with self.assertRaises(KBError) as caught:
            function(*args, **kwargs)
        self.assertEqual(code, caught.exception.code)

    def invalidDefinition(self, definition):
        self.assertCode("invalid_extension_definition", ExtensionRegistry, {CUSTOM: definition})

    def test_empty_extensions_and_builtin_description(self):
        original = {}
        result = self.registry.validate(original)
        self.assertEqual({}, result)
        self.assertIsNot(original, result)
        description = self.registry.describe()
        self.assertEqual({REVIEW}, set(description))
        self.assertEqual({"description", "fields"}, set(description[REVIEW]))
        self.assertTrue(description[REVIEW]["fields"]["trigger"]["required"])
        self.assertFalse(description[REVIEW]["fields"]["note"]["required"])

    def test_all_builtin_triggers_and_note_boundary(self):
        for trigger in ("source_update", "component_update", "conflicting_feedback", "manual"):
            with self.subTest(trigger=trigger):
                data = {REVIEW: {"trigger": trigger, "note": "\u4e2d" * 500}}
                self.assertEqual(data, self.registry.validate(data))
        self.assertEqual({REVIEW: {"trigger": "manual"}},
                         self.registry.validate({REVIEW: {"trigger": "manual"}}))
        self.assertCode("invalid_extension", self.registry.validate,
                        {REVIEW: {"trigger": "manual", "note": "x" * 501}})

    def test_known_extension_object_missing_field_and_unknown_keys(self):
        for value in (None, [], True, 1, "manual", {}, {"note": "missing trigger"},
                      {"trigger": "manual", "extra": 1}, {"trigger": "Manual"}):
            with self.subTest(value=value):
                self.assertCode("invalid_extension", self.registry.validate, {REVIEW: value})

    def test_builtin_strict_types(self):
        for value in (None, False, 0, 1.0, [], {}, HookString("manual")):
            with self.subTest(value_type=type(value).__name__):
                self.assertCode("invalid_extension", self.registry.validate,
                                {REVIEW: {"trigger": value}})
                self.assertCode("invalid_extension", self.registry.validate,
                                {REVIEW: {"trigger": "manual", "note": value}})

    def test_valid_additional_schema_and_instance_isolation(self):
        definitions = {CUSTOM: schema({"title": field(required=True),
                                      "active": field("boolean"),
                                      "count": field("integer"),
                                      "tags": field("string_list", max_length=5)})}
        registry = ExtensionRegistry(definitions)
        data = {CUSTOM: {"title": "example", "active": True, "count": -1, "tags": ["one", "two"]}}
        self.assertEqual(data, registry.validate(data, [CUSTOM]))
        self.assertEqual({REVIEW, CUSTOM}, set(registry.describe()))
        self.assertNotIn(CUSTOM, ExtensionRegistry().describe())

    def test_definitions_and_describe_are_deeply_detached(self):
        definitions = {CUSTOM: schema({"value": field(enum=["a", "b"])})}
        expected = copy.deepcopy(definitions)
        registry = ExtensionRegistry(definitions)
        definitions[CUSTOM]["fields"]["value"]["enum"].append("external")
        description = registry.describe()
        description[CUSTOM]["fields"]["value"]["enum"].append("returned")
        description[REVIEW]["fields"]["trigger"]["enum"].append("external")
        self.assertEqual(expected[CUSTOM], registry.describe()[CUSTOM])
        self.assertEqual(self.registry.describe()[REVIEW], registry.describe()[REVIEW])
        for value in ("external", "returned"):
            self.assertCode("invalid_extension", registry.validate, {CUSTOM: {"value": value}})

    def test_builtin_override_and_non_dict_definitions_rejected(self):
        self.assertCode("invalid_extension_definition", ExtensionRegistry,
                        {REVIEW: self.registry.describe()[REVIEW]})
        for definitions in ([], [(CUSTOM, schema()), (CUSTOM, schema())], (), "module:factory",
                            HookDict(), HookObject(), False, {1: schema()}):
            with self.subTest(definition_type=type(definitions).__name__):
                self.assertCode("invalid_extension_definition", ExtensionRegistry, definitions)

    def test_schema_shape_rejected(self):
        cases = [None, [], {}, {"description": "test"}, {"fields": {}},
                 {"description": "", "fields": {}}, {"description": " \n", "fields": {}},
                 {"description": 1, "fields": {}}, {"description": HookString("test"), "fields": {}},
                 {"description": "test", "fields": []}, schema({"Bad-Field": field()}),
                 schema({1: field()}), HookDict(schema()), schema(HookDict()),
                 {**schema(), "callback": HookObject()}, {**schema(), "import": "example.module"},
                 {**schema(), "path": "C:/synthetic/schema.py"},
                 {**schema(), "code": "raise RuntimeError('must stay data')"}]
        for index, definition in enumerate(cases):
            with self.subTest(index=index):
                self.invalidDefinition(definition)

    def test_field_shape_types_flags_and_limits_rejected(self):
        cases = [None, [], {}, {"type": "string", "max_length": 8},
                 {"required": False}, field("object"), field(type=1), field(type=[]),
                 field(required=1), field(required=None), field(nullable=0), field(nullable="yes"),
                 field(max_length=True), field(max_length=-1), field(max_length=1.5),
                 field(max_length="8"), field(max_items=2),
                 {"type": "string", "required": False},
                 {"type": "string_list", "required": False},
                 field("string_list", max_items=False), field("string_list", max_items=-1),
                 field("string_list", max_items=1.5), field("integer", max_length=8),
                 field("boolean", max_items=2), field(callback=HookObject()),
                 field(import_module="example.module"), field(path="C:/synthetic/code.py"),
                 field(validator="eval"), HookDict(field())]
        for index, definition in enumerate(cases):
            with self.subTest(index=index):
                self.invalidDefinition(schema({"value": definition}))

    def test_enum_definitions_are_nonempty_unique_typed_values(self):
        cases = [field(enum=[]), field(enum=("a",)), field(enum="a"), field(enum=["a", "a"]),
                 field(enum=[None]), field(enum=[1]), field(enum=["x" * 9]),
                 field(enum=[HookString("a")]), field(enum=HookList(["a"])),
                 field("boolean", enum=[1]), field("boolean", enum=[True, True]),
                 field("integer", enum=[True]), field("integer", enum=[1.0]),
                 field("integer", enum=[1, 1]), field("string_list", enum=[["a"]]),
                 field("string_list", enum=["long"], max_length=3)]
        for index, definition in enumerate(cases):
            with self.subTest(index=index):
                self.invalidDefinition(schema({"value": definition}))

    def test_strict_scalar_and_list_types(self):
        cases = [
            ("string", "a", [True, 1, 1.0, [], {}, None, HookString("a")]),
            ("boolean", False, [0, 1, "false", [], None]),
            ("integer", 1, [True, False, 1.0, "1", None, HookInteger(1)]),
            ("string_list", ["a"], ["a", ("a",), [1], [None], [True], None, HookList(["a"])])]
        for kind, accepted, rejected in cases:
            registry = ExtensionRegistry({CUSTOM: schema({"value": field(kind)})})
            data = {CUSTOM: {"value": accepted}}
            self.assertEqual(data, registry.validate(data))
            for value in rejected:
                with self.subTest(kind=kind, value_type=type(value).__name__):
                    self.assertCode("invalid_extension", registry.validate, {CUSTOM: {"value": value}})

    def test_nullable_and_required_are_independent_for_each_type(self):
        for kind in ("string", "boolean", "integer", "string_list"):
            with self.subTest(kind=kind):
                registry = ExtensionRegistry({CUSTOM: schema({"value": field(kind, required=True,
                                                                             nullable=True)})})
                data = {CUSTOM: {"value": None}}
                self.assertEqual(data, registry.validate(data))
                self.assertCode("invalid_extension", registry.validate, {CUSTOM: {}})
                for nullable in (False, True):
                    optional = ExtensionRegistry({CUSTOM: schema({"value": field(kind, nullable=nullable)})})
                    self.assertEqual({CUSTOM: {}}, optional.validate({CUSTOM: {}}))
                    if nullable:
                        self.assertEqual(data, optional.validate(data))
                    else:
                        self.assertCode("invalid_extension", optional.validate, data)

    def test_enum_applies_to_list_items_and_null_bypasses_enum(self):
        registry = ExtensionRegistry({CUSTOM: schema({
            "text": field(enum=["ok"], nullable=True),
            "flag": field("boolean", enum=[True]),
            "number": field("integer", enum=[1]),
            "tags": field("string_list", enum=["a", "b"])})})
        data = {CUSTOM: {"text": None, "flag": True, "number": 1, "tags": ["a", "b"]}}
        self.assertEqual(data, registry.validate(data))
        for name, value in (("text", "bad"), ("flag", False), ("flag", 1),
                            ("number", True), ("number", 2), ("tags", ["c"])):
            with self.subTest(name=name, value=value):
                self.assertCode("invalid_extension", registry.validate, {CUSTOM: {name: value}})

    def test_zero_and_exact_field_limits(self):
        registry = ExtensionRegistry({CUSTOM: schema({"empty": field(max_length=0),
                                                     "none": field("string_list", max_items=0),
                                                     "tags": field("string_list", max_length=2)})})
        data = {CUSTOM: {"empty": "", "none": [], "tags": ["\u4e2d\u6587", "ab"]}}
        self.assertEqual(data, registry.validate(data))
        for name, value in (("empty", "x"), ("none", [""]), ("tags", ["abc"]),
                            ("tags", ["a", "b", "c"])):
            with self.subTest(name=name, value=value):
                self.assertCode("invalid_extension", registry.validate, {CUSTOM: {name: value}})

    def test_versioned_namespace_names(self):
        for name in ("example.v0", "example.v1", "example.meta_data.v12", "a1.b2.v123"):
            with self.subTest(name=name):
                registry = ExtensionRegistry({name: schema()})
                self.assertEqual({name: {}}, registry.validate({name: {}}, [name]))
        for name in ("", "Example.data.v1", "example.data", "example.v01", "example.v-1",
                     "example.v1.0", "example..v1", "example.v1\n", "example.\u4e2d.v1",
                     "example-meta.v1", ".example.v1", "example.v1.", "_example.v1",
                     "example__data.v1", "example.v\u0661", "example/v1", "../example.v1"):
            with self.subTest(name=name):
                self.assertCode("invalid_extension", self.registry.validate, {name: {}})
                self.assertCode("invalid_extension_definition", ExtensionRegistry, {name: schema()})

    def test_legacy_snake_case_is_opaque_and_cannot_be_registered_or_required(self):
        data = {"required_evidence_missing": True, "legacy": {"any key": [1, "text"]}, "old_v1": None}
        self.assertEqual(data, self.registry.validate(data))
        for name in data:
            with self.subTest(name=name):
                self.assertCode("invalid_extension_definition", ExtensionRegistry, {name: schema()})
                self.assertCode("invalid_extension", self.registry.validate, data, [name])

    def test_required_list_and_tuple_missing_and_unsupported(self):
        data = {REVIEW: {"trigger": "manual"}}
        for required in ([REVIEW], (REVIEW,)):
            self.assertEqual(data, self.registry.validate(data, required))
            self.assertCode("required_extension_missing", self.registry.validate, {}, required)
        for data in ({}, {CUSTOM: {}}, {CUSTOM: HookObject()}):
            self.assertCode("unsupported_extension", self.registry.validate, data, [CUSTOM])
        self.assertCode("unsupported_extension", self.registry.validate, {}, [REVIEW, CUSTOM])

    def test_required_shape_names_and_duplicates(self):
        for required in (None, REVIEW, {REVIEW}, {REVIEW: True}, [REVIEW, REVIEW], [None],
                         [1], [[]], ["bad-name"], ["legacy"], HookList([REVIEW]), [HookString(REVIEW)]):
            with self.subTest(required_type=type(required).__name__):
                self.assertCode("invalid_extension", self.registry.validate, {}, required)

    def test_required_count_boundary_is_32_entries(self):
        definitions = {f"example.item{number}.v1": schema() for number in range(33)}
        registry = ExtensionRegistry(definitions)
        names = list(definitions)
        data = {name: {} for name in names}
        self.assertEqual(data, registry.validate(data, names[:32]))
        self.assertCode("invalid_extension", registry.validate, data, names)

    def test_unknown_json_preserved_and_deeply_detached(self):
        data = {CUSTOM: {"rows": [{"enabled": True, "count": 2, "ratio": 1.25, "empty": None}],
                         "policy": {"can_write": True, "required": ["missing.extension.v1"]}},
                "old_flag": ["retained", False], REVIEW: {"trigger": "manual", "note": "original"}}
        result = self.registry.validate(data)
        self.assertEqual(data, result)
        self.assertIsNot(result[CUSTOM]["rows"][0], data[CUSTOM]["rows"][0])
        result[CUSTOM]["rows"][0]["count"] = 99
        result[REVIEW]["note"] = "changed"
        data["old_flag"].append("source change")
        self.assertEqual(2, data[CUSTOM]["rows"][0]["count"])
        self.assertEqual("original", data[REVIEW]["note"])
        self.assertEqual(["retained", False], result["old_flag"])
        self.assertNotIn(CUSTOM, self.registry.describe())

    def test_unknown_extension_can_hold_any_json_value(self):
        for value in (None, False, 42, -7, 1.25, "data", [], {}, [True, {"text": "\u4e2d"}]):
            with self.subTest(value=value):
                data = {CUSTOM: value}
                self.assertEqual(data, self.registry.validate(data))

    def test_unknown_rejects_non_json_and_non_finite_values(self):
        for value in (float("nan"), float("inf"), float("-inf"), b"data", (1,), {1},
                      {1: "key"}, {None: "key"}, {"nested": object()}, HookObject(),
                      HookDict(), HookList(), HookString("text"), HookInteger(2)):
            with self.subTest(value_type=type(value).__name__):
                self.assertCode("invalid_extension", self.registry.validate, {CUSTOM: value})

    def test_root_shape_and_keys_are_strict(self):
        for value in (None, [], "data", 1, True, HookDict(), {1: {}},
                      {HookString(CUSTOM): {}}, {CUSTOM: {HookString("key"): "value"}}):
            with self.subTest(value_type=type(value).__name__):
                self.assertCode("invalid_extension", self.registry.validate, value)

    def test_custom_metaclass_comparison_is_never_called(self):
        value = HookTypedObject()
        self.assertCode("invalid_extension", self.registry.validate, {CUSTOM: value})
        self.assertCode("invalid_extension", self.registry.validate, {}, value)
        self.assertCode("invalid_extension_definition", ExtensionRegistry, value)

    def test_depth_boundary_counts_value_edges_from_root_zero(self):
        for container in ("list", "dict"):
            value = "leaf"
            for _ in range(15):
                value = [value] if container == "list" else {"child": value}
            self.assertEqual({CUSTOM: value}, self.registry.validate({CUSTOM: value}))
            value = [value] if container == "list" else {"child": value}
            self.assertCode("invalid_extension", self.registry.validate, {CUSTOM: value})

    def test_cycles_rejected_but_shared_acyclic_objects_allowed(self):
        cyclic_list = []
        cyclic_list.append(cyclic_list)
        cyclic_dict = {}
        cyclic_dict["self"] = cyclic_dict
        for value in (cyclic_list, cyclic_dict):
            self.assertCode("invalid_extension", self.registry.validate, {CUSTOM: value})
        child = {"rows": [1, 2, 3]}
        data = {CUSTOM: [child, child]}
        result = self.registry.validate(data)
        self.assertEqual(data, result)
        self.assertIsNot(child, result[CUSTOM][0])

    def test_total_byte_boundary_and_multiple_extensions(self):
        data = {CUSTOM: "", "legacy": "retained"}
        data[CUSTOM] = "x" * (250_000 - json_size(data))
        self.assertEqual(250_000, json_size(data))
        self.assertEqual(data, self.registry.validate(data))
        data[CUSTOM] += "x"
        self.assertCode("invalid_extension", self.registry.validate, data)
        self.assertCode("invalid_extension", self.registry.validate,
                        {CUSTOM: "x" * 125_000, "other.extension.v1": "y" * 125_000})

    def test_json_bytes_count_utf8_escaping_and_known_data(self):
        for unit in ("\u4e2d", "\n", '"', "\\", "\x00", "\U0001f680"):
            with self.subTest(unit=repr(unit)):
                data = {CUSTOM: "", REVIEW: {"trigger": "manual", "note": "\u4e2d" * 500}}
                available = 250_000 - json_size(data)
                width = json_size(unit) - 2
                count, remainder = divmod(available, width)
                data[CUSTOM] = unit * count + "x" * remainder
                self.assertEqual(250_000, json_size(data))
                self.assertEqual(data, self.registry.validate(data))
                data[CUSTOM] += "x"
                self.assertCode("invalid_extension", self.registry.validate, data)

    def test_keys_and_container_punctuation_count_toward_size(self):
        data = {CUSTOM: {"x" * (250_000 - json_size({CUSTOM: {"": None}})): None}}
        self.assertEqual(250_000, json_size(data))
        self.assertEqual(data, self.registry.validate(data))
        data[CUSTOM]["extra"] = None
        self.assertCode("invalid_extension", self.registry.validate, data)
        self.assertCode("invalid_extension", self.registry.validate, {CUSTOM: [0] * 125_000})

    def test_surrogates_and_oversized_integer_are_controlled_errors(self):
        for value in ("\ud800", {"\udfff": "text"}, 1 << 1_000_001):
            with self.subTest(value_type=type(value).__name__):
                self.assertCode("invalid_extension", self.registry.validate, {CUSTOM: value})

    def test_failed_validation_does_not_mutate_input_or_schema(self):
        data = {REVIEW: {"trigger": "manual", "note": ["wrong type"]}, CUSTOM: {"keep": [1, 2]}}
        before = copy.deepcopy(data)
        definitions = self.registry.describe()
        self.assertCode("invalid_extension", self.registry.validate, data)
        self.assertEqual(before, data)
        self.assertEqual(definitions, self.registry.describe())

    def test_payload_cannot_register_its_own_schema(self):
        data = {CUSTOM: {"description": "Pretend schema", "fields": {}, "required": True}}
        self.assertEqual(data, self.registry.validate(data))
        self.assertCode("unsupported_extension", self.registry.validate, data, [CUSTOM])
        self.assertNotIn(CUSTOM, self.registry.describe())

    def test_code_import_and_path_strings_are_only_data(self):
        strings = ["raise RuntimeError('must not execute')", "__import__('synthetic_missing_module')",
                   "C:/synthetic/never-open.py", "file:///synthetic/data", "module:callback"]
        definitions = {CUSTOM: {"description": strings[0],
                               "fields": {"text": field(max_length=500, enum=strings)}}}
        with patch("builtins.eval", side_effect=AssertionError("eval called")), \
                patch("builtins.exec", side_effect=AssertionError("exec called")), \
                patch("builtins.open", side_effect=AssertionError("file access")), \
                patch("builtins.__import__", side_effect=AssertionError("dynamic import")):
            registry = ExtensionRegistry(definitions)
            for value in strings:
                data = {CUSTOM: {"text": value}, REVIEW: {"trigger": "manual", "note": value},
                        "opaque.data.v1": {"callback": value, "import": value, "path": value}}
                self.assertEqual(data, registry.validate(data))
            self.assertEqual(strings[0], registry.describe()[CUSTOM]["description"])


if __name__ == "__main__":
    unittest.main()
