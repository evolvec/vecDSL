"""Server-side configuration: connections only from the file or the environment, writes only from the flag."""

from __future__ import annotations

from pathlib import Path

import pytest

from vecdsl_mcp.config import ConfigError, load


def write(tmp_path: Path, text: str) -> Path:
    path = tmp_path / "c.toml"
    path.write_text(text, encoding="utf-8")
    return path


def test_defaults_without_anything() -> None:
    config = load(environ={})
    assert (dict(config.connections), config.allow_write, config.row_limit, config.timeout_ms) == ({}, False, 100,
                                                                                                    30000)


def test_file_environment_and_flags(tmp_path: Path) -> None:
    path = write(tmp_path, 'row_limit = 7\ntimeout_ms = 900\n[connections.a]\nurl = "vecdsl:duckdb::memory:"\n'
                           '[connections.b]\nurl = "vecdsl:qdrant:http://localhost:6333"\nread_only = true\n'
                           '[connections.b.options]\napiKeyEnv = "QDRANT_KEY"\n')
    config = load(environ={"VECDSL_MCP_CONFIG": str(path), "VECDSL_MCP_URL": "vecdsl:lancedb:./x"},
                  allow_write=True, timeout_ms=500)
    assert sorted(config.connections) == ["a", "b", "default"]
    assert config.connections["b"].vendor == "qdrant" and config.connections["b"].options == {"apiKeyEnv": "QDRANT_KEY"}
    assert config.row_limit == 7 and config.timeout_ms == 500
    assert config.writable(config.connections["a"]) and not config.writable(config.connections["b"])
    assert config.source == f"{path}, VECDSL_MCP_URL"


def test_writes_only_from_the_flag(tmp_path: Path) -> None:
    path = write(tmp_path, 'allow_write = true\n')
    with pytest.raises(ConfigError, match="only by the command-line flag --allow-write"):
        load(path, environ={})
    config = load(environ={"VECDSL_MCP_URL": "vecdsl:duckdb::memory:", "VECDSL_MCP_ALLOW_WRITE": "1"})
    assert not config.allow_write and not config.writable(config.connections["default"])


@pytest.mark.parametrize("text, message", [
    ('[connections.x]\nurl = "http://localhost"\n', "VDBC URL"),
    ('[connections."1x"]\nurl = "vecdsl:duckdb::memory:"\n', "connection name"),
    ('[connections.x]\nurl = "vecdsl:duckdb::memory:"\npassword = "p"\n', "unknown key"),
    ('row_limit = 0\n', "between 1 and 10000"),
    ('timeout_ms = "fast"\n', "integer"),
    ('[connections.x\n', "not valid TOML"),
])
def test_rejected_files(tmp_path: Path, text: str, message: str) -> None:
    with pytest.raises(ConfigError, match=message):
        load(write(tmp_path, text), environ={})


def test_missing_file(tmp_path: Path) -> None:
    with pytest.raises(ConfigError, match="cannot read"):
        load(tmp_path / "none.toml", environ={})
