"""Only whole, real PDFs land in the chart and SOP caches."""

from __future__ import annotations

import io
import os
import sys
import urllib.request
from pathlib import Path

import pytest
from pypdf import PdfReader, PdfWriter

from zoa_ref import cache, charts, commands, procedures

HTML = b"<!DOCTYPE html><html><body>Service Unavailable</body></html>"
CHART_URL = "https://example.invalid/d-tpp/2512/00294CNDEL.PDF"
SECOND_URL = "https://example.invalid/d-tpp/2512/00294CNDEL_C.PDF"
SOP_URL = "https://example.invalid/zoapdfs/abc.pdf"


def _pdf(pages: int = 1) -> bytes:
    writer = PdfWriter()
    for _ in range(pages):
        writer.add_blank_page(width=300, height=500)
    buffer = io.BytesIO()
    writer.write(buffer)
    return buffer.getvalue()


class Reply(io.BytesIO):
    def __exit__(self, *exc_info):
        return False


@pytest.fixture(autouse=True)
def cache_dir(monkeypatch, tmp_path):
    """Keep every cache write inside the test's own folder."""
    folder = tmp_path / "cache"
    monkeypatch.setattr(cache, "CACHE_DIR", folder)
    return folder


@pytest.fixture
def serve(monkeypatch):
    """Answer each urlopen call with the body for its URL."""

    def install(bodies: dict[str, bytes]):
        def respond(request, *args, **kwargs):
            return Reply(bodies[request.full_url])

        monkeypatch.setattr(urllib.request, "urlopen", respond)

    return install


@pytest.fixture
def opened(monkeypatch):
    """Record what would be opened, in place of a browser."""
    calls = {"url": [], "file": []}
    monkeypatch.setattr(commands.webbrowser, "open", calls["url"].append)
    monkeypatch.setattr(
        commands, "open_in_browser", lambda path, **kwargs: calls["file"].append(path)
    )
    return calls


def _files(folder: Path) -> list[Path]:
    return [path for path in folder.rglob("*") if path.is_file()]


DOWNLOADERS = [
    (charts.download_pdf, CHART_URL),
    (procedures._download_pdf, SOP_URL),
]


@pytest.mark.parametrize(("download", "url"), DOWNLOADERS, ids=["chart", "sop"])
def test_html_reply_is_not_cached(serve, cache_dir, download, url):
    serve({url: HTML})

    assert download(url) is None

    assert _files(cache_dir) == []


@pytest.mark.parametrize(("download", "url"), DOWNLOADERS, ids=["chart", "sop"])
def test_cached_html_page_is_replaced(serve, cache_dir, download, url):
    if url == CHART_URL:
        cached = cache.cache_chart_pdf_by_url(url, HTML)
    else:
        airac = cache.get_current_airac_cycle()[0]
        cached = cache.cache_procedure_pdf("abc", HTML, airac)
    pdf = _pdf()
    serve({url: pdf})

    assert download(url) == pdf

    assert cached.read_bytes() == pdf


@pytest.mark.parametrize(("download", "url"), DOWNLOADERS, ids=["chart", "sop"])
def test_pdf_after_leading_junk_passes(serve, download, url):
    body = b" " * 1000 + _pdf()
    serve({url: body})

    assert download(url) == body


def _open_single():
    commands.open_chart_pdf([CHART_URL], "OAK", "CNDEL FIVE", rotation=0)


def _open_rotated():
    commands.open_chart_pdf([CHART_URL], "OAK", "CNDEL FIVE", rotation=90)


def _open_merged():
    urls = [CHART_URL, SECOND_URL]
    commands.open_chart_pdf(urls, "OAK", "CNDEL FIVE", rotation=90)


def _open_sop():
    procedure = procedures.ProcedureInfo(
        name="Oakland SOP", pdf_url=SOP_URL, category="sop"
    )
    commands.open_procedure_pdf(procedure)


