from pathlib import Path
import re


SHA256_IMAGE_REFERENCE = re.compile(r"^[^\s]+@sha256:[0-9a-f]{64}$")


def test_python_base_image_is_pinned_by_digest() -> None:
    project_root = Path(__file__).resolve().parents[1]
    first_line = (project_root / "Dockerfile").read_text(
        encoding="utf-8"
    ).splitlines()[0]

    instruction, image_reference = first_line.split(maxsplit=1)
    assert instruction == "FROM"
    assert SHA256_IMAGE_REFERENCE.fullmatch(image_reference)


def test_compose_infrastructure_images_are_pinned_by_digest() -> None:
    project_root = Path(__file__).resolve().parents[1]
    compose_text = (project_root / "docker-compose.yml").read_text(
        encoding="utf-8"
    )
    image_references = [
        line.split("image:", maxsplit=1)[1].strip()
        for line in compose_text.splitlines()
        if line.strip().startswith("image:")
    ]

    assert len(image_references) == 3
    assert all(
        SHA256_IMAGE_REFERENCE.fullmatch(reference)
        for reference in image_references
    )
