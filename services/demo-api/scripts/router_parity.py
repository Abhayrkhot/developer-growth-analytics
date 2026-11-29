"""Write a parity fixture for the router demo using the router project's own code as the oracle.

Run inside model-router-cost-optimizer's environment (its package `modelrouter` must import):

    python router_parity.py --router artifacts/routers/knn-mlp-random-s0 \
        --questions load_pool.jsonl --corpus corpus.jsonl --out parity.npz

The fixture holds prompts (short questions, the demo's examples, and long passages that hit the
256-token truncation), the project's embeddings for them, its predicted quality and cost per
model, and its decision at each demo preset. The demo service's tests check that its own
embedder and NumPy router reproduce all of it.
"""

from __future__ import annotations

import argparse
import json
import random
from pathlib import Path

import numpy as np
from modelrouter.features.embed import Embedder
from modelrouter.routers.base import Inputs, load_router, route

PRESETS = {"best": 0.0, "balanced": 31.62, "economy": 300.0, "cheapest": 1e6}
EXAMPLES = [
    "Write a Python function that checks whether a string is a palindrome.",
    "What is the capital of Australia?",
    "Prove that the square root of 2 is irrational.",
    "Summarize the main causes of the French Revolution in three sentences.",
    "A train leaves at 3 pm at 60 mph and a second leaves the same station at 4 pm at 80 mph. "
    "When does the second train catch up?",
]


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--router", type=Path, required=True)
    ap.add_argument("--questions", type=Path, required=True)
    ap.add_argument("--corpus", type=Path, required=True)
    ap.add_argument("--out", type=Path, required=True)
    ap.add_argument("--n-questions", type=int, default=200)
    ap.add_argument("--n-long", type=int, default=51)
    args = ap.parse_args()

    rng = random.Random(0)
    questions = [json.loads(line)["question"] for line in args.questions.open()]
    docs = [json.loads(line) for line in args.corpus.open()]
    long_texts = []
    for d in rng.sample(docs, args.n_long * 4):
        text = f"{d['title']}\n{''.join(d['sentences']).strip()}"
        if len(text) > 400:
            long_texts.append((text + " ") * 3)  # well past 256 tokens
        if len(long_texts) == args.n_long:
            break
    prompts = EXAMPLES + rng.sample(questions, args.n_questions) + long_texts

    qm, cm, _ = load_router(args.router)
    emb = Embedder().embed(prompts)
    chars = np.array([len(p) for p in prompts], dtype=np.int64)
    q_hat = qm.predict(Inputs(text=prompts, prompt_chars=chars, embedding=emb))
    c_hat = cm.predict(chars)
    decisions = np.stack([route(q_hat, c_hat, lam) for lam in PRESETS.values()], axis=1)

    args.out.parent.mkdir(parents=True, exist_ok=True)
    np.savez_compressed(
        args.out,
        prompts=np.array(json.dumps(prompts)),
        embeddings=emb.astype(np.float32),
        quality=q_hat.astype(np.float64),
        cost=c_hat.astype(np.float64),
        decisions=decisions.astype(np.int64),
        presets=np.array(json.dumps(PRESETS)),
    )
    print(f"wrote {len(prompts)} prompts to {args.out}")


if __name__ == "__main__":
    main()
