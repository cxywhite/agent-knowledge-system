"""Pure-data extension schemas; no I/O, evaluation or policy decisions.

Only exact built-in dict/list/scalar types are accepted, including definitions.
Registered names must be versioned (e.g. personal.review.v1); simple snake_case
keys are accepted only as opaque legacy data. Versions include v0, with no
leading zeroes. A Python dict has already discarded any duplicate literal keys;
callers must detect those while constructing/parsing their definitions.

Payloads are limited to 250,000 compact UTF-8 JSON bytes. The extensions object
has depth zero; each value edge adds one, up to 16. ``required`` accepts at most
32 distinct versioned names. All malformed data raises invalid_extension;
malformed definitions raise invalid_extension_definition.

Schemas contain exactly description (nonblank string) and fields (dict). Each
field declares type and required. Strings require max_length; string_list
requires max_items and optionally max_length per item. Limits are nonnegative
integers. Enum is a nonempty list of distinct typed values, or allowed *items*
for string_list. Nullable permits None independently of enum, but does not make
a required field optional. Unknown extensions never grant authority or affect
applicability; consumers must preserve that boundary.
"""
from __future__ import annotations

import copy
import json
import math
import re

from agent_knowledge.storage.safeio import KBError


_MAX_BYTES = 250_000
_MAX_DEPTH = 16
_MAX_REQUIRED = 32
_SEGMENT = r"[a-z][a-z0-9]*(?:_[a-z0-9]+)*"
_NAMESPACE = re.compile(rf"(?:{_SEGMENT}\.)+v(?:0|[1-9][0-9]*)")
_SIMPLE_NAME = re.compile(_SEGMENT)
_FIELD_KEYS = {"type", "required", "nullable", "max_length", "max_items", "enum"}
_TYPES = {"string": str, "boolean": bool, "integer": int, "string_list": list}
_BUILTINS = {
    "personal.review.v1": {
        "description": "Personal review metadata recorded as data only.",
        "fields": {
            "trigger": {
                "type": "string",
                "required": True,
                "max_length": 20,
                "enum": ["source_update", "component_update", "conflicting_feedback", "manual"],
            },
            "note": {"type": "string", "required": False, "max_length": 500},
        },
    },
}


def _name(value, pattern):
    return type(value) is str and pattern.fullmatch(value) is not None


def _string_keys(value):
    return type(value) is dict and all(type(key) is str for key in value)


def _check_json(value):
    """Check types before deepcopy can call hooks; count bytes incrementally."""
    remaining = _MAX_BYTES
    active = set()

    def consume(count):
        nonlocal remaining
        remaining -= count
        if remaining < 0:
            raise KBError("invalid_extension", "JSON byte limit exceeded")

    def scalar(item):
        # Avoid serializing an already oversized string or integer.
        if type(item) is str and len(item) > remaining:
            raise KBError("invalid_extension", "JSON byte limit exceeded")
        if type(item) is int and item.bit_length() > _MAX_BYTES * 4:
            raise KBError("invalid_extension", "JSON byte limit exceeded")
        try:
            encoded = json.dumps(item, ensure_ascii=False, allow_nan=False,
                                 separators=(",", ":")).encode("utf-8")
        except (UnicodeError, ValueError):
            raise KBError("invalid_extension", "Invalid JSON scalar") from None
        consume(len(encoded))

    def visit(item, depth):
        if depth > _MAX_DEPTH:
            raise KBError("invalid_extension", "JSON depth limit exceeded")
        kind = type(item)
        if kind is dict or kind is list:
            identity = id(item)
            if identity in active:
                raise KBError("invalid_extension", "Cyclic JSON data")
            active.add(identity)
            try:
                consume(2 + max(0, len(item) - 1))
                if kind is dict:
                    for key, child in item.items():
                        if type(key) is not str:
                            raise KBError("invalid_extension", "JSON keys must be strings")
                        scalar(key)
                        consume(1)
                        visit(child, depth + 1)
                else:
                    for child in item:
                        visit(child, depth + 1)
            finally:
                active.remove(identity)
        elif kind is str or kind is bool or kind is int or item is None:
            scalar(item)
        elif kind is float and math.isfinite(item):
            scalar(item)
        else:
            raise KBError("invalid_extension", "Expected plain JSON data")

    visit(value, 0)


