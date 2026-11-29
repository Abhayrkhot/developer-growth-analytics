from __future__ import annotations

import uuid

import pytest
from dga_events import EVENT_MODELS, PLAN_VERSION, check_payload, is_collector_key
from dga_events.generated import CommonServerProps, DemoRunSucceeded
from pydantic import ValidationError

RUN_ID = str(uuid.UUID(int=7))
CLIENT_COMMON = {"schema_version": PLAN_VERSION, "page_path": "/posts/router"}


def test_server_event_builds_and_rejects_bad_values() -> None:
    ev = DemoRunSucceeded(
        demo="router",
        run_id=RUN_ID,
        input_kind="example",
        latency_ms=12.5,
        queue_ms=1.0,
        batch_size=4,
        cache_hit=False,
    )
    assert ev.model_dump()["demo"] == "router"
    with pytest.raises(ValidationError):
        DemoRunSucceeded(**{**ev.model_dump(), "demo": "chatbot"})
    with pytest.raises(ValidationError):
        DemoRunSucceeded(**{**ev.model_dump(), "batch_size": 0})
    with pytest.raises(ValidationError):  # strict: no silent coercion from strings
        DemoRunSucceeded(**{**ev.model_dump(), "cache_hit": "false"})
    with pytest.raises(ValidationError):
        DemoRunSucceeded(**{**ev.model_dump(), "run_id": "not-a-uuid"})
    CommonServerProps(schema_version=PLAN_VERSION, service_version="abc1234")


def test_check_payload_accepts_valid_client_event_with_collector_keys() -> None:
    props = {
        **CLIENT_COMMON,
        "ft_source": "hn",
        "exp_onboarding_v1": "treatment",
        "slug": "learned-llm-router",
        "demo": "router",
        "run_id": RUN_ID,
        "input_kind": "custom",
        "$current_url": "https://example.test/posts/learned-llm-router",
        "$session_id": "0190",
        "utm_source": "hn",
        "token": "phc_x",
    }
    result = check_payload("demo_run_requested", props)
    assert result.ok, result.errors


@pytest.mark.parametrize(
    ("event", "props", "needle"),
    [
        ("nope", {}, "unknown event"),
        ("article_viewed", {**CLIENT_COMMON, "slug": "a", "has_demo": True}, "word_count"),
        (
            "article_viewed",
            {**CLIENT_COMMON, "slug": "Bad Slug", "has_demo": True, "word_count": 1},
            "slug",
        ),
        (
            "article_viewed",
            {**CLIENT_COMMON, "slug": "a", "has_demo": True, "word_count": 1, "extra": 1},
            "unknown property 'extra'",
        ),
        ("article_viewed", {"slug": "a", "has_demo": True, "word_count": 1}, "common.client"),
        (
            "article_viewed",
            {
                **CLIENT_COMMON,
                "exp_onboarding_v1": "b",
                "slug": "a",
                "has_demo": True,
                "word_count": 1,
            },
            "exp_onboarding_v1",
        ),
    ],
)
def test_check_payload_reports_violations(
    event: str, props: dict[str, object], needle: str
) -> None:
    result = check_payload(event, props)
    assert not result.ok
    assert any(needle in e for e in result.errors), result.errors


def test_collector_keys() -> None:
    assert is_collector_key("$pathname")
    assert is_collector_key("utm_campaign")
    assert not is_collector_key("slug")


def test_every_event_has_metadata() -> None:
    assert len(EVENT_MODELS) == 12
    for name, model in EVENT_MODELS.items():
        assert name == model.EVENT
        assert model.SOURCE in {"client", "server"}
        assert model.__doc__


def test_assignment_matches_the_committed_fixture() -> None:
    """The fixture the TypeScript tests read is what the Python implementation produces."""
    import json
    from pathlib import Path

    from dga_events.assignment import fixture

    path = Path(__file__).resolve().parents[2] / "events" / "test" / "fixtures" / "assignment.json"
    assert json.loads(path.read_text()) == json.loads(json.dumps(fixture()))
