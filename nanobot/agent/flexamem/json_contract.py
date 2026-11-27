"""Validate the JSON schema subset used by Flex memory, before caching a reply."""
from __future__ import annotations

import json


class MemorySchemaError(ValueError):
    pass


def messages_with_contract(messages, schema: dict) -> list[dict]:
    rows = [{"role": "user", "content": messages}] if isinstance(messages, str) else list(messages)
    return [{"role": "system", "content": "Return only JSON matching this exact schema. Use the exact property names; do not rename short to note.\n"
             + json.dumps(schema, ensure_ascii=False, sort_keys=True)}, *rows]


def validate(value, schema: dict, path: str = "response") -> None:
    kind = schema.get("type")
    types = {"object": dict, "array": list, "string": str, "boolean": bool, "integer": int, "number": (int, float), "null": type(None)}
    if kind not in types:
        raise MemorySchemaError("Unsupported memory schema type")
    if not isinstance(value, types[kind]) or (kind in {"integer", "number"} and isinstance(value, bool)):
        raise MemorySchemaError(f"{path}: expected {kind}")
    if "enum" in schema and value not in schema["enum"]:
        raise MemorySchemaError(f"{path}: value outside allowed enum")
    if kind == "object":
        props = schema.get("properties", {})
        for key in schema.get("required", []):
            if key not in value:
                raise MemorySchemaError(f"{path}: missing required field {key}")
        if schema.get("additionalProperties") is False and set(value) - set(props):
            raise MemorySchemaError(f"{path}: unexpected fields")
        for key, child in props.items():
            if key in value:
                validate(value[key], child, f"{path}.{key}")
    elif kind == "array":
        for child in value:
            validate(child, schema["items"], path + "[]")
