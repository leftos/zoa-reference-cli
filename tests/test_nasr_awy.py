"""Tests for NASR AWY.txt record parsing.

NASR duplicates airway designators between CONUS and Alaska/Hawaii (e.g. V334
exists in both California and Alaska). The records are distinguished by a
one-char airway type at column 10 (blank = CONUS, "A" = Alaska, "H" = Hawaii).
Parsers must keep these separate or the fixes/restrictions merge.

Fixture lines are verbatim records from AWY.txt: the 2608 cycle, and the 2613 cycle for the
two-MEA, GNSS, border, DME, crossing, MAA, signal gap, MRA and remark records.
"""

import pytest

from zoa_ref.nasr import (
    Crossing,
    DirectedAltitude,
    _parse_awy1_record,
    _parse_awy2_record,
    _parse_awy2_sequence,
    _parse_awy_lines,
)

CONUS_AWY1 = "AWY1V334     1007/09/2026                   000.00000.00008.85188.93015.2505000             BND 17500         03000S BND         BND  NN  16EZOASUNOL*CA                         V334 *OAKEY*CA                                            BND V334 *OAKEY*CA                                                N     0000001"
ALASKA_AWY1 = "AWY1V334 A   1007/09/2026                   000.00000.00016.76198.23011.3707000             BND 175002000            BND         BND  NN     ZANWALUS*AK                         V334 A*CLAMS*AK                         02000             BND                                                           BND N     0000001"
CONUS_AWY2 = "AWY2V334     10SAN JOSE                      VOR/DME                           CA  37-22-28.964N 121-56-40.807W     SJC V334 *SJC*D                                                                                                                                                                                0000002"
ALASKA_AWY2 = "AWY2V334 A   10AUGEY                         REP-PT             FIX            AKPA59-28-10.96N  152-53-19.4W           V334 A*AUGEY*AK                                                                                                                                                                            0000002"
TWO_WAY_AWY1 = "AWY1V1      16012/24/2026                   000.00000.00054.80233.52015.5202100NE BND05000SW BND17500                BND         BND  NN     ZJXPLANN*SC                         V1   *CRE*C                             02100             BND                                                           BND N      0000001"
BORDER_AWY1 = "AWY1V21     77012/24/2026                   000.00000.00                                    BND                      BND         BND  NN        YQL*D                            V21  *YQL*D                                               BND                                                           BND N     N0000001"
BORDER_AWY2 = "AWY2V21     770U.S. CANADIAN BORDER                                                                                     V21  *U.S. CANADIAN BORDER                                                                                                                                                                  0000002"
GNSS_AWY1 = "AWY1T257     2012/24/2026                   000.00000.00300.85119.97066.04                  BND 17500                BND         BND  NN  14EZLAMQO*C                            T257 *MQO*C                             07300             BND                                                           BND Y      0000001"
TWO_WAY_GNSS_AWY1 = "AWY1T252 A   3012/24/2026                   000.00000.00042.47229.78013.00                  BND 17500                BND         BND  NN  09EZANPERCI*AK                         T252 A*PERCI*AK                         03000SW BND03500NE BND                                                          BND Y      0000001"
BOTH_AWY1 = "AWY1V1      11012/24/2026                   000.00000.00054.80233.52010.0005000             BND 17500      046       BND         BND  NN  05WZJXCARNO*SC                         V1   *KIMMY*SC                          02000             BND                                                           BND N      0000001"
V_GNSS_AWY1 = "AWY1V3       1012/24/2026                   000.00000.00082.00262.51024.00                  BND 17500         14500W BND         BND  NN  01EZMABIPIN*FL                         V3   *BIPIN*FL                          15000             BND V3   *BIPIN*FL                                            BND N      0000001"
DME_AWY1 = "AWY1Q1       1012/24/2026                   000.00000.00335.36154.95061.91                  BND 45000                BND         BND  NN  17EZOAETCHY*CA                         Q1   *ETCHY*CA                          18000             BND                                         24000             BND Y      0000001"
CROSSING_AWY1 = "AWY1V244     1012/24/2026                   000.00000.00060.01240.30012.8604000             BND 17500         04700NE BND        BND  NN  17EZOASALAD*CA                         V244 *SALAD*CA                                            BND V244 *SALAD*CA                                                N      0000001"
TWO_CROSSINGS_AWY1 = "AWY1V33      7012/24/2026                   000.00000.00337.23156.93024.2907000             BND 17500         03600NW BND 04600SE BND NN     ZNYHAR*C                            V33  *HAR*C                             05000             BND V33  *HAR*C                                               BND N      0000001"
LOW_MAA_AWY1 = "AWY1J6      23012/24/2026                   000.00000.00065.08248.07034.0218000             BND 32000      024       BND         BND  NN  07WZDCHYPER*MD                         J6   *LRP*D                                               BND                                                           BND N      0000001"
GAP_AWY1 = "AWY1J2      11012/24/2026                   000.00000.00080.82263.27037.0225000             BND 45000                BND         BND  YN  12EZABOLIIN*AZ                         J2   *ELP*C                                               BND                                                               N      0000001"
UNNAMED_CROSSING_AWY1 = "AWY1T291    16012/24/2026                   000.00000.00026.99207.30012.11                  BND 17500         03800NE BND        BND  NN     ZNYSEG*D                            T291 *SEG*D                             03300             BND                                                           BND N      0000001"
MRA_AWY2 = "AWY2J6      370ACOVE                         REP-PT             FIX            NYK642-14-05.22N  074-01-54.59W 8000     J6   *ACOVE*NY                                                                                                                                                                              0000002"
V184_AWY1 = "AWY1V184     1012/24/2026                   000.00000.00140.81321.41021.4204900             BND 17500      02103600NW BND        BND  NN  10WZNYRASHE*PA                         V184 *HAR*C                                               BND V184 *HAR*C                                                   N      0000001"
V184_AWY2 = "AWY2V184     10PHILIPSBURG                   VORTAC                            PA  40-54-58.532N 077-59-33.781W     PSB V184 *PSB*C                                                                                                                                                                                 0000002"
V184_REMARK = "AWY4V184     104800 MCA PHILIPSBURG, PA VORTAC, SE BND                                                                                                                                                                                                                                                              0000004"
V24H_AWY1 = "AWY1V24  H   1012/24/2026                   000.00000.00063.49243.69031.9509000             BND 450007800     05100NE BND        BND  NN  11EZHNOGG*C                            V24  H*OGG*C                                              BND V24  H*LNY*C                                                  N      0000001"
V24H_AWY2 = "AWY2V24  H   10LANAI                         VORTAC                            HI  20-45-52.214N 156-58-08.04W      LNY V24  H*LNY*C                                                                                                                                                                                0000002"
V24H_MAUI_AWY2 = "AWY2V24  H   20MAUI                          VORTAC                            HI  20-54-23.3N   156-25-15.425W     OGG V24  H*OGG*C                                                                                                                                                                                0000002"
V24H_REMARK = "AWY4V24  H   106700 - MCA MAUI, HI VORTAC , SW BND                                                                                                                                                                                                                                                                  0000003"
V465_AWY1 = "AWY1V465     7012/24/2026                   000.00000.00024.07209.24039.2011500             BND 17500      063       BND         BND  NN  17EZLCLUNDI*ID                         V465 *LUNDI*ID                                            BND                                                               N      0000001"
V465_REMARK = "AWY5V465     70MEA GAP AT COP                                                                                                                                                                                                                                                                                       0000004"
UNRELATED_REMARK = "AWY4J15      60WINK R-311 UNUSABLE, USE CHISUM R-129                                                                                                                                                                                                                                                                0000003"


