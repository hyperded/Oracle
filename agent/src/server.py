from contextlib import asynccontextmanager
from fastapi import BackgroundTasks, FastAPI
from langchain_core.messages import HumanMessage
from langgraph.checkpoint.memory import MemorySaver
from langgraph.types import Command
from pydantic import BaseModel

# Import your graph builder and mcp_client from your existing module
from .harness import harness


@asynccontextmanager
async def lifespan(app: FastAPI):
    graph_obj = await harness.create()
    tools = graph_obj.tools
    app.state.harness = graph_obj
    app.state.graph = graph_obj.build_graph(checkpointer=MemorySaver())
    yield


app = FastAPI(lifespan=lifespan)


class DiscordMessagePayload(BaseModel):
    channel_id: str
    user_id: str
    content: str


async def process_discord_message(payload: DiscordMessagePayload) -> None:
    graph = app.state.graph
    config = {"configurable": {"thread_id": f"{payload.channel_id}:{payload.user_id}"}}

    # Check if this user/channel thread is currently paused at interrupt()
    snapshot = await graph.aget_state(config)
    is_interrupted = bool(snapshot.next) and any(
        task.interrupts for task in snapshot.tasks
    )

    try:
        if is_interrupted:
            # Resume user_approval_node with the user's reply ("approve" / "reject")
            await graph.ainvoke(Command(resume=payload.content), config=config)
            print("has previously been interrupted")
        else:
            # Start a brand-new run from guard_rail
            await graph.ainvoke(
                {
                    "message": [HumanMessage(content=payload.content)],
                    "user_id": payload.user_id,
                    "channel_id": payload.channel_id,
                },
                config=config,
            )
            print(
                f"brand new run in progress, {payload.user_id}, {payload.channel_id}, {payload.content}"
            )
    except Exception as exc:
        print(f"process_discord_message error: {exc}")
        try:
            await app.state.harness.send_message_toolcall(
                payload.channel_id, f"Request failed: {exc}"
            )
        except Exception as notify_exc:
            print(f"Failed to send error notification to Discord: {notify_exc}")


@app.post("/discord-event", status_code=202)
async def receive_discord_event(
    payload: DiscordMessagePayload, background_tasks: BackgroundTasks
):
    # Run LangGraph in the background so discord.js doesn't block waiting for LLM inference
    background_tasks.add_task(process_discord_message, payload)
    return {"status": "queued"}
