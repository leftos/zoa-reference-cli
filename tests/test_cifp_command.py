"""The ``cifp`` command: which typed words are the procedure and which a transition."""

from __future__ import annotations

from types import SimpleNamespace

import pytest
from click.testing import CliRunner

from tests.conftest import make_cifp_line
from zoa_ref.cli import main

# Approaches as (id, fix); SIDs and STARs as (subsection, id, type, transition, fix)
APPROACHES = [
    ("I28R", "APILS"),
    ("R28RZ", "APRNZ"),
    ("H28RY", "APRNY"),
    ("I07L", "APSVL"),
    ("I07R", "APSVR"),
    ("H07LY", "APSVY"),
    ("VDM-A", "APVDM"),
]
ROUTES = [
    ("E", "BDEGA4", "2", "", "STARC"),
    ("E", "BDEGA4", "1", "LEGGS", "TRLEG"),
    ("E", "BDEGA4", "1", "MOGEE", "TRMOG"),
    ("E", "CCR2", "2", "", "CCRFX"),
    ("D", "CNDEL5", "5", "", "SIDCM"),
    ("D", "CNDEL5", "6", "SUSEY", "TRSUS"),
    ("D", "CNDEL5", "6", "MOGEE", "TRMOG"),
]


@pytest.fixture(autouse=True)
def _sfo_data(tmp_path, monkeypatch):
    """Serve a fixed CIFP file and navaid index, and fail on any selection prompt."""
    lines = [
        make_cifp_line(procedure_id=proc_id, procedure_type=proc_id[0], fix_id=fix)
        for proc_id, fix in APPROACHES
    ] + [
        make_cifp_line(
            fac_sub_code=subsection,
            procedure_id=proc_id,
            procedure_type=route_type,
            transition_id=transition,
            fix_id=fix,
        )
        for subsection, proc_id, route_type, transition, fix in ROUTES
    ]
    path = tmp_path / "FAACIFP18"
    path.write_text("\n".join(lines) + "\n", encoding="latin-1")
    navaids = {"CONCORD": [SimpleNamespace(ident="CCR")]}

    def no_prompt(count: int) -> None:
        raise AssertionError(f"asked to choose among {count}")

    monkeypatch.setattr("zoa_ref.cifp.ensure_cifp_data", lambda: path)
    monkeypatch.setattr("zoa_ref.nasr._build_navaid_indexes", lambda: ({}, navaids))
    monkeypatch.setattr("zoa_ref.commands.record_airport", lambda airport: None)
    monkeypatch.setattr("zoa_ref.commands.prompt_single_choice", no_prompt)


def run_cifp(typed: str, separate_words: bool) -> str:
    words = typed.split() if separate_words else [typed]
    result = CliRunner().invoke(main, ["cifp", "SFO", *words])
    assert result.exit_code == 0, repr(result.exception)
    return result.output


@pytest.mark.parametrize("separate_words", [False, True])
@pytest.mark.parametrize(
    ("typed", "looked_up", "shown"),
    [
        ("ILS 28R", "ILS 28R", "SFO - I28R"),
        ("RNAV Y 28R", "RNAV Y 28R", "SFO - H28RY"),
        ("RNAV 28R Z", "RNAV 28R Z", "SFO - R28RZ"),
        ("ILS28R", "ILS28R", "SFO - I28R"),
        ("I28R", "I28R", "SFO - I28R"),
        ("CONCORD 2", "CONCORD 2", "SFO - CCR2"),
        ("CONCORD TWO", "CONCORD TWO", "SFO - CCR2"),
    ],
)
def test_whole_name(typed, looked_up, shown, separate_words):
    output = run_cifp(typed, separate_words)

    assert f"Looking up procedure: SFO {looked_up}..." in output
    assert shown in output


@pytest.mark.parametrize("separate_words", [False, True])
@pytest.mark.parametrize(
    ("typed", "procedure", "fix"),
    [
        ("LEGGS BDEGA4", "BDEGA4", "TRLEG"),
        ("BDEGA4 LEGGS", "BDEGA4", "TRLEG"),
        ("CNDEL5 SUSEY", "CNDEL5", "TRSUS"),
        ("LEGGS.BDEGA4", "BDEGA4", "TRLEG"),
        ("CNDEL5.SUSEY", "CNDEL5", "TRSUS"),
    ],
)
def test_name_with_transition(typed, procedure, fix, separate_words):
    output = run_cifp(typed, separate_words)

    assert f"Looking up procedure: SFO {procedure}..." in output
    assert f"SFO - {procedure}" in output
    assert fix in output
    assert "TRMOG" not in output


@pytest.mark.parametrize("separate_words", [False, True])
@pytest.mark.parametrize(
    ("typed", "shown"),
    [
        ("ILS 7L", "SFO - I07L"),
        ("ILS7L", "SFO - I07L"),
        ("ILS 07L", "SFO - I07L"),
        ("RNAV Y 7L", "SFO - H07LY"),
        ("ILS 28R", "SFO - I28R"),
    ],
)
def test_single_digit_runway(typed, shown, separate_words):
    assert shown in run_cifp(typed, separate_words)


def test_single_digit_runway_without_side_lists_both(monkeypatch):
    monkeypatch.setattr("zoa_ref.commands.prompt_single_choice", lambda count: None)

    output = run_cifp("ILS 7", separate_words=False)

    assert "1. I07L" in output
    assert "2. I07R" in output


@pytest.mark.parametrize("separate_words", [False, True])
def test_unknown_runway_is_not_found(separate_words):
    output = run_cifp("ILS 99", separate_words)

    assert "Looking up procedure: SFO ILS 99..." in output
    assert "Procedure 'ILS 99' not found for SFO" in output
    assert "Matched" not in output


@pytest.mark.parametrize(
    ("typed", "header"),
    [
        ("ILS 28R", "SFO - I28R (ILS APPROACH RWY 28R)"),
        ("I28R", "SFO - I28R (ILS APPROACH RWY 28R)"),
        ("RNAV Y 28R", "SFO - H28RY (RNAV (RNP) APPROACH RWY 28R)"),
        ("VDM-A", "SFO - VDM-A (VOR/DME APPROACH)"),
        ("BDEGA4", "SFO - BDEGA4 (STAR)"),
        ("CNDEL5", "SFO - CNDEL5 (SID)"),
    ],
)
def test_header_line(typed, header):
    assert f"  {header}" in run_cifp(typed, separate_words=False).splitlines()
