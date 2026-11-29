"""Server-side analytics events, typed by the tracking plan and sent to PostHog.

Events are built from the generated Pydantic models, so a property the plan does not define is a
validation error, not a silent new column. The PostHog client queues and sends from its own
thread; a full queue drops events rather than blocking a request. Event UUIDs are derived from
the run id, so a retried send is deduplicated downstream.
"""

from __future__ import annotations

import logging
import uuid
from typing import Any

from dga_events import PLAN_VERSION
from dga_events.generated import CommonServerProps, DemoRunFailed, DemoRunSucceeded, EventProps

log = logging.getLogger(__name__)
EVENT_NAMESPACE = uuid.UUID("6f1c3a52-8d0e-4f8e-9a51-2b0d8c4e7a11")


def event_uuid(run_id: str, event: str) -> str:
    return str(uuid.uuid5(EVENT_NAMESPACE, f"{event}:{run_id}"))


class ServerEvents:
    def __init__(self, api_key: str | None, host: str, service_version: str) -> None:
        self.common = CommonServerProps(
            schema_version=PLAN_VERSION, service_version=service_version[:40]
        )
        self.dropped = 0
        self._client: Any = None
        if api_key:
            from posthog import Posthog

            self._client = Posthog(
                api_key,
                host=host,
                max_queue_size=20_000,
                flush_at=100,
                flush_interval=2.0,
                disable_geoip=True,
                on_error=self._on_error,
            )

    def _on_error(self, error: Exception, batch: list[Any]) -> None:
        self.dropped += len(batch)
        log.warning("posthog: %d events failed: %s", len(batch), error)

    @property
    def enabled(self) -> bool:
        return self._client is not None

    def emit(self, props: EventProps, *, distinct_id: str, ph_session_id: str | None) -> None:
        if self._client is None:
            return
        properties: dict[str, Any] = {**self.common.model_dump(), **props.model_dump()}
        if ph_session_id:
            properties["$session_id"] = ph_session_id
        run_id = str(properties.get("run_id", uuid.uuid4()))
        try:
            self._client.capture(
                props.EVENT,
                distinct_id=distinct_id,
                properties=properties,
                uuid=event_uuid(run_id, props.EVENT),
            )
        except Exception as exc:  # the SDK should not raise, but analytics must never break a run
            self.dropped += 1
            log.warning("posthog capture failed: %s", exc)

    def shutdown(self) -> None:
        if self._client is not None:
            self._client.shutdown()


__all__ = ["DemoRunFailed", "DemoRunSucceeded", "ServerEvents", "event_uuid"]
