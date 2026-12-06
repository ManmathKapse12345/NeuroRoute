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
      <div className="min-h-screen bg-slate-950 text-slate-100">
      {route.path === '/' ? (
        <div className="min-h-screen md:flex">
          <aside className="hidden w-60 shrink-0 flex-col border-r border-slate-800 bg-slate-950 md:flex">
            <BrandLink />
            <PageLinks route={route} vertical />
          </aside>
          <div className="min-w-0 flex-1">
            <header className="sticky top-0 z-40 border-b border-slate-800 bg-slate-950/95 backdrop-blur">
              <div className="mx-auto flex max-w-[1600px] flex-wrap items-center gap-3 px-4 py-3 sm:px-6">
                <button type="button" className="btn-quiet gap-2 md:hidden" aria-expanded={mobileNavOpen} aria-controls="mobile-pages" onClick={() => setMobileNavOpen((open) => !open)}>
                  <span aria-hidden="true">☰</span> Menu
                </button>
                <a className="flex items-center gap-2 font-semibold md:hidden" href="/"><img src="/favicon.svg" alt="" width="20" height="20" />NeuroRoute</a>
                <span className="hidden text-sm text-slate-400 md:inline">Acme Cloud <span className="text-slate-500">workspace · mock</span></span>
                <div className="ml-auto flex items-center gap-2"><ApiStatus /><ThemeButton theme={theme} setTheme={setTheme} /></div>
              </div>
            </header>
            {mobileNavOpen && <PageLinks route={route} id="mobile-pages" />}
            <main id="main" className="mx-auto flex w-full max-w-[1600px] flex-1 flex-col gap-6 px-4 py-6 sm:px-6 sm:py-8">
              <Suspense fallback={<LoadingPage />}><Playground /></Suspense>
            </main>
          </div>
        </div>
      ) : (
        <>
          <header className="sticky top-0 z-40 border-b border-slate-800 bg-slate-950/95 backdrop-blur">
            <div className="mx-auto flex min-h-[68px] max-w-[1600px] flex-wrap items-center gap-x-5 gap-y-0 px-4 sm:px-6">
              <BrandLink compact />
              <PageLinks route={route} horizontal />
              <div className="ml-auto flex shrink-0 items-center gap-2"><span className="hidden rounded-lg border border-slate-700 bg-slate-900 px-2.5 py-1.5 text-xs text-slate-300 xl:inline">Engineering Preview</span><ThemeButton theme={theme} setTheme={setTheme} /></div>
            </div>
            <div className="flex items-center justify-end border-t border-slate-800/70 px-4 py-1.5 sm:hidden"><ApiStatus /></div>
          </header>
          <main id="main" className="mx-auto flex w-full max-w-[1600px] flex-1 flex-col gap-6 px-4 py-6 sm:px-6 sm:py-8">
        <Suspense fallback={<p className="text-sm text-slate-400">Loading…</p>}>
            {route.path === '/traces' && <TracesPage />}
            {route.path === '/benchmark' && <BenchmarkPage />}
            {route.path === '/safety' && <SafetyPage />}
            {route.path === '/developers' && <DevelopersPage />}
            {route.path === 'trace' && <TracePage id={route.id} />}
          </Suspense>
          </main>
        </>
      )}

      <footer className="mt-8 border-t border-slate-800 bg-slate-950/60">
        <p className="mx-auto max-w-[1600px] px-4 py-4 text-sm text-slate-400 sm:px-6">
          SNH'26 entry, problem SNH-AI-02. Acme Cloud and Priya are made up for the demo. Every number says
          whether it was measured, estimated or projected.
        </p>
      </footer>
      </div>
    </div>
  )
}

function BrandLink({ compact = false }: { compact?: boolean }) {
  return <a href="/" className={`flex h-[68px] shrink-0 items-center gap-2 border-b border-slate-800 font-semibold tracking-tight text-slate-100 ${compact ? 'border-0 px-0' : 'px-6'}`}>
    <span className="flex size-8 items-center justify-center rounded-lg bg-accent/15 ring-1 ring-accent/25"><img src="/favicon.svg" alt="" width="20" height="20" /></span>
    <span className="text-lg">NeuroRoute</span>
  </a>
}

function PageLinks({ route, vertical = false, horizontal = false, id }: { route: ReturnType<typeof currentRoute>; vertical?: boolean; horizontal?: boolean; id?: string }) {
  const active = (page: (typeof PAGES)[number]) => route.path === 'trace' ? page.path === '/traces' : page.path === route.path
  return <nav id={id} aria-label="Pages" className={vertical ? 'flex flex-1 flex-col gap-1 px-3 py-5 text-sm' : horizontal ? 'order-last flex w-full min-w-0 items-center gap-1 overflow-x-auto border-t border-slate-800 py-2 text-sm md:order-none md:w-auto md:flex-1 md:border-0' : 'grid grid-cols-2 gap-2 border-b border-slate-800 bg-slate-900 p-3 md:hidden'}>
    {PAGES.map((page) => <a key={page.path} href={page.path} aria-current={active(page) ? 'page' : undefined} className={`${vertical ? 'flex gap-3 px-3 py-3' : horizontal ? 'whitespace-nowrap px-3 py-2' : 'flex gap-2 px-3 py-3'} items-center rounded-lg text-slate-400 transition-colors hover:bg-slate-800/70 hover:text-slate-100 aria-[current=page]:bg-accent/10 aria-[current=page]:font-semibold aria-[current=page]:text-accent`}>{!horizontal && <NavIcon name={page.name} />}{page.name}</a>)}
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
    Safety: 'M12 3 20 6v5c0 5-3.4 8.5-8 10-4.6-1.5-8-5-8-10V6l8-3Z M9 12l2 2 4-4',
    Developers: 'm8 7-5 5 5 5m8-10 5 5-5 5m-3-12-2 14',
  }
  return <svg aria-hidden="true" className="h-[18px] w-[18px] shrink-0" viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="1.7" strokeLinecap="round" strokeLinejoin="round"><path d={paths[name]} /></svg>
}
