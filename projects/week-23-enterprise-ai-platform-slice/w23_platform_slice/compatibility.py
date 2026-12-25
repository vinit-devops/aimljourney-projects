"""Compare two OpenAPI documents and list the changes that would break an existing client."""

from collections.abc import Iterator
from typing import Any

Json = dict[str, Any]


def _resolve(spec: Json, schema: Json) -> Json:
    while "$ref" in schema:
        schema = spec["components"]["schemas"][schema["$ref"].rsplit("/", 1)[1]]
    return schema


def _compare(
    old_spec: Json, new_spec: Json, old: Json, new: Json, where: str, sent: bool
) -> Iterator[str]:
    """`sent` is True for what clients send and False for what they receive."""
    old, new = _resolve(old_spec, old), _resolve(new_spec, new)
    if old.get("type") != new.get("type"):
        yield f"{where}: type changed from {old.get('type')} to {new.get('type')}"
        return
    before, after = set(old.get("enum", [])), set(new.get("enum", []))
    # Accepting more is safe. Returning a value nobody has seen is not, and vice versa.
    for value in sorted((before - after) if sent else (after - before)):
        yield f"{where}: value '{value}' is {'no longer accepted' if sent else 'new in replies'}"
    fields, new_fields = old.get("properties", {}), new.get("properties", {})
    for name, schema in fields.items():
        if name not in new_fields:
            yield f"{where}.{name}: removed"
        else:
            yield from _compare(
                old_spec, new_spec, schema, new_fields[name], f"{where}.{name}", sent
            )
    if sent:
        for name in sorted(set(new.get("required", [])) - set(old.get("required", []))):
            yield f"{where}.{name}: now required"
    if "items" in old and "items" in new:
        yield from _compare(old_spec, new_spec, old["items"], new["items"], f"{where}[]", sent)


def _body(holder: Json) -> Json:
    return holder.get("content", {}).get("application/json", {}).get("schema", {})


def breaking_changes(old: Json, new: Json) -> list[str]:
    found: list[str] = []
    for path, operations in old["paths"].items():
        for method, operation in operations.items():
            name = f"{method.upper()} {path}"
            current = new["paths"].get(path, {}).get(method)
            if current is None:
                found.append(f"{name}: removed")
                continue
            pairs = [("requestBody", True, operation, current)]
            pairs += [("200", False, operation["responses"], current["responses"])]
            for key, sent, before, after in pairs:
                a, b = _body(before.get(key, {})), _body(after.get(key, {}))
                side = "request" if sent else "reply"
                found += _compare(old, new, a, b, f"{name} {side}", sent)
    return found
