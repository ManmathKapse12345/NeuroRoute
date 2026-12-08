import { lazy, Suspense, useEffect, useState } from 'react'
import ApiStatus from './ApiStatus.tsx'
import { readHistory } from './history.ts'
import breakIt from './data/break_it.json'
import estimate from './data/estimate_check.json'

// Loaded only when opened: their chart and graph libraries are most of their weight.
const Playground = lazy(() => import('./Playground.tsx'))
const BenchmarkPage = lazy(() => import('./benchmark/BenchmarkPage.tsx'))
const SafetyPage = lazy(() => import('./SafetyPage.tsx'))
const DevelopersPage = lazy(() => import('./DevelopersPage.tsx'))
const TracePage = lazy(() => import('./TracePage.tsx'))
const TracesPage = lazy(() => import('./TracesPage.tsx'))
const ActivityPage = lazy(() => import('./ActivityPage.tsx'))
const SavingsPage = lazy(() => import('./SavingsPage.tsx'))

// Pages, chosen by the path (vercel.json sends every path to index.html). Plain links, no router:
// a page change is a page load, which is all these pages need. /trace/<id> opens from an answer.
// The pages, in the order of the Stitch design (8 Dec). "Receipt" opens the newest receipt saved in
// this browser (/trace/<id>), or Traces when there is none. `tag` is the small label the header shows for the page:
// facts only, the one number read from its result file.
const PAGES = [
  { path: '/', name: 'Playground', tag: 'Live answers' },
  { path: '/benchmark', name: 'Benchmark', tag: `Frozen 4 Dec · n=${breakIt.questions}` },
  { path: '/activity', name: 'Activity', tag: 'GET /v1/metrics' },
  { path: '/savings', name: 'Your savings', tag: `Sorting check: ${estimate.agreed} of ${estimate.questions} · measured` },
  { path: '/traces', name: 'Traces', tag: 'Saved in this browser' },
  { path: '/receipt', name: 'Receipt', tag: '' },
  { path: '/safety', name: 'Safety', tag: 'Honest limits' },
  { path: '/developers', name: 'Developers', tag: 'OpenAI-compatible' },
] as const

type Path = (typeof PAGES)[number]['path']

function currentRoute(): { path: Path } | { path: 'trace'; id: string } {
  const path = window.location.pathname.replace(/\/+$/, '') || '/'
  const trace = /^\/trace\/([A-Za-z0-9_-]+)$/.exec(path)
  if (trace) return { path: 'trace', id: trace[1] }
  if (path === '/receipt') return { path: '/traces' } // the Receipt link's target when typed by hand
  return { path: (path === '/playground' ? '/' : PAGES.find((p) => p.path === path)?.path ?? '/') as Path }
}

