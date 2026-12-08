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
// One flat list in the order of the Stitch design (8 Dec). A receipt opens from an answer or from
// Traces, so it has no entry of its own. `tag` is the small label the header shows for the page:
// facts only, the one number read from its result file.
const PAGES = [
  { path: '/', name: 'Playground', tag: 'Live answers' },
  { path: '/benchmark', name: 'Benchmark', tag: `Frozen 4 Dec · n=${breakIt.questions}` },
  { path: '/activity', name: 'Activity', tag: 'GET /v1/metrics' },
  { path: '/savings', name: 'Your savings', tag: `Sorting check: ${estimate.agreed} of ${estimate.questions} · measured` },
  { path: '/traces', name: 'Traces', tag: 'Saved in this browser' },
  { path: '/safety', name: 'Safety', tag: 'Honest limits' },
  { path: '/developers', name: 'Developers', tag: 'OpenAI-compatible' },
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
  const tag = route.path === 'trace' ? `trace ${route.id}` : PAGES.find((p) => p.path === route.path)?.tag
  const [sidebarOpen, setSidebarOpen] = useState(() => window.matchMedia('(min-width: 768px)').matches)
  const desktop = useDesktop()
  // On a computer a closed sidebar stays as a strip of icons with the toggle on top; on a phone
  // it slides away completely, and the top bar's button brings it back.
  const rail = desktop && !sidebarOpen
  const toggle = () => setSidebarOpen((open) => !open)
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
    document.querySelector('meta[name="theme-color"]')?.setAttribute('content', theme === 'dark' ? '#0b0b0c' : '#f4f6f9')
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
        {sidebarOpen && <button type="button" aria-label="Close navigation" className="fixed inset-0 z-40 cursor-default bg-slate-950/50 md:hidden" onClick={() => setSidebarOpen(false)} />}
        <aside
          id="workspace-nav"
          aria-label="Workspace navigation"
          aria-hidden={!sidebarOpen && !desktop}
          inert={!sidebarOpen && !desktop}
          className={`fixed inset-y-0 left-0 z-50 flex w-60 shrink-0 flex-col border-r border-slate-800 bg-slate-950 transition-[transform,width] duration-200 motion-reduce:transition-none md:sticky md:top-0 md:z-30 md:h-screen md:translate-x-0 md:overflow-hidden ${sidebarOpen ? 'translate-x-0 md:w-60' : '-translate-x-full md:w-16'}`}
        >
          <BrandRow rail={rail} open={sidebarOpen} onToggle={toggle} />
          <div className={`px-3 pt-3 ${rail ? 'hidden' : ''}`}><div className="flex items-center gap-2.5 rounded-lg border border-slate-800 bg-slate-900 px-2.5 py-2" title="An illustrative customer: the support assistant in this demo is simulated">
            <span aria-hidden="true" className="grid size-6 shrink-0 place-items-center rounded-md bg-slate-800 text-xs font-semibold text-slate-200">A</span>
            <span className="min-w-0 leading-tight"><span className="block text-sm font-medium">Acme Cloud</span><span className="block text-[11px] text-slate-500">demo workspace · SIMULATED</span></span>
          </div></div>
          <PageLinks route={route} rail={rail} />
        </aside>
        <div className="flex min-w-0 flex-1 flex-col">
          <header className="sticky top-0 z-40 border-b border-slate-800 bg-slate-950/95 backdrop-blur">
            <div className="mx-auto flex min-h-16 max-w-[1600px] flex-wrap items-center gap-3 px-4 sm:px-6">
              {/* Phones only: the sidebar slides away there, so this is how it comes back. */}
              <span className="md:hidden"><NavToggle open={sidebarOpen} onToggle={toggle} /></span>
              <a className="flex items-center gap-2 font-semibold md:hidden" href="/"><img src="/favicon.svg" alt="" width="28" height="28" />NeuroRoute</a>
              <p className="hidden font-display text-base font-semibold text-slate-100 md:block">{name}</p>
              {tag && <span className="hidden rounded-md border border-slate-700 px-2 py-0.5 font-mono text-[11px] text-slate-400 sm:inline">{tag}</span>}
              <span className="ml-auto hidden text-xs text-slate-500 lg:inline">SNH’26 · AI track · SNH-AI-02</span>
              <ApiStatus />
              <ThemeButton theme={theme} setTheme={setTheme} />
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
          <footer className="border-t border-slate-800 bg-slate-950/60"><p className="mx-auto max-w-[1600px] px-4 py-4 text-xs text-slate-500 sm:px-6">SNH’26 · Illustrative demo data. Labels identify measured, estimated, simulated, or planned values.</p></footer>
        </div>
      </div>
    </div>
  )
}

/** Whether the screen is computer-sized (the md breakpoint), kept current as the window resizes. */
function useDesktop(): boolean {
  const [desktop, setDesktop] = useState(() => window.matchMedia('(min-width: 768px)').matches)
  useEffect(() => {
    const query = window.matchMedia('(min-width: 768px)')
    const update = () => setDesktop(query.matches)
    query.addEventListener('change', update)
    return () => query.removeEventListener('change', update)
  }, [])
  return desktop
}

