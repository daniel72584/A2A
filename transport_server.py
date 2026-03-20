from __future__ import annotations

import json

import uvicorn
from a2a.server.agent_execution import AgentExecutor, RequestContext
from a2a.server.apps import A2AStarletteApplication
from a2a.server.events import EventQueue
from a2a.server.request_handlers import DefaultRequestHandler
from a2a.server.tasks import InMemoryTaskStore
from a2a.types import AgentCapabilities, AgentCard, AgentSkill
from a2a.utils import new_agent_text_message

from common import TRANSPORT_PORT, build_research_chain, extract_destination, normalize_agent_payload, parse_text_message

TRANSPORT_INSTRUCTIONS = """Focus ONLY on transport, weather, and timing:
- How to get around (public transport, taxi, walking, ride-hailing).
- Best season/months to visit and why.
- Practical weather and packing advice.
- Airport to city center transit tips.
"""


class TransportAgent:
    def __init__(self) -> None:
        self.chain = build_research_chain(TRANSPORT_INSTRUCTIONS, temperature=0.3)

    async def invoke(self, user_message: str) -> str:
        destination = extract_destination(user_message)
        raw = await self.chain.ainvoke(
            {
                "destination": destination,
                "user_message": user_message,
                "agent_name": "transport",
            }
        )
        normalized = normalize_agent_payload(raw, agent="transport", destination=destination)
        return json.dumps(normalized, ensure_ascii=False)


class TransportAgentExecutor(AgentExecutor):
    def __init__(self) -> None:
        self.agent = TransportAgent()

    async def execute(self, context: RequestContext, event_queue: EventQueue) -> None:
        user_message = parse_text_message(context) or "I want to visit Astana"
        result = await self.agent.invoke(user_message)
        await event_queue.enqueue_event(new_agent_text_message(result))

    async def cancel(self, context: RequestContext, event_queue: EventQueue) -> None:
        raise NotImplementedError("cancel not supported")


def build_app() -> A2AStarletteApplication:
    skill = AgentSkill(
        id="transport_research",
        name="Transport and timing research",
        description="Returns transport and weather travel bullets as strict JSON.",
        tags=["travel", "transport", "weather", "gemini"],
        examples=["I want to visit Mexico City"],
    )
    card = AgentCard(
        name="Travel Transport Agent",
        description="Transport and timing specialist for travel planning.",
        url=f"http://localhost:{TRANSPORT_PORT}/",
        version="1.0.0",
        default_input_modes=["text"],
        default_output_modes=["text"],
        capabilities=AgentCapabilities(streaming=True),
        skills=[skill],
    )
    request_handler = DefaultRequestHandler(
        agent_executor=TransportAgentExecutor(),
        task_store=InMemoryTaskStore(),
    )
    return A2AStarletteApplication(agent_card=card, http_handler=request_handler)


if __name__ == "__main__":
    uvicorn.run(build_app().build(), host="127.0.0.1", port=TRANSPORT_PORT)

