"""The study tutor's shelf, fetcher and eval, tested without the network or scikit-learn."""
import io
import json
import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

import study_books as sb  # noqa: E402


# ---------- the shelf: what gets indexed ----------
def test_book_files_walks_subfolders_and_skips_parked(tmp_path):
    for rel in ["Forshaw.pdf", "notes.md", "free/powershell-about/about_Signing.md",
                "_parked/Violent Python.pdf", "free/_old/x.md", ".hidden/y.md",
                ".book_index.pkl", "free/powershell-about/_SOURCE.txt", "free/powershell-about/x.md.part", "cover.jpg"]:
        p = tmp_path / rel
        p.parent.mkdir(parents=True, exist_ok=True)
        p.write_text("x")
    got = [f.relative_to(tmp_path).as_posix() for f in sb.book_files(tmp_path)]
    assert got == ["Forshaw.pdf", "free/powershell-about/about_Signing.md", "notes.md"]


# ---------- the manifest ----------
def test_every_free_source_is_complete_and_https():
    sources = sb.load_sources()
    names = [s["name"] for s in sources]
    assert len(names) == len(set(names)), "source names must be unique"
    for s in sources:
        assert s["name"] == sb._safe_name(s["name"])
        for key in ("title", "home", "license", "kind", "verified"):
            assert s.get(key) not in (None, ""), f"{s['name']} lacks {key}"
        assert s["home"].startswith("https://")
        if s["kind"] == "github":
            assert s["repo"].count("/") == 1 and s["path"] and s.get("include")
            assert isinstance(s["include"], (str, list))
        else:
            assert s["kind"] == "url" and s["files"]
            for f in s["files"]:
                assert f["url"].startswith("https://")
                assert f["file"] == sb._safe_name(f["file"])


# ---------- the fetcher, with a fake network ----------
class FakeNet:
    def __init__(self, pages):
        self.pages, self.asked = pages, []

    def __call__(self, req, timeout=None):
        url = req.full_url
        self.asked.append(url)
        if url not in self.pages:
            raise OSError(f"404 {url}")
        return io.BytesIO(self.pages[url])


GH = {"name": "ps", "title": "PS docs", "home": "https://example.org", "license": "CC-BY-4.0",
      "kind": "github", "repo": "o/r", "ref": "main", "path": "About", "include": "about_*.md"}
PDF = {"name": "nist", "title": "NIST", "home": "https://example.org", "license": "US Gov",
       "kind": "url", "files": [{"file": "n.pdf", "url": "https://example.org/n.pdf"}]}


def _listing():
    return json.dumps([
        {"type": "file", "name": "about_Signing.md", "download_url": "https://raw/a"},
        {"type": "file", "name": "README.md", "download_url": "https://raw/r"},
        {"type": "dir", "name": "about_dir", "download_url": None},
    ]).encode()


def test_fetch_downloads_matching_files_and_writes_attribution(tmp_path):
    net = FakeNet({"https://api.github.com/repos/o/r/contents/About?ref=main": _listing(),
                   "https://raw/a": b"# about_Signing", "https://example.org/n.pdf": b"%PDF-1.7"})
    report = sb.fetch(opener=net, sources=[GH, PDF], books=tmp_path)
    assert report == {"ps": "1 file(s)", "nist": "1 file(s)"}
    assert (tmp_path / "free/ps/about_Signing.md").read_text() == "# about_Signing"
    assert not (tmp_path / "free/ps/README.md").exists()
    assert "License: CC-BY-4.0" in (tmp_path / "free/ps/_SOURCE.txt").read_text()
    assert (tmp_path / "free/nist/n.pdf").read_bytes() == b"%PDF-1.7"
    # a second run skips what is already there; --refresh downloads again
    asked = len(net.asked)
    assert "already here" in sb.fetch(opener=net, sources=[GH], books=tmp_path)["ps"]
    assert len(net.asked) == asked
    assert sb.fetch(refresh=True, opener=net, sources=[GH], books=tmp_path)["ps"] == "1 file(s)"


