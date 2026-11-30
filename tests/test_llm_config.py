from pathlib import Path

from app.core.settings import load_settings


def test_settings_reads_llm_toml_config(tmp_path: Path, monkeypatch) -> None:
    path = tmp_path / "llm.toml"
    path.write_text(
        '[llm]\nprovider = "deepseek"\n'
        'api_key = "file-key"\n'
        'base_url = "https://api.deepseek.com"\n'
        'model = "deepseek-reasoner"\n',
        encoding="utf-8",
    )
    monkeypatch.setenv("LLM_CONFIG_PATH", str(path))
    monkeypatch.delenv("DEEPSEEK_API_KEY", raising=False)
    monkeypatch.delenv("DEEPSEEK_BASE_URL", raising=False)
    monkeypatch.delenv("DEEPSEEK_MODEL", raising=False)

    settings = load_settings()

    assert settings.deepseek_api_key == "file-key"
    assert settings.deepseek_base_url == "https://api.deepseek.com"
    assert settings.deepseek_model == "deepseek-reasoner"


def test_environment_overrides_llm_file(tmp_path: Path, monkeypatch) -> None:
    path = tmp_path / "llm.toml"
    path.write_text('[llm]\napi_key = "file-key"\nmodel = "file-model"\n', encoding="utf-8")
    monkeypatch.setenv("LLM_CONFIG_PATH", str(path))
    monkeypatch.setenv("DEEPSEEK_API_KEY", "env-key")
    monkeypatch.delenv("DEEPSEEK_MODEL", raising=False)

    settings = load_settings()

    assert settings.deepseek_api_key == "env-key"
    assert settings.deepseek_model == "file-model"
