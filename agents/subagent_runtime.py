from __future__ import annotations

from infra.llm import LLMService
from skills.registry import SkillRegistry
from skills.schemas import SkillSpec
from tools.executor import ToolExecutor
from tools.registry import ToolRegistry

from .message_schema import SubAgentTaskRequest, SubAgentTaskResult
from .react_loop import ReActLoop


class SubAgentRuntime:
    """
    Runtime for task-driven sub-agents.

    Behavior:
    1. Resolve skill from explicit `skill_name` or by `task_type`.
    2. Run constrained ReAct loop.
    3. Enforce static skill allowlist in each tool call.
    """

    def __init__(
        self,
        tool_registry: ToolRegistry,
        skill_registry: SkillRegistry,
        tool_executor: ToolExecutor,
        llm_service: LLMService | None = None,
        metrics_service=None,
        structured_logger=None,
    ) -> None:
        self._tool_registry = tool_registry
        self._skill_registry = skill_registry
        self._tool_executor = tool_executor
        self._react_loop = ReActLoop(
            tool_registry=tool_registry,
            tool_executor=tool_executor,
            llm_service=llm_service,
            metrics_service=metrics_service,
            structured_logger=structured_logger,
        )

    async def run_task_async(self, request: SubAgentTaskRequest) -> SubAgentTaskResult:
        self._validate_request(request)
        skill = self._resolve_skill(request)
        return await self._react_loop.run_async(task=request, skill=skill)

    def run_task(self, request: SubAgentTaskRequest) -> SubAgentTaskResult:
        return _run_sync(self.run_task_async(request=request))

    def _resolve_skill(self, request: SubAgentTaskRequest) -> SkillSpec:
        if request.skill_name:
            return self._skill_registry.get(request.skill_name)
        return self._skill_registry.find_by_task_type(request.task_type)

    @staticmethod
    def _validate_request(request: SubAgentTaskRequest) -> None:
        if request.max_reasoning_rounds <= 0:
            raise ValueError("max_reasoning_rounds must be positive")
        if request.max_tool_calls <= 0:
            raise ValueError("max_tool_calls must be positive")


def _run_sync(awaitable):
    import asyncio

    try:
        asyncio.get_running_loop()
    except RuntimeError:
        return asyncio.run(awaitable)
    raise RuntimeError(
        "SubAgentRuntime sync API cannot run inside an active event loop; "
        "use run_task_async instead."
    )
