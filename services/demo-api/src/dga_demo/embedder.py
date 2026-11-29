"""bge-small-en-v1.5 sentence embeddings with ONNX Runtime on CPU.

Uses the same ONNX export (Qdrant/bge-small-en-v1.5-onnx-Q via fastembed) and the same
preprocessing as the router project: 256-token truncation, CLS pooling, L2 normalisation.
The router's kNN bank was built with exactly this, so the demo reproduces its decisions; a parity
fixture in artifacts/ checks it.
"""

from __future__ import annotations

from collections.abc import Sequence
from pathlib import Path

import numpy as np
import numpy.typing as npt
import onnxruntime as ort
from tokenizers import Tokenizer

F32 = npt.NDArray[np.float32]


class Embedder:
    def __init__(self, model_dir: Path, *, max_tokens: int = 256, threads: int = 1) -> None:
        opts = ort.SessionOptions()
        opts.intra_op_num_threads = threads
        opts.inter_op_num_threads = 1
        opts.execution_mode = ort.ExecutionMode.ORT_SEQUENTIAL
        opts.graph_optimization_level = ort.GraphOptimizationLevel.ORT_ENABLE_ALL
        self.session = ort.InferenceSession(
            str(model_dir / "model_optimized.onnx"), opts, providers=["CPUExecutionProvider"]
        )
        self.input_names = {i.name for i in self.session.get_inputs()}
        self.tokenizer = Tokenizer.from_file(str(model_dir / "tokenizer.json"))
        self.tokenizer.enable_truncation(max_length=max_tokens)
        self.tokenizer.enable_padding(pad_id=0, pad_token="[PAD]")
        self.max_tokens = max_tokens
        self.dim = int(self.embed(["dimension probe"]).shape[1])

    def embed(self, texts: Sequence[str]) -> F32:
        if not texts:
            return np.zeros((0, getattr(self, "dim", 0)), dtype=np.float32)
        enc = self.tokenizer.encode_batch(list(texts))
        ids = np.array([e.ids for e in enc], dtype=np.int64)
        mask = np.array([e.attention_mask for e in enc], dtype=np.int64)
        feeds = {"input_ids": ids, "attention_mask": mask}
        if "token_type_ids" in self.input_names:
            feeds["token_type_ids"] = np.zeros_like(ids)
        hidden = self.session.run(None, feeds)[0]
        cls = np.asarray(hidden[:, 0], dtype=np.float32)
        norms = np.linalg.norm(cls, axis=1, keepdims=True)
        out: F32 = cls / np.maximum(norms, 1e-12)
        return out

    def embed_sorted(self, texts: Sequence[str], batch_size: int = 64) -> F32:
        """Embed many texts in length-sorted batches (less padding); used to build indexes."""
        order = np.argsort([len(t) for t in texts], kind="stable")
        out = np.empty((len(texts), self.dim), dtype=np.float32)
        for start in range(0, len(texts), batch_size):
            idx = order[start : start + batch_size]
            out[idx] = self.embed([texts[i] for i in idx])
        return out
