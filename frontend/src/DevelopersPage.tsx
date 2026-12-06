import { API_URL } from './api.ts'
import { CodeBlock, PageHeading, Panel } from './ui.tsx'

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
  ['X-NeuroRoute-Note', 'single-turn: earlier messages were not used'],
  ['X-NeuroRoute-Recorded', 'true: a recorded run of an example question'],
  ['X-NeuroRoute-Sabotaged', 'true: the break-it demo corrupted a small-model answer'],
  ['X-NeuroRoute-Handoff', 'true: stopped before calling a model; check the trace for the reason'],
  ['X-NeuroRoute-PII-Masked', 'Count of email addresses and phone-like values replaced before routing'],
]

export default function DevelopersPage() {
  return (
    <>
      <PageHeading title="Use it from your app">
        NeuroRoute speaks the OpenAI chat completions format. Keep your SDK; change the base URL.
      </PageHeading>
      <Panel id="endpoint" title="Endpoint">
        <CodeBlock label="POST" code={`${API_URL}/v1/chat/completions`} />
      </Panel>
      <div className="grid gap-6 lg:grid-cols-2">
        <CodeBlock label="Python" code={PYTHON} />
        <CodeBlock label="JavaScript" code={JAVASCRIPT} />
        <CodeBlock label="curl" code={CURL} />
        <CodeBlock label="Response shape" code={RESPONSE} />
      </div>
      <Panel id="auth" title="Authentication">
        <p className="max-w-2xl text-sm text-slate-300">
          The public demo has no real authentication: any API key is accepted. It is protected by a limit of
          10 requests a minute per IP address, 4,000 characters per question and a daily spending cap. Add
          your own authentication before putting it in front of real users. Provider keys stay on the server.
        </p>
      </Panel>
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
      <Panel id="limits" title="Not supported yet">
        <p className="max-w-2xl text-sm text-slate-300">
          Streaming, images, client-supplied tools and multi-turn conversations. Streaming, tools, images and
          unknown model names return a 400 error in OpenAI's format.
        </p>
      </Panel>
    </>
  )
}
