"""Evaluate a small, stated subset of AWS IAM policies. Anything outside it is refused.

Supported: Effect, Action, Resource, Principal (role ARN or "*"), Sid, and Condition with
StringEquals, StringLike and StringNotEquals. Wildcards are * and ?. The only policy variable is
${aws:PrincipalTag/...}. One account, identity policies plus one resource policy.
"""

import re
from collections.abc import Mapping, Sequence
from dataclasses import dataclass
from typing import Literal

from pydantic import BaseModel, ConfigDict, Field, field_validator

Operator = Literal["StringEquals", "StringLike", "StringNotEquals"]
_VARIABLE = re.compile(r"\$\{([^}]*)\}")


def _as_tuple(value: object) -> object:
    return (value,) if isinstance(value, str) else value


class Statement(BaseModel):
    # Forbidding unknown keys matters: ignoring NotAction would turn a deny into nothing.
    model_config = ConfigDict(extra="forbid", frozen=True)

    Sid: str
    Effect: Literal["Allow", "Deny"]
    Action: tuple[str, ...] = Field(min_length=1)
    Resource: tuple[str, ...] = Field(min_length=1)
    Principal: tuple[str, ...] | None = None  # identity policies leave this out
    Condition: dict[Operator, dict[str, tuple[str, ...]]] = {}

    @field_validator("Action", "Resource", mode="before")
    @classmethod
    def one_or_many(cls, value: object) -> object:
        return _as_tuple(value)

    @field_validator("Principal", mode="before")
    @classmethod
    def principal_arns(cls, value: object) -> object:
        if isinstance(value, dict):
            if set(value) != {"AWS"}:
                raise ValueError("only AWS principals are supported here")
            value = value["AWS"]
        return _as_tuple(value)

    @field_validator("Condition", mode="before")
    @classmethod
    def condition_values(cls, value: object) -> object:
        if not isinstance(value, dict):
            return value
        return {
            operator: {key: _as_tuple(wanted) for key, wanted in keys.items()}
            for operator, keys in value.items()
        }


class Policy(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True)

    Version: Literal["2012-10-17"]
    Statement: tuple[Statement, ...]


@dataclass(frozen=True)
class Request:
    principal: str
    action: str
    resource: str
    context: Mapping[str, str]


@dataclass(frozen=True)
class Verdict:
    allowed: bool
    reason: str


def _pattern(text: str, context: Mapping[str, str]) -> re.Pattern[str] | None:
    """Compile a wildcard pattern. A variable with no value makes the whole pattern unusable."""
    parts: list[str] = []
    position = 0
    for match in _VARIABLE.finditer(text):
        value = context.get(match.group(1))
        if value is None:
            return None
        parts.append(_wild(text[position : match.start()]))
        # A tag value is data. Escaping it stops a tag of "*" from widening the policy.
        parts.append(re.escape(value))
        position = match.end()
    parts.append(_wild(text[position:]))
    return re.compile("".join(parts), re.DOTALL)


def _wild(text: str) -> str:
    return re.escape(text).replace(r"\*", ".*").replace(r"\?", ".")


def _matches(patterns: Sequence[str], value: str, context: Mapping[str, str]) -> bool:
    compiled = (_pattern(p, context) for p in patterns)
    return any(p is not None and p.fullmatch(value) for p in compiled)


def _condition_holds(statement: Statement, context: Mapping[str, str]) -> bool:
    """Every operator and key must hold. Several values for one key mean any of them."""
    for operator, keys in statement.Condition.items():
        for key, wanted in keys.items():
            actual = context.get(key)
            if operator == "StringNotEquals":
                # AWS treats a missing key as "not equal", which surprises many people.
                holds = actual is None or actual not in wanted
            elif actual is None:
                holds = False
            elif operator == "StringEquals":
                holds = actual in wanted
            else:
                holds = _matches(wanted, actual, context)
            if not holds:
                return False
    return True


def applies(statement: Statement, request: Request) -> bool:
    return (
        (
            statement.Principal is None
            or "*" in statement.Principal
            or request.principal in statement.Principal
        )
        # Action names ignore case. Resource names do not.
        and _matches([a.lower() for a in statement.Action], request.action.lower(), {})
        and _matches(statement.Resource, request.resource, request.context)
        and _condition_holds(statement, request.context)
    )


def evaluate(request: Request, policies: Sequence[Policy]) -> Verdict:
    """Deny by default, allow if any statement allows, and any matching deny beats every allow."""
    matching = [s for policy in policies for s in policy.Statement if applies(s, request)]
    for statement in matching:
        if statement.Effect == "Deny":
            return Verdict(False, f"explicit deny: {statement.Sid}")
    if matching:
        return Verdict(True, f"allowed by {matching[0].Sid}")
    return Verdict(False, "no statement allows it")
