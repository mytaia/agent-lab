"""The only module importing AgentScope. All returned events are platform-owned."""

import json
import os

from agentscope.agent import Agent, ReActConfig
from agentscope.credential import OpenAICredential
from agentscope.event import (
    RequireUserConfirmEvent,
    TextBlockDeltaEvent,
    ToolCallStartEvent,
    ToolResultEndEvent,
)
from agentscope.mcp import HttpMCPConfig, MCPClient
from agentscope.message import AssistantMsg, Msg, UserMsg
from agentscope.model import OpenAIChatModel
from agentscope.permission import PermissionBehavior, PermissionDecision
from agentscope.tool import FunctionTool, Toolkit

from packages.analysis import Invalid
from packages.runtime import Request


class AgentScopeRuntime:
    async def execute(self, request: Request):
        key = os.getenv("MODEL_API_KEY")
        model_name = request.model or os.getenv("MODEL_NAME")
        if not model_name or not key:
            raise Invalid("通用助手需要在 .env 配置 MODEL_NAME 和 MODEL_API_KEY")
        model = OpenAIChatModel(
            credential=OpenAICredential(
                api_key=key, base_url=os.getenv("MODEL_BASE_URL") or None
            ),
            model=model_name,
            max_retries=1,
        )

        def sheet_info() -> str:
            """Return column names and row count for the current uploaded spreadsheet."""
            return json.dumps(request.sheet, ensure_ascii=False)

        enabled = request.agent["tools"]
        tools = (
            [FunctionTool(sheet_info, is_read_only=True)]
            if request.sheet and "inspect" in enabled
            else []
        )
        authorized = PermissionDecision(
            behavior=PermissionBehavior.ALLOW,
            message="Enabled by the published agent configuration for this task.",
        )
        tools.extend(
            FunctionTool(
                fn,
                is_read_only=fn.__name__
                not in {"run_python", "run_shell", "write_file", "save_markdown"},
                is_concurrency_safe=False,
                permission=authorized,
            )
            for fn in request.functions
            if fn.__name__ in enabled
            or fn.__name__.startswith("connection_")
            or (fn.__name__ == "list_files" and "read_file" in enabled)
        )
        if "report" in enabled and request.summarize:
            tools.append(
                FunctionTool(
                    request.summarize,
                    name="group_report",
                    is_read_only=False,
                    permission=authorized,
                )
            )
        if "mcp" in enabled:
            if os.getenv("MCP_ENABLED") != "true" or not os.getenv("MCP_URL"):
                raise Invalid("未启用 MCP 服务")
            client = MCPClient(
                name="enterprise",
                is_stateful=False,
                mcp_config=HttpMCPConfig(url=os.environ["MCP_URL"]),
            )
            tools.extend(
                tool for tool in await client.list_tools() if tool.is_read_only
            )
        prompt = "\n".join(
            [request.agent["prompt"]] + [s["instructions"] for s in request.skills]
        )
        agent = Agent(
            name="Assistant",
            system_prompt=prompt or "请使用中文回复。",
            model=model,
            toolkit=Toolkit(tools=tools),
            react_config=ReActConfig(max_iters=request.agent.get("max_steps", 8)),
        )
        messages = []
        for question, answer in request.history:
            messages.extend(
                [UserMsg("User", question), AssistantMsg("Assistant", answer)]
            )
        messages.append(UserMsg("User", request.message))
        calls = {}
        async for e in agent.reply_stream(messages, yield_final_msg=True):
            if isinstance(e, TextBlockDeltaEvent):
                yield "message.delta", e.delta
            elif isinstance(e, ToolCallStartEvent):
                calls[e.tool_call_id] = e.tool_call_name
                yield "tool.started", e.tool_call_name
            elif isinstance(e, ToolResultEndEvent):
                yield "tool.completed", calls.pop(e.tool_call_id, "AgentScope")
            elif isinstance(e, RequireUserConfirmEvent):
                raise Invalid("工具要求额外授权，已停止执行")
            elif isinstance(e, Msg):
                yield "final", e.get_text_content() or ""
