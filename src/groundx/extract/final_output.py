import copy
import json
import typing

from .custom_outputs import _child_destinations  # pyright: ignore[reportPrivateUsage]
from .prompt.utility import FinalFieldPath, _encode_pointer, _resolve_final_field  # pyright: ignore[reportPrivateUsage]
from .utility import coerce_value


def saved_output_rules(
    workflow_extract: typing.Mapping[str, typing.Any],
    metadata: typing.Mapping[str, typing.Any],
) -> tuple[dict[str, dict[str, typing.Any]], set[str]]:
    """Read saved defaults from the loaded workflow using its existing routes."""
    raw_rules = metadata.get("output_containers")
    if raw_rules is None:
        raw_rules = {}
    if not isinstance(raw_rules, dict):
        raise ValueError("invalid output container metadata")
    rules = dict(typing.cast(dict[str, dict[str, typing.Any]], raw_rules))
    required: set[str] = set()
    required_routes: dict[str, set[str]] = {}
    destinations = _child_destinations(metadata.get("output_relationships"))
    routes = metadata.get("custom_output_routes", [])
    authored_groups = workflow_extract.get("_groundx_persisted_extract", {})
    groups = {
        **(authored_groups if isinstance(authored_groups, dict) else {}),
        **workflow_extract,
    }
    group_metadata = metadata.get("workflow_group_metadata", {})
    for route in routes:
        path, group = route["final_path"], route["workflow_group"]
        parts = FinalFieldPath.parse(path).segments
        scope = group_metadata.get(group, {}).get("output_scope")
        schema_parts = (group, *parts) if scope == "document_root" else parts
        try:
            _, _, _, field = _resolve_final_field(groups, FinalFieldPath.parse(_encode_pointer(schema_parts)))
        except ValueError:
            continue
        prompt = field.get("prompt", {})
        targets = {path}
        if len(parts) > 1 and parts[1] == "*" and parts[0] in destinations:
            targets = {_encode_pointer((*target, *parts[1:])) for target in destinations[parts[0]]}
        if prompt.get("required") is True:
            required_routes[path] = targets
        if "default" not in prompt:
            continue
        value = prompt["default"]
        field_type = prompt.get("type")
        if isinstance(value, str) and "str" not in (field_type or []):
            try:
                value = json.loads(value)
            except ValueError:
                pass
        if value is None and "null" not in (field_type or []):
            continue
        coerced = coerce_value(value, field_type)
        if coerced.matched:
            for target in targets:
                rules.setdefault(target, {"default_json": json.dumps(coerced.value)})
    for source, targets in required_routes.items():
        if any(target == path or target.startswith(path + "/") for target in targets for path in rules):
            required.add(source)
    return rules, required


def serialize_final_output(
    output: typing.Dict[str, typing.Any],
    rules: typing.Mapping[str, typing.Mapping[str, typing.Any]],
    presence: typing.Optional[typing.Mapping[str, typing.Mapping[str, typing.Any]]] = None,
    *,
    indent: typing.Optional[int] = None,
    relationships: typing.Sequence[typing.Any] = (),
) -> str:
    """Apply compiled rules to a freshly assembled output tree and encode it.

    Presence facts use concrete JSON Pointers and refer to the final tree.
    A supplied fact restores the original literal where upstream rendering lost
    it. An omitted fact permits the configured default. Callers only supply
    facts that still describe the final value after custom processing.
    """
    _omit_undeclared_unmatched(output, rules, relationships)
    default_containers: typing.Set[int] = set()
    # Apply the parent rule first so its configured default can supply records.
    for path in sorted(rules, key=lambda item: item.count("/")):
        rule = rules[path]
        if not isinstance(rule, dict):
            raise ValueError("invalid output container metadata")
        segments = FinalFieldPath.parse(path).segments
        if segments[-1] == "*":
            raise ValueError("invalid output container path")
        kind = rule.get("type")
        nullable = rule.get("nullable")
        if ("type" in rule or "nullable" in rule) and (
            kind not in ("object", "array") or not isinstance(nullable, bool)
        ):
            raise ValueError("invalid output container type or nullability")
        has_default = "default_json" in rule
        default = json.loads(rule["default_json"]) if has_default else None
        key = segments[-1]
        for parent, location, from_default in _output_parents(output, segments[:-1], default_containers):
            observation = (
                presence.get(_encode_pointer((*location, key)), {})
                if presence is not None and not from_default else {}
            )
            state = observation.get("state")
            missing = state == "omitted" or (key not in parent and (presence is None or from_default))
            if has_default and state == "supplied" and "value" in observation:
                parent[key] = copy.deepcopy(observation["value"])
            elif has_default and missing:
                value = copy.deepcopy(default)
                parent[key] = value
                if type(value) in (dict, list):
                    default_containers.add(id(value))
            if key in parent and kind is not None:
                _validate_container(parent[key], path, kind, nullable is True)

    return json.dumps(output, indent=indent, sort_keys=True)


def _output_parents(
    value: typing.Any,
    segments: typing.Tuple[str, ...],
    default_containers: typing.AbstractSet[int],
    location: typing.Tuple[str, ...] = (),
    from_default: bool = False,
) -> typing.Iterator[typing.Tuple[typing.Dict[str, typing.Any], typing.Tuple[str, ...], bool]]:
    from_default = from_default or id(value) in default_containers
    if not segments:
        if isinstance(value, dict):
            yield typing.cast(typing.Dict[str, typing.Any], value), location, from_default
        return

    segment = segments[0]
    if segment == "*" and isinstance(value, list):
        for index, item in enumerate(typing.cast(typing.List[typing.Any], value)):
            yield from _output_parents(item, segments[1:], default_containers, (*location, str(index)), from_default)
    elif segment != "*" and isinstance(value, dict):
        parent = typing.cast(typing.Dict[str, typing.Any], value)
        if segment in parent:
            yield from _output_parents(
                parent[segment], segments[1:], default_containers, (*location, segment), from_default
            )


def _validate_container(value: typing.Any, path: str, kind: str, nullable: bool) -> None:
    if value is None:
        if not nullable:
            raise ValueError(f"output {path} container disallows null")
    elif kind == "object" and not isinstance(value, dict):
        raise ValueError(f"output {path} container must be an object")
    elif kind == "array" and (
        not isinstance(value, list)
        or any(not isinstance(item, dict) for item in typing.cast(typing.List[typing.Any], value))
    ):
        raise ValueError(f"output {path} container must be an array of objects")


def _omit_undeclared_unmatched(
    output: typing.Dict[str, typing.Any],
    rules: typing.Mapping[str, typing.Mapping[str, typing.Any]],
    relationships: typing.Sequence[typing.Any],
) -> None:
    for relationship in relationships:
        if not isinstance(relationship, dict):
            continue
        rule = typing.cast(typing.Dict[str, typing.Any], relationship)
        parent = rule.get("parent_group")
        field = rule.get("parent_output_field")
        unmatched = rule.get("unmatched_child_group")
        if not isinstance(parent, str) or not isinstance(field, str) or not isinstance(unmatched, str):
            continue
        child_path = _encode_pointer((parent, "*", field))
        unmatched_path = _encode_pointer((unmatched,))
        if child_path in rules and unmatched_path not in rules and output.get(unmatched) == []:
            output.pop(unmatched)
