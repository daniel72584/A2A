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

from common import FOOD_PORT, build_research_chain, extract_destination, normalize_agent_payload, parse_text_message

FOOD_INSTRUCTIONS = """Focus ONLY on food and local cuisine:
- Typical and local food to try.
- 2-3 must-try dishes and where they are commonly found.
- Practical dietary notes (vegetarian, halal, allergy awareness) if relevant.
"""


class FoodAgent:
    def __init__(self) -> None:
        self.chain = build_research_chain(FOOD_INSTRUCTIONS, temperature=0.5)

    async def invoke(self, user_message: str) -> str:
        destination = extract_destination(user_message)
        raw = await self.chain.ainvoke(
            {
                "destination": destination,
                "user_message": user_message,
                "agent_name": "food",
            }
        )
        normalized = normalize_agent_payload(raw, agent="food", destination=destination)
        return json.dumps(normalized, ensure_ascii=False)


class FoodAgentExecutor(AgentExecutor):
    def __init__(self) -> None:
        self.agent = FoodAgent()

    async def execute(self, context: RequestContext, event_queue: EventQueue) -> None:
        user_message = parse_text_message(context) or "I want to visit Astana"
        result = await self.agent.invoke(user_message)
        await event_queue.enqueue_event(new_agent_text_message(result))

    async def cancel(self, context: RequestContext, event_queue: EventQueue) -> None:
        raise NotImplementedError("cancel not supported")


def build_app() -> A2AStarletteApplication:
    skill = AgentSkill(
        id="food_research",
        name="Food research",
        description="Returns food-focused travel bullets as strict JSON.",
        tags=["travel", "food", "gemini"],
        examples=["I want to visit Tokyo"],
    )
    card = AgentCard(
        name="Travel Food Agent",
        description="Food and cuisine specialist for travel planning.",
        url=f"http://localhost:{FOOD_PORT}/",
        version="1.0.0",
        default_input_modes=["text"],
        default_output_modes=["text"],
        capabilities=AgentCapabilities(streaming=True),
        skills=[skill],
    )
    request_handler = DefaultRequestHandler(
        agent_executor=FoodAgentExecutor(),
        task_store=InMemoryTaskStore(),
    )
    return A2AStarletteApplication(agent_card=card, http_handler=request_handler)


if __name__ == "__main__":
    uvicorn.run(build_app().build(), host="127.0.0.1", port=FOOD_PORT)

