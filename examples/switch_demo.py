"""F1, the one-line switch (blueprint 7): an existing OpenAI SDK app, pointed at NeuroRoute.

Priya's support assistant already calls the OpenAI SDK. To route through NeuroRoute she changes the
client's base_url and nothing else; to switch back she changes it back.

Run:  python examples/switch_demo.py [BASE_URL]
      BASE_URL defaults to http://localhost:8000, e.g. https://neuroroute-api-aru4.onrender.com
Needs the openai package (pip install openai, or use backend/.venv).
"""

import sys

from openai import OpenAI

BASE_URL = (sys.argv[1] if len(sys.argv) > 1 else "http://localhost:8000").rstrip("/")

# client = OpenAI()                                          # before
client = OpenAI(base_url=f"{BASE_URL}/v1", api_key="demo")  # after: the only change

raw = client.chat.completions.with_raw_response.create(
    model="neuroroute-balanced",
    messages=[{"role": "user", "content": "Can I get a refund 20 days after upgrading to Pro?"}],
)
print(raw.parse().choices[0].message.content)
print()
print(f"trace id:  {raw.headers.get('X-NeuroRoute-Trace')}")
print(f"tier:      {raw.headers.get('X-NeuroRoute-Tier')}")
print(f"cost:      ${raw.headers.get('X-NeuroRoute-Cost-USD')} (tokens x list price)")
print(f"full trace: {BASE_URL}/v1/traces/{raw.headers.get('X-NeuroRoute-Trace')}")
