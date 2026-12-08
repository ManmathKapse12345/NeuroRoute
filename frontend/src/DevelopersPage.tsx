import { API_URL } from './api.ts'
import { CodeBlock, PageHeading, Panel, Tag } from './ui.tsx'

/** How to call NeuroRoute from an app (feature F1). The behaviour described is the API's own:
 * backend/app/api/openai_compat.py and guards.py. */

const QUESTION = 'Can I get a refund 20 days after upgrading to Pro?'

const PYTHON = `from openai import OpenAI

client = OpenAI(base_url="${API_URL}/v1", api_key="demo")  # the only change
raw = client.chat.completions.with_raw_response.create(
    model="neuroroute-balanced",  # or neuroroute-cost, neuroroute-quality
    messages=[{"role": "user", "content": "${QUESTION}"}],
)
print(raw.parse().choices[0].message.content)
print(raw.headers.get("X-NeuroRoute-Trace"))`

const JAVASCRIPT = `import OpenAI from "openai";

const client = new OpenAI({ baseURL: "${API_URL}/v1", apiKey: "demo" });
const { data, response } = await client.chat.completions
  .create({
    model: "neuroroute-balanced",
    messages: [{ role: "user", content: "${QUESTION}" }],
  })
  .withResponse();
console.log(data.choices[0].message.content);
console.log(response.headers.get("X-NeuroRoute-Trace"));`

const CURL = `curl -i ${API_URL}/v1/chat/completions \\
  -H "Content-Type: application/json" \\
  -H "Authorization: Bearer demo" \\
  -d '{"model":"neuroroute-balanced","messages":[{"role":"user","content":"${QUESTION}"}]}'`

const RESPONSE = `{
  "id": "chatcmpl-<trace id>",
  "object": "chat.completion",
  "created": <unix time>,
  "model": "neuroroute-balanced",
  "choices": [{ "index": 0, "finish_reason": "stop",
                "message": { "role": "assistant", "content": "<answer>" } }],
  "usage": { "prompt_tokens": <n>, "completion_tokens": <n>, "total_tokens": <n> }
}`

const HEADERS = [
  ['X-NeuroRoute-Trace', 'The id of this answer’s record: GET /v1/traces/{id}'],
  ['X-NeuroRoute-Cost-USD', 'Estimated cost at list prices'],
  ['X-NeuroRoute-Tier', 'The model size that wrote the answer: S, M or L'],
  ['X-NeuroRoute-Rewritten', 'true: a follow-up, read as a standalone question from the earlier messages'],
  ['X-NeuroRoute-Note', 'single-turn: some earlier messages (roles other than user and assistant) were not used'],
  ['X-NeuroRoute-Recorded', 'true: a recorded run of an example question'],
  ['X-NeuroRoute-Sabotaged', 'true: the break-it demo corrupted a small-model answer'],
  ['X-NeuroRoute-Handoff', 'true: stopped before calling a model; check the trace for the reason'],
  ['X-NeuroRoute-PII-Masked', 'Count of email addresses and phone-like values replaced before routing'],
]

export default function DevelopersPage() {
  return (
    <div className="space-y-5">
      <PageHeading title="Switch your endpoint">
        Keep your OpenAI-compatible client. Point it at NeuroRoute and choose the matching NeuroRoute model alias for your routing preference.
      </PageHeading>
      <div className="grid items-center gap-5 xl:grid-cols-[1fr_auto_1fr]">
        <CodeBlock label="Before · direct provider" code={`from openai import OpenAI\n\nclient = OpenAI(\n    api_key=API_KEY,\n    base_url="https://api.openai.com/v1",\n)\n\nresponse = client.chat.completions.create(\n    model="gpt-4o",\n    messages=[{"role": "user", "content": "${QUESTION}"}],\n)`} />
        <span aria-hidden="true" className="px-4 text-center text-2xl text-accent">→</span>
        <CodeBlock label="After · NeuroRoute" code={`from openai import OpenAI\n\nclient = OpenAI(\n    api_key=API_KEY,\n    base_url="${API_URL}/v1",\n)\n\nresponse = client.chat.completions.create(\n    model="neuroroute-balanced",\n    messages=[{"role": "user", "content": "${QUESTION}"}],\n)`} />
      </div>
      <div className="grid gap-5 sm:grid-cols-2 xl:grid-cols-4">
      <Panel id="endpoint" title="Endpoint">
        <CodeBlock label="POST" code={`${API_URL}/v1/chat/completions`} />
      </Panel>
      <Panel id="openai-compatible" title="OpenAI-compatible client">
        <p className="text-sm text-slate-300">Keep the SDK and request shape you already use. Change the base URL and select a NeuroRoute model alias to set the routing preference.</p>
      </Panel>
      <Panel id="keys" title="Provider keys stay on the server">
        <p className="text-sm text-slate-300">Provider credentials are configured server-side. The example key shown in the client is a placeholder for the demo endpoint.</p>
      </Panel>
      <Panel id="limits" title="Rate limit and request size">
        <p className="text-sm text-slate-300"><strong>10 requests per minute per IP</strong> and a maximum question length of <strong>4,000 characters</strong> <Tag tip="Source: backend/config/policy.yaml and backend/app/schemas.py">CITED</Tag>. A daily spending cap is also applied from the server environment.</p>
      </Panel>
      </div>
      <details className="panel">
        <summary className="card-title cursor-pointer">SDK examples and response shape</summary>
        <div className="mt-4 grid auto-rows-fr gap-5 lg:grid-cols-2 [&>*]:h-full">
        <CodeBlock label="Python" code={PYTHON} />
        <CodeBlock label="JavaScript" code={JAVASCRIPT} />
        <CodeBlock label="curl" code={CURL} />
        <CodeBlock label="Response shape" code={RESPONSE} />
        </div>
      </details>
      <details className="panel">
      <summary className="card-title cursor-pointer">Demo access and endpoint details</summary>
      <div className="mt-4 space-y-5">
      <Panel id="auth" title="Demo access"><p className="max-w-2xl text-sm text-slate-300">The demo accepts a placeholder API key; it does not provide user authentication. Add your own authentication before using it with real users.</p></Panel>
      <Panel id="headers" title="Response headers">
        <dl className="text-sm">
          {HEADERS.map(([name, meaning]) => (
            <div key={name} className="grid gap-x-4 border-t border-slate-800 py-1.5 first:border-t-0 sm:grid-cols-[15rem_minmax(0,1fr)]">
              <dt>
                <code className="break-all">{name}</code>
              </dt>
              <dd className="text-slate-300">{meaning}</dd>
            </div>
          ))}
        </dl>
      </Panel>
      <Panel id="unsupported" title="Not supported yet">
        <p className="max-w-2xl text-sm text-slate-300">
          Client-supplied tools and spoken questions (use POST /v1/route with audio_b64 for those). They, and
          unknown model names, return a 400 error in OpenAI's format. Follow-ups are rewritten as a standalone
          question; the answer model never sees the conversation itself.
        </p>
      </Panel>
      </div>
      </details>
    </div>
  )
}
