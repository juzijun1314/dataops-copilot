import json
import math
from typing import Any

from pydantic import BaseModel, Field

from app.clients.llm_client import LLMMessage


class ContextWindowExceededError(Exception):
    def __init__(self, estimated_tokens: int, max_input_tokens: int) -> None:
        self.estimated_tokens = estimated_tokens
        self.max_input_tokens = max_input_tokens
        super().__init__(
            "Required context exceeds input token budget: "
            f"{estimated_tokens} > {max_input_tokens}"
        )


class ApproximateTokenCounter(BaseModel):
    characters_per_token: float = Field(default=4.0, gt=0)

    def count_text(self, text: str) -> int:
        return max(1, math.ceil(len(text) / self.characters_per_token))

    def count_value(self, value: Any) -> int:
        serialized = json.dumps(
            value,
            ensure_ascii=False,
            separators=(",", ":"),
        )
        return self.count_text(serialized)


class ToolOutputFormatter(BaseModel):
    max_characters: int = Field(default=4000, ge=1)

    def format(self, output: dict[str, Any]) -> str:
        serialized = json.dumps(output, ensure_ascii=False)
        if len(serialized) <= self.max_characters:
            return json.dumps(
                {
                    "untrusted_data": True,
                    "truncated": False,
                    "data": output,
                },
                ensure_ascii=False,
            )

        return json.dumps(
            {
                "untrusted_data": True,
                "truncated": True,
                "original_characters": len(serialized),
                "preview": serialized[: self.max_characters],
            },
            ensure_ascii=False,
        )


class ConversationContextBuilder(BaseModel):
    max_conversation_turns: int = Field(ge=1)
    max_input_tokens: int = Field(default=3584, ge=1)
    token_counter: ApproximateTokenCounter = Field(
        default_factory=ApproximateTokenCounter
    )

    def build(
        self,
        messages: list[LLMMessage],
        additional_system_messages: list[LLMMessage] | None = None,
        reserved_tokens: int = 0,
    ) -> list[LLMMessage]:
        if reserved_tokens < 0:
            raise ValueError("reserved_tokens must not be negative")

        system_messages = [
            message for message in messages if message.role == "system"
        ]
        conversation_messages = [
            message for message in messages if message.role != "system"
        ]
        turns = self._group_into_turns(conversation_messages)
        candidate_turns = turns[-self.max_conversation_turns :]
        fixed_messages = [
            *system_messages,
            *(additional_system_messages or []),
        ]
        available_tokens = self.max_input_tokens - reserved_tokens
        used_tokens = self.count_messages(fixed_messages)
        if available_tokens < 1 or used_tokens > available_tokens:
            raise ContextWindowExceededError(
                estimated_tokens=used_tokens + reserved_tokens,
                max_input_tokens=self.max_input_tokens,
            )

        selected_turns: list[list[LLMMessage]] = []
        for turn in reversed(candidate_turns):
            turn_tokens = self.count_messages(turn)
            if used_tokens + turn_tokens > available_tokens:
                if not selected_turns:
                    raise ContextWindowExceededError(
                        estimated_tokens=(
                            used_tokens + turn_tokens + reserved_tokens
                        ),
                        max_input_tokens=self.max_input_tokens,
                    )
                break
            selected_turns.append(turn)
            used_tokens += turn_tokens

        selected_turns.reverse()

        return [
            *fixed_messages,
            *[
                message
                for turn in selected_turns
                for message in turn
            ],
        ]

    def count_messages(self, messages: list[LLMMessage]) -> int:
        return self.token_counter.count_value(
            [message.model_dump(exclude_none=True) for message in messages]
        )

    def count_value(self, value: Any) -> int:
        return self.token_counter.count_value(value)

    def _group_into_turns(
        self,
        messages: list[LLMMessage],
    ) -> list[list[LLMMessage]]:
        turns: list[list[LLMMessage]] = []
        current_turn: list[LLMMessage] = []

        for message in messages:
            if message.role == "user" and current_turn:
                turns.append(current_turn)
                current_turn = []
            current_turn.append(message)

        if current_turn:
            turns.append(current_turn)
        return turns
