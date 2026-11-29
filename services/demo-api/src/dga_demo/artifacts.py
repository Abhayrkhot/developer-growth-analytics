"""Build, verify and load the demo service's model artifacts.

    dga-demo-artifacts embedder  --src DIR --source REPO@REV
    dga-demo-artifacts router    --src DIR [--parity FILE] --source TEXT
    dga-demo-artifacts retrieval --corpus corpus.jsonl --dev dev.jsonl --test test.jsonl \
        --source TEXT
    dga-demo-artifacts quantize  --model-dir DIR --layer 14 --source REPO@REV
    dga-demo-artifacts verify

Each component is a directory under the artifacts root. manifest.json records where every
component came from and the sha256 of every file, and `verify` checks them, so a deployed image
can prove which model it serves.
"""

from __future__ import annotations

import argparse
import hashlib
import json
import shutil
import struct
import sys
import time
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

import numpy as np

from dga_demo.config import Settings

ALPHA = 0.7  # weighted fusion, the rag-evaluation-platform project's selected value
DEPTH = 100  # candidates taken from each retriever before fusion
BM25_K1, BM25_B = 0.9, 0.4
HNSW_M, HNSW_EF_CONSTRUCTION = 32, 200
# Demo example questions: answerable HotpotQA dev questions, picked by hand for clean wording.
RETRIEVAL_EXAMPLE_QIDS = (
    "5a87e3d65542993e715abff8",  # Alfie Allen played Theon Greyjoy on which show?
    "5ac401bb55429919431738f4",  # Who worked on the origins of Mickey Mouse and created Oswald...
    "5abb9928554299642a094ab9",  # Which brother of John F. Kennedy had a memoir released ...
    "5a820cb355429903bc27ba2f",  # Who helped initially design the Gotha Go 229 ...
    "5ac132a755429964131be17c",  # Blackfin is a family of processors developed by ...
)
QUANT_MATRICES = {
    "self_attn.q_proj": "Attention query projection",
    "self_attn.o_proj": "Attention output projection",
    "mlp.up_proj": "MLP up projection",
    "mlp.down_proj": "MLP down projection",
}


def sha256(path: Path) -> str:
    h = hashlib.sha256()
    with path.open("rb") as f:
        for chunk in iter(lambda: f.read(1 << 20), b""):
            h.update(chunk)
    return h.hexdigest()


def _record(root: Path, component: str, source: dict[str, Any]) -> None:
    manifest_path = root / "manifest.json"
    manifest = json.loads(manifest_path.read_text()) if manifest_path.exists() else {}
    comp_dir = root / component
    files = {
        str(p.relative_to(root)): sha256(p) for p in sorted(comp_dir.rglob("*")) if p.is_file()
    }
    manifest[component] = {
        "source": source,
        "built_at": datetime.now(UTC).isoformat(timespec="seconds"),
        "files": files,
    }
    manifest_path.write_text(json.dumps(manifest, indent=2, sort_keys=True) + "\n")


# ---------------------------------------------------------------------- builders


def build_embedder(root: Path, src: Path, source: str) -> None:
    out = root / "embedder"
    out.mkdir(parents=True, exist_ok=True)
    for name in ("model_optimized.onnx", "tokenizer.json", "config.json"):
        shutil.copy2(src / name, out / name)
    _record(root, "embedder", {"model": source, "pooling": "cls", "max_tokens": 256})


def build_router(root: Path, src: Path, parity: Path | None, source: str) -> None:
    out = root / "router"
    out.mkdir(parents=True, exist_ok=True)
    for name in ("router.json", "arrays.npz"):
        shutil.copy2(src / name, out / name)
    if parity is not None:
        shutil.copy2(parity, out / "parity.npz")
    _record(root, "router", {"router": source})


def _read_jsonl(path: Path) -> list[dict[str, Any]]:
    with path.open() as f:
        return [json.loads(line) for line in f]