def test_awy2_conus_record():
    airway, fix = _parse_awy2_record(CONUS_AWY2)
    assert airway == "V334"
    assert fix.identifier == "SJC"
    assert fix.sequence == 10
    assert round(fix.latitude, 2) == 37.37
    assert round(fix.longitude, 2) == -121.94


def test_awy2_alaska_record_keyed_separately():
    airway, fix = _parse_awy2_record(ALASKA_AWY2)
    assert airway == "V334A"
    assert fix.identifier == "AUGEY"
    assert fix.sequence == 10


def test_awy1_conus_record():
    airway, restriction = _parse_awy1_record(CONUS_AWY1)
    assert airway == "V334"
    assert restriction.sequence == 10
    assert restriction.mea == 5000


def test_awy1_alaska_record_keyed_separately():
    airway, restriction = _parse_awy1_record(ALASKA_AWY1)
    assert airway == "V334A"
    assert restriction.sequence == 10
    assert restriction.mea == 7000
    assert restriction.moca == 2000


def test_awy1_two_mea_record_keeps_both_directions():
    _, restriction = _parse_awy1_record(TWO_WAY_AWY1)
    assert (restriction.mea, restriction.mea_direction) == (2100, "NE")
    assert (restriction.mea_opposite, restriction.mea_opposite_direction) == (
        5000,
        "SW",
    )


