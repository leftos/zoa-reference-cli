"""Tests for the route search output in display.py."""

from zoa_ref.display import display_routes, display_tec_aar_adr_table
from zoa_ref.routes import RealWorldRoute, RouteSearchResult, TecAarAdrRoute


def _empty_result(unread_sections: list[str]) -> RouteSearchResult:
    return RouteSearchResult(
        departure="SFO",
        arrival="LAS",
        tec_aar_adr=[],
        loa_rules=[],
        real_world=[],
        recent_flights=[],
        unread_sections=unread_sections,
    )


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


def test_unread_section_is_reported_instead_of_no_routes(capsys):
    display_routes(_empty_result(["LOA Routes"]))

    captured = capsys.readouterr()
    assert (
        captured.err == 'Couldn\'t read the "LOA Routes" section of the routes page.\n'
    )
    assert "No routes found." not in captured.out


def test_no_routes_and_nothing_unread(capsys):
    display_routes(_empty_result([]))

    captured = capsys.readouterr()
    assert "No routes found." in captured.out
    assert captured.err == ""


def test_unread_flights_are_reported_next_to_the_routes(capsys):
    result = _empty_result(["Individual Flights"])
    result.real_world = [RealWorldRoute(frequency="1", route="GAPP7 OSI", altitude="")]

    display_routes(result, show_flights=True)

    captured = capsys.readouterr()
    assert "GAPP7 OSI" in captured.out
    assert captured.err == (
        'Couldn\'t read the "Individual Flights" section of the routes page.\n'
    )


def test_unread_flights_that_were_not_asked_for_are_not_reported(capsys):
    display_routes(_empty_result(["Individual Flights"]))

    captured = capsys.readouterr()
    assert captured.err == ""
    assert "No routes found." in captured.out
