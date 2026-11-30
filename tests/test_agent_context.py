import json

import pytest
from pydantic import ValidationError

from app.agents.context import (
    ApproximateTokenCounter,
    ContextWindowExceededError,
    ConversationContextBuilder,
    ToolOutputFormatter,
)
from app.clients.llm_client import LLMMessage


def test_context_builder_keeps_complete_recent_turn() -> None:
    messages = [
        LLMMessage(role="system", content="System rules"),
        LLMMessage(role="user", content="Old question"),
        LLMMessage(role="assistant", content="Old answer"),
        LLMMessage(role="user", content="New question"),
        LLMMessage(role="assistant", content='{"tool_call": {}}'),
        LLMMessage(role="tool", name="lookup", content='{"result": 1}'),
        LLMMessage(role="assistant", content="New answer"),
    ]
    builder = ConversationContextBuilder(max_conversation_turns=1)

    context = builder.build(messages)

    assert [(message.role, message.content) for message in context] == [
        ("system", "System rules"),
        ("user", "New question"),
        ("assistant", '{"tool_call": {}}'),
        ("tool", '{"result": 1}'),
        ("assistant", "New answer"),
    ]


def test_context_builder_places_memory_after_system_rules() -> None:
    builder = ConversationContextBuilder(max_conversation_turns=1)

    context = builder.build(
        [
            LLMMessage(role="system", content="System rules"),
            LLMMessage(role="user", content="Question"),
        ],
        additional_system_messages=[
            LLMMessage(role="system", content="Stored memory")
        ],
    )

    assert [message.content for message in context] == [
        "System rules",
        "Stored memory",
        "Question",
    ]


def test_context_builder_rejects_zero_turn_limit() -> None:
    with pytest.raises(ValidationError):
        ConversationContextBuilder(max_conversation_turns=0)


def test_context_builder_uses_token_budget_and_keeps_newest_turn() -> None:
    counter = ApproximateTokenCounter(characters_per_token=1)
    system = LLMMessage(role="system", content="rules")
    old_turn = [
        LLMMessage(role="user", content="old question"),
        LLMMessage(role="assistant", content="old answer"),
    ]
    newest_turn = [LLMMessage(role="user", content="new question")]
    probe = ConversationContextBuilder(
        max_conversation_turns=3,
        max_input_tokens=10_000,
        token_counter=counter,
    )
    exact_newest_budget = probe.count_messages([system]) + probe.count_messages(
        newest_turn
    )
    builder = ConversationContextBuilder(
        max_conversation_turns=3,
        max_input_tokens=exact_newest_budget,
        token_counter=counter,
    )

    context = builder.build([system, *old_turn, *newest_turn])

    assert context == [system, *newest_turn]


def test_context_builder_rejects_oversized_current_turn() -> None:
    counter = ApproximateTokenCounter(characters_per_token=1)
    messages = [
        LLMMessage(role="system", content="rules"),
        LLMMessage(role="user", content="current question"),
    ]
    probe = ConversationContextBuilder(
        max_conversation_turns=1,
        max_input_tokens=10_000,
        token_counter=counter,
    )
    required_tokens = probe.count_messages(messages[:1]) + probe.count_messages(
        messages[1:]
    )
    builder = ConversationContextBuilder(
        max_conversation_turns=1,
        max_input_tokens=required_tokens - 1,
        token_counter=counter,
    )

    with pytest.raises(ContextWindowExceededError, match="exceeds input token"):
        builder.build(messages)


def test_tool_output_formatter_preserves_small_output() -> None:
    formatter = ToolOutputFormatter(max_characters=100)

    content = formatter.format({"status": "FAILED"})

    assert json.loads(content) == {
        "untrusted_data": True,
        "truncated": False,
        "data": {"status": "FAILED"},
    }


def test_tool_output_formatter_marks_large_output_as_truncated() -> None:
    formatter = ToolOutputFormatter(max_characters=12)

    content = formatter.format({"logs": "x" * 100})
    parsed = json.loads(content)

    assert parsed["untrusted_data"] is True
    assert parsed["truncated"] is True
    assert parsed["original_characters"] > 12
    assert len(parsed["preview"]) == 12