CHART_NAME = commands.sanitize_chart_filename("OAK", "CNDEL FIVE")
SOP_NAME = commands.sanitize_procedure_filename("Oakland SOP")
SAVES = {
    "single": (_open_single, CHART_NAME, CHART_URL),
    "rotated": (_open_rotated, CHART_NAME, CHART_URL),
    "merged": (_open_merged, CHART_NAME, CHART_URL),
    "sop": (_open_sop, SOP_NAME, SOP_URL),
}


@pytest.fixture
def served_pdfs(serve):
    serve({CHART_URL: _pdf(), SECOND_URL: _pdf(), SOP_URL: _pdf()})


def _assert_opened_directly(opened, capsys, message: str, url: str) -> None:
    assert message in capsys.readouterr().err
    assert opened["file"] == []
    assert [address.split("#")[0] for address in opened["url"]] == [url]


@pytest.mark.parametrize("case", SAVES)
def test_full_disk_opens_the_url(
    served_pdfs, opened, cache_dir, monkeypatch, capsys, case
):
    write_bytes = Path.write_bytes

    def cut_short(path: Path, data: bytes):
        write_bytes(path, data[:4])
        raise OSError("disk full")

    monkeypatch.setattr(Path, "write_bytes", cut_short)
    save, name, url = SAVES[case]

    save()

    _assert_opened_directly(opened, capsys, f"Failed to save {name}: disk full", url)
    assert _files(cache_dir) == []


@pytest.mark.parametrize("case", SAVES)
def test_folder_failure_opens_the_url(
    served_pdfs, opened, cache_dir, monkeypatch, capsys, case
):
    mkdir = Path.mkdir

    def refuse(path: Path, *args, **kwargs):
        if path.is_relative_to(cache_dir / "processed"):
            raise OSError("read-only")
        mkdir(path, *args, **kwargs)

    monkeypatch.setattr(Path, "mkdir", refuse)
    save, name, url = SAVES[case]

    save()

    _assert_opened_directly(opened, capsys, f"Failed to save {name}: read-only", url)


@pytest.fixture
def refused_replace(monkeypatch):
    def refuse(*args):
        raise PermissionError("in use")

    monkeypatch.setattr(cache.os, "replace", refuse)


def test_refused_replace_writes_changed_content_in_place(tmp_path, refused_replace):
    dest = tmp_path / "chart.pdf"
    dest.write_bytes(b"old")

    cache.write_processed_pdf(dest, b"new")

    assert dest.read_bytes() == b"new"
    assert _files(tmp_path) == [dest]


def test_refused_replace_leaves_the_same_content(tmp_path, refused_replace):
    dest = tmp_path / "chart.pdf"
    dest.write_bytes(b"same")
    os.utime(dest, (1000, 1000))

    cache.write_processed_pdf(dest, b"same")

    assert dest.stat().st_mtime == 1000


@pytest.mark.skipif(sys.platform != "win32", reason="Windows refuses the replace")
def test_open_file_gets_the_new_content(tmp_path):
    dest = tmp_path / "chart.pdf"
    dest.write_bytes(b"old")

    with open(dest, "rb"):
        cache.write_processed_pdf(dest, b"new")

    assert dest.read_bytes() == b"new"


def _rotations(path: Path) -> list[int]:
    return [page.rotation for page in PdfReader(path).pages]


@pytest.mark.parametrize(("rotation", "expected"), [(0, [0, 0]), (90, [90, 90])])
def test_single_chart_keeps_its_pages(serve, tmp_path, rotation, expected):
    serve({CHART_URL: _pdf(pages=2)})
    output = tmp_path / "out.pdf"

    assert charts.download_and_rotate_pdf(CHART_URL, str(output), rotation)

    assert _rotations(output) == expected


def test_merged_chart_keeps_every_page(serve, tmp_path):
    serve({CHART_URL: _pdf(pages=2), SECOND_URL: _pdf()})
    output = tmp_path / "out.pdf"

    urls = [CHART_URL, SECOND_URL]
    assert charts.download_and_merge_pdfs(urls, str(output), 90)

    assert _rotations(output) == [90, 90, 90]
