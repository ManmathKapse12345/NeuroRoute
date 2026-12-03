import { lazy, Suspense } from 'react'
import ApiStatus from './ApiStatus.tsx'
import Playground from './Playground.tsx'

// Loaded only when opened: its charts library is most of its weight.
const BenchmarkPage = lazy(() => import('./benchmark/BenchmarkPage.tsx'))

// Two pages, chosen by the path (vercel.json sends every path to index.html). Plain links, no
// router: a page change is a page load, which is all two pages need.
const PAGES = [
  { path: '/', name: 'Playground' },
  { path: '/benchmark', name: 'Benchmark' },
] as const

function currentPath(): (typeof PAGES)[number]['path'] {
  return window.location.pathname.replace(/\/+$/, '') === '/benchmark' ? '/benchmark' : '/'
}

export default function App() {
  const path = currentPath()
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
                aria-current={page.path === path ? 'page' : undefined}
                className="rounded-md px-3 py-1.5 font-medium text-slate-600 hover:bg-slate-100 aria-[current=page]:bg-slate-900 aria-[current=page]:text-white dark:text-slate-300 dark:hover:bg-slate-800 dark:aria-[current=page]:bg-white dark:aria-[current=page]:text-slate-900"
              >
                {page.name}
              </a>
            ))}
          </nav>
        </div>
        <ApiStatus />
      </header>

      {path === '/benchmark' ? (
        <Suspense fallback={<p className="text-sm text-slate-500">Loading…</p>}>
          <BenchmarkPage />
        </Suspense>
      ) : (
        <Playground />
      )}

      <footer className="text-sm text-slate-500 dark:text-slate-400">
        Milestone 4 of 6: the benchmark is measured and frozen, and each answer's steps replay as a
        graph. The receipt, the confidence badge and the trace page come next.
      </footer>
    </main>
  )
}
