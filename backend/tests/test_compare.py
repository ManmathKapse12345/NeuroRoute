"""The side-by-side compare (added 2026-12-07): a fixed run through the usual answer path.

The Playground asks the same question twice, once adaptive and once with mode "fixed_L_rag" (the
large model + handbook, Priya's pipeline today). These tests check the fixed half is what it says:
one large-model call, no analyzer, no receipt, and its mode saved on the trace.
"""

from app.recorded import Recordings, answer
from app.schemas import RouteRequest
from tests.conftest import OPENROUTER, ok


async def test_fixed_run_uses_the_large_model_once_and_records_its_mode(services, fake):
    fake.add(OPENROUTER, ok(text="Pro costs more.\nFINAL: Pro"))
    request = RouteRequest(query="How much more is Pro than Starter?", mode="fixed_L_rag")
    trace = await answer(request, services, Recordings([], {}))

    assert trace is not None
    assert trace.mode == "fixed_L_rag"
    assert trace.answer_tier == "L"
    assert trace.receipt is None and trace.confidence is None
    assert trace.totals.model_calls == 1
    assert len(fake.requests) == 1  # no analyzer call in a fixed run
    stored = await services.store.get(trace.id)
    assert stored is not None and stored.mode == "fixed_L_rag"


async def test_adaptive_run_records_adaptive(services, fake):
    fake.add(OPENROUTER, ok(text="Hello!\nFINAL: greeting"))
    trace = await answer(RouteRequest(query="Hi there"), services, Recordings([], {}))
    assert trace is not None and trace.mode == "adaptive"
