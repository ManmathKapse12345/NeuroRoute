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

export function ImageAttach({
  image,
  onChange,
  disabled,
  maxBytes,
  onSample,
}: {
  image: string | null
  onChange: (image: string | null) => void
  disabled: boolean
  maxBytes: number
  onSample?: () => void // also fills in the sample's question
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

  async function sample() {
    setError(null)
    try {
      const response = await fetch(SAMPLE_INVOICE)
      const blob = await response.blob()
      pick(new File([blob], 'acme-invoice.png', { type: blob.type }))
      onSample?.()
    } catch {
      setError('Could not load the sample invoice.')
    }
  }

  return (
    <div className="mt-3 flex flex-wrap items-center gap-3 text-xs text-slate-400">
      <input
        ref={input}
        type="file"
        accept={TYPES.join(',')}
        className="sr-only"
        aria-label="Attach an image to the question"
        onChange={(event) => {
          pick(event.target.files?.[0])
          event.target.value = '' // the same file can be picked again after removing it
        }}
      />
      {image ? (
        <span className="flex items-center gap-2 rounded-lg border border-slate-700 p-1 pr-2">
          <img src={image} alt="The attached image" className="h-10 w-10 rounded object-cover" />
          <span>Image attached: the large model reads it</span>
          <button type="button" className="text-accent underline underline-offset-4" onClick={() => onChange(null)} disabled={disabled}>Remove</button>
        </span>
      ) : (
        <button type="button" className="rounded-full border border-slate-700 px-3 py-1.5 hover:border-accent hover:text-accent" onClick={() => input.current?.click()} disabled={disabled}>
          + Attach image
        </button>
      )}
      {!image && (
        <button type="button" className="text-accent underline underline-offset-4" onClick={() => void sample()} disabled={disabled}>
          Use a sample invoice
        </button>
      )}
      <span className="text-slate-500">PNG, JPEG or WebP, up to 2 MB. Emails and phone numbers inside a picture are not masked.</span>
      {error && <span role="alert" className="text-rose-600 dark:text-rose-300">{error}</span>}
    </div>
  )
}
