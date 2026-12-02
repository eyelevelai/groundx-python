"""Resolve workflow defaults against the final, placed extraction records."""

from __future__ import annotations

import copy
import json
from collections.abc import Callable, Iterator, Mapping, Sequence
from typing import Any, cast

from .utility import coerce_value


def workflow_field_defaults(extract: Mapping[str, Any], metadata: Mapping[str, Any]) -> dict[str, Any]:
    """Read typed prompt defaults by the compiled route's final JSON Pointer."""
    from .prompt.utility import FinalFieldPath, _encode_pointer, _resolve_final_field

    groups = {**extract, **extract.get("_groundx_persisted_extract", {})}
    policies = metadata.get("workflow_group_metadata", {})
    defaults: dict[str, Any] = {}
    for route in metadata.get("custom_output_routes", ()):
        path, group = route["final_path"], route["workflow_group"]
        pointer = FinalFieldPath.parse(path)
        if policies.get(group, {}).get("output_scope") == "document_root":
            pointer = FinalFieldPath.parse(_encode_pointer((group, *pointer.segments)))
        try:
            _, _, _, field = _resolve_final_field(groups, pointer)
        except ValueError:
            continue
        prompt = field.get("prompt", {})
        if "default" not in prompt:
            continue
        value, types = prompt["default"], prompt.get("type")
        if value is None and "null" not in (types or ()):
            continue
        if isinstance(value, str) and types and "str" not in types:
            try:
                value = json.loads(value)
            except ValueError:
                pass
        converted = coerce_value(value, types)
        if converted.matched:
            defaults[path] = converted.value
    return defaults


def placed_paths(
    path: tuple[str, ...], relationships: Sequence[Any], visited: tuple[str, ...] = ()
) -> Iterator[tuple[str, ...]]:
    """Map a routed child field to its nested and unmatched output paths."""
    if path[0] not in visited:
        for raw in relationships:
            if not isinstance(raw, Mapping):
                continue
            rel = cast(Mapping[str, Any], raw)
            if rel.get("child_group") == path[0]:
                parent, field = rel.get("parent_group"), rel.get("parent_output_field")
                if isinstance(parent, str) and isinstance(field, str):
                    yield from placed_paths((parent, "*", field, *path[1:]), relationships, (*visited, path[0]))
                    unmatched = rel.get("unmatched_child_group")
                    if isinstance(unmatched, str):
                        yield (unmatched, *path[1:])
                    return
    yield path


def output_parents(
    value: Any,
    parts: Sequence[str],
    allow_record_defaults: Callable[[dict[str, Any]], bool] | None = None,
    eligible: bool = True,
) -> Iterator[tuple[dict[str, Any], bool]]:
    if not parts:
        if isinstance(value, dict):
            yield value, eligible
        return
    head, *tail = parts
    if head == "*" and isinstance(value, list):
        for item in cast(list[Any], value):
            allowed = eligible
            if allowed and allow_record_defaults is not None and isinstance(item, dict):
                allowed = allow_record_defaults(cast(dict[str, Any], item))
            yield from output_parents(item, tail, allow_record_defaults, allowed)
    elif isinstance(value, dict) and head in value:
        yield from output_parents(value[head], tail, allow_record_defaults, eligible)


def apply_output_defaults(
    output: dict[str, Any],
    metadata: Mapping[str, Any],
    field_defaults: Mapping[str, Any] | None = None,
    *,
    root_name: Callable[[str], str] | None = None,
    retain_repeated_empty: Callable[[str, Any], bool] | None = None,
    allow_record_defaults: Callable[[dict[str, Any]], bool] | None = None,
) -> None:
    """Fill absent keys on existing output objects and validate declared containers."""

    from .prompt.utility import FinalFieldPath, _encode_pointer

    def output_path(parts: tuple[str, ...]) -> tuple[str, ...]:
        return (root_name(parts[0]), *parts[1:]) if root_name is not None else parts

    allow_defaults = allow_record_defaults is None or allow_record_defaults(output)
    raw_rules = metadata.get("output_containers", {})
    if raw_rules is None:
        raw_rules = {}
    if not isinstance(raw_rules, dict):
        raise ValueError("invalid output container metadata")

    rules = cast(dict[str, Any], raw_rules)
    relationships = metadata.get("output_relationships", ())
    for raw in relationships:
        if not isinstance(raw, Mapping):
            continue
        rel = cast(Mapping[str, Any], raw)
        parent, field, unmatched = (
            rel.get(key) for key in ("parent_group", "parent_output_field", "unmatched_child_group")
        )
        if isinstance(parent, str) and isinstance(field, str) and isinstance(unmatched, str):
            if _encode_pointer((parent, "*", field)) in rules and _encode_pointer((unmatched,)) not in rules:
                if output.get(unmatched) == []:
                    del output[unmatched]

    for path in sorted(rules, key=lambda item: item.count("/")):
        raw_rule = rules[path]
        if not path.startswith("/") or not isinstance(raw_rule, dict):
            raise ValueError("invalid output container metadata")
        rule = cast(dict[str, Any], raw_rule)
        parts = output_path(FinalFieldPath.parse(path).segments)
        if parts[-1] == "*":
            raise ValueError("invalid output container path")
        kind, nullable = rule.get("type"), rule.get("nullable")
        if kind not in ("object", "array") or not isinstance(nullable, bool):
            raise ValueError("invalid output container type or nullability")
        default = json.loads(rule["default_json"]) if "default_json" in rule else None
        key = parts[-1]
        for parent, eligible in output_parents(output, parts[:-1], allow_record_defaults, allow_defaults):
            if key not in parent:
                if not eligible or "default_json" not in rule:
                    continue
                parent[key] = copy.deepcopy(default)
            value = parent[key]
            if value is None:
                if not nullable:
                    raise ValueError(f"output {path} container disallows null")
            elif kind == "object" and not isinstance(value, dict):
                raise ValueError(f"output {path} container must be an object")
            elif kind == "array" and (
                not isinstance(value, list) or any(not isinstance(item, dict) for item in cast(list[Any], value))
            ):
                raise ValueError(f"output {path} container must be an array of objects")

    for path, default in (field_defaults or {}).items():
        for placed in placed_paths(FinalFieldPath.parse(path).segments, relationships):
            parts = output_path(placed)
            for parent, eligible in output_parents(output, parts[:-1], allow_record_defaults, allow_defaults):
                if not eligible:
                    continue
                key = parts[-1]
                if key not in parent:
                    parent[key] = copy.deepcopy(default)
                elif retain_repeated_empty is not None and "*" in placed:
                    value = parent[key]
                    if (value is None or value == "" or value == []) and not retain_repeated_empty(path, value):
                        del parent[key]
