"""Tests for the notice about a downloaded NCT document that differs from the reviewed one."""

from __future__ import annotations

import hashlib
from pathlib import Path
from typing import Any

import pytest

from zoa_ref import nct_routes
from zoa_ref.commands import do_xfer_lookup
from zoa_ref.nct_routes import XferQuery

REVIEWED_SOP = b"reviewed SOP"
REVIEWED_LOA = b"reviewed LOA"
NEWER = b"a newer copy"
SOP_ID = "11111111-1111-1111-1111-111111111111"
LOA_ID = "22222222-2222-2222-2222-222222222222"
SOP_LINE = (
    "Your downloaded NCT SOP differs from the one this data was reviewed from "
    "(9.9, 01JAN2000). Check the answer against it."
)
LOA_LINE = (
    "Your downloaded NCT-ZOA LOA differs from the one this data was reviewed from "
    "(CHG99, 02FEB2000). Check the answer against it."
)
FLOWS = "SFOW SMFS RNOS"


def _stamp(version: str, date: str, file: str, pdf: bytes) -> dict[str, str]:
    digest = hashlib.sha256(pdf).hexdigest()
    return {"version": version, "date": date, "file": file, "sha256": digest}


@pytest.fixture(autouse=True)
def reviewed_from(monkeypatch: pytest.MonkeyPatch) -> None:
    """Give the route data a source stamp whose PDFs the test can write."""
    data: dict[str, Any] = {
        **nct_routes.load_data(),
        "source": {
            "sop": _stamp("9.9", "01JAN2000", SOP_ID, REVIEWED_SOP),
            "loa": _stamp("CHG99", "02FEB2000", LOA_ID, REVIEWED_LOA),
        },
    }
    monkeypatch.setattr("zoa_ref.nct_routes.load_data", lambda: data)


def _download(pdfs: Path, folder: str, file_id: str, pdf: bytes) -> None:
    path = pdfs / folder / f"{file_id}.pdf"
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_bytes(pdf)


def _notices(capsys: pytest.CaptureFixture[str], sector: str = "morgan") -> list[str]:
    do_xfer_lookup(XferQuery(sector, "SFO", "J", False, False), FLOWS)
    return capsys.readouterr().err.splitlines()


def test_no_pdfs_folder_is_silent(
    nct_pdfs_dir: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    assert not nct_pdfs_dir.exists()
    assert _notices(capsys) == []


def test_same_hash_is_silent(
    nct_pdfs_dir: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    _download(nct_pdfs_dir, "2612", SOP_ID, REVIEWED_SOP)
    _download(nct_pdfs_dir, "2612", LOA_ID, REVIEWED_LOA)
    assert _notices(capsys) == []


def test_newest_differs_warns_after_the_flow_notices_and_leaves_stdout(
    nct_pdfs_dir: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    query = XferQuery("morgan", "SFO", "J", False, False)
    assert do_xfer_lookup(query, None)
    before = capsys.readouterr()
    _download(nct_pdfs_dir, "2612", SOP_ID, NEWER)

    assert do_xfer_lookup(query, None)
    after = capsys.readouterr()

    assert before.err
    assert after.err == f"{before.err}{SOP_LINE}\n"
    assert after.out == before.out


@pytest.mark.parametrize(
    ("older", "newest", "expected"),
    [(NEWER, REVIEWED_SOP, []), (REVIEWED_SOP, NEWER, [SOP_LINE])],
    ids=["only-the-older-differs", "only-the-newest-differs"],
)
def test_only_the_newest_copy_counts(
    nct_pdfs_dir: Path,
    capsys: pytest.CaptureFixture[str],
    older: bytes,
    newest: bytes,
    expected: list[str],
) -> None:
    _download(nct_pdfs_dir, "2611", SOP_ID, older)
    _download(nct_pdfs_dir, "2612", SOP_ID, newest)
    assert _notices(capsys) == expected


def test_only_the_loa_differs(
    nct_pdfs_dir: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    _download(nct_pdfs_dir, "2612", SOP_ID, REVIEWED_SOP)
    _download(nct_pdfs_dir, "2612", LOA_ID, NEWER)
    assert _notices(capsys) == [LOA_LINE]


def test_both_differ_names_the_sop_first(
    nct_pdfs_dir: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    _download(nct_pdfs_dir, "2612", LOA_ID, NEWER)
    _download(nct_pdfs_dir, "2611", SOP_ID, NEWER)
    assert _notices(capsys) == [SOP_LINE, LOA_LINE]


def test_a_folder_that_is_not_a_cycle_is_ignored(
    nct_pdfs_dir: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    _download(nct_pdfs_dir, "2612", SOP_ID, REVIEWED_SOP)
    _download(nct_pdfs_dir, "current", SOP_ID, NEWER)
    assert _notices(capsys) == []


def test_an_unreadable_copy_is_silent(
    nct_pdfs_dir: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    _download(nct_pdfs_dir, "2611", SOP_ID, NEWER)
    (nct_pdfs_dir / "2612" / f"{SOP_ID}.pdf").mkdir(parents=True)
    assert _notices(capsys) == []


def test_an_empty_copy_is_silent(
    nct_pdfs_dir: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    _download(nct_pdfs_dir, "2611", SOP_ID, REVIEWED_SOP)
    _download(nct_pdfs_dir, "2612", SOP_ID, b"")
    assert _notices(capsys) == []


def test_unknown_sector_prints_its_error_and_no_notice(
    nct_pdfs_dir: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    _download(nct_pdfs_dir, "2612", SOP_ID, NEWER)
    lines = _notices(capsys, sector="nowhere")
    assert lines
    assert SOP_LINE not in lines


def test_interactive_xfer_gives_the_same_notice(
    nct_pdfs_dir: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    from zoa_ref.interactive import _handle_xfer_interactive

    _download(nct_pdfs_dir, "2612", SOP_ID, NEWER)
    _handle_xfer_interactive("morgan SFO J -f SFOW,SMFS,RNOS")
    assert capsys.readouterr().err.splitlines() == [SOP_LINE]
