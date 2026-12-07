import breakIt from './data/break_it.json'
import numberCheck from './data/number_check.json'
import proof from './data/proof.json'
import results from './data/results.json'
import type { Proof } from './api.ts'
import type { BenchmarkResults } from './results.ts'

/**
 * The frozen evidence, built into the page so the first screen shows it at once, even while the
 * free API server is still waking up. The files in src/data/ are byte-identical copies of
 * backend/data/ (backend/tests/test_frontend_evidence.py fails if they drift). The UI formats
 * these numbers and never computes new ones.
 */

export const RESULTS = results as unknown as BenchmarkResults
export const PROOF = proof as unknown as Proof

type Caught = {
  n: number
  caught: number
  missed: number
  catch_rate: number
  wilson_95: number[]
}

export const BREAK_IT: {
  label: string
  preference: string
  questions: number
  overall: Caught
  by_category: Record<'easy' | 'moderate' | 'complex', Caught>
} = breakIt

export const BASELINE = RESULTS.configs[RESULTS.headline.baseline]
export const NEUROROUTE = RESULTS.configs[RESULTS.headline.neuroroute]
export const MEDIUM = RESULTS.configs.fixed_M_rag
export const CHECKS = RESULTS.checks! // the bundled copy has it; a test pins the file

type Counts = { passed: number; flagged: number; not_checked: number; checked: number }
type Side = { questions: number; correct: number; accuracy: number; inr_per_1k: number; stepped_up: number }

/** The number check's measurements (added 7 Dec; bench/number_check.py). The two runs are null
 * until they have been run. */
export const NUMBER_CHECK = numberCheck as unknown as {
  label: string
  rule: string
  trial: { rounds: number; right: Counts; wrong: Counts }
  break_it: null | {
    before: { overall: Caught }
    after: { overall: Caught; number_check_fired: number; by_category: Record<'easy' | 'moderate' | 'complex', Caught> }
  }
  balanced: null | {
    before: Side
    after: Side & { number_check_fired: number }
    changed: { right_to_wrong: number; wrong_to_right: number }
  }
}
