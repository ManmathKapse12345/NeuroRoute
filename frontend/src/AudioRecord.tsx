import { useEffect, useRef, useState } from 'react'

/**
 * Ask out loud (added 8 Dec; strategy row 24). The browser records up to MAX_SECONDS of speech and
 * sends it as a data URL; the API checks it again and Whisper on Groq turns it into text (backend
 * app/audio.py). The note says plainly what masking can't do: the recording itself reaches the
 * speech-to-text provider before anything is masked; only the transcript is masked after that.
 */

export const MAX_AUDIO_SECONDS = 30 // policy.yaml audio.max_seconds
const MAX_AUDIO_BYTES = 1_000_000 // policy.yaml audio.max_bytes
// "What does SSL stand for?", spoken by the Windows voice: scripts/make_demo_audio.py.
export const SAMPLE_AUDIO = '/demo/spoken-question.wav'

export function AudioRecord({
  audio,
  onChange,
  disabled,
}: {
  audio: string | null
  onChange: (audio: string | null) => void
  disabled: boolean
}) {
  const [recording, setRecording] = useState(false)
  const [elapsed, setElapsed] = useState(0)
  const [error, setError] = useState<string | null>(null)
  const recorder = useRef<MediaRecorder | null>(null)
  const timer = useRef<number | null>(null)

  // Stop the microphone if the page goes away mid-recording.
  useEffect(() => () => {
    if (timer.current !== null) window.clearInterval(timer.current)
    recorder.current?.stream.getTracks().forEach((track) => track.stop())
  }, [])

  function keep(blob: Blob) {
    if (blob.size === 0) return setError('Nothing was recorded. Try again.')
    if (blob.size > MAX_AUDIO_BYTES) return setError('The recording is larger than 1 MB. Try a shorter question.')
    const reader = new FileReader()
    reader.onload = () => onChange(typeof reader.result === 'string' ? reader.result : null)
    reader.onerror = () => setError('Could not read the recording.')
    reader.readAsDataURL(blob)
  }

  async function start() {
    setError(null)
    if (!navigator.mediaDevices?.getUserMedia || typeof MediaRecorder === 'undefined') {
      return setError("This browser can't record here (it needs HTTPS or localhost). Try the spoken sample.")
    }
    let stream: MediaStream
    try {
      stream = await navigator.mediaDevices.getUserMedia({ audio: true })
    } catch {
      return setError('No microphone access. Allow it in the browser, or try the spoken sample.')
    }
    const chunks: Blob[] = []
    const media = new MediaRecorder(stream)
    media.ondataavailable = (event) => { if (event.data.size > 0) chunks.push(event.data) }
    media.onstop = () => {
      stream.getTracks().forEach((track) => track.stop())
      if (timer.current !== null) window.clearInterval(timer.current)
      timer.current = null
      setRecording(false)
      keep(new Blob(chunks, { type: media.mimeType }))
    }
    recorder.current = media
    media.start()
    setRecording(true)
    setElapsed(0)
    const began = Date.now()
    timer.current = window.setInterval(() => {
      const seconds = Math.floor((Date.now() - began) / 1000)
      setElapsed(seconds)
      if (seconds >= MAX_AUDIO_SECONDS && media.state === 'recording') media.stop()
    }, 250)
  }

  function stop() {
    if (recorder.current?.state === 'recording') recorder.current.stop()
  }

  async function sample() {
    setError(null)
    try {
      const response = await fetch(SAMPLE_AUDIO)
      keep(await response.blob())
    } catch {
      setError('Could not load the spoken sample.')
    }
  }

  const clock = (s: number) => `0:${String(s).padStart(2, '0')}`

  return (
    <div className="mt-3 flex flex-wrap items-center gap-3 text-xs text-slate-400">
      {recording ? (
        <button type="button" onClick={stop} className="flex items-center gap-2 rounded-full border border-rose-500/50 px-3 py-1.5 text-rose-600 dark:text-rose-300" aria-label="Stop recording">
          <span className="h-2 w-2 animate-pulse rounded-full bg-rose-500" aria-hidden="true" />
          Stop · {clock(elapsed)} / {clock(MAX_AUDIO_SECONDS)}
        </button>
      ) : audio ? (
        <span className="flex flex-wrap items-center gap-2 rounded-lg border border-slate-700 p-1 pr-2">
          <audio src={audio} controls className="h-8 max-w-56" aria-label="The recorded question" />
          <span>Spoken question ready: it is turned into text first</span>
          <button type="button" className="text-accent underline underline-offset-4" onClick={() => onChange(null)} disabled={disabled}>Remove</button>
        </span>
      ) : (
        <>
          <button type="button" className="rounded-full border border-slate-700 px-3 py-1.5 hover:border-accent hover:text-accent" onClick={() => void start()} disabled={disabled}>
            🎤 Ask out loud
          </button>
          <button type="button" className="text-accent underline underline-offset-4" onClick={() => void sample()} disabled={disabled}>
            Use a spoken sample
          </button>
        </>
      )}
      <span className="text-slate-500" title="Speech-to-text runs before masking can: a spoken email address or phone number reaches Groq. The transcript is masked before any other model sees it, and the recording is never stored.">
        Up to {MAX_AUDIO_SECONDS} s, in English. The recording goes to Groq for speech-to-text before anything is masked.
      </span>
      {error && <span role="alert" className="text-rose-600 dark:text-rose-300">{error}</span>}
    </div>
  )
}
