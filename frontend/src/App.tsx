import { lazy, Suspense, useEffect } from 'react'
import ApiStatus from './ApiStatus.tsx'
import Overview from './Overview.tsx'

// Loaded only when opened: their chart and graph libraries are most of their weight.
const Playground = lazy(() => import('./Playground.tsx'))
const BenchmarkPage = lazy(() => import('./benchmark/BenchmarkPage.tsx'))
const SafetyPage = lazy(() => import('./SafetyPage.tsx'))
const DevelopersPage = lazy(() => import('./DevelopersPage.tsx'))
const TracePage = lazy(() => import('./TracePage.tsx'))

// Pages, chosen by the path (vercel.json sends every path to index.html). Plain links, no router:
// a page change is a page load, which is all these pages need. /trace/<id> opens from an answer.
const PAGES = [
  { path: '/', name: 'Overview' },
  { path: '/playground', name: 'Playground' },
  { path: '/benchmark', name: 'Evidence' },
  { path: '/safety', name: 'Safety' },
  { path: '/developers', name: 'Developers' },
] as const

type Path = (typeof PAGES)[number]['path']

function currentRoute(): { path: Path } | { path: 'trace'; id: string } {
  const path = window.location.pathname.replace(/\/+$/, '') || '/'
  const trace = /^\/trace\/([A-Za-z0-9_-]+)$/.exec(path)
  if (trace) return { path: 'trace', id: trace[1] }
  return { path: PAGES.find((p) => p.path === path)?.path ?? '/' }
}

export default function App() {
  const route = currentRoute()
  const name = PAGES.find((p) => p.path === route.path)?.name ?? 'Receipt'
  useEffect(() => {
    document.title = `NeuroRoute: ${name}`
  }, [name])

  return (
    <div className="flex min-h-screen flex-col">
      <a href="#main" className="sr-only focus:not-sr-only focus:absolute focus:top-2 focus:left-2 focus:z-10 focus:rounded focus:bg-slate-900 focus:px-3 focus:py-2">
        Skip to content
      </a>
      <header className="border-b border-slate-800 bg-slate-950">
        <div className="mx-auto flex max-w-7xl flex-wrap items-center gap-x-6 gap-y-2 px-4 py-3">
          <a href="/" className="flex items-center gap-2 font-semibold tracking-tight">
            <img src="/favicon.svg" alt="" width="22" height="22" />
            NeuroRoute
          </a>
          <nav aria-label="Pages" className="order-last -mx-1.5 flex w-[calc(100%+0.75rem)] justify-between overflow-x-auto text-[13px] md:order-none md:mx-0 md:w-auto md:justify-start md:gap-1 md:text-sm">
            {PAGES.map((page) => (
              <a
                key={page.path}
                href={page.path}
                aria-current={page.path === route.path ? 'page' : undefined}
                className="rounded-md px-1.5 py-1.5 whitespace-nowrap md:px-2.5 text-slate-400 hover:text-slate-100 aria-[current=page]:bg-slate-800 aria-[current=page]:text-accent"
              >
                {page.name}
              </a>
            ))}
          </nav>
          <div className="ml-auto">
            <ApiStatus />
          </div>
        </div>
      </header>

      <main id="main" className="mx-auto flex w-full max-w-7xl flex-1 flex-col gap-6 px-4 py-6 sm:py-8">
        {route.path === '/' ? (
          <Overview />
        ) : (
          <Suspense fallback={<p className="text-sm text-slate-400">Loading…</p>}>
            {route.path === '/playground' && <Playground />}
            {route.path === '/benchmark' && <BenchmarkPage />}
            {route.path === '/safety' && <SafetyPage />}
            {route.path === '/developers' && <DevelopersPage />}
            {route.path === 'trace' && <TracePage id={route.id} />}
          </Suspense>
        )}
      </main>

      <footer className="border-t border-slate-800">
        <p className="mx-auto max-w-7xl px-4 py-4 text-sm text-slate-400">
          SNH'26 entry, problem SNH-AI-02. Acme Cloud and Priya are made up for the demo. Every number says
          whether it was measured, estimated or projected.
        </p>
      </footer>
    </div>
  )
}
