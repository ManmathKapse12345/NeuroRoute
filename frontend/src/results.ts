/**
 * The benchmark results (results.json, schema 1), written by bench/analyze.py from the raw logs and
 * served unchanged by GET /v1/benchmark. The page only formats these numbers: it never computes a
 * new one, so everything it shows is in results.json under the same label.
 *
 * Typed by hand: the endpoint returns the file as it is, so the OpenAPI schema can't describe it.
 * Only the fields the page reads are listed.
 */

/** The results.json format this page reads; bench/analyze.py bumps it when the format changes. */
export const SCHEMA = 2

export type Label = 'measured' | 'estimated' | 'projected'

/** A number with its label, and its 95% interval when it has one. */
export type Num = {
  value: number | null
  ci95?: [number, number]
  label: Label
  basis?: string
  per?: string
  paired?: boolean
}

export type Tier = 'S' | 'M' | 'L'
export type Preference = 'cost' | 'balanced' | 'quality'
export type Kind = 'fixed' | 'neuroroute' | 'shuffled' | 'oracle'

export type Config = {
  name: string
  kind: Kind
  n: number
  accuracy: Num
  cost_usd: Num
  inr_per_1k: Num
  latency_ms: { p50: Num; p95: Num; mean: Num }
  tier_mix: Record<Tier, Num>
  rates: Record<'escalation' | 'tool' | 'retrieval' | 'verify' | 'failure' | 'unsure', Num>
  by_category: Record<'easy' | 'moderate' | 'complex', { accuracy: Num; inr_per_1k: Num }>
  vs_baseline?: { accuracy_diff: Num; cost_ratio: Num }
}

type Verdicts = {
  wrong: number
  wrong_flagged: number
  wrong_passed: number
  right: number
  right_flagged: number
}

/** The comparisons added on 5 Dec (bench/analyze.py --add-checks). */
export type Checks = {
  label: string
  label_meaning: string
  static_medium: { neuroroute_balanced_minus_this: { accuracy_diff: Num; cost_ratio: Num } }
  own_trace: {
    questions: number
    first_answer_right: number
    final_right: number
    second_round: number
    fixed: number
    broken: number
  }
  verifier: { quality_test: Verdicts; calibration_walks: Verdicts }
}

export type ReliabilityBin = {
  from: number
  to: number
  rows: number
  mean_p?: number
  accuracy?: number
}

export type TauPoint = {
  preference: Preference
  shift: number
  questions: number
  accuracy: Num
  inr_per_1k: Num
  escalation: Num
}

export type BenchmarkResults = {
  schema: number
  labels: Record<Label, string>
  split: string
  questions: number
  partial: boolean
  generated: { commit: string; at: string }
  frozen: { at: string; commit: string } | null
  dataset_sha256: string
  bootstrap: { resamples: number; seed: number; paired: boolean }
  headline: { baseline: string; neuroroute: string; shuffled: string }
  neuroroute_vs_shuffled: Num
  cheaper_tier_right: Num
  order: string[]
  configs: Record<string, Config>
  calibration: {
    cross_validated: {
      auroc?: number
      auroc_95?: [number, number]
      ece?: number
      rows?: number
      questions?: number
      reliability: ReliabilityBin[]
    }
    held_out_test: {
      auroc?: number | null
      auroc_95?: [number, number] | null
      ece?: number
      rows: number
      questions?: number
      reliability?: ReliabilityBin[]
    }
  }
  tau_curve: TauPoint[]
  checks?: Checks
  notes: string[]
}

// ---- Formatting: no arithmetic beyond unit scaling ---------------------------------------------

export function pct(value: number | null | undefined, digits = 1): string {
  return value === null || value === undefined ? 'n/a' : `${(value * 100).toFixed(digits)}%`
}

/** A signed difference in percentage points, e.g. "+6.7 points". */
export function points(value: number | null | undefined): string {
  if (value === null || value === undefined) return 'n/a'
  const text = (value * 100).toFixed(1)
  return `${value > 0 ? '+' : value < 0 ? '−' : ''}${text.replace('-', '')} points`
}

export function inr(value: number | null | undefined): string {
  if (value === null || value === undefined) return 'n/a'
  return `₹${value.toLocaleString('en-IN', { minimumFractionDigits: 2, maximumFractionDigits: 2 })}`
}

export function seconds(ms: number | null | undefined): string {
  return ms === null || ms === undefined ? 'n/a' : `${(ms / 1000).toFixed(1)} s`
}

/** "86.7–97.8%" from a 95% interval of shares. */
export function pctRange(ci: [number, number] | undefined | null): string | null {
  return ci ? `${(ci[0] * 100).toFixed(1)}–${(ci[1] * 100).toFixed(1)}%` : null
}

export function inrRange(ci: [number, number] | undefined | null): string | null {
  return ci ? `${inr(ci[0])}–${inr(ci[1])}` : null
}

/** A commit's short hash, keeping the "+dirty" mark of a tree with uncommitted changes. */
export function shortCommit(commit: string): string {
  return commit.slice(0, 7) + (commit.endsWith('+dirty') ? '+dirty' : '')
}

/** The date and time an ISO timestamp names, in India Standard Time. */
export function istTime(iso: string): string {
  return new Date(iso).toLocaleString('en-IN', {
    timeZone: 'Asia/Kolkata',
    day: 'numeric',
    month: 'short',
    year: 'numeric',
    hour: '2-digit',
    minute: '2-digit',
    hour12: false,
  })
}
