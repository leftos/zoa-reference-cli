"""Tests for downloads and cache writes when the connection or the disk fails."""

import http.client
import io
import logging
import urllib.error
import urllib.request
import zipfile
import zlib
from pathlib import Path

import pytest
from click.testing import CliRunner

from zoa_ref import cache, charts, cifp, metar, nasr, procedures
from zoa_ref.cli import main

PDF = b"%PDF-1.4 first line\r\nsecond line\n"
PDF_URL = "https://example.invalid/d-tpp/2512/00294CNDEL.PDF"
CIFP_CONTENT = b"SUSAP first line\r\nSUSAP second line\n"

DROPPED = [
    http.client.IncompleteRead(b""),
    ConnectionResetError("reset"),
    urllib.error.URLError("no route"),
]
UNREADABLE = [b"{not json", b'["\xff"]']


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


@pytest.fixture(autouse=True)
def cache_dir(monkeypatch, tmp_path):
    """Keep every cache write inside the folder conftest gives the procedure PDFs."""
    folder = tmp_path / "zoa-ref"
    monkeypatch.setattr(cache, "CACHE_DIR", folder)
    return folder


@pytest.fixture
def serve(monkeypatch):
    """Answer every urlopen call with the given body, or raise it from read()."""

    def install(body: bytes | Exception):
        def respond(*args, **kwargs):
            return FakeResponse(body)

        monkeypatch.setattr(urllib.request, "urlopen", respond)
        monkeypatch.setattr(metar, "urlopen", respond)

    return install


@pytest.fixture
def full_disk(monkeypatch):
    """Make every write stop after a few bytes."""
    write_bytes = Path.write_bytes

    def cut_short(path: Path, data: bytes):
        write_bytes(path, data[:4])
        raise OSError("disk full")

    monkeypatch.setattr(Path, "write_bytes", cut_short)


@pytest.fixture
def cifp_file(monkeypatch, tmp_path):
    path = tmp_path / "cifp" / "FAACIFP18"
    monkeypatch.setattr(cifp, "get_cifp_cache_path", lambda: path)
    return path


def _cifp_zip() -> bytes:
    buffer = io.BytesIO()
    with zipfile.ZipFile(buffer, "w") as zf:
        zf.writestr("FAACIFP18", CIFP_CONTENT)
    return buffer.getvalue()


@pytest.mark.parametrize("body", DROPPED + UNREADABLE)
def test_metar_failure_is_a_runtime_error(serve, body):
    serve(body)

    with pytest.raises(RuntimeError, match="Failed to fetch METAR for KSFO: "):
        metar.fetch_metar("SFO")


@pytest.mark.parametrize("body", DROPPED + UNREADABLE)
def test_metars_failure_is_a_runtime_error(serve, body):
    serve(body)

    with pytest.raises(RuntimeError, match="Failed to fetch METARs: "):
        metar.fetch_metars(["SFO", "OAK"])


@pytest.mark.parametrize(
    ("body", "message"),
    [(body, "Error fetching charts from API: ") for body in DROPPED]
    + [(body, "Error parsing API response: ") for body in UNREADABLE],
)
def test_chart_list_failure_gives_no_charts(serve, capsys, body, message):
    serve(body)

    assert charts.fetch_charts_from_api("OAK") == []

    assert message in capsys.readouterr().out


@pytest.mark.parametrize("body", DROPPED)
@pytest.mark.parametrize("download", [charts.download_pdf, procedures._download_pdf])
def test_pdf_failure_gives_none(serve, download, body):
    serve(body)

    assert download(PDF_URL, use_cache=False) is None


@pytest.mark.parametrize("body", DROPPED)
def test_cifp_fetch_failure_gives_none(serve, cifp_file, capsys, body):
    serve(body)

    assert cifp.ensure_cifp_data() is None

    assert "Failed to download CIFP: " in capsys.readouterr().out
    assert not cifp_file.exists()


