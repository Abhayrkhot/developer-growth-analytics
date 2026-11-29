"""The learned LLM router from model-router-cost-optimizer, served from its saved arrays.

Quality: mean of a cosine kNN (k neighbours over the training-prompt bank, shrunk toward each
model's prior) and an MLP on [embedding, log prompt length]. Cost: per-model linear function of
prompt length with a floor. Decision: argmax_m q[m] - lambda * c[m]. This is a NumPy port of the
project's own serving path, checked against its arrays by the parity test.
"""

from __future__ import annotations

import json
import math
from dataclasses import dataclass
from pathlib import Path
from typing import Any

import numpy as np
import numpy.typing as npt

F32 = npt.NDArray[np.float32]
F64 = npt.NDArray[np.float64]

# Operating points shown in the demo. 31.6 is the lambda the project calibrated on its validation
# split to reach 95% of GPT-4 Turbo's quality; 300 is its gateway default.
PRESETS: dict[str, float] = {
    "best": 0.0,
    "balanced": 31.62,
    "economy": 300.0,
    "cheapest": 1e6,
}

DISPLAY_NAMES = {
    "wizardlm-13b": "WizardLM 13B",
    "claude-instant-v1": "Claude Instant",
    "claude-v1": "Claude 1",
    "claude-v2": "Claude 2",
    "gpt-3.5-turbo-1106": "GPT-3.5 Turbo",
    "gpt-4-1106-preview": "GPT-4 Turbo",
    "codellama-34b": "Code Llama 34B",
    "llama-2-70b": "Llama 2 70B",
    "mistral-7b": "Mistral 7B",
    "mixtral-8x7b": "Mixtral 8x7B",
    "yi-34b": "Yi 34B",
}
REFERENCE_MODEL = "gpt-4-1106-preview"


def _gelu_tanh(x: F32) -> F32:
    out: F32 = 0.5 * x * (1.0 + np.tanh(np.sqrt(2.0 / np.pi) * (x + 0.044715 * x**3)))
    return out


@dataclass(frozen=True, slots=True)
class RouterResult:
    models: tuple[str, ...]
    quality: tuple[float, ...]
    cost_usd: tuple[float, ...]
    choices: dict[str, int]  # preset -> model index

    def to_json(self) -> dict[str, Any]:
        ref = self.models.index(REFERENCE_MODEL)
        return {
            "models": [
                {
                    "id": m,
                    "name": DISPLAY_NAMES.get(m, m),
                    "quality": round(q, 4),
                    "cost_usd": c,
                }
                for m, q, c in zip(self.models, self.quality, self.cost_usd, strict=True)
            ],
            "reference_model": REFERENCE_MODEL,
            "choices": {
                name: {
                    "lambda": PRESETS[name],
                    "model": self.models[i],
                    "cost_vs_reference": round(self.cost_usd[i] / self.cost_usd[ref], 4),
                }
                for name, i in self.choices.items()
            },
        }


class Router:
    def __init__(self, directory: Path) -> None:
        spec = json.loads((directory / "router.json").read_text())
        if spec["kind"] != "ensemble":
            raise ValueError(f"expected the kNN + MLP ensemble, got {spec['kind']}")
        members = spec["config"]["members"]
        if [m["kind"] for m in members] != ["knn", "mlp"]:
            raise ValueError("expected members [knn, mlp]")
        arrays = np.load(directory / "arrays.npz")
        self.models: tuple[str, ...] = tuple(spec["models"])
        self.k = int(members[0]["config"]["k"])
        self.alpha = float(members[0]["config"]["alpha"])
        self.bank: F32 = np.ascontiguousarray(arrays["0__bank"], dtype=np.float32)
        self.labels: F64 = np.asarray(arrays["0__labels"], dtype=np.float64)
        self.prior: F64 = np.asarray(arrays["0__prior"], dtype=np.float64)
        self.w0: F32 = arrays["1__0_weight"]
        self.b0: F32 = arrays["1__0_bias"]
        self.w3: F32 = arrays["1__3_weight"]
        self.b3: F32 = arrays["1__3_bias"]
        cost = spec["cost_model"]
        if tuple(cost["models"]) != self.models:
            raise ValueError("cost model and quality model list different models")
        self.cost_coef: F64 = np.asarray(cost["coef"], dtype=np.float64)
        self.cost_floor: F64 = np.asarray(cost["floor"], dtype=np.float64)

    def knn(self, emb: F32) -> F64:
        sims = emb @ self.bank.T
        k = min(self.k, sims.shape[1])
        idx = np.argpartition(-sims, kth=k - 1, axis=1)[:, :k]
        top = np.take_along_axis(sims, idx, axis=1)
        w = np.clip(top, 0.0, None).astype(np.float64)
        num = np.einsum("nk,nkm->nm", w, self.labels[idx]) + self.alpha * self.prior
        out: F64 = num / (w.sum(axis=1, keepdims=True) + self.alpha)
        return out

    def mlp(self, emb: F32, prompt_chars: npt.NDArray[np.int64]) -> F64:
        length = ((np.log1p(prompt_chars.astype(np.float32)) - 6.0) / 2.0)[:, None]
        feats = np.hstack([emb, length]).astype(np.float32)
        hidden = _gelu_tanh(feats @ self.w0.T + self.b0)
        logits = hidden @ self.w3.T + self.b3
        out: F64 = 1.0 / (1.0 + np.exp(-logits.astype(np.float64)))
        return out

    def quality(self, emb: F32, prompt_chars: npt.NDArray[np.int64]) -> F64:
        out: F64 = np.mean([self.knn(emb), self.mlp(emb, prompt_chars)], axis=0)
        return out

    def cost(self, prompt_chars: npt.NDArray[np.int64]) -> F64:
        x = np.column_stack([np.ones(len(prompt_chars)), prompt_chars.astype(np.float64)])
        out: F64 = np.maximum(x @ self.cost_coef, self.cost_floor)
        return out

    def run(self, emb: F32, prompts: list[str]) -> list[RouterResult]:
        chars = np.array([len(p) for p in prompts], dtype=np.int64)
        q = self.quality(emb, chars)
        c = self.cost(chars)
        results = []
        for i in range(len(prompts)):
            choices = {name: int(np.argmax(q[i] - lam * c[i])) for name, lam in PRESETS.items()}
            results.append(
                RouterResult(
                    self.models,
                    tuple(float(v) for v in q[i]),
                    tuple(float(f"{v:.3g}") if math.isfinite(v) else 0.0 for v in c[i]),
                    choices,
                )
            )
        return results
