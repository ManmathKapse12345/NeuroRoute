import { lazy, Suspense, useEffect, useState } from 'react'
import ApiStatus from './ApiStatus.tsx'

// Loaded only when opened: their chart and graph libraries are most of their weight.
const Playground = lazy(() => import('./Playground.tsx'))
const BenchmarkPage = lazy(() => import('./benchmark/BenchmarkPage.tsx'))
const SafetyPage = lazy(() => import('./SafetyPage.tsx'))
const DevelopersPage = lazy(() => import('./DevelopersPage.tsx'))
const TracePage = lazy(() => import('./TracePage.tsx'))
const TracesPage = lazy(() => import('./TracesPage.tsx'))

// Pages, chosen by the path (vercel.json sends every path to index.html). Plain links, no router:
// a page change is a page load, which is all these pages need. /trace/<id> opens from an answer.
const PAGES = [
  { path: '/', name: 'Playground' },
  { path: '/benchmark', name: 'Benchmark' },
  { path: '/traces', name: 'Traces' },
  { path: '/safety', name: 'Safety' },
  { path: '/developers', name: 'Developers' },
] as const

type Path = (typeof PAGES)[number]['path']

function currentRoute(): { path: Path } | { path: 'trace'; id: string } {
  const path = window.location.pathname.replace(/\/+$/, '') || '/'
  const trace = /^\/trace\/([A-Za-z0-9_-]+)$/.exec(path)
  if (trace) return { path: 'trace', id: trace[1] }
  return { path: (path === '/playground' ? '/' : PAGES.find((p) => p.path === path)?.path ?? '/') as Path }
}

export default function App() {
  const route = currentRoute()
  const name = PAGES.find((p) => p.path === route.path)?.name ?? 'Receipt'
  const [theme, setTheme] = useState<'light' | 'dark'>(() => {
    try {
      return localStorage.getItem('neuroroute-theme') === 'light' ? 'light' : 'dark'
    } catch {
      return 'dark'
    }
  })

  useEffect(() => {
    document.title = `NeuroRoute: ${name}`
  }, [name])

  useEffect(() => {
    document.documentElement.classList.toggle('dark', theme === 'dark')
    document.documentElement.style.colorScheme = theme
    document.querySelector('meta[name="theme-color"]')?.setAttribute('content', theme === 'dark' ? '#090e1a' : '#f4f7fc')
    try {
      localStorage.setItem('neuroroute-theme', theme)
    } catch {
      // The selected theme still applies for this page load when storage is unavailable.
    }
  }, [theme])

  return (
    <div className="flex min-h-screen flex-col">
      <a href="#main" className="sr-only focus:not-sr-only focus:absolute focus:top-2 focus:left-2 focus:z-10 focus:rounded focus:bg-slate-900 focus:px-3 focus:py-2">
        Skip to content
      </a>
      <div className="min-h-screen bg-slate-950 text-slate-100 md:flex">
      <aside className="hidden w-60 shrink-0 flex-col border-r border-slate-800 bg-slate-950 md:flex">
          <a href="/" className="flex h-[68px] items-center gap-3 border-b border-slate-800 px-6 font-semibold tracking-tight text-slate-100">
            <span className="flex size-8 items-center justify-center rounded-lg bg-accent/15 ring-1 ring-accent/25">
              <img src="/favicon.svg" alt="" width="20" height="20" />
            </span>
            <span className="text-lg">NeuroRoute</span>
          </a>
          <nav aria-label="Pages" className="flex flex-1 flex-col gap-1 px-3 py-5 text-sm">
            {PAGES.map((page) => (
              <a
                key={page.path}
                href={page.path}
                aria-current={page.path === route.path ? 'page' : undefined}
                className="flex items-center gap-3 rounded-lg px-3 py-3 text-slate-400 transition-colors hover:bg-slate-800/70 hover:text-slate-100 aria-[current=page]:bg-accent/10 aria-[current=page]:font-semibold aria-[current=page]:text-accent"
              >
                <span aria-hidden="true" className="w-5 text-center">{{Playground: '▷', Benchmark: '▥', Traces: '⌁', Safety: '⬡', Developers: '</>'}[page.name]}</span>
                {page.name}
              </a>
            ))}
          </nav>
      </aside>
      <div className="min-w-0 flex-1">
      <header className="sticky top-0 z-40 border-b border-slate-800 bg-slate-950/95 backdrop-blur">
        <div className="mx-auto flex max-w-[1600px] flex-wrap items-center gap-x-5 gap-y-2 px-4 py-3">
          <nav aria-label="Pages" className="flex w-full gap-1 overflow-x-auto text-[13px] md:hidden">
            {PAGES.map((page) => <a key={page.path} href={page.path} aria-current={page.path === route.path ? 'page' : undefined} className="whitespace-nowrap rounded-lg px-3 py-2 text-slate-400 aria-[current=page]:bg-accent/10 aria-[current=page]:font-medium aria-[current=page]:text-accent">{page.name}</a>)}
          </nav>
          <div className="ml-auto flex items-center gap-2">
            <ApiStatus />
            <span className="hidden border-l border-slate-700 pl-3 text-xs text-slate-400 sm:inline">Acme Cloud · MOCK</span>
            <button
              type="button"
              onClick={() => setTheme((current) => current === 'dark' ? 'light' : 'dark')}
              className="btn-quiet flex items-center gap-2 px-2.5 py-1.5 text-xs sm:text-sm"
              aria-label={`Switch to ${theme === 'dark' ? 'light' : 'dark'} mode`}
              title={`Switch to ${theme === 'dark' ? 'light' : 'dark'} mode`}
            >
              <span aria-hidden="true">{theme === 'dark' ? '☀' : '☾'}</span>
              <span className="hidden sm:inline">{theme === 'dark' ? 'Light' : 'Dark'}</span>
            </button>
          </div>
        </div>
      </header>

      <main id="main" className="mx-auto flex w-full max-w-[1600px] flex-1 flex-col gap-6 px-4 py-6 sm:px-6 sm:py-8">
        <Suspense fallback={<p className="text-sm text-slate-400">Loading…</p>}>
            {route.path === '/' && <Playground />}
            {route.path === '/traces' && <TracesPage />}
            {route.path === '/benchmark' && <BenchmarkPage />}
            {route.path === '/safety' && <SafetyPage />}
            {route.path === '/developers' && <DevelopersPage />}
            {route.path === 'trace' && <TracePage id={route.id} />}
          </Suspense>
      </main>

      <footer className="mt-8 border-t border-slate-800 bg-slate-950/60">
        <p className="mx-auto max-w-7xl px-4 py-4 text-sm text-slate-400">
          SNH'26 entry, problem SNH-AI-02. Acme Cloud and Priya are made up for the demo. Every number says
          whether it was measured, estimated or projected.
        </p>
      </footer>
      </div></div>
    </div>
  )
}