def _check_field_definition(field):
    code = "invalid_extension_definition"
    if (not _string_keys(field) or set(field) - _FIELD_KEYS
            or not {"type", "required"} <= field.keys()):
        raise KBError(code)
    kind = field["type"]
    if type(kind) is not str or kind not in _TYPES:
        raise KBError(code)
    if type(field["required"]) is not bool:
        raise KBError(code)
    if "nullable" in field and type(field["nullable"]) is not bool:
        raise KBError(code)
    for limit in ("max_length", "max_items"):
        if limit in field and (type(field[limit]) is not int or field[limit] < 0):
            raise KBError(code)
    if kind == "string":
        if "max_length" not in field or "max_items" in field:
            raise KBError(code)
    elif kind == "string_list":
        if "max_items" not in field:
            raise KBError(code)
    elif "max_length" in field or "max_items" in field:
        raise KBError(code)
    if "enum" in field:
        choices = field["enum"]
        if type(choices) is not list or not choices:
            raise KBError(code)
        expected = str if kind == "string_list" else _TYPES[kind]
        seen = set()
        for choice in choices:
            if type(choice) is not expected:
                raise KBError(code)
            if expected is str and "max_length" in field and len(choice) > field["max_length"]:
                raise KBError(code)
            if choice in seen:
                raise KBError(code)
            seen.add(choice)


def _check_definition(schema):
    code = "invalid_extension_definition"
    if not _string_keys(schema) or set(schema) != {"description", "fields"}:
        raise KBError(code)
    if type(schema["description"]) is not str or not schema["description"].strip():
        raise KBError(code)
    if not _string_keys(schema["fields"]):
        raise KBError(code)
    for name, field in schema["fields"].items():
        if not _name(name, _SIMPLE_NAME):
            raise KBError(code)
        _check_field_definition(field)


def _check_value(value, field):
    if value is None and field.get("nullable", False):
        return
    kind = field["type"]
    if type(value) is not _TYPES[kind]:
        raise KBError("invalid_extension", "Wrong field type")
    if kind == "string_list":
        if len(value) > field["max_items"] or any(type(item) is not str for item in value):
            raise KBError("invalid_extension", "Invalid string list")
        values = value
    else:
        values = (value,)
    for item in values:
        if type(item) is str and "max_length" in field and len(item) > field["max_length"]:
            raise KBError("invalid_extension", "String length limit exceeded")
        if "enum" in field and item not in field["enum"]:
            raise KBError("invalid_extension", "Value outside enum")


class ExtensionRegistry:
    """Instance-local, data-only schemas, fixed at construction time.

    Definitions are trusted process-local dictionaries, never loaded from
    extension payloads. They can add versioned namespaces, not replace builtins.
    """

    def __init__(self, definitions=None):
        if definitions is None:
            definitions = {}
        if not _string_keys(definitions):
            raise KBError("invalid_extension_definition")
        for name, schema in definitions.items():
            if not _name(name, _NAMESPACE) or name in _BUILTINS:
                raise KBError("invalid_extension_definition", "Invalid or duplicate namespace")
            _check_definition(schema)
        # Every reachable object has now been checked for exact builtin types.
        self._definitions = copy.deepcopy(_BUILTINS)
        self._definitions.update(copy.deepcopy(definitions))

    def describe(self):
        """Return an independent namespace-to-schema dictionary."""
        return copy.deepcopy(self._definitions)

    def validate(self, extensions, required=()):
        """Return a deep copy, preserving opaque unknown and legacy extensions.

        Malformed required lists raise invalid_extension. Unsupported required
        names are checked before missing names, even if their data is supplied.
        """
        if (type(required) is not list and type(required) is not tuple) or len(required) > _MAX_REQUIRED:
            raise KBError("invalid_extension", "Invalid required namespaces")
        seen = set()
        for name in required:
            if not _name(name, _NAMESPACE) or name in seen:
                raise KBError("invalid_extension", "Invalid required namespaces")
            seen.add(name)
        for name in required:
            if name not in self._definitions:
                raise KBError("unsupported_extension", name)
        if type(extensions) is not dict:
            raise KBError("invalid_extension", "Extensions must be an object")
        _check_json(extensions)
        for name in extensions:
            if not (_name(name, _NAMESPACE) or _name(name, _SIMPLE_NAME)):
                raise KBError("invalid_extension", "Invalid extension name")
        for name in required:
            if name not in extensions:
                raise KBError("required_extension_missing", name)
        for name, value in extensions.items():
            schema = self._definitions.get(name)
            if schema is None:
                continue
            fields = schema["fields"]
            if type(value) is not dict or set(value) - fields.keys():
                raise KBError("invalid_extension", "Expected object with known fields")
            for field_name, field in fields.items():
                if field_name not in value:
                    if field["required"]:
                        raise KBError("invalid_extension", "Required field missing")
                else:
                    _check_value(value[field_name], field)
        return copy.deepcopy(extensions)
