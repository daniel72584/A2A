from __future__ import annotations

import json
import os
import re
from typing import Any

from langchain_core.output_parsers import StrOutputParser
from langchain_core.prompts import ChatPromptTemplate
from langchain_google_genai import ChatGoogleGenerativeAI

FOOD_PORT = 10001
PLACES_PORT = 10002
TRANSPORT_PORT = 10003

MODEL_NAME = "gemini-2.0-flash"


def extract_destination(text: str) -> str:
    """Extract destination from basic travel phrases."""
    cleaned = (text or "").strip()
    patterns = [
        r"(?:visit|visiting|go to|travel to|see)\s+([A-Za-zÀ-ÿ\s\-']+)",
        r"(?:like to|want to)\s+(?:visit|go to|travel to)\s+([A-Za-zÀ-ÿ\s\-']+)",
        r"^(?:I'd like|I would like)\s+to\s+visit\s+([A-Za-zÀ-ÿ\s\-']+)",
    ]
    for pattern in patterns:
        match = re.search(pattern, cleaned, re.IGNORECASE)
        if match:
            return match.group(1).strip()
    return cleaned or "Unknown"


def make_gemini_llm(*, temperature: float) -> ChatGoogleGenerativeAI:
    """Create Gemini model client. Requires GOOGLE_API_KEY."""
    if not os.environ.get("GOOGLE_API_KEY"):
        raise RuntimeError("GOOGLE_API_KEY is required for A2A travel agents.")
    return ChatGoogleGenerativeAI(model=MODEL_NAME, temperature=temperature)


def parse_text_message(raw_context_or_request: Any) -> str:
    """Best-effort extraction of user text from A2A RequestContext or request."""
    try:
        # a2a-sdk RequestContext API
        get_user_input = getattr(raw_context_or_request, "get_user_input", None)
        if callable(get_user_input):
            text = get_user_input()
            if text:
                return str(text).strip()
    except Exception:
        pass

    try:
        # Legacy/fallback request shape
        message = raw_context_or_request.params.message
        for part in message.parts:
            if getattr(part, "kind", None) == "text":
                return getattr(part, "text", "")
    except Exception:
        pass
    return ""


def _strip_json_fence(text: str) -> str:
    candidate = text.strip()
    if candidate.startswith("```"):
        candidate = re.sub(r"^```(?:json)?\s*", "", candidate, flags=re.IGNORECASE)
        candidate = re.sub(r"\s*```$", "", candidate)
    return candidate.strip()


def normalize_agent_payload(
    raw_text: str, *, agent: str, destination: str
) -> dict[str, Any]:
    """
    Normalize model output to strict JSON contract:
    {"agent": str, "destination": str, "bullets": list[str]}
    """
    fallback = {
        "agent": agent,
        "destination": destination,
        "bullets": [line.strip("- ").strip() for line in raw_text.splitlines() if line.strip()][:5]
        or ["No response generated."],
    }
    try:
        parsed = json.loads(_strip_json_fence(raw_text))
    except Exception:
        return fallback

    bullets = parsed.get("bullets")
    if not isinstance(bullets, list):
        bullets = fallback["bullets"]
    else:
        bullets = [str(item).strip() for item in bullets if str(item).strip()][:5] or fallback["bullets"]

    return {
        "agent": str(parsed.get("agent") or agent),
        "destination": str(parsed.get("destination") or destination),
        "bullets": bullets,
    }


def build_research_chain(instructions: str, *, temperature: float):
    """Create a prompt -> Gemini -> text parser chain for one specialist."""
    prompt = ChatPromptTemplate.from_messages(
        [
            (
                "human",
                """You are a specialized travel research agent.

Destination: {destination}
User request: {user_message}

{instructions}

Return ONLY valid JSON with this exact schema:
{{
  "agent": "{agent_name}",
  "destination": "{destination}",
  "bullets": ["bullet 1", "bullet 2", "bullet 3"]
}}

Rules:
- 3 to 5 bullets.
- No markdown, no code fences, no extra keys.
- Keep content practical and specific.
""",
            ),
        ]
    )
    return (
        prompt.partial(instructions=instructions)
        | make_gemini_llm(temperature=temperature)
        | StrOutputParser()
    )

