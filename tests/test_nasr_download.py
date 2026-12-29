"""Tests for downloading a NASR file when the connection or the disk fails."""

import http.client
import io
import logging
import os
import urllib.error
import zipfile
from pathlib import Path

import pytest
from click.testing import CliRunner

from tests.test_nasr_awy import CONUS_AWY1, CONUS_AWY2
from zoa_ref import nasr
from zoa_ref.cli import main

URL = "https://example.invalid/AWY.zip"
CONTENT = b"AWY1 first line\r\nAWY1 second line\n"


class FakeResponse:
    def __init__(self, body: bytes | Exception):
        self.body = body

    def __enter__(self):
        return self

    def __exit__(self, *exc_info):
        return False

    def read(self) -> bytes:
        if isinstance(self.body, Exception):
            raise self.body
        return self.body


def _zip(
    name: str, content: bytes = CONTENT, method: int = zipfile.ZIP_STORED
) -> bytes:
    buffer = io.BytesIO()
    with zipfile.ZipFile(buffer, "w", method) as zf:
        zf.writestr(name, content)
    return buffer.getvalue()


def _corrupted_member() -> bytes:
    """A deflated zip whose directory is whole and whose member data is not."""
    data = bytearray(_zip("AWY.txt", method=zipfile.ZIP_DEFLATED))
    # The first compressed byte follows the 30-byte local header and the name;
    # 0xFF names a block type that deflate does not have.
    data[30 + len("AWY.txt")] = 0xFF
    return bytes(data)


