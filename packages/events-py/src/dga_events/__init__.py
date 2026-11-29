"""Typed events from the tracking plan, plus validation of raw event payloads.

Server code builds events from the generated models so a wrong property is a type error.
The warehouse sync uses `check_payload` to sort ingested events into valid and quarantined.
"""

from __future__ import annotations

import re
from dataclasses import dataclass, field
from typing import Any

from pydantic import ValidationError

from dga_events.generated import (
    COMMON_MODELS,
    EVENT_MODELS,
    EXPERIMENTS,
    PLAN_VERSION,
    EventProps,
)

__all__ = [
    "COMMON_MODELS",
    "EVENT_MODELS",
    "EXPERIMENTS",
    "PLAN_VERSION",
    "CheckResult",
    "EventProps",
    "check_payload",
    "is_collector_key",
]

# Keys the collector (PostHog) adds to every event. They are not part of the plan.
_COLLECTOR_KEY = re.compile(r"^(\$.*|token|distinct_id|(utm|ft_utm)_[a-z_]+|gclid|fbclid|msclkid)$")


def is_collector_key(key: str) -> bool:
    return bool(_COLLECTOR_KEY.match(key))


@dataclass(frozen=True)
class CheckResult:
    event: str
    errors: list[str] = field(default_factory=list)

    @property
    def ok(self) -> bool:
        return not self.errors


def _errors(model: type[EventProps], props: dict[str, Any], prefix: str) -> list[str]:
    try:
        model.model_validate(props)
    except ValidationError as exc:
        return [
            f"{prefix}.{'.'.join(str(p) for p in err['loc']) or '<root>'}: {err['msg']}"
            for err in exc.errors()
        ]
    return []


def check_payload(event: str, properties: dict[str, Any]) -> CheckResult:
    """Validate one event's properties against the plan.

    Collector keys are ignored. The remaining keys must split exactly into the source's
    common properties and the event's own properties.
    """
    model = EVENT_MODELS.get(event)
    if model is None:
        return CheckResult(event, [f"unknown event {event!r}"])
    common = COMMON_MODELS[model.SOURCE]
    own_keys = set(model.model_fields)
    common_keys = set(common.model_fields)
    own: dict[str, Any] = {}
    shared: dict[str, Any] = {}
    unknown: list[str] = []
    for key, value in properties.items():
        if key in own_keys:
            own[key] = value
        elif key in common_keys:
            shared[key] = value
        elif not is_collector_key(key):
            unknown.append(key)
    errors = [f"{event}: unknown property {k!r}" for k in sorted(unknown)]
    errors += _errors(model, own, event)
    errors += _errors(common, shared, f"common.{model.SOURCE}")
    return CheckResult(event, errors)
