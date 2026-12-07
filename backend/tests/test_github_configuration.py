"""Private config writer preserves unrelated secrets without echoing them."""

import importlib.util
from pathlib import Path
import pytest
from dotenv import dotenv_values


def helper():
    path = Path(__file__).resolve().parents[2] / "scripts/configure_github.py"
    spec = importlib.util.spec_from_file_location("configure_github", path)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def test_private_config_atomic_and_unrelated_values_preserved(tmp_path):
    module = helper()
    path = tmp_path / ".env"
    path.write_text(
        "JWT_SECRET='existing-private-value'\nWORKSPACE_NAME='Existing AQ'\n"
    )
    values = {k: "" for k in module.FIELDS}
    values.update(
        GITHUB_ENABLED="false",
        GITHUB_PRIVATE_KEY="synthetic\\nkey",
        GITHUB_TOKEN_KEY="synthetic",
    )
    module.save(path, values)
    parsed = dotenv_values(path, interpolate=False)
    assert (
        parsed["JWT_SECRET"] == "existing-private-value"
        and parsed["WORKSPACE_NAME"] == "Existing AQ"
    )
    assert parsed["GITHUB_PRIVATE_KEY"] == "synthetic\\nkey"
    assert path.stat().st_mode & 0o777 == 0o600
    link = tmp_path / "symlink"
    link.symlink_to(path)
    with pytest.raises(ValueError):
        module.save(link, values)
    before = path.read_text()
    with pytest.raises(ValueError):
        module.save(path, {**values, "GITHUB_CLIENT_SECRET": "bad\nvalue"})
    assert path.read_text() == before
