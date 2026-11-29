"""Tests for the TEC/AAR/ADR table layout in display.py."""

from zoa_ref.display import display_tec_aar_adr_table
from zoa_ref.routes import TecAarAdrRoute


def _route_lines(capsys) -> list[str]:
    out = capsys.readouterr().out.splitlines()
    rule = out.index("-" * 80)
    return [line for line in out[rule + 1 :] if line]


def test_alternate_routes_align_under_route_column(capsys):
    route = TecAarAdrRoute(
        dep_runway="Any",
        arr_runway="Any",
        types="Jet",
        route="[SFOW] +THORN ALWYS CEDES ARCHI+ 150\n[SFOE] +THORN ALWYS ARRTU BERKS+ 150",
    )

    display_tec_aar_adr_table([route])

    lines = _route_lines(capsys)
    assert lines == [
        "Any        Any        Jet        [SFOW] +THORN ALWYS CEDES ARCHI+ 150",
        "                                 [SFOE] +THORN ALWYS ARRTU BERKS+ 150",
    ]


def test_single_route_prints_one_line(capsys):
    route = TecAarAdrRoute(dep_runway="28L", arr_runway="Any", types="Prop", route="+SAC V6 RYMAR CCR+ 080")

    display_tec_aar_adr_table([route])

    assert _route_lines(capsys) == ["28L        Any        Prop       +SAC V6 RYMAR CCR+ 080"]


def test_blank_lines_in_route_are_dropped(capsys):
    route = TecAarAdrRoute(dep_runway="Any", arr_runway="Any", types="Jet", route="A B C\n\n  \nD E F\n")

    display_tec_aar_adr_table([route])

    assert _route_lines(capsys) == [
        "Any        Any        Jet        A B C",
        "                                 D E F",
    ]
