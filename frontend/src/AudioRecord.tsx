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
      return setError("This browser can't record here (it needs HTTPS or localhost). Try the spoken sample below.")
    }
    let stream: MediaStream
    try {
      stream = await navigator.mediaDevices.getUserMedia({ audio: true })
    } catch {
      return setError('No microphone access. Allow it in the browser, or try the spoken sample below.')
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

  const clock = (s: number) => `0:${String(s).padStart(2, '0')}`

  return (
    <div className="relative shrink-0">
      {recording ? (
        <button type="button" onClick={stop} className="flex h-11 items-center gap-2 rounded-lg border border-rose-500/50 px-3 font-mono text-xs text-rose-600 dark:text-rose-300" aria-label="Stop recording">
          <span className="h-2.5 w-2.5 animate-pulse rounded-sm bg-rose-500" aria-hidden="true" />
          {clock(elapsed)}/{clock(MAX_AUDIO_SECONDS)}
        </button>
      ) : audio ? (
        <button type="button" onClick={() => onChange(null)} disabled={disabled} aria-label="Remove the spoken question" title="Spoken question ready: it is turned into text first. Click to remove." className="icon-btn relative border-accent text-accent">
          <MicIcon />
          <span aria-hidden="true" className="absolute top-0 right-0 rounded-bl bg-slate-950/80 px-1 text-[10px] leading-4 text-slate-100">×</span>
        </button>
      ) : (
        <button type="button" onClick={() => void start()} disabled={disabled} aria-label="Ask out loud" title={`Ask out loud: up to ${MAX_AUDIO_SECONDS} s, in English. The recording goes to Groq for speech-to-text before anything is masked; the transcript is masked before any other model sees it.`} className="icon-btn">
          <MicIcon />
        </button>
      )}
      {error && <p role="alert" className="absolute bottom-full left-0 mb-2 w-56 rounded-lg border border-rose-500/30 bg-slate-900 p-2 text-xs text-rose-600 shadow dark:text-rose-300">{error}</p>}
    </div>
  )
}

function MicIcon() {
  return <svg aria-hidden="true" width="18" height="18" viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="2" strokeLinecap="round" strokeLinejoin="round"><rect x="9" y="2" width="6" height="12" rx="3" /><path d="M19 10v1a7 7 0 0 1-14 0v-1M12 18v4" /></svg>
}
