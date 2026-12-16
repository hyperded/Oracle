import re
from typing import Any, Annotated, Literal
from typing_extensions import TypedDict
from dotenv import load_dotenv
from os import getenv
from langchain_mcp_adapters.client import MultiServerMCPClient
from langgraph.checkpoint.memory import MemorySaver
from langchain_core.messages import AnyMessage, HumanMessage, AIMessage, SystemMessage
from langchain_google_genai import ChatGoogleGenerativeAI
from langgraph.prebuilt import ToolNode
from langgraph.graph import StateGraph, message, START, END
from langgraph.graph.message import add_messages
from langgraph.types import interrupt

allowed_user_ids = ["316538256345006081"]

load_dotenv()


def _sanitize_schema_for_gemini(schema: Any, *, is_properties_map: bool = False) -> Any:
    """Sanitize MCP JSON Schema dicts for Gemini FunctionDeclaration validation."""
    if isinstance(schema, list):
        return [_sanitize_schema_for_gemini(item) for item in schema]
    if not isinstance(schema, dict):
        return schema

    if is_properties_map:
        return {
            prop_name: _sanitize_schema_for_gemini(prop_schema)
            for prop_name, prop_schema in schema.items()
        }

    cleaned = {}
    for key, value in schema.items():
        if key == "additionalProperties":
            continue
        cleaned[key] = _sanitize_schema_for_gemini(
            value, is_properties_map=(key == "properties")
        )

    if "enum" in cleaned and isinstance(cleaned["enum"], list):
        if any(not isinstance(v, str) for v in cleaned["enum"]):
            enum_values = cleaned.pop("enum")
            allowed_note = f"Allowed values: {', '.join(map(str, enum_values))}."
            existing_desc = cleaned.get("description", "").strip()
            cleaned["description"] = (
                f"{existing_desc} {allowed_note}".strip()
                if existing_desc
                else allowed_note
            )

    return cleaned


class OverallState(TypedDict):
    message: Annotated[list[AnyMessage], add_messages]
    user_id: str
    guard_rail_certified: bool
    user_approved: bool
    retry_count: int
    plan_text: str
    channel_id: str


class InputState(TypedDict):
    message: Annotated[list[AnyMessage], add_messages]
    user_id: str
    channel_id: str


class OutputState(TypedDict):
    message: Annotated[list[AnyMessage], add_messages]


class harness:
    def __init__(self, model="gemini-3.1-flash-lite", mcp_client_port=3000) -> None:
        self.llm = ChatGoogleGenerativeAI(model=model)
        self.mcp_client = MultiServerMCPClient(
            {
                "discord": {
                    "transport": "streamable_http",
                    "url": f"http://127.0.0.1:{mcp_client_port}/mcp",
                    "headers": {
                        "Authorization": f"Bearer {getenv('DISCORD_MCP_HTTP_TOKEN')}"
                    },
                }
            }
        )

    async def initialize(self):
        raw_tools = await self.mcp_client.get_tools()
        self.tools = [
            tool.model_copy(
                update={"args_schema": _sanitize_schema_for_gemini(tool.args_schema)}
            )
            if isinstance(tool.args_schema, dict)
            else tool
            for tool in raw_tools
        ]
        self.llm_with_tools = self.llm.bind_tools(self.tools)
        self.mcp_tool_node = ToolNode(self.tools, messages_key="message")
        return self

    @classmethod
    async def create(cls, model="gemini-3.1-flash-lite", mcp_client_port=3000):
        instance = cls(model, mcp_client_port)
        await instance.initialize()
        return instance

    def guard_rail_node(self, state: OverallState) -> dict[str, Any]:
        return (
            {"guard_rail_certified": True}
            if state["user_id"] in allowed_user_ids
            else {
                "guard_rail_certified": False,
                "message": [AIMessage(content="unauthorized.")],
            }
        )

    async def planning_node(self, state: OverallState) -> dict[str, Any]:
        tool_descriptions = "\n".join(
            f"- {tool.name}: {tool.description}" for tool in self.tools
        )
        plan_prompt = [
            SystemMessage(
                content=(
                    "You are a planning assistant. After user approval, the execution step "
                    "will have access to these tools:\n"
                    f"{tool_descriptions}\n\n"
                    "Analyze the user's request and outline clear, concise next steps using these tools. "
                    "End by asking the user to reply with 'approve' to proceed."
                )
            ),
            *state["message"],
        ]
        plan_response: AIMessage = await self.llm.ainvoke(plan_prompt)
        plan_text = str(plan_response.content)
        print("planning node:" + "\n" + plan_text)
        synthetic_call = AIMessage(
            content="",
            tool_calls=[
                {
                    "name": "discord_send_message",
                    "args": {
                        "channel_id": state["channel_id"],
                        "content": plan_text[:2000],
                    },
                    "id": "call_send_plan",
                    "type": "tool_call",
                }
            ],
        )
        tool_output = await self.mcp_tool_node.ainvoke({"message": [synthetic_call]})
        for msg in tool_output.get("message", []):
            if getattr(msg, "status", None) == "error":
                print("planning_node send_message error:", msg.content)
        return {
            "plan_text": plan_text,
            "message": [plan_response],
        }

    def user_approved(self, user_msg):
        return bool(re.search(r"\b(approve|approved|yes|y)\b", user_msg.lower()))

    def user_approval_node(self, state: OverallState):
        print("user approval node:" + "\n")
        user_decision = interrupt(
            {
                "question": "Execute this plan?",
                "plan": state["plan_text"],
                "channel_id": state["channel_id"],
            }
        )
        return {
            "user_approved": self.user_approved(user_decision),
            "message": [HumanMessage(content=user_decision)],
        }

    async def execute_plan_node(self, state: OverallState):
        prompt = [
            SystemMessage(
                content=(
                    "Execute the approved plan using your tools. "
                    f"Current Discord channel_id: {state['channel_id']}. "
                    "When finished, send a concise summary of the result to this channel using discord_send_message."
                )
            ),
            *state["message"],
        ]
        response: AIMessage = await self.llm_with_tools.ainvoke(prompt)
        print(f"execution node {response.content}")
        return {"message": [response]}

    def route_execution(self, state: OverallState) -> Literal["mcp_tools", "__end__"]:
        last_msg = state["message"][-1]
        if isinstance(last_msg, AIMessage) and last_msg.tool_calls:
            return "mcp_tools"
        return "__end__"

    def guard_rail_cond_edge(self, state: OverallState):
        return "planning" if state["guard_rail_certified"] else END

    def user_approval_cond_edge(self, state: OverallState):
        return "execute_plan" if state["user_approved"] else END

    def build_graph(self, checkpointer):
        builder = StateGraph(
            OverallState, input_schema=InputState, output_schema=OutputState
        )
        builder.add_node("guard_rail", self.guard_rail_node)
        builder.add_node("planning", self.planning_node)
        builder.add_node("user_approval", self.user_approval_node)
        builder.add_node("execute_plan", self.execute_plan_node)
        builder.add_node("mcp_tools", self.mcp_tool_node)

        builder.add_edge(START, "guard_rail")
        builder.add_conditional_edges("guard_rail", self.guard_rail_cond_edge)
        builder.add_edge("planning", "user_approval")
        builder.add_conditional_edges("user_approval", self.user_approval_cond_edge)
        builder.add_conditional_edges("execute_plan", self.route_execution)
        builder.add_edge("mcp_tools", "execute_plan")
        # builder.add_edge("execute_plan", END)
        graph = builder.compile(checkpointer=checkpointer)
        return graph


# bot = await harness.create()