def _truncated_member() -> bytes:
    """A zip that lost half its member data, its directory moved up to match."""
    data = bytearray(_zip("AWY.txt"))
    start = 30 + len("AWY.txt")
    del data[start : start + len(CONTENT) // 2]
    end = data.index(b"PK\x05\x06")
    data[end + 16 : end + 20] = data.index(b"PK\x01\x02").to_bytes(4, "little")
    return bytes(data)


def _nav_line(ident: str, name: str) -> str:
    line = [" "] * 805
    for start, value in (
        (0, "NAV1"),
        (4, ident),
        (8, "VORTAC"),
        (42, name),
        (371, "37-43-33.240N"),
        (396, "122-13-24.900W"),
    ):
        line[start : start + len(value)] = value
    return "".join(line) + "\n"


@pytest.fixture
def empty_cache(monkeypatch, tmp_path):
    """Point NASR at an empty cache folder, with nothing loaded yet."""
    monkeypatch.setattr(nasr, "get_nasr_cache_path", lambda: tmp_path)
    nasr.clear_nasr_cache()
    yield tmp_path
    nasr.clear_nasr_cache()


@pytest.fixture
def serve(monkeypatch):
    """Answer every urlopen call with the given body, or raise it from read()."""

    def install(body: bytes | Exception):
        monkeypatch.setattr(
            nasr.urllib.request, "urlopen", lambda *a, **k: FakeResponse(body)
        )

    return install


@pytest.mark.parametrize(
    "body",
    [
        http.client.IncompleteRead(b""),
        ConnectionResetError("reset"),
        urllib.error.URLError("no route"),
        b"not a zip",
    ],
)
def test_failed_download_returns_false(serve, tmp_path, capsys, body):
    serve(body)

    assert nasr._download_nasr_file(URL, tmp_path / "AWY.txt") is False

    assert f"Failed to download {URL}" in capsys.readouterr().out
    assert list(tmp_path.iterdir()) == []


def test_zip_without_the_txt_returns_false(serve, tmp_path, capsys):
    serve(_zip("OTHER.dat"))

    assert nasr._download_nasr_file(URL, tmp_path / "AWY.txt") is False

    assert f"AWY.txt not found in {URL}" in capsys.readouterr().out
    assert list(tmp_path.iterdir()) == []


def test_failed_write_leaves_no_file(serve, monkeypatch, tmp_path, capsys):
    write_bytes = Path.write_bytes

    def cut_short(path: Path, data: bytes):
        write_bytes(path, data[:4])
        raise OSError("disk full")

    serve(_zip("AWY.txt"))
    monkeypatch.setattr(Path, "write_bytes", cut_short)

    assert nasr._download_nasr_file(URL, tmp_path / "AWY.txt") is False

    assert f"Failed to download {URL}" in capsys.readouterr().out
    assert list(tmp_path.iterdir()) == []


def test_download_writes_the_exact_bytes(serve, tmp_path):
    serve(_zip("AWY.txt"))

    assert nasr._download_nasr_file(URL, tmp_path / "AWY.txt") is True

    assert (tmp_path / "AWY.txt").read_bytes() == CONTENT
    assert [path.name for path in tmp_path.iterdir()] == ["AWY.txt"]


def test_mea_command_survives_a_dropped_download(serve, monkeypatch, tmp_path):
    monkeypatch.setattr(nasr, "get_nasr_cache_path", lambda: tmp_path)
    serve(http.client.IncompleteRead(b""))

    result = CliRunner().invoke(main, ["mea", "V25"])

    assert result.exception is None
    assert "Failed to download NASR data from FAA." in result.output


@pytest.mark.parametrize(
    "body", [_corrupted_member(), _truncated_member()], ids=["corrupted", "truncated"]
)
def test_damaged_member_returns_false(serve, tmp_path, capsys, body):
    serve(body)

    assert nasr._download_nasr_file(URL, tmp_path / "AWY.txt") is False

    assert f"Failed to download {URL}" in capsys.readouterr().out
    assert list(tmp_path.iterdir()) == []


def test_member_that_ends_early_returns_false(serve, monkeypatch, tmp_path):
    def end_early(*args):
        raise EOFError

    serve(_zip("AWY.txt"))
    monkeypatch.setattr(zipfile.ZipExtFile, "read", end_early)

    assert nasr._download_nasr_file(URL, tmp_path / "AWY.txt") is False
    assert list(tmp_path.iterdir()) == []


@pytest.mark.parametrize("present", [True, False])
def test_replace_refused(serve, monkeypatch, tmp_path, present):
    def refuse(source, target):
        raise PermissionError("in use")

    dest_file = tmp_path / "AWY.txt"
    if present:
        dest_file.write_bytes(CONTENT)
    serve(_zip("AWY.txt"))
    monkeypatch.setattr(os, "replace", refuse)

    assert nasr._download_nasr_file(URL, dest_file) is present

    assert list(tmp_path.iterdir()) == ([dest_file] if present else [])


@pytest.mark.parametrize(
    "body",
    [http.client.IncompleteRead(b""), _zip("OTHER.dat")],
    ids=["dropped", "no-txt"],
)
def test_quiet_failure_is_logged(serve, tmp_path, caplog, capsys, body):
    serve(body)

    with caplog.at_level(logging.WARNING, logger=nasr.__name__):
        nasr._download_nasr_file(URL, tmp_path / "AWY.txt", quiet=True)

    [record] = caplog.records
    assert URL in record.getMessage()
    if isinstance(body, Exception):
        assert str(body) in record.getMessage()
    assert capsys.readouterr().out == ""


def test_navaid_is_found_after_a_later_download(serve, empty_cache):
    serve(http.client.IncompleteRead(b""))
    assert nasr.get_navaid_identifier("TESTNAME") is None

    serve(_zip("NAV.txt", _nav_line("TST", "TESTNAME").encode("latin-1")))
    assert nasr.ensure_nasr_data(["NAV"], quiet=True) == empty_cache

    assert nasr.get_navaid_identifier("TESTNAME") == "TST"


def test_airway_is_found_after_a_later_download(serve, empty_cache):
    serve(http.client.IncompleteRead(b""))
    assert nasr.load_airway_data().airways == {}

    serve(_zip("AWY.txt", f"{CONUS_AWY1}\n{CONUS_AWY2}\n".encode("latin-1")))
    assert nasr.ensure_nasr_data(["AWY"], quiet=True) == empty_cache

    assert "V334" in nasr.load_airway_data().airways
