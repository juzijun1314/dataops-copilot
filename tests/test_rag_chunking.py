import pytest

from app.rag.chunking import CharacterTextSplitter, KnowledgeDocument


def create_document(content: str) -> KnowledgeDocument:
    return KnowledgeDocument(
        document_id="runbook-kafka-lag",
        title="Kafka backlog runbook",
        content=content,
        source="runbooks/kafka-lag.md",
        metadata={"category": "messaging"},
    )


def test_splitter_keeps_a_short_document_in_one_chunk() -> None:
    chunks = CharacterTextSplitter(
        chunk_size=20,
        chunk_overlap=5,
    ).split(create_document("Check consumer lag."))

    assert len(chunks) == 1
    assert chunks[0].content == "Check consumer lag."
    assert chunks[0].start_character == 0
    assert chunks[0].end_character == 19


def test_splitter_creates_overlapping_character_windows() -> None:
    chunks = CharacterTextSplitter(
        chunk_size=6,
        chunk_overlap=2,
    ).split(create_document("ABCDEFGHIJKLMNO"))

    assert [chunk.content for chunk in chunks] == [
        "ABCDEF",
        "EFGHIJ",
        "IJKLMN",
        "MNO",
    ]
    assert [chunk.start_character for chunk in chunks] == [0, 4, 8, 12]
    assert [chunk.end_character for chunk in chunks] == [6, 10, 14, 15]
    assert [chunk.position for chunk in chunks] == [0, 1, 2, 3]
    assert [chunk.chunk_id for chunk in chunks] == [
        "runbook-kafka-lag:0",
        "runbook-kafka-lag:1",
        "runbook-kafka-lag:2",
        "runbook-kafka-lag:3",
    ]


def test_splitter_copies_source_metadata_to_every_chunk() -> None:
    chunks = CharacterTextSplitter(
        chunk_size=6,
        chunk_overlap=2,
    ).split(create_document("ABCDEFGHIJ"))

    assert all(chunk.document_id == "runbook-kafka-lag" for chunk in chunks)
    assert all(chunk.source == "runbooks/kafka-lag.md" for chunk in chunks)
    assert all(chunk.metadata["category"] == "messaging" for chunk in chunks)
    assert all(
        chunk.metadata["document_title"] == "Kafka backlog runbook"
        for chunk in chunks
    )


@pytest.mark.parametrize(
    ("chunk_size", "chunk_overlap", "message"),
    [
        (0, 0, "chunk_size"),
        (10, -1, "chunk_overlap"),
        (10, 10, "smaller than chunk_size"),
        (10, 11, "smaller than chunk_size"),
    ],
)
def test_splitter_rejects_invalid_window_configuration(
    chunk_size: int,
    chunk_overlap: int,
    message: str,
) -> None:
    with pytest.raises(ValueError, match=message):
        CharacterTextSplitter(
            chunk_size=chunk_size,
            chunk_overlap=chunk_overlap,
        )
