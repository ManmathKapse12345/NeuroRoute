import ApiStatus from './ApiStatus.tsx'
import Playground from './Playground.tsx'

export default function App() {
  return (
    <main className="mx-auto flex min-h-screen max-w-7xl flex-col gap-6 px-4 py-8">
      <header className="flex flex-wrap items-start justify-between gap-4">
        <div className="max-w-2xl">
          <h1 className="text-3xl font-semibold tracking-tight">NeuroRoute</h1>
          <p className="mt-2 text-slate-600 dark:text-slate-300">
            Gives each question the cheapest plan likely to get it right, double-checks the answer
            when unsure, and shows a receipt.
          </p>
        </div>
        <ApiStatus />
      </header>

      <Playground />

      <footer className="text-sm text-slate-500 dark:text-slate-400">
        Milestone 2 of 6: the end-to-end slice. The graph view, the receipt and the benchmark page
        come next.
      </footer>
    </main>
  )
}
