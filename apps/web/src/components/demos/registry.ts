import type { DemoId } from "@/lib/posts";

export interface DemoInfo {
  title: string;
  blurb: string;
  /** Height reserved before the island loads, so loading it causes no layout shift. */
  minHeight: string;
}

export const DEMO_INFO: Record<DemoId, DemoInfo> = {
  router: {
    title: "Try the router",
    blurb: "Type a prompt and pick a quality/cost trade-off. The kNN + MLP router predicts how well each model would answer and picks one.",
    minHeight: "24rem",
  },
  retrieval: {
    title: "Search 100,000 Wikipedia passages",
    blurb: "Hybrid search on a CPU budget: bge-small embeddings and BM25, fused. No reranker in this demo.",
    minHeight: "26rem",
  },
  quantize: {
    title: "Quantize a real weight matrix",
    blurb: "Round-to-nearest quantization of a real Qwen3-0.6B projection matrix. Pick bits, group size and symmetry, and see the error.",
    minHeight: "24rem",
  },
};