def build_retrieval(
    root: Path, corpus: Path, dev: Path, test: Path, source: str, threads: int
) -> None:
    import bm25s
    import faiss
    import Stemmer
    from bm25s.tokenization import Tokenizer

    from dga_demo.embedder import Embedder

    out = root / "retrieval"
    out.mkdir(parents=True, exist_ok=True)
    docs = _read_jsonl(corpus)
    texts = [f"{d['title']}\n{''.join(d['sentences']).strip()}" for d in docs]
    with (out / "docs.jsonl").open("w") as f:
        for d in docs:
            row = {"doc_id": d["doc_id"], "title": d["title"]}
            row["text"] = "".join(d["sentences"]).strip()
            f.write(json.dumps(row, ensure_ascii=False) + "\n")

    t0 = time.perf_counter()
    embedder = Embedder(root / "embedder", threads=threads)
    vecs = embedder.embed_sorted(texts, batch_size=64)
    embed_s = time.perf_counter() - t0
    np.save(out / "vectors.npy", vecs)  # exact-search reference for evaluation, not served

    t0 = time.perf_counter()
    faiss.omp_set_num_threads(threads)
    index = faiss.IndexHNSWFlat(vecs.shape[1], HNSW_M, faiss.METRIC_INNER_PRODUCT)
    index.hnsw.efConstruction = HNSW_EF_CONSTRUCTION
    index.add(vecs)
    faiss.write_index(index, str(out / "dense.faiss"))
    hnsw_s = time.perf_counter() - t0

    t0 = time.perf_counter()
    tokenizer = Tokenizer(stemmer=Stemmer.Stemmer("english"), stopwords="en")
    tokens = tokenizer.tokenize(texts, return_as="tuple", show_progress=False)
    bm25 = bm25s.BM25(k1=BM25_K1, b=BM25_B)
    bm25.index(tokens, show_progress=False)
    bm25.save(str(out / "bm25s"))
    tokenizer.save_vocab(str(out / "bm25s"))
    tokenizer.save_stopwords(str(out / "bm25s"))
    bm25_s = time.perf_counter() - t0

    examples = [
        q["question"] for q in _read_jsonl(dev) if q.get("answerable") and len(q["question"]) <= 90
    ][:5]
    (out / "examples.json").write_text(json.dumps(examples, indent=2) + "\n")
    shutil.copy2(test, out / "test.jsonl")  # evaluation questions, not served
    params = {
        "alpha": ALPHA,
        "depth": DEPTH,
        "bm25": {"k1": BM25_K1, "b": BM25_B, "stemmer": "snowball-english", "stopwords": "en"},
        "hnsw": {"M": HNSW_M, "efConstruction": HNSW_EF_CONSTRUCTION},
        "docs": len(docs),
        "build_seconds": {
            "embed": round(embed_s, 1),
            "hnsw": round(hnsw_s, 1),
            "bm25": round(bm25_s, 1),
        },
        "threads": threads,
    }
    (out / "params.json").write_text(json.dumps(params, indent=2) + "\n")
    _record(root, "retrieval", {"corpus": source, "embedder": "artifacts/embedder"})
    print(
        f"retrieval: {len(docs)} docs, embed {embed_s:.0f}s "
        f"({len(docs) / embed_s:.0f} docs/s), hnsw {hnsw_s:.0f}s, bm25 {bm25_s:.0f}s"
    )


def write_retrieval_examples(out: Path, dev: Path) -> None:
    by_qid = {q["qid"]: q for q in _read_jsonl(dev)}
    missing = [q for q in RETRIEVAL_EXAMPLE_QIDS if q not in by_qid or not by_qid[q]["answerable"]]
    if missing:
        raise ValueError(f"example questions missing or unanswerable in {dev}: {missing}")
    examples = [by_qid[q]["question"] for q in RETRIEVAL_EXAMPLE_QIDS]
    (out / "examples.json").write_text(json.dumps(examples, indent=2) + "\n")


def read_safetensors(path: Path, names: list[str]) -> dict[str, np.ndarray[Any, Any]]:
    """Read selected tensors as float32. Handles bf16, which NumPy has no dtype for."""
    with path.open("rb") as f:
        (header_len,) = struct.unpack("<Q", f.read(8))
        header = json.loads(f.read(header_len))
        base = 8 + header_len
        out = {}
        for name in names:
            meta = header[name]
            start, end = meta["data_offsets"]
            f.seek(base + start)
            raw = f.read(end - start)
            if meta["dtype"] == "BF16":
                bits = np.frombuffer(raw, dtype=np.uint16).astype(np.uint32) << 16
                arr = bits.view(np.float32)
            elif meta["dtype"] == "F16":
                arr = np.frombuffer(raw, dtype=np.float16).astype(np.float32)
            elif meta["dtype"] == "F32":
                arr = np.frombuffer(raw, dtype=np.float32).copy()
            else:
                raise ValueError(f"{name}: unsupported dtype {meta['dtype']}")
            out[name] = arr.reshape(meta["shape"])
    return out


