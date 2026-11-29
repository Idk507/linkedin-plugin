"""The review screen, terminal requirement and first-run concurrency."""

import subprocess
import sys
import unicodedata
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from threading import Barrier

import pytest

from linkedin_mcp import approval_cli, approvals, drafts

ROOT = Path(__file__).resolve().parents[1]


def review(monkeypatch, approval_id: str, answer) -> int:
    monkeypatch.setattr("sys.argv", ["approval_cli", "--", approval_id])
    monkeypatch.setattr(approval_cli, "_interactive", lambda: True)
    monkeypatch.setattr("builtins.input", answer)
    return approval_cli.main()


def pending(content: str) -> str:
    return approvals.create_approval(drafts.create_draft(content)["id"])["id"]


def test_hidden_characters_cannot_disguise_the_review(monkeypatch, capsys):
    approval_id = pending("Real text\x1b[2J\x1b[H\u202eesrever\roverwritten \U0001f680")

    review(monkeypatch, approval_id, lambda _: "no")
    output = capsys.readouterr().out

    assert not {"\x1b", "\u202e", "\r"} & set(output.replace("\r\n", "\n"))
    assert "<U+001B>" in output and "<U+202E>" in output and "<U+000D>" in output
    assert "WARNING" in output and "\U0001f680" in output


def test_ordinary_text_has_no_warning(monkeypatch, capsys):
    approval_id = pending("Line one\r\nLine two")

    assert review(monkeypatch, approval_id, lambda _: "APPROVE") == 0
    assert "WARNING" not in capsys.readouterr().out


@pytest.mark.parametrize("interrupt", [EOFError, KeyboardInterrupt])
def test_closed_input_records_no_decision(monkeypatch, capsys, interrupt):
    approval_id = pending("Undecided")

    def stop(_):
        raise interrupt

    assert review(monkeypatch, approval_id, stop) == 1
    assert approvals.get_approval(approval_id)["status"] == "PENDING"


def test_piped_input_cannot_decide():
    """A real subprocess with redirected input is refused and changes nothing."""
    approval_id = pending("Piped")

    result = subprocess.run(
        [sys.executable, "-m", "linkedin_mcp.approval_cli", "--", approval_id],
        input="APPROVE\n", capture_output=True, text=True, cwd=ROOT / "src", timeout=60,
    )

    assert result.returncode == 2 and "Nothing was decided" in result.stderr
    assert approvals.get_approval(approval_id)["status"] == "PENDING"


def test_concurrent_first_use_does_not_lock(monkeypatch, tmp_path):
    for attempt in range(5):
        monkeypatch.setenv("LINKEDIN_DRAFT_DB", str(tmp_path / f"{attempt}.db"))
        barrier = Barrier(16)

        def create(number: int, barrier: Barrier = barrier) -> None:
            barrier.wait()
            drafts.create_draft(f"Draft {number}")

        with ThreadPoolExecutor(16) as pool:
            list(pool.map(create, range(16)))

        assert len(drafts.list_drafts(100)) == 16


def test_source_files_contain_no_invisible_characters():
    """Source that hides characters could read differently from what it runs."""
    for path in [*ROOT.glob("src/**/*.py"), *ROOT.glob("tests/*.py"), *ROOT.glob("scripts/**/*.py")]:
        text = path.read_text(encoding="utf-8")
        found = {f"U+{ord(c):04X}" for c in text
                 if c not in "\n\r\t" and unicodedata.category(c) in {"Cc", "Cf", "Zl", "Zp"}}
        assert not found, (path, found)