export default function App() {
  const route = currentRoute()
  const name = PAGES.find((p) => p.path === route.path)?.name ?? 'Receipt'
  const tag = route.path === 'trace' ? `trace ${route.id}` : PAGES.find((p) => p.path === route.path)?.tag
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
    document.querySelector('meta[name="theme-color"]')?.setAttribute('content', theme === 'dark' ? '#101414' : '#f7faf8')
    try {
      localStorage.setItem('neuroroute-theme', theme)
    } catch {
      // The selected theme still applies for this page load when storage is unavailable.
    }
  }, [theme])

  // The newest receipt saved in this browser, for the Receipt link; none yet sends you to Traces.
  const [latest] = useState(() => readHistory()[0]?.id)

  return (
    <div className="flex min-h-screen flex-col bg-slate-950 text-slate-100">
      <a href="#main" className="sr-only focus:not-sr-only focus:absolute focus:top-2 focus:left-2 focus:z-50 focus:rounded focus:bg-slate-900 focus:px-3 focus:py-2">
        Skip to content
      </a>
      {/* Top bar from the Stitch design (8 Dec): brand, every page, then the page's tag or
          controls (the Playground puts its preference switch in #header-slot) and the theme. */}
      <header className="sticky top-0 z-40 border-b border-slate-800 bg-slate-950/95 backdrop-blur">
        <div className="mx-auto flex min-h-14 max-w-[1600px] items-center gap-3 px-4 sm:gap-6 sm:px-6">
          <a href="/" className="flex shrink-0 items-center gap-2.5 font-display text-lg font-bold tracking-tight text-slate-50">
            <img className="size-8 rounded-lg" src="/favicon.svg" alt="" width="32" height="32" />
            <span className="hidden sm:inline">NeuroRoute</span>
          </a>
          <nav aria-label="Pages" className="-mx-1 flex min-w-0 flex-1 gap-1 overflow-x-auto px-1 py-2 text-sm">
            {PAGES.map((page) => {
              const href = page.path === '/receipt' ? (latest ? `/trace/${latest}` : '/traces') : page.path
              const current = page.path === '/receipt' ? route.path === 'trace' : page.path === route.path
              return <a key={page.path} href={href} aria-current={current ? 'page' : undefined} title={page.path === '/receipt' && !latest ? 'No receipt saved in this browser yet: opens Traces' : undefined} className="shrink-0 rounded-lg px-3 py-1.5 font-medium text-slate-300 transition-colors hover:bg-slate-900 hover:text-slate-50 aria-[current=page]:bg-accent/20 aria-[current=page]:text-accent">{page.name}</a>
            })}
          </nav>
          <div className="flex shrink-0 items-center gap-2">
            <div id="header-slot" className="contents" />
            {tag && route.path !== '/' && <span className="hidden rounded-full border border-slate-700 px-3 py-1 font-mono text-[11px] text-slate-300 lg:inline">{tag}</span>}
            <ApiStatus />
            <ThemeButton theme={theme} setTheme={setTheme} />
          </div>
        </div>
      </header>
      <main id="main" className="mx-auto flex w-full max-w-[1600px] flex-1 flex-col gap-6 px-4 py-6 sm:px-6 sm:py-8">
        <Suspense fallback={route.path === '/' ? <LoadingPage /> : <p className="text-sm text-slate-400">Loading…</p>}>
          {route.path === '/' && <Playground />}
          {route.path === '/traces' && <TracesPage />}
          {route.path === '/activity' && <ActivityPage />}
          {route.path === '/savings' && <SavingsPage />}
          {route.path === '/benchmark' && <BenchmarkPage />}
          {route.path === '/safety' && <SafetyPage />}
          {route.path === '/developers' && <DevelopersPage />}
          {route.path === 'trace' && <TracePage id={route.id} />}
        </Suspense>
      </main>
      <footer className="border-t border-slate-800"><p className="mx-auto max-w-[1600px] px-4 py-4 text-xs text-slate-400 sm:px-6">SNH’26 · AI track · SNH-AI-02 · Acme Cloud is a made-up company. Labels identify measured, estimated, derived and projected values.</p></footer>
    </div>
  )
}

function ThemeButton({ theme, setTheme }: { theme: 'light' | 'dark'; setTheme: React.Dispatch<React.SetStateAction<'light' | 'dark'>> }) {
  return <button type="button" onClick={() => setTheme((current) => current === 'dark' ? 'light' : 'dark')} className="btn-quiet grid size-10 shrink-0 place-items-center p-0" aria-label={`Switch to ${theme === 'dark' ? 'light' : 'dark'} mode`} title={`Switch to ${theme === 'dark' ? 'light' : 'dark'} mode`}>
    <svg aria-hidden="true" className="size-5" viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="1.8" strokeLinecap="round">{theme === 'dark'
      ? <><circle cx="12" cy="12" r="4" /><path d="M12 2v2m0 16v2M4.9 4.9l1.4 1.4m11.4 11.4 1.4 1.4M2 12h2m16 0h2M4.9 19.1l1.4-1.4M17.7 6.3l1.4-1.4" /></>
      : <path d="M20 14.5A8 8 0 0 1 9.5 4 8 8 0 1 0 20 14.5Z" />}</svg>
  </button>
}

function LoadingPage() { return <div role="status" className="panel animate-pulse p-6 text-sm text-slate-400">Loading page…</div> }
