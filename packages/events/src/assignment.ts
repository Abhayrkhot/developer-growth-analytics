import { EXPERIMENTS, EXPERIMENT_CONFIG, type ExperimentKey, type Variant } from "./generated";

/**
 * Deterministic experiment assignment, identical to dga_events.assignment in Python:
 * bucket = first 8 bytes of sha256("<experiment>:<salt>:<unit>") as an unsigned big-endian
 * integer / 2^64, compared with the cumulative variant weights. Both languages round the
 * 64-bit integer to the nearest double the same way, so the arms match bit for bit.
 */
export async function bucket(experiment: string, salt: string, unit: string): Promise<number> {
  const data = new TextEncoder().encode(`${experiment}:${salt}:${unit}`);
  const digest = new Uint8Array(await crypto.subtle.digest("SHA-256", data));
  let x = 0n;
  for (let i = 0; i < 8; i++) x = (x << 8n) | BigInt(digest[i]!);
  return Number(x) / 2 ** 64;
}

export async function assign<K extends ExperimentKey>(experiment: K, unit: string): Promise<Variant<K>> {
  const { salt, weights } = EXPERIMENT_CONFIG[experiment];
  const b = await bucket(experiment, salt, unit);
  const variants = EXPERIMENTS[experiment] as readonly Variant<K>[];
  let cumulative = 0;
  for (let i = 0; i < variants.length; i++) {
    cumulative += weights[i]!;
    if (b < cumulative) return variants[i]!;
  }
  return variants[variants.length - 1]!;
}
