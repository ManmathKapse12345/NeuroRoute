"""GET /v1/examples (blueprint 7): the demo's example questions with their recorded trace ids.

The Playground shows them as example buttons; scripts/demo_check.py checks that each has a
recording (demo moment 7). The questions are in config/examples.yaml, the recordings in
data/recorded/ (app/recorded.py).
"""

from fastapi import APIRouter, Request

from app.recorded import ExampleOut, Recordings

router = APIRouter(tags=["demo"])


@router.get("/v1/examples")
async def examples(request: Request) -> list[ExampleOut]:
    """The example questions, each with the ids of its recorded runs per preference."""
    recordings: Recordings = request.app.state.recordings
    return recordings.listing()
