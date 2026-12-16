from harness import harness


async def handle_incoming_message(channel_id: str, user_id: int, text: str):
    config = {"configurable": {"thread_id": f"{channel_id}:{user_id}"}}

    # Check if this thread is already waiting at user_approval
    state_snapshot = await graph.aget_state(config)
    waiting_for_approval = bool(state_snapshot.next)

    if waiting_for_approval:
        # Resume from interrupt()
        return await graph.ainvoke(Command(resume=text), config=config)

    # Otherwise, start a new run from START
    return await graph.ainvoke(
        {
            "message": [HumanMessage(content=text)],
            "user_id": user_id,
            "channel_id": channel_id,
        },
        config=config,
    )


# async def main():
graph = harness()
await graph.initialize()
await graph.build_graph()
