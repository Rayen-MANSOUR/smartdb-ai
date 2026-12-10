import asyncio
import json
import time

from fastapi import APIRouter, HTTPException
from openai import APIError, RateLimitError

from agents import supervisor
from backend.schemas import AskRequest, AskResponse, Reference, SourceInfo, SourceUsed, ToolStep, Verdict
from data.catalog_reader import load_catalog as _catalog
from observability import request_context

router = APIRouter()

REQUEST_TIMEOUT_S = 180
RESULT_PREVIEW_CHARS = 300


@router.get("/health")
def health() -> dict:
    return {"status": "ok"}


@router.get("/sources", response_model=list[SourceInfo])
def sources() -> list[dict]:
    return [{k: s[k] for k in SourceInfo.model_fields} for s in _catalog()]


def _steps(state: dict) -> list[ToolStep]:
    steps = []
    for agent, r in state.get("results", {}).items():
        for t in r["trace"]:
            args = t["args"] if isinstance(t["args"], str) else json.dumps(t["args"], ensure_ascii=False)
            steps.append(ToolStep(agent=agent, tool=t["tool"], args=args,
                                  result=str(t["result"])[:RESULT_PREVIEW_CHARS]))
    return steps


@router.post("/ask", response_model=AskResponse)
async def ask(req: AskRequest) -> AskResponse:
    start = time.perf_counter()
    try:
        with request_context():  # un identifiant par question, repris dans les logs clients et serveurs MCP
            state = await asyncio.wait_for(supervisor.ask(req.question), timeout=REQUEST_TIMEOUT_S)
    except TimeoutError as e:
        raise HTTPException(504, "Délai dépassé pendant l'analyse.") from e
    except RateLimitError as e:
        raise HTTPException(429, "Quota du fournisseur LLM atteint, réessayez plus tard.") from e
    except APIError as e:
        raise HTTPException(502, f"Erreur du fournisseur LLM : {type(e).__name__}") from e
    plan_sources = state.get("plan", {}).get("sources", [])
    return AskResponse(
        answer=state["answer"],
        sources=[SourceUsed(source_id=s["source_id"], reason=s.get("reason", ""), storage=s["storage"])
                 for s in plan_sources],
        agents=list(state.get("results", {})),
        steps=_steps(state),
        verdict=Verdict(**state["verdict"]) if state.get("verdict") else None,
        references=[Reference(**r) for r in state.get("references", [])],
        duration_s=round(time.perf_counter() - start, 2),
    )
