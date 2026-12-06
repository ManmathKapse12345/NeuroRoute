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
  const [mobileNavOpen, setMobileNavOpen] = useState(false)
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
                aria-current={(route.path === 'trace' ? page.path === '/traces' : page.path === route.path) ? 'page' : undefined}
                className="flex items-center gap-3 rounded-lg px-3 py-3 text-slate-400 transition-colors hover:bg-slate-800/70 hover:text-slate-100 aria-[current=page]:bg-accent/10 aria-[current=page]:font-semibold aria-[current=page]:text-accent"
              >
                <NavIcon name={page.name} />
                {page.name}
              </a>
            ))}
          </nav>
      </aside>
      <div className="min-w-0 flex-1">
      <header className="sticky top-0 z-40 border-b border-slate-800 bg-slate-950/95 backdrop-blur">
        <div className="mx-auto flex max-w-[1600px] flex-wrap items-center gap-x-5 gap-y-2 px-4 py-3">
          <button type="button" className="btn-quiet gap-2 md:hidden" aria-expanded={mobileNavOpen} aria-controls="mobile-pages" onClick={() => setMobileNavOpen((open) => !open)}>
            <span aria-hidden="true">☰</span> Menu
          </button>
          <a className="flex items-center gap-2 font-semibold md:hidden" href="/"><img src="/favicon.svg" alt="" width="20" height="20" />NeuroRoute</a>
          <div className="ml-auto flex items-center gap-2">
            <ApiStatus />
            <span className="hidden rounded-lg border border-slate-700 px-2.5 py-1.5 text-xs text-slate-300 sm:inline">Acme Cloud <span className="ml-1 text-slate-500">workspace · mock</span></span>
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
      {mobileNavOpen && <nav id="mobile-pages" aria-label="Pages" className="grid grid-cols-2 gap-2 border-b border-slate-800 bg-slate-900 p-3 md:hidden">
        {PAGES.map((page) => <a key={page.path} href={page.path} aria-current={(route.path === 'trace' ? page.path === '/traces' : page.path === route.path) ? 'page' : undefined} className="flex items-center gap-2 rounded-lg px-3 py-3 text-sm text-slate-300 hover:bg-slate-800 aria-[current=page]:bg-accent/10 aria-[current=page]:text-accent"><NavIcon name={page.name} />{page.name}</a>)}
      </nav>}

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

function NavIcon({ name }: { name: string }) {
  const paths: Record<string, string> = {
    Playground: 'M7 4v16l13-8-13-8Z',
    Benchmark: 'M4 19V5m0 14h17M8 16v-4m5 4V8m5 8V5',
    Traces: 'M4 6h7l3 6h6M4 18h7l3-6',
    Safety: 'M12 3 20 6v5c0 5-3.4 8.5-8 10-4.6-1.5-8-5-8-10V6l8-3Z M9 12l2 2 4-4',
    Developers: 'm8 7-5 5 5 5m8-10 5 5-5 5m-3-12-2 14',
  }
  return <svg aria-hidden="true" className="h-[18px] w-[18px] shrink-0" viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="1.7" strokeLinecap="round" strokeLinejoin="round"><path d={paths[name]} /></svg>
}
