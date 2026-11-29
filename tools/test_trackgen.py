from __future__ import annotations

from pathlib import Path

import pytest
import trackgen
import yaml


def _write(tmp_path: Path, plan: dict[str, object]) -> Path:
    path = tmp_path / "plan.yaml"
    path.write_text(yaml.safe_dump(plan))
    return path


def _base() -> dict[str, object]:
    return {
        "version": 1,
        "types": {"demo": {"type": "enum", "values": ["a", "b"]}},
        "experiments": {"exp_one": {"variants": ["control", "treatment"], "salt": "salt-1"}},
        "common": {"client": {"page_path": {"type": "string"}}, "server": {}},
        "events": {
            "thing_done": {
                "stage": "activation",
                "source": "client",
                "description": "A thing was done.",
                "properties": {"demo": {"type": "demo"}, "count": {"type": "integer", "min": 0}},
            }
        },
    }


def test_repo_plan_is_current() -> None:
    """The committed generated files match the committed plan."""
    plan = trackgen.load_plan()
    for path, text in trackgen.outputs(plan).items():
        assert path.read_text() == text, f"{path} is stale; run tools/trackgen.py"


def test_experiment_adds_common_property(tmp_path: Path) -> None:
    plan = trackgen.load_plan(_write(tmp_path, _base()))
    names = [p.name for p in plan.common["client"]]
    assert "exp_exp_one" in names
    ts = trackgen.render_ts(plan)
    assert 'exp_exp_one?: "control" | "treatment";' in ts
    assert 'export type Demo = "a" | "b";' in ts
    py = trackgen.render_py(plan)
    assert "demo: Demo" in py
    assert "count: Annotated[int, Field(ge=0)]" in py


@pytest.mark.parametrize(
    ("mutate", "message"),
    [
        (
            lambda p: p["events"]["thing_done"]["properties"].update(user_email={"type": "string"}),
            "personal data",
        ),
        (
            lambda p: p["events"]["thing_done"]["properties"].update(client_ip={"type": "string"}),
            "personal data",
        ),
        (lambda p: p["events"]["thing_done"].update(stage="vibes"), "stage"),
        (lambda p: p["events"]["thing_done"].update(description=""), "description"),
        (
            lambda p: p["events"]["thing_done"]["properties"].update(x={"type": "nope"}),
            "unknown type",
        ),
        (
            lambda p: p["events"]["thing_done"]["properties"].update(
                x={"type": "integer", "min": 5, "max": 1}
            ),
            "min > max",
        ),
        (
            lambda p: p["events"]["thing_done"]["properties"].update(
                x={"type": "string", "min": 1}
            ),
            "only apply to numbers",
        ),
        (
            lambda p: p["events"]["thing_done"]["properties"].update(page_path={"type": "string"}),
            "shadow common",
        ),
        (
            lambda p: p["events"].update(
                BadName={"stage": "activation", "source": "client", "description": "x"}
            ),
            "snake_case",
        ),
        (lambda p: p["experiments"].update(solo={"variants": ["only"]}), "two unique variants"),
        (lambda p: p["experiments"]["exp_one"].update(salt="x"), "salt"),
        (lambda p: p["experiments"]["exp_one"].update(weights=[0.7, 0.7]), "sum to 1"),
        (lambda p: p["experiments"]["exp_one"].update(weights=[1.0]), "one positive weight"),
    ],
)
def test_plan_errors(tmp_path: Path, mutate, message: str) -> None:  # type: ignore[no-untyped-def]
    plan = _base()
    mutate(plan)
    with pytest.raises(trackgen.PlanError, match=message):
        trackgen.load_plan(_write(tmp_path, plan))


def test_markdown_lists_every_event() -> None:
    plan = trackgen.load_plan()
    md = trackgen.render_md(plan)
    for ev in plan.events:
        assert f"### {ev.name}" in md