def build_quantize(root: Path, model_dir: Path, layer: int, source: str) -> None:
    out = root / "quantize"
    out.mkdir(parents=True, exist_ok=True)
    names = [f"model.layers.{layer}.{m}.weight" for m in QUANT_MATRICES]
    tensors = read_safetensors(model_dir / "model.safetensors", names)
    manifest: dict[str, Any] = {"source": f"{source}, layer {layer}", "matrices": {}}
    for short, full in zip(QUANT_MATRICES, names, strict=True):
        w = tensors[full]
        file = f"layer{layer}.{short}.npy"
        np.save(out / file, w.astype(np.float32))
        manifest["matrices"][short] = {
            "file": file,
            "shape": list(w.shape),
            "description": f"{QUANT_MATRICES[short]}, layer {layer}",
        }
    (out / "matrices.json").write_text(json.dumps(manifest, indent=2) + "\n")
    _record(root, "quantize", {"model": source, "layer": layer})


def verify(root: Path) -> list[str]:
    manifest = json.loads((root / "manifest.json").read_text())
    problems = []
    for component, entry in manifest.items():
        for rel, digest in entry["files"].items():
            path = root / rel
            if not path.exists():
                problems.append(f"{component}: missing {rel}")
            elif sha256(path) != digest:
                problems.append(f"{component}: checksum mismatch {rel}")
    return problems


# ---------------------------------------------------------------------- loading


def load_models(settings: Settings) -> Any:
    from dga_demo.demos.quantize import Quantizer
    from dga_demo.demos.retrieval import Retrieval
    from dga_demo.demos.router import Router
    from dga_demo.embedder import Embedder
    from dga_demo.service import Models

    root = settings.artifacts
    retrieval = Retrieval(root / "retrieval")
    params = json.loads((root / "retrieval" / "params.json").read_text())
    return Models(
        embedder=Embedder(root / "embedder", threads=settings.embed_threads),
        router=Router(root / "router"),
        retrieval=retrieval,
        quantizer=Quantizer(root / "quantize"),
        retrieval_examples=json.loads((root / "retrieval" / "examples.json").read_text()),
        info={"retrieval": {"docs": params["docs"], "alpha": params["alpha"]}},
    )


# ---------------------------------------------------------------------- CLI


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawTextHelpFormatter)
    ap.add_argument("--root", type=Path, default=Settings().artifacts_dir)
    sub = ap.add_subparsers(dest="cmd", required=True)
    p = sub.add_parser("embedder")
    p.add_argument("--src", type=Path, required=True)
    p.add_argument("--source", required=True)
    p = sub.add_parser("router")
    p.add_argument("--src", type=Path, required=True)
    p.add_argument("--parity", type=Path)
    p.add_argument("--source", required=True)
    p = sub.add_parser("retrieval")
    p.add_argument("--corpus", type=Path, required=True)
    p.add_argument("--dev", type=Path, required=True)
    p.add_argument("--test", type=Path, required=True)
    p.add_argument("--source", required=True)
    p.add_argument("--threads", type=int, default=8)
    p = sub.add_parser("quantize")
    p.add_argument("--model-dir", type=Path, required=True)
    p.add_argument("--layer", type=int, default=14)
    p.add_argument("--source", required=True)
    p = sub.add_parser("retrieval-examples")
    p.add_argument("--dev", type=Path, required=True)
    sub.add_parser("verify")
    args = ap.parse_args(argv)
    root: Path = args.root
    root.mkdir(parents=True, exist_ok=True)
    if args.cmd == "embedder":
        build_embedder(root, args.src, args.source)
    elif args.cmd == "router":
        build_router(root, args.src, args.parity, args.source)
    elif args.cmd == "retrieval":
        build_retrieval(root, args.corpus, args.dev, args.test, args.source, args.threads)
    elif args.cmd == "retrieval-examples":
        write_retrieval_examples(root / "retrieval", args.dev)
        manifest = json.loads((root / "manifest.json").read_text())
        _record(root, "retrieval", manifest["retrieval"]["source"])
    elif args.cmd == "quantize":
        build_quantize(root, args.model_dir, args.layer, args.source)
    else:
        problems = verify(root)
        for line in problems:
            print(line, file=sys.stderr)
        print("ok" if not problems else f"{len(problems)} problems")
        return 1 if problems else 0
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
