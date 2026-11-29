"""Round-to-nearest weight quantization of real Qwen3-0.6B projection matrices.

A NumPy port of the integer formats in Quantized-inference-lab (qlab/formats.py), so the demo's
conventions match the article's tables:

* codes q in [0, 2^bits - 1], dequantized as (q - zero) * scale;
* symmetric: zero = 2^(bits-1), scale = absmax / (2^(bits-1) - 0.5);
* asymmetric: [min(w, 0), max(w, 0)] mapped onto all codes, integer zero point;
* groups run along the input dimension, one (scale, zero) per output row per group;
* storage counts fp16 scales and, for asymmetric, zeros packed at `bits` each.
"""

from __future__ import annotations

import json
from dataclasses import dataclass
from pathlib import Path
from typing import Any, Literal

import numpy as np
import numpy.typing as npt

F32 = npt.NDArray[np.float32]
Granularity = Literal["group", "channel", "tensor"]

BITS = (2, 3, 4, 8)
GROUP_SIZES = (32, 64, 128)
SCALE_BITS = 16
HIST_BINS = 41


@dataclass(frozen=True, slots=True)
class QuantParams:
    matrix: str
    bits: int
    granularity: Granularity
    group_size: int | None
    symmetric: bool

    def validate(self, matrices: dict[str, F32]) -> None:
        if self.matrix not in matrices:
            raise ValueError(f"unknown matrix {self.matrix!r}")
        if self.bits not in BITS:
            raise ValueError(f"bits must be one of {BITS}")
        if self.granularity == "group":
            if self.group_size not in GROUP_SIZES:
                raise ValueError(f"group_size must be one of {GROUP_SIZES}")
        elif self.group_size is not None:
            raise ValueError("group_size only applies to group granularity")


@dataclass(frozen=True, slots=True)
class QuantResult:
    params: QuantParams
    shape: tuple[int, int]
    rel_error: float
    sqnr_db: float
    max_abs_error: float
    bits_per_weight: float
    size_bytes: int
    fp16_bytes: int
    error_hist: tuple[int, ...]
    error_edges: tuple[float, float]
    row_rel_error_p50: float
    row_rel_error_p99: float

    def to_json(self) -> dict[str, Any]:
        total = sum(self.error_hist)
        return {
            "matrix": self.params.matrix,
            "shape": list(self.shape),
            "bits": self.params.bits,
            "granularity": self.params.granularity,
            "group_size": self.params.group_size,
            "symmetric": self.params.symmetric,
            "rel_error": round(self.rel_error, 6),
            "sqnr_db": round(self.sqnr_db, 2),
            "max_abs_error": float(f"{self.max_abs_error:.4g}"),
            "bits_per_weight": round(self.bits_per_weight, 4),
            "size_bytes": self.size_bytes,
            "fp16_bytes": self.fp16_bytes,
            "error_hist": [round(c / total, 5) for c in self.error_hist],
            "error_range": [float(f"{e:.4g}") for e in self.error_edges],
            "row_rel_error": {
                "p50": round(self.row_rel_error_p50, 6),
                "p99": round(self.row_rel_error_p99, 6),
            },
        }


def _grouped(w: F32, p: QuantParams) -> F32:
    rows, cols = w.shape
    if p.granularity == "tensor":
        return w.reshape(1, 1, -1)
    if p.granularity == "channel":
        return w.reshape(rows, 1, cols)
    assert p.group_size is not None
    if cols % p.group_size:
        raise ValueError(f"{cols} input features are not a multiple of {p.group_size}")
    return w.reshape(rows, cols // p.group_size, p.group_size)


def qparams(wg: F32, bits: int, symmetric: bool) -> tuple[F32, F32]:
    """Scale and zero per group, float32, shaped like `wg` without its last axis."""
    maxq = 2**bits - 1
    if symmetric:
        half = 2 ** (bits - 1)
        scale = np.abs(wg).max(axis=-1) / (half - 0.5)
        scale = np.where(scale > 0, scale, 1.0).astype(np.float32)
        zero = np.full_like(scale, float(half))
    else:
        wmin = np.minimum(wg.min(axis=-1), 0.0)
        wmax = np.maximum(wg.max(axis=-1), 0.0)
        scale = ((wmax - wmin) / maxq).astype(np.float32)
        scale = np.where(scale > 0, scale, 1.0).astype(np.float32)
        zero = np.clip(np.round(-wmin / scale), 0, maxq).astype(np.float32)
    return scale, zero


def fake_quant(w: F32, p: QuantParams) -> F32:
    """Quantize then dequantize: the weights a kernel would actually compute with."""
    wg = _grouped(w, p)
    scale, zero = qparams(wg, p.bits, p.symmetric)
    q = np.clip(np.round(wg / scale[..., None]) + zero[..., None], 0, 2**p.bits - 1)
    out: F32 = ((q - zero[..., None]) * scale[..., None]).reshape(w.shape).astype(np.float32)
    return out


def storage_bits(shape: tuple[int, int], p: QuantParams) -> int:
    rows, cols = shape
    if p.granularity == "tensor":
        sets = 1
    elif p.granularity == "channel":
        sets = rows
    else:
        assert p.group_size is not None
        sets = rows * (cols // p.group_size)
    per_set = SCALE_BITS + (0 if p.symmetric else p.bits)
    return rows * cols * p.bits + sets * per_set


class Quantizer:
    def __init__(self, directory: Path) -> None:
        manifest = json.loads((directory / "matrices.json").read_text())
        self.source: str = manifest["source"]
        self.matrices: dict[str, F32] = {}
        self.descriptions: dict[str, str] = {}
        for name, spec in manifest["matrices"].items():
            w = np.load(directory / spec["file"]).astype(np.float32)
            if list(w.shape) != spec["shape"]:
                raise ValueError(f"{name}: shape {w.shape} != manifest {spec['shape']}")
            self.matrices[name] = np.ascontiguousarray(w)
            self.descriptions[name] = spec["description"]

    def run_one(self, p: QuantParams) -> QuantResult:
        p.validate(self.matrices)
        w = self.matrices[p.matrix]
        err = fake_quant(w, p) - w
        err64 = err.astype(np.float64)
        signal = float(np.sum(w.astype(np.float64) ** 2))
        noise = float(np.sum(err64**2))
        max_err = float(np.abs(err).max())
        edge = max(max_err, 1e-12)
        hist, _ = np.histogram(err, bins=HIST_BINS, range=(-edge, edge))
        row_rel = np.sqrt(
            (err64**2).sum(axis=1) / np.maximum((w.astype(np.float64) ** 2).sum(axis=1), 1e-30)
        )
        bits = storage_bits((w.shape[0], w.shape[1]), p)
        return QuantResult(
            params=p,
            shape=(w.shape[0], w.shape[1]),
            rel_error=float(np.sqrt(noise / signal)),
            sqnr_db=float(10 * np.log10(signal / noise)) if noise > 0 else float("inf"),
            max_abs_error=max_err,
            bits_per_weight=bits / w.size,
            size_bytes=-(-bits // 8),
            fp16_bytes=w.size * 2,
            error_hist=tuple(int(c) for c in hist),
            error_edges=(-edge, edge),
            row_rel_error_p50=float(np.percentile(row_rel, 50)),
            row_rel_error_p99=float(np.percentile(row_rel, 99)),
        )

    def run(self, params: list[QuantParams]) -> list[QuantResult]:
        return [self.run_one(p) for p in params]
