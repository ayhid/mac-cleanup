"""Check manifests against schemas, using a small subset of JSON Schema."""

import json
import os
import re
import sys

ROOT = os.path.dirname(os.path.dirname(os.path.realpath(__file__)))
TYPES = {"object": dict, "array": list, "string": str, "integer": int, "number": (int, float),
         "boolean": bool, "null": type(None)}
MANIFESTS = (
    (".claude-plugin/plugin.json", "plugin.schema.json"),
    (".claude-plugin/marketplace.json", "marketplace.schema.json"),
)


def validate(value, schema, where="$"):
    kinds = schema.get("type")
    if kinds:
        kinds = kinds if isinstance(kinds, list) else [kinds]
        ok = any(isinstance(value, TYPES[k]) and not (k in ("integer", "number")
                 and isinstance(value, bool)) for k in kinds)
        if not ok:
            raise ValueError("%s: expected %s" % (where, "/".join(kinds)))
    if "const" in schema and value != schema["const"]:
        raise ValueError("%s: expected %r" % (where, schema["const"]))
    if "enum" in schema and value not in schema["enum"]:
        raise ValueError("%s: %r not allowed" % (where, value))
    if "pattern" in schema and isinstance(value, str) and not re.search(schema["pattern"], value):
        raise ValueError("%s: %r does not match" % (where, value))
    if isinstance(value, dict):
        for key in schema.get("required", []):
            if key not in value:
                raise ValueError("%s: missing %s" % (where, key))
        for key, sub in schema.get("properties", {}).items():
            if key in value:
                validate(value[key], sub, "%s.%s" % (where, key))
    if isinstance(value, list):
        if len(value) < schema.get("minItems", 0):
            raise ValueError("%s: too few items" % where)
        for index, item in enumerate(value):
            validate(item, schema.get("items", {}), "%s[%d]" % (where, index))


def _load(relative):
    with open(os.path.join(ROOT, relative), encoding="utf-8") as handle:
        return json.load(handle)


def validate_file_object(value, schema_name):
    validate(value, _load(os.path.join("schemas", schema_name)))


def main():
    for manifest, schema in MANIFESTS:
        validate_file_object(_load(manifest), schema)
        print("ok  %s" % manifest)
    _load("hooks/hooks.json")
    print("ok  hooks/hooks.json")
    sys.path.insert(0, os.path.join(ROOT, "scripts"))
    from maccleanup import config
    validate_file_object(config.DEFAULTS, "config.schema.json")
    print("ok  default config")
    entry = _load(".claude-plugin/marketplace.json")["plugins"][0]
    if entry["name"] != _load(".claude-plugin/plugin.json")["name"] or entry["source"] != "./":
        raise ValueError("marketplace entry does not point at this plugin")


if __name__ == "__main__":
    main()
