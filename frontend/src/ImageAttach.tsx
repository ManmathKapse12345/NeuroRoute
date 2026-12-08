import { useRef, useState } from 'react'

/**
 * Attach one picture to a question (added 7 Dec; strategy row 20). The file is read in the browser
 * and sent as a data URL with the question; the API checks it again (backend app/images.py). The
 * note says plainly what the text masking can't do: details inside a picture are sent as they are.
 */

export const MAX_IMAGE_BYTES = 2_000_000 // policy.yaml images.max_bytes (blueprint 13: 2 MB)
// A made-up Acme Cloud invoice drawn by scripts/make_demo_invoice.py from the handbook's prices.
export const SAMPLE_INVOICE = '/demo/acme-invoice.png'
export const SAMPLE_INVOICE_QUESTION = 'Why is this invoice more than the Pro price?'
const TYPES = ['image/png', 'image/jpeg', 'image/webp']

/** Reads a bundled sample file as a data URL, as if it had been picked or recorded. */
export async function loadSample(url: string): Promise<string> {
  const blob = await (await fetch(url)).blob()
  return new Promise((resolve, reject) => {
    const reader = new FileReader()
    reader.onload = () => (typeof reader.result === 'string' ? resolve(reader.result) : reject(new Error('unreadable')))
    reader.onerror = () => reject(new Error('unreadable'))
    reader.readAsDataURL(blob)
  })
}

/** Square icon button beside the question box (Stitch Playground, 8 Dec); a thumbnail once attached. */
export function ImageAttach({
  image,
  onChange,
  disabled,
  maxBytes,
}: {
  image: string | null
  onChange: (image: string | null) => void
  disabled: boolean
  maxBytes: number
}) {
  const input = useRef<HTMLInputElement>(null)
  const [error, setError] = useState<string | null>(null)

  function pick(file: File | undefined) {
    setError(null)
    if (!file) return
    if (!TYPES.includes(file.type)) return setError('Only PNG, JPEG and WebP images are supported.')
    if (file.size > maxBytes) return setError(`The image is larger than ${maxBytes / 1_000_000} MB.`)
    const reader = new FileReader()
    reader.onload = () => onChange(typeof reader.result === 'string' ? reader.result : null)
    reader.onerror = () => setError('Could not read that file.')
    reader.readAsDataURL(file)
  }

  return (
    <div className="relative shrink-0">
      <input
        ref={input}
        type="file"
        accept={TYPES.join(',')}
        className="sr-only"
        tabIndex={-1}
        aria-hidden="true"
        onChange={(event) => {
          pick(event.target.files?.[0])
          event.target.value = '' // the same file can be picked again after removing it
        }}
      />
      {image ? (
        <button type="button" onClick={() => onChange(null)} disabled={disabled} aria-label="Remove the attached image" title="Image attached: the large model reads it. Click to remove." className="relative block h-11 w-11 overflow-hidden rounded-lg border border-accent">
          <img src={image} alt="" className="h-full w-full object-cover" />
          <span aria-hidden="true" className="absolute top-0 right-0 rounded-bl bg-slate-950/80 px-1 text-[10px] leading-4 text-slate-100">×</span>
        </button>
      ) : (
        <button type="button" onClick={() => input.current?.click()} disabled={disabled} aria-label="Attach an image to the question" title={`Attach an image: PNG, JPEG or WebP, up to ${maxBytes / 1_000_000} MB. Emails and phone numbers inside a picture are not masked.`} className="icon-btn">
          <svg aria-hidden="true" width="18" height="18" viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="2" strokeLinecap="round" strokeLinejoin="round"><rect x="3" y="3" width="18" height="18" rx="2" /><circle cx="9" cy="9" r="2" /><path d="m21 15-3.1-3.1a2 2 0 0 0-2.8 0L6 21" /></svg>
        </button>
      )}
      {error && <p role="alert" className="absolute bottom-full left-0 mb-2 w-56 rounded-lg border border-rose-500/30 bg-slate-900 p-2 text-xs text-rose-600 shadow dark:text-rose-300">{error}</p>}
    </div>
  )
}