function NavToggle({ open, onToggle }: { open: boolean; onToggle: () => void }) {
  return <button
    type="button"
    className="btn-quiet size-9 shrink-0 p-0"
    aria-label={open ? 'Hide navigation sidebar' : 'Show navigation sidebar'}
    aria-expanded={open}
    aria-controls="workspace-nav"
    title={open ? 'Hide navigation' : 'Show navigation'}
    onClick={onToggle}
  >
    <svg aria-hidden="true" className="size-4" viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="1.8" strokeLinecap="round"><path d="M4 6h16M4 12h16M4 18h16" /></svg>
  </button>
}

/** The sidebar's top row: the brand and the toggle, or only the toggle when it is a strip of icons. */
function BrandRow({ rail, open, onToggle }: { rail: boolean; open: boolean; onToggle: () => void }) {
  return <div className={`flex h-16 shrink-0 items-center gap-2 border-b border-slate-800 ${rail ? 'justify-center px-0' : 'pr-3 pl-5'}`}>
    {!rail && <a href="/" className="flex min-w-0 flex-1 items-center gap-2 font-semibold tracking-tight text-slate-100">
      <img className="size-7 rounded-md" src="/favicon.svg" alt="" width="28" height="28" />
      <span className="text-[15px] uppercase tracking-[0.12em]">NeuroRoute</span>
    </a>}
    <NavToggle open={open} onToggle={onToggle} />
  </div>
}

function PageLinks({ route, rail }: { route: ReturnType<typeof currentRoute>; rail: boolean }) {
  const active = (page: (typeof PAGES)[number]) => route.path === 'trace' ? page.path === '/traces' : page.path === route.path
  // Receipts saved in this browser (history.ts); the API has no public trace listing.
  const [saved] = useState(() => readHistory().length)
  return <nav aria-label="Pages" className={`flex flex-1 flex-col gap-5 py-5 text-sm ${rail ? 'px-2' : 'px-3'}`}>
    {[0].map((group) => <div key={group}>
      <div className="flex flex-col gap-0.5">{PAGES.map((page) => <a key={page.path} href={page.path} title={rail ? page.name : undefined} aria-current={active(page) ? 'page' : undefined} className={`flex items-center gap-3 rounded-lg py-2 text-slate-400 transition-colors hover:bg-slate-900 hover:text-slate-100 aria-[current=page]:bg-accent/15 aria-[current=page]:font-medium aria-[current=page]:text-accent ${rail ? 'justify-center px-0' : 'px-3'}`}>
        <NavIcon name={page.name} />
        <span className={rail ? 'sr-only' : undefined}>{page.name}</span>
        {!rail && page.name === 'Traces' && saved > 0 && <span className="ml-auto text-xs tabular-nums text-slate-500" title="Receipts saved in this browser">{saved}</span>}
      </a>)}</div>
    </div>)}
  </nav>
}

function ThemeButton({ theme, setTheme }: { theme: 'light' | 'dark'; setTheme: React.Dispatch<React.SetStateAction<'light' | 'dark'>> }) {
  return <button type="button" onClick={() => setTheme((current) => current === 'dark' ? 'light' : 'dark')} className="btn-quiet flex shrink-0 items-center gap-2 px-2.5 py-1.5 text-xs sm:text-sm" aria-label={`Switch to ${theme === 'dark' ? 'light' : 'dark'} mode`} title={`Switch to ${theme === 'dark' ? 'light' : 'dark'} mode`}><span aria-hidden="true">{theme === 'dark' ? '☀' : '☾'}</span><span>{theme === 'dark' ? 'Light' : 'Dark'}</span></button>
}

function LoadingPage() { return <div role="status" className="panel animate-pulse p-6 text-sm text-slate-400">Loading page…</div> }

function NavIcon({ name }: { name: string }) {
  const paths: Record<string, string> = {
    Playground: 'M7 4v16l13-8-13-8Z',
    Benchmark: 'M4 19V5m0 14h17M8 16v-4m5 4V8m5 8V5',
    Traces: 'M4 6h7l3 6h6M4 18h7l3-6',
    Activity: 'M3 12h4l3-8 4 16 3-8h4',
    'Your savings': 'M12 3v18M17 7.5c0-1.9-2.2-3-5-3s-5 1.1-5 3 2.2 2.8 5 3.5 5 1.6 5 3.5-2.2 3-5 3-5-1.1-5-3',
    Safety: 'M12 3 20 6v5c0 5-3.4 8.5-8 10-4.6-1.5-8-5-8-10V6l8-3Z M9 12l2 2 4-4',
    Developers: 'm8 7-5 5 5 5m8-10 5 5-5 5m-3-12-2 14',
  }
  return <svg aria-hidden="true" className="h-[18px] w-[18px] shrink-0" viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="1.7" strokeLinecap="round" strokeLinejoin="round"><path d={paths[name]} /></svg>
}