@pytest.mark.parametrize(
    "error", [OSError("disk"), EOFError("ended"), zlib.error("bad block")]
)
def test_cifp_unpack_failure_gives_none(serve, cifp_file, monkeypatch, capsys, error):
    def fail(*args):
        raise error

    serve(_cifp_zip())
    monkeypatch.setattr(zipfile.ZipExtFile, "read", fail)

    assert cifp.ensure_cifp_data() is None

    assert f"Failed to save CIFP data: {error}" in capsys.readouterr().out
    assert not cifp_file.exists()


def test_bad_cifp_zip_keeps_its_own_message(serve, cifp_file, capsys):
    serve(b"not a zip")

    assert cifp.ensure_cifp_data() is None

    assert "Invalid zip file: " in capsys.readouterr().out


def test_cifp_full_disk_leaves_no_file(serve, cifp_file, full_disk, capsys):
    serve(_cifp_zip())

    assert cifp.ensure_cifp_data() is None

    assert "Failed to save CIFP data: disk full" in capsys.readouterr().out
    assert list(cifp_file.parent.iterdir()) == []


def test_cifp_writes_the_exact_bytes(serve, cifp_file):
    serve(_cifp_zip())

    assert cifp.ensure_cifp_data() == cifp_file

    assert cifp_file.read_bytes() == CIFP_CONTENT
    assert list(cifp_file.parent.iterdir()) == [cifp_file]


PDF_WRITERS = {
    "chart": lambda: cache.cache_chart_pdf("OAK", "CNDEL FIVE", PDF, "2512"),
    "chart-by-url": lambda: cache.cache_chart_pdf_by_url(PDF_URL, PDF),
    "procedure": lambda: cache.cache_procedure_pdf("abc", PDF, "2512"),
}


@pytest.mark.parametrize("name", PDF_WRITERS)
def test_pdf_writer_full_disk_leaves_no_file(cache_dir, full_disk, name):
    assert PDF_WRITERS[name]() is None

    assert [path for path in cache_dir.rglob("*") if path.is_file()] == []


@pytest.mark.parametrize("name", PDF_WRITERS)
def test_pdf_writer_writes_the_exact_bytes(cache_dir, name):
    path = PDF_WRITERS[name]()

    assert path.read_bytes() == PDF
    assert [path for path in cache_dir.rglob("*") if path.is_file()] == [path]


def test_metar_command_survives_a_dropped_download(serve):
    serve(http.client.IncompleteRead(b""))

    result = CliRunner().invoke(main, ["metar", "SFO"])

    assert result.exception is None
    assert "Failed to fetch METAR for KSFO" in result.output
    assert "Traceback" not in result.output


@pytest.fixture
def no_nasr_folder(monkeypatch, tmp_path):
    """Make the NASR cache folder impossible to create."""
    monkeypatch.setattr(nasr, "CACHE_DIR", tmp_path / "nasr-cache")
    mkdir = Path.mkdir

    def refuse(path: Path, *args, **kwargs):
        if path.is_relative_to(tmp_path / "nasr-cache"):
            raise OSError("read-only")
        mkdir(path, *args, **kwargs)

    monkeypatch.setattr(Path, "mkdir", refuse)
    nasr.clear_nasr_cache()
    yield nasr.get_nasr_cache_path()
    nasr.clear_nasr_cache()


@pytest.mark.parametrize("quiet", [True, False], ids=["quiet", "printed"])
def test_nasr_folder_failure_gives_none(no_nasr_folder, caplog, capsys, quiet):
    with caplog.at_level(logging.WARNING, logger=nasr.__name__):
        assert nasr.ensure_nasr_data(["NAV"], quiet=quiet) is None

    message = f"Failed to create {no_nasr_folder}: read-only"
    logged = [record.getMessage() for record in caplog.records]
    assert logged == ([message] if quiet else [])
    assert capsys.readouterr().out == ("" if quiet else f"{message}\n")


def test_navaid_command_survives_a_folder_failure(no_nasr_folder):
    result = CliRunner().invoke(main, ["navaid", "FMG"])

    assert not isinstance(result.exception, OSError)
    assert "Traceback" not in result.output