def test_awy1_single_mea_record_has_no_direction():
    _, restriction = _parse_awy1_record(CONUS_AWY1)
    assert restriction.mea_direction is None


def test_border_point_without_values_keeps_its_sequence_number():
    assert _parse_awy1_record(BORDER_AWY1) is None
    assert _parse_awy2_record(BORDER_AWY2) is None
    assert _parse_awy2_sequence(BORDER_AWY2) == ("V21", 770)


@pytest.mark.parametrize(
    ("line", "altitudes", "directions", "is_gnss"),
    [
        (GNSS_AWY1, (7300, None), (None, None), True),
        (TWO_WAY_GNSS_AWY1, (3000, 3500), ("SW", "NE"), True),
        (BOTH_AWY1, (5000, None), (None, None), False),
        (V_GNSS_AWY1, (15000, None), (None, None), True),
    ],
    ids=["t-route", "two-way", "v-route-with-both", "v-route-gnss-only"],
)
def test_awy1_takes_the_conventional_mea_before_the_gnss_one(
    line, altitudes, directions, is_gnss
):
    _, restriction = _parse_awy1_record(line)
    assert (restriction.mea, restriction.mea_opposite) == altitudes
    assert (
        restriction.mea_direction,
        restriction.mea_opposite_direction,
    ) == directions
    assert restriction.is_gnss is is_gnss


def test_awy1_keeps_the_gnss_mea_beside_a_conventional_one():
    _, restriction = _parse_awy1_record(BOTH_AWY1)
    assert restriction.mea == 5000
    assert restriction.gnss_beside == DirectedAltitude(2000, None, None, None)


@pytest.mark.parametrize("line", [V_GNSS_AWY1, CONUS_AWY1], ids=["gnss-only", "none"])
def test_awy1_has_no_gnss_mea_beside(line):
    _, restriction = _parse_awy1_record(line)
    assert restriction.gnss_beside is None


def test_awy1_dme_mea():
    _, restriction = _parse_awy1_record(DME_AWY1)
    assert (restriction.mea, restriction.is_gnss) == (18000, True)
    assert restriction.dme == DirectedAltitude(24000, None, None, None)


def test_awy1_without_a_dme_mea():
    _, restriction = _parse_awy1_record(CONUS_AWY1)
    assert restriction.dme is None


def test_awy1_both_values_of_each_extra_mea():
    """No record of the cycle has these, so the fields are filled in a real one."""
    line = BOTH_AWY1[:217] + "02000NE BND03000SW BND" + BOTH_AWY1[239:279]
    line += "09000N BND 08000S BND "
    _, restriction = _parse_awy1_record(line)
    assert restriction.gnss_beside == DirectedAltitude(2000, "NE", 3000, "SW")
    assert restriction.dme == DirectedAltitude(9000, "N", 8000, "S")


@pytest.mark.parametrize(
    ("line", "crossings"),
    [
        (CROSSING_AWY1, (Crossing(4700, "NE", "SALAD"),)),
        (
            TWO_CROSSINGS_AWY1,
            (Crossing(3600, "NW", "HAR"), Crossing(4600, "SE", "HAR")),
        ),
        (UNNAMED_CROSSING_AWY1, (Crossing(3800, "NE", None),)),
        (GNSS_AWY1, ()),
    ],
    ids=["one", "two", "no-fix-named", "none"],
)
def test_awy1_crossings(line, crossings):
    _, restriction = _parse_awy1_record(line)
    assert restriction.crossings == crossings