def test_fetch_retries_a_source_that_was_cut_off(tmp_path):
    half = tmp_path / "free/ps"
    half.mkdir(parents=True)
    (half / "about_Signing.md").write_text("partial")   # no _SOURCE.txt: never finished
    net = FakeNet({"https://api.github.com/repos/o/r/contents/About?ref=main": _listing(),
                   "https://raw/a": b"# full"})
    assert sb.fetch(opener=net, sources=[GH], books=tmp_path)["ps"] == "1 file(s)"
    assert (half / "about_Signing.md").read_text() == "# full"


def test_include_may_list_several_patterns(tmp_path):
    src = {**GH, "include": ["about_Signing.md", "README.md"]}
    net = FakeNet({"https://api.github.com/repos/o/r/contents/About?ref=main": _listing(),
                   "https://raw/a": b"a", "https://raw/r": b"r"})
    assert sb.fetch(opener=net, sources=[src], books=tmp_path)["ps"] == "2 file(s)"


def test_fetch_refuses_an_html_page_saved_as_pdf_and_keeps_going(tmp_path):
    net = FakeNet({"https://example.org/n.pdf": b"<html>sign in</html>",
                   "https://api.github.com/repos/o/r/contents/About?ref=main": _listing(),
                   "https://raw/a": b"ok"})
    report = sb.fetch(opener=net, sources=[PDF, GH], books=tmp_path)
    assert report["nist"].startswith("FAILED") and "did not send a PDF" in report["nist"]
    assert report["ps"] == "1 file(s)"
    assert not list((tmp_path / "free/nist").glob("*.pdf"))


@pytest.mark.parametrize("bad", ["..", ".bashrc", "../.bashrc", ""])
def test_safe_name_refuses_hidden_and_empty_names(bad):
    with pytest.raises(ValueError):
        sb._safe_name(bad)


def test_safe_name_keeps_only_the_last_part_of_a_path():
    assert sb._safe_name("../evil.md") == "evil.md"
    assert sb._safe_name("sub\\dir/ok.md") == "ok.md"


# ---------- the eval ----------
def _hit(book, text="x"):
    return {"book": book, "page": "p.1", "score": 1.0, "text": text}


def test_score_question_finds_first_right_passage_and_counts_on_target():
    hits = [_hit("Metasploit.pdf", "access check"), _hit("Forshaw.pdf", "no match here"),
            _hit("Forshaw.pdf", "The Access Check runs"), _hit("Forshaw.pdf")]
    got = sb.score_question(hits, {"source": "forshaw", "contains": ["access check"]})
    assert got == {"rank": 3, "on_target": 3, "returned": 4}
    assert sb.score_question(hits, {"source": "OSTEP"})["rank"] is None
    assert sb.score_question(hits, {"source": "Forshaw"})["rank"] == 2


def test_run_eval_summarizes_by_tag():
    questions = [
        {"id": "a", "tag": "core", "q": "q1", "expect": {"source": "Forshaw"}},
        {"id": "b", "tag": "core", "q": "q2", "expect": {"source": "Forshaw"}},
        {"id": "c", "tag": "free", "q": "q3", "expect": {"source": "owasp"}},
    ]
    shelf = {"q1": [_hit("Forshaw.pdf"), _hit("Hacking.pdf")],
             "q2": [_hit("Hacking.pdf"), _hit("Forshaw.pdf")], "q3": []}
    result = sb.run_eval(questions, retrieve_fn=lambda q, k: shelf[q], k=6)
    assert result["summary"]["core"] == {"questions": 2, "hit_at_k": 2, "first_place": 1,
                                         "on_target_share": 0.5}
    assert result["summary"]["free"]["hit_at_k"] == 0
    assert [r["rank"] for r in result["rows"]] == [1, 2, None]


def test_the_eval_set_is_well_formed():
    spec = json.loads(sb.EVAL.read_text(encoding="utf-8"))
    ids = [q["id"] for q in spec["questions"]]
    assert len(ids) == len(set(ids))
    sources = {s["name"] for s in sb.load_sources()}
    for q in spec["questions"]:
        assert q["tag"] in {"core", "free"} and q["q"].strip() and q["expect"]["source"]
        if q["tag"] == "free":   # a free question must point at a source fetch can download
            assert any(q["expect"]["source"] in name for name in sources), q["id"]
