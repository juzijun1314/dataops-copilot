from __future__ import annotations

import json
from enum import StrEnum
from typing import Any

from pydantic import BaseModel, Field

from app.agents.tools import (
    ToolArgumentsError,
    ToolExecutionError,
    ToolNotFoundError,
    ToolRegistry,
    ToolResult,
    redact_sensitive,
)
from app.clients.llm_client import (
    LLMClient,
    LLMClientError,
    LLMMessage,
    LLMToolCall,
    LLMUsage,
)


class AgentMaxStepsError(Exception):
    def __init__(
        self,
        max_steps: int,
        trace: list[AgentTraceEvent] | None = None,
    ) -> None:
        self.max_steps = max_steps
        self.trace = list(trace or [])
        super().__init__(f"Agent reached maximum steps: {max_steps}")


class AgentStep(BaseModel):
    number: int = Field(ge=1)
    tool_call: LLMToolCall
    tool_result: ToolResult


class AgentEventKind(StrEnum):
    INTENT = "INTENT"
    ACTION = "ACTION"
    OBSERVATION = "OBSERVATION"
    FINAL_ANSWER = "FINAL_ANSWER"
    ERROR = "ERROR"


class AgentTraceEvent(BaseModel):
    sequence: int = Field(ge=1)
    step: int = Field(ge=1)
    kind: AgentEventKind
    name: str
    data: dict[str, Any]


class AgentRunFailedError(Exception):
    def __init__(self, step: int, trace: list[AgentTraceEvent]) -> None:
        self.step = step
        self.trace = list(trace)
        super().__init__(f"Agent run failed at step {step}")


class AgentRunResult(BaseModel):
    final_answer: str = Field(min_length=1)
    steps: list[AgentStep]
    trace: list[AgentTraceEvent]
    total_tokens: int = Field(ge=0)
    usage: LLMUsage | None = None


class MinimalToolAgent:
    def __init__(
        self,
        llm_client: LLMClient,
        tool_registry: ToolRegistry,
        max_steps: int = 5,
    ) -> None:
        if max_steps < 1:
            raise ValueError("max_steps must be at least 1")
        self._llm_client = llm_client
        self._tool_registry = tool_registry
        self._max_steps = max_steps

    async def run(self, user_input: str) -> AgentRunResult:
        if user_input == "":
            raise ValueError("user_input must not be empty")

        messages = [
            LLMMessage(
                role="system",
                content=(
                    "Use the available tools when evidence is needed. "
                    "Return a final answer only after enough evidence is available."
                ),
            ),
            LLMMessage(role="user", content=user_input),
        ]
        steps: list[AgentStep] = []
        trace: list[AgentTraceEvent] = []
        total_tokens = 0

        for step_number in range(1, self._max_steps + 1):
            try:
                response = await self._llm_client.decide_next_action(
                    messages,
                    self._tool_registry.definitions(),
                )
            except LLMClientError as exc:
                trace.append(
                    AgentTraceEvent(
                        sequence=len(trace) + 1,
                        step=step_number,
                        kind=AgentEventKind.ERROR,
                        name="model_decision",
                        data={
                            "error_type": type(exc).__name__,
                            "message": str(exc),
                        },
                    )
                )
                raise AgentRunFailedError(step_number, trace) from exc
            if response.usage is not None:
                total_tokens += response.usage.total_tokens

            decision = response.decision
            if decision.final_answer is not None:
                trace.append(
                    AgentTraceEvent(
                        sequence=len(trace) + 1,
                        step=step_number,
                        kind=AgentEventKind.FINAL_ANSWER,
                        name="final_answer",
                        data={"answer": decision.final_answer},
                    )
                )
                return AgentRunResult(
                    final_answer=decision.final_answer,
                    steps=steps,
                    trace=trace,
                    total_tokens=total_tokens,
                )

            tool_call = decision.tool_call
            if tool_call is None:
                raise RuntimeError("Validated decision contains no action")

            trace.append(
                AgentTraceEvent(
                    sequence=len(trace) + 1,
                    step=step_number,
                    kind=AgentEventKind.ACTION,
                    name=tool_call.name,
                    data={"arguments": redact_sensitive(tool_call.arguments)},
                )
            )
            try:
                tool_result = await self._tool_registry.execute(tool_call)
            except (
                ToolNotFoundError,
                ToolArgumentsError,
                ToolExecutionError,
            ) as exc:
                trace.append(
                    AgentTraceEvent(
                        sequence=len(trace) + 1,
                        step=step_number,
                        kind=AgentEventKind.ERROR,
                        name=tool_call.name,
                        data={
                            "error_type": type(exc).__name__,
                            "message": str(exc),
                        },
                    )
                )
                raise AgentRunFailedError(step_number, trace) from exc
            trace.append(
                AgentTraceEvent(
                    sequence=len(trace) + 1,
                    step=step_number,
                    kind=AgentEventKind.OBSERVATION,
                    name=tool_result.name,
                    data={"output": redact_sensitive(tool_result.output)},
                )
            )
            steps.append(
                AgentStep(
                    number=step_number,
                    tool_call=tool_call,
                    tool_result=tool_result,
                )
            )
            messages.extend(
                [
                    LLMMessage(
                        role="assistant",
                        content=json.dumps(
                            {"tool_call": tool_call.model_dump()},
                            ensure_ascii=False,
                        ),
                    ),
                    LLMMessage(
                        role="tool",
                        name=tool_result.name,
                        content=json.dumps(
                            tool_result.output,
                            ensure_ascii=False,
                        ),
                    ),
                ]
            )

        trace.append(
            AgentTraceEvent(
                sequence=len(trace) + 1,
                step=self._max_steps,
                kind=AgentEventKind.ERROR,
                name="max_steps",
                data={
                    "error_type": "AgentMaxStepsError",
                    "message": f"Agent reached maximum steps: {self._max_steps}",
                },
            )
        )
        raise AgentMaxStepsError(self._max_steps, trace)
