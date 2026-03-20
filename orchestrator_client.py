from __future__ import annotations

import argparse
import asyncio
import json
from typing import Any
from uuid import uuid4

import httpx
from a2a.client import A2ACardResolver, A2AClient
from a2a.types import AgentCard, MessageSendParams, SendMessageRequest
from a2a.utils.constants import AGENT_CARD_WELL_KNOWN_PATH

from common import FOOD_PORT, PLACES_PORT, TRANSPORT_PORT, extract_destination

TIMEOUT_SECONDS = 12.0


def _build_request(message: str) -> SendMessageRequest:
    payload: dict[str, Any] = {
        "message": {
            "role": "user",
            "parts": [{"kind": "text", "text": message}],
            "messageId": uuid4().hex,
        },
    }
    return SendMessageRequest(id=str(uuid4()), params=MessageSendParams(**payload))


def _extract_texts(obj: Any) -> list[str]:
    texts: list[str] = []
    if isinstance(obj, dict):
        if obj.get("kind") == "text" and isinstance(obj.get("text"), str):
            texts.append(obj["text"])
        for value in obj.values():
            texts.extend(_extract_texts(value))
    elif isinstance(obj, list):
        for item in obj:
            texts.extend(_extract_texts(item))
    return texts


def _parse_agent_json(raw_response: Any, fallback_agent: str, destination: str) -> dict[str, Any]:
    dumped = raw_response.model_dump(mode="json", exclude_none=True)
    texts = _extract_texts(dumped)
    for text in reversed(texts):
        try:
            parsed = json.loads(text)
            bullets = parsed.get("bullets")
            if isinstance(bullets, list):
                return {
                    "agent": str(parsed.get("agent") or fallback_agent),
                    "destination": str(parsed.get("destination") or destination),
                    "bullets": [str(item).strip() for item in bullets if str(item).strip()],
                }
        except Exception:
            continue
    return {
        "agent": fallback_agent,
        "destination": destination,
        "bullets": [f"{fallback_agent} agent returned an unparsable response."],
    }


async def _resolve_card(httpx_client: httpx.AsyncClient, base_url: str) -> AgentCard:
    resolver = A2ACardResolver(httpx_client=httpx_client, base_url=base_url)
    return await resolver.get_agent_card(relative_card_path=AGENT_CARD_WELL_KNOWN_PATH)


async def _call_agent(httpx_client: httpx.AsyncClient, base_url: str, message: str, agent: str) -> dict[str, Any]:
    destination = extract_destination(message)
    card = await _resolve_card(httpx_client, base_url)
    client = A2AClient(httpx_client=httpx_client, agent_card=card)
    request = _build_request(message)
    response = await asyncio.wait_for(client.send_message(request), timeout=TIMEOUT_SECONDS)
    return _parse_agent_json(response, fallback_agent=agent, destination=destination)


async def run_orchestrator(message: str) -> dict[str, Any]:
    async with httpx.AsyncClient() as httpx_client:
        calls = [
            _call_agent(httpx_client, f"http://localhost:{FOOD_PORT}", message, "food"),
            _call_agent(httpx_client, f"http://localhost:{PLACES_PORT}", message, "places"),
            _call_agent(httpx_client, f"http://localhost:{TRANSPORT_PORT}", message, "transport"),
        ]
        results = await asyncio.gather(*calls, return_exceptions=True)

    destination = extract_destination(message)
    sections: dict[str, dict[str, Any]] = {}
    for name, result in zip(["food", "places", "transport"], results):
        if isinstance(result, Exception):
            sections[name] = {
                "agent": name,
                "destination": destination,
                "bullets": [f"{name} agent failed: {type(result).__name__}"],
            }
        else:
            sections[name] = result

    return {
        "destination": destination,
        "food": sections["food"],
        "places": sections["places"],
        "transport": sections["transport"],
    }


def _build_report(payload: dict[str, Any]) -> str:
    destination = payload["destination"]
    lines = [f"Travel report for {destination}", ""]

    for section_name in ("food", "places", "transport"):
        section = payload[section_name]
        lines.append(f"{section_name.upper()}:")
        for bullet in section.get("bullets", []):
            lines.append(f"- {bullet}")
        lines.append("")

    return "\n".join(lines).strip()


def main() -> None:
    parser = argparse.ArgumentParser(description="A2A orchestrator client for three Gemini travel agents.")
    parser.add_argument("--message", "-m", default="I want to visit Tokyo", help="Travel request")
    parser.add_argument("--json", action="store_true", help="Print JSON payload instead of plain report")
    args = parser.parse_args()

    payload = asyncio.run(run_orchestrator(args.message))
    if args.json:
        print(json.dumps(payload, indent=2, ensure_ascii=False))
    else:
        print(_build_report(payload))


if __name__ == "__main__":
    main()

