from __future__ import annotations

from pathlib import Path

import pytest
import yaml

from orchestralab import __version__
from orchestralab.cli import main

ROOT = Path(__file__).resolve().parent.parent


def test_version(capsys: pytest.CaptureFixture[str]) -> None:
    with pytest.raises(SystemExit):
        main(["--version"])
    assert capsys.readouterr().out.strip() == f"orchestra-lab {__version__}"


def test_lint_passes_on_the_repo(capsys: pytest.CaptureFixture[str]) -> None:
    assert main(["lint", "--root", str(ROOT)]) == 0
    assert "follow the rules" in capsys.readouterr().out


def test_k8s_secret(capsys: pytest.CaptureFixture[str]) -> None:
    assert main(["k8s-secret", "--namespace", "other"]) == 0
    secret = yaml.safe_load(capsys.readouterr().out)
    assert secret["metadata"]["namespace"] == "other" and set(secret["stringData"]) == {"user", "password", "rpcauth"}


def test_bootstrap_failure_is_exit_1(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    monkeypatch.setenv("ORCHESTRA_BITCOIN_COOKIE", str(tmp_path / "missing"))
    assert main(["bootstrap", "--state", str(tmp_path), "--timeout", "0"]) == 1
    assert "gave up waiting for the Bitcoin Core cookie" in capsys.readouterr().err


def test_indexer_only(tmp_path: Path) -> None:
    assert main(["bootstrap", "--indexer-only", "--state", str(tmp_path)]) == 0
    assert (tmp_path / "indexer.json").is_file()


def test_demo_against_nothing_fails_cleanly(tmp_path: Path, capsys: pytest.CaptureFixture[str]) -> None:
    code = main(
        [
            "demo",
            "--mesh",
            "http://127.0.0.1:9",
            "--indexer",
            "http://127.0.0.1:9",
            "--timeout",
            "0",
            "--json",
            str(tmp_path / "o.json"),
        ]
    )
    assert code == 1
    assert '"ok": false' in (tmp_path / "o.json").read_text()
    assert "0/12 checks passed" in capsys.readouterr().out
