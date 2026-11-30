from pathlib import Path
import tomllib

from packaging.requirements import Requirement
from packaging.utils import canonicalize_name


def test_runtime_requirements_match_project_dependencies() -> None:
    project_root = Path(__file__).resolve().parents[1]
    pyproject = tomllib.loads(
        (project_root / "pyproject.toml").read_text(encoding="utf-8")
    )
    declared = {
        line.strip()
        for line in (
            project_root / "requirements.runtime.txt"
        ).read_text(encoding="utf-8").splitlines()
        if line.strip() and not line.lstrip().startswith("#")
    }

    assert declared == set(pyproject["project"]["dependencies"])


def test_lock_contains_compatible_version_for_every_direct_dependency() -> None:
    project_root = Path(__file__).resolve().parents[1]
    pyproject = tomllib.loads(
        (project_root / "pyproject.toml").read_text(encoding="utf-8")
    )
    locked = {}
    for line in (project_root / "requirements.lock").read_text(
        encoding="utf-8"
    ).splitlines():
        line = line.strip()
        if not line or line.startswith("#"):
            continue
        requirement_text, separator, wheel_hash = line.partition(" --hash=sha256:")
        assert separator, f"locked requirement has no SHA-256: {line}"
        assert len(wheel_hash) == 64
        assert all(character in "0123456789abcdef" for character in wheel_hash)
        requirement = Requirement(requirement_text)
        versions = list(requirement.specifier)
        assert len(versions) == 1
        assert versions[0].operator == "=="
        locked[canonicalize_name(requirement.name)] = versions[0].version

    for declaration in pyproject["project"]["dependencies"]:
        direct = Requirement(declaration)
        name = canonicalize_name(direct.name)
        assert name in locked, f"{direct.name} is missing from requirements.lock"
        assert direct.specifier.contains(
            locked[name], prereleases=True
        ), f"locked {direct.name} version violates {direct.specifier}"