def test_awy1_with_only_a_crossing_is_kept():
    line = CROSSING_AWY1[:74] + " " * 5 + CROSSING_AWY1[79:]
    _, restriction = _parse_awy1_record(line)
    assert (restriction.mea, restriction.moca) == (None, None)
    assert restriction.crossings == (Crossing(4700, "NE", "SALAD"),)


@pytest.mark.parametrize(("line", "maa"), [(LOW_MAA_AWY1, 32000), (CONUS_AWY1, 17500)])
def test_awy1_maa_is_kept_as_printed(line, maa):
    _, restriction = _parse_awy1_record(line)
    assert restriction.maa == maa


@pytest.mark.parametrize(("line", "gap"), [(GAP_AWY1, True), (CONUS_AWY1, False)])
def test_awy1_signal_gap(line, gap):
    _, restriction = _parse_awy1_record(line)
    assert restriction.signal_gap is gap


@pytest.mark.parametrize(("line", "mra"), [(MRA_AWY2, 8000), (CONUS_AWY2, None)])
def test_awy2_mra(line, mra):
    _, fix = _parse_awy2_record(line)
    assert fix.mra == mra


V184_PRINTED = Crossing(3600, "NW", "HAR")
V184_REMARKED = Crossing(4800, "SE", "PSB")
V24H_PRINTED = Crossing(5100, "NE", "LNY")


def test_mca_remark_names_its_fix_by_the_facility_name(caplog):
    data = _parse_awy_lines([V184_AWY1, V184_AWY2, V184_REMARK])

    assert data.restrictions["V184"][10].crossings == (V184_PRINTED, V184_REMARKED)
    assert caplog.text == ""


def test_mca_remark_with_a_dash_and_a_spaced_comma():
    lines = [V24H_AWY1, V24H_AWY2, V24H_REMARK, V24H_MAUI_AWY2]

    crossings = _parse_awy_lines(lines).restrictions["V24H"][10].crossings

    assert crossings == (V24H_PRINTED, Crossing(6700, "SW", "OGG"))


def test_mca_remark_naming_no_point_of_the_airway_has_no_fix():
    data = _parse_awy_lines([V24H_AWY1, V24H_AWY2, V24H_REMARK])

    crossings = data.restrictions["V24H"][10].crossings
    assert crossings == (V24H_PRINTED, Crossing(6700, "SW", None))


def test_mea_gap_remark_sets_the_signal_gap(caplog):
    assert _parse_awy1_record(V465_AWY1)[1].signal_gap is False

    data = _parse_awy_lines([V465_AWY1, V465_REMARK])

    assert data.restrictions["V465"][70].signal_gap is True
    assert caplog.text == ""


def test_remarks_before_their_records_apply():
    data = _parse_awy_lines([V184_REMARK, V184_AWY2, V184_AWY1, V465_REMARK, V465_AWY1])

    assert V184_REMARKED in data.restrictions["V184"][10].crossings
    assert data.restrictions["V465"][70].signal_gap is True


def test_mca_remark_that_cannot_be_read_is_logged(caplog):
    remark = V184_REMARK.replace("SE BND", "SOUTH ")

    data = _parse_awy_lines([V184_AWY1, V184_AWY2, remark])

    assert data.restrictions["V184"][10].crossings == (V184_PRINTED,)
    assert "V184" in caplog.text
    assert "10" in caplog.text
    assert "4800 MCA PHILIPSBURG, PA VORTAC, SOUTH" in caplog.text


@pytest.mark.parametrize(
    ("remark", "airway", "sequence", "text"),
    [
        (V184_REMARK, "V184", "10", "4800 MCA PHILIPSBURG, PA VORTAC, SE BND"),
        (V465_REMARK, "V465", "70", "MEA GAP AT COP"),
    ],
)
def test_remark_without_a_restriction_is_logged(caplog, remark, airway, sequence, text):
    data = _parse_awy_lines([remark])

    assert data.restrictions == {}
    assert all(part in caplog.text for part in (airway, sequence, text))


def test_other_remarks_are_ignored_without_a_warning(caplog):
    assert _parse_awy_lines([UNRELATED_REMARK]).restrictions == {}
    assert caplog.text == ""
