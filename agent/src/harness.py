import re
from enum import Enum
from pydantic import BaseModel
from typing import Any, Annotated, Literal
from typing_extensions import TypedDict
from dotenv import load_dotenv
from os import getenv
from langchain_mcp_adapters.client import MultiServerMCPClient
from langgraph.checkpoint.memory import MemorySaver
from langchain_core.messages import (
    AnyMessage,
    HumanMessage,
    AIMessage,
    SystemMessage,
    ToolMessage,
)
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


DecisionType = Literal["approve", "disapprove with changes", "termination"]
ConvoType = Literal["casual", "work_mode"]


class CasualConvoClassifier(BaseModel):
    decision: ConvoType
    reply: str = ""


class UserDecision(BaseModel):
    decision: DecisionType


class OverallState(TypedDict):
    message: Annotated[list[AnyMessage], add_messages]
    user_id: str
    guard_rail_certified: bool
    user_approved: DecisionType
    retry_count: int
    plan_text: str
    channel_id: str
    convo_type: ConvoType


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
                "google-search": {
                    "transport": "stdio",
                    "command": "node",
                    "args": ["./agent/google-search-mcp/dist/index.js"],
                },
                "discord": {
                    "transport": "streamable_http",
                    "url": f"http://127.0.0.1:{mcp_client_port}/mcp",
                    "headers": {
                        "Authorization": f"Bearer {getenv('DISCORD_MCP_HTTP_TOKEN')}"
                    },
                },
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

    def _text_history(self, messages: list[AnyMessage]) -> list[AnyMessage]:
        """Flatten tool calls/results to plain text and drop empty AI turns for unbound LLM calls."""
        history: list[AnyMessage] = []
        for msg in messages:
            if isinstance(msg, HumanMessage):
                history.append(msg)
            elif isinstance(msg, AIMessage):
                parts: list[str] = []
                if msg.text.strip():
                    parts.append(msg.text.strip())
                if msg.tool_calls:
                    calls = ", ".join(
                        f"{tc['name']}({tc.get('args', {})})" for tc in msg.tool_calls
                    )
                    parts.append(f"[Called tools: {calls}]")
                if parts:
                    history.append(AIMessage(content="\n".join(parts)))
            elif isinstance(msg, ToolMessage):
                tool_text = msg.text.strip() or str(msg.content).strip()
                if tool_text:
                    label = msg.name or "tool"
                    history.append(
                        AIMessage(content=f"[Tool result ({label}): {tool_text}]")
                    )
        return history

    async def send_message_toolcall(self, channel_id: str, text: str):
        if not text or not text.strip():
            return
        synthetic_call = AIMessage(
            content="",
            tool_calls=[
                {
                    "name": "discord_send_message",
                    "args": {
                        "channel_id": channel_id,
                        "content": text[:2000],
                    },
                    "id": "call_send_plan",
                    "type": "tool_call",
                }
            ],
        )
        tool_output = await self.mcp_tool_node.ainvoke({"message": [synthetic_call]})
        for msg in tool_output.get("message", []):
            if getattr(msg, "status", None) == "error":
                print("send_message_toolcall error:", msg.content)

    async def casual_convo_node(self, state: OverallState) -> dict[str, Any]:
        prompt = [
            SystemMessage(
                content=(
                    "Route user message.\n"
                    "- `casual`: greeting, banter, general chat. Set `reply` to a concise response.\n"
                    "- `work_mode`: request for Discord server operations or actions. Set `reply` to an empty string."
                )
            ),
            *self._text_history(state["message"]),
        ]
        structured_llm = self.llm.with_structured_output(CasualConvoClassifier)
        raw_response = await structured_llm.ainvoke(prompt)
        casual_convo_bool = (
            raw_response
            if isinstance(raw_response, CasualConvoClassifier)
            else CasualConvoClassifier.model_validate(raw_response)
        )
        if casual_convo_bool.decision == "casual" and casual_convo_bool.reply.strip():
            await self.send_message_toolcall(
                state["channel_id"], casual_convo_bool.reply
            )
            return {
                "convo_type": casual_convo_bool.decision,
                "message": [AIMessage(content=casual_convo_bool.reply)],
            }
        return {"convo_type": casual_convo_bool.decision}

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
            *self._text_history(state["message"]),
        ]
        plan_response: AIMessage = await self.llm.ainvoke(plan_prompt)
        plan_text = plan_response.text
        print("planning node:" + "\n" + plan_text)
        if plan_text.strip():
            await self.send_message_toolcall(state["channel_id"], plan_text)
        else:
            print(
                "planning_node empty response:",
                plan_response.response_metadata,
                plan_response.content,
            )
        return {
            "plan_text": plan_text,
            "message": [plan_response],
        }

    async def user_approval(self, user_msg: str) -> DecisionType:
        plan_prompt = [
            SystemMessage(
                content=(
                    "Classify user response to plan. Output exactly one: approve, disapprove with changes, termination"
                )
            ),
            HumanMessage(content=user_msg),
        ]
        structured_llm = self.llm.with_structured_output(UserDecision)
        raw_response = await structured_llm.ainvoke(plan_prompt)
        plan_response = (
            raw_response
            if isinstance(raw_response, UserDecision)
            else UserDecision.model_validate(raw_response)
        )
        return plan_response.decision

    async def user_approval_node(self, state: OverallState):
        print("user approval node:" + "\n")
        user_decision = interrupt(
            {
                "question": "Execute this plan?",
                "plan": state["plan_text"],
                "channel_id": state["channel_id"],
            }
        )
        user_msg = str(user_decision)
        return {
            "user_approved": await self.user_approval(user_msg),
            "message": [HumanMessage(content=user_msg)],
        }

    async def execute_plan_node(self, state: OverallState):
        prompt = [
            SystemMessage(
                content=(
                    "Execute the approved plan using your tools. "
                    "NEVER log tool use in your messages"
                    "Provide a concise summary of the final result (or any failure) when finished."
                )
            ),
            *state["message"],
        ]
        try:
            response: AIMessage = await self.llm_with_tools.ainvoke(prompt)
        except Exception as exc:
            err_msg = f"Execution failed: {exc}"
            print(err_msg)
            await self.send_message_toolcall(state["channel_id"], err_msg)
            return {"message": [AIMessage(content=err_msg)]}

        print(f"execution node {response.text}")
        if not response.tool_calls:
            final_text = response.text.strip()
            if (
                not final_text
                and state["message"]
                and getattr(state["message"][-1], "status", None) == "error"
            ):
                final_text = f"Execution failed: {state['message'][-1].content}"
            if final_text:
                await self.send_message_toolcall(state["channel_id"], final_text)
        return {"message": [response]}

    def route_execution(self, state: OverallState) -> Literal["mcp_tools", "__end__"]:
        last_msg = state["message"][-1]
        if isinstance(last_msg, AIMessage) and last_msg.tool_calls:
            return "mcp_tools"
        return "__end__"

    def start_graph_cond_edge(self, state: OverallState):
        if state["convo_type"] == "work_mode":
            return "guard_rail"
        return END

    def guard_rail_cond_edge(self, state: OverallState):
        return "planning" if state["guard_rail_certified"] else END

    def user_approval_cond_edge(self, state: OverallState):
        if state["user_approved"] == "approve":
            return "execute_plan"
        elif state["user_approved"] == "disapprove with changes":
            return "planning"
        return END

    def build_graph(self, checkpointer):
        builder = StateGraph(
            OverallState, input_schema=InputState, output_schema=OutputState
        )
        builder.add_node("casual_convo", self.casual_convo_node)
        builder.add_node("guard_rail", self.guard_rail_node)
        builder.add_node("planning", self.planning_node)
        builder.add_node("user_approval", self.user_approval_node)
        builder.add_node("execute_plan", self.execute_plan_node)
        builder.add_node("mcp_tools", self.mcp_tool_node)

        builder.add_edge(START, "casual_convo")
        builder.add_conditional_edges("casual_convo", self.start_graph_cond_edge)
        builder.add_conditional_edges("guard_rail", self.guard_rail_cond_edge)
        builder.add_edge("planning", "user_approval")
        builder.add_conditional_edges("user_approval", self.user_approval_cond_edge)
        builder.add_conditional_edges("execute_plan", self.route_execution)
        builder.add_edge("mcp_tools", "execute_plan")
        # builder.add_edge("execute_plan", END)
        graph = builder.compile(checkpointer=checkpointer)
        return graph


# bot = await harness.create()
