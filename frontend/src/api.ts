/**
 * Calls to the NeuroRoute API. The base URL comes from VITE_API_URL at build time (set it in
 * Vercel's project settings); without it the UI talks to a local API.
 */
export const API_URL: string = (import.meta.env.VITE_API_URL || 'http://localhost:8000').replace(
  /\/+$/,
  '',
)

export type Health = { status: string; version: string; commit: string }

/** GET /health: a liveness check that calls no model. */
export async function fetchHealth(signal: AbortSignal): Promise<Health> {
  const response = await fetch(`${API_URL}/health`, { signal })
  if (!response.ok) {
    throw new Error(`HTTP ${response.status}`)
  }
  return (await response.json()) as Health
}
