import { lazy, Suspense } from 'react'
import ApiStatus from './ApiStatus.tsx'
import Playground from './Playground.tsx'

// Loaded only when opened: their chart and graph libraries are most of their weight.
const BenchmarkPage = lazy(() => import('./benchmark/BenchmarkPage.tsx'))
const TracePage = lazy(() => import('./TracePage.tsx'))

// Pages, chosen by the path (vercel.json sends every path to index.html). Plain links, no router:
// a page change is a page load, which is all three pages need. /trace/<id> opens from an answer.
const PAGES = [
  { path: '/', name: 'Playground' },
  { path: '/benchmark', name: 'Benchmark' },
] as const

type Route = { page: 'playground' } | { page: 'benchmark' } | { page: 'trace'; id: string }

function currentRoute(): Route {
  const path = window.location.pathname.replace(/\/+$/, '')
  if (path === '/benchmark') return { page: 'benchmark' }
  const trace = /^\/trace\/([A-Za-z0-9_-]+)$/.exec(path)
  return trace ? { page: 'trace', id: trace[1] } : { page: 'playground' }
}

export default function App() {
  const route = currentRoute()
  const current = route.page === 'benchmark' ? '/benchmark' : route.page === 'playground' ? '/' : null
  return (
    <main className="mx-auto flex min-h-screen max-w-7xl flex-col gap-6 px-4 py-8">
      <header className="flex flex-wrap items-start justify-between gap-4">
        <div className="max-w-2xl">
          <h1 className="text-3xl font-semibold tracking-tight">NeuroRoute</h1>
          <p className="mt-2 text-slate-600 dark:text-slate-300">
            Gives each question the cheapest plan likely to get it right, double-checks the answer
            when unsure, and shows a receipt.
          </p>
          <nav aria-label="Pages" className="mt-4 flex gap-1 text-sm">
            {PAGES.map((page) => (
              <a
                key={page.path}
                href={page.path}
                aria-current={page.path === current ? 'page' : undefined}
                className="rounded-md px-3 py-1.5 font-medium text-slate-600 hover:bg-slate-100 aria-[current=page]:bg-slate-900 aria-[current=page]:text-white dark:text-slate-300 dark:hover:bg-slate-800 dark:aria-[current=page]:bg-white dark:aria-[current=page]:text-slate-900"
              >
                {page.name}
              </a>
            ))}
          </nav>
        </div>
        <ApiStatus />
      </header>

      {route.page === 'playground' ? (
        <Playground />
      ) : (
        <Suspense fallback={<p className="text-sm text-slate-500">Loading…</p>}>
          {route.page === 'benchmark' ? <BenchmarkPage /> : <TracePage id={route.id} />}
        </Suspense>
      )}

      <footer className="text-sm text-slate-500 dark:text-slate-400">
        SNH'26 entry, problem SNH-AI-02. Acme Cloud and Priya are made up for the demo. Every number
        says whether it was measured, estimated or projected.
      </footer>
    </main>
  )
}
