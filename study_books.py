#!/usr/bin/env python3
"""study_books.py - ask questions, get summaries, and generate lessons from books
you OWN, entirely on your own machine.

This is a personal study aid. It runs on your computer, over files you put in ./books/
(PDF, TXT, or MD). Because it never redistributes anything, you can index any book you
legally own here - including the Windows Internals PDFs. It does two things:

  1. RETRIEVE  - a local index finds the most relevant pages for your question.
  2. SYNTHESIZE - an LLM turns those pages into an answer / summary / lesson, grounded
                  in the text and citing [book p.N]. If no LLM is configured it just
                  shows you the passages to read.

Commands:
    python study_books.py index                      build/refresh the index
    python study_books.py search  "access tokens"    show matching passages (no LLM)
    python study_books.py ask     "how does an access check work?"
    python study_books.py summarize "the object manager"
    python study_books.py lesson  "processes and threads"
    python study_books.py fetch   [--refresh]         download the free texts in free_sources.json
    python study_books.py eval    [--json]            score retrieval on tutor_eval.json

LLM backends (auto-detected, in this order):
    - Anthropic API   : set ANTHROPIC_API_KEY  (pip install anthropic)
    - Local Ollama    : run `ollama serve` and set OLLAMA_MODEL=llama3.1 (no API, no cost)
    - none            : commands fall back to showing passages to read yourself

Setup:
    pip install pypdf scikit-learn
    # put PDFs/notes you own in ./books/ (subfolders are fine)
    # a folder whose name starts with _ or . is skipped, so books/_parked/ holds books
    # you keep but don't want in the index

Environment:
    ELITE_BOOKS  another books folder (default ./books)
    ELITE_INDEX  another index file (default ./.book_index.pkl)
"""
import fnmatch
import json
import logging
import os
import pickle
import sys
import urllib.error
import urllib.request
from pathlib import Path

ROOT = Path(__file__).resolve().parent
BOOKS = Path(os.environ.get("ELITE_BOOKS") or ROOT / "books")
INDEX = Path(os.environ.get("ELITE_INDEX") or ROOT / ".book_index.pkl")
SOURCES = ROOT / "free_sources.json"
EVAL = ROOT / "tutor_eval.json"
TOPK = 6
EXTS = {".pdf", ".txt", ".md", ".docx", ".pptx", ".html", ".htm", ".epub"}


def book_files(root=None):
    """Every indexable file under the books folder, in a stable order.

    Subfolders are walked, so fetched texts in books/free/<name>/ are indexed. Any folder
    or file whose name starts with "_" or "." is skipped: books/_parked/ keeps a book on
    disk without letting it compete for the top passages."""
    root = Path(root or BOOKS)
    for f in sorted(root.rglob("*")):
        rel = f.relative_to(root)
        if any(part.startswith(("_", ".")) for part in rel.parts):
            continue
        if f.is_file() and f.suffix.lower() in EXTS:
            yield f


# ---------- indexing & retrieval (always local) ----------
def _chunk(text, label_prefix, size=1500):
    for i in range(0, len(text), size):
        yield f"{label_prefix} {i // size + 1}", text[i:i + size]


def _read_file(path):
    """Yield (label, text) for a file. PDFs go page-by-page (so citations are p.N);
    other formats go through Microsoft's markitdown when available."""
    ext = path.suffix.lower()
    if ext == ".pdf":
        try:
            from pypdf import PdfReader
            for i, page in enumerate(PdfReader(str(path)).pages, 1):
                yield f"p.{i}", (page.extract_text() or "")
            return
        except Exception:
            pass  # fall through to markitdown for tricky PDFs
    if ext in {".txt", ".md"}:
        yield from _chunk(path.read_text(encoding="utf-8", errors="ignore"), "chunk")
        return
    # docx/pptx/html/epub/pdf-fallback: markitdown -> one markdown doc, chunked
    try:
        from markitdown import MarkItDown
    except ImportError:
        sys.exit(f"{path.name}: need markitdown for this format.  pip install markitdown")
    md = MarkItDown().convert(str(path)).text_content
    yield from _chunk(md, "section")


def build():
    logging.getLogger("pypdf").setLevel(logging.ERROR)   # hush font-encoding chatter
    try:
        from sklearn.feature_extraction.text import TfidfVectorizer  # noqa: F401
    except ImportError:
        sys.exit("Install deps:  pip install pypdf scikit-learn")
    from sklearn.feature_extraction.text import TfidfVectorizer
    if not BOOKS.is_dir() or not any(BOOKS.iterdir()):
        sys.exit("Put books you own (.pdf/.txt/.md) in ./books/ first.")
    chunks, meta = [], []
    for f in book_files():
        name = f.relative_to(BOOKS).as_posix()   # top-level books keep their plain name
        for label, text in _read_file(f):
            if len((text or "").strip()) > 40:
                chunks.append(text)
                meta.append((name, label))
    if not chunks:
        sys.exit("No extractable text found in ./books/.")
    vec = TfidfVectorizer(stop_words="english")
    matrix = vec.fit_transform(chunks)
    INDEX.write_bytes(pickle.dumps({"vec": vec, "matrix": matrix, "meta": meta, "chunks": chunks}))
    print(f"Indexed {len(chunks)} pages/chunks from {len(set(m[0] for m in meta))} file(s). "
          "(Local only; gitignored.)")


def retrieve(query, k=TOPK):
    if not INDEX.exists():
        sys.exit("No index yet. Run:  python study_books.py index")
    from sklearn.metrics.pairwise import cosine_similarity
    data = pickle.loads(INDEX.read_bytes())
    scores = cosine_similarity(data["vec"].transform([query]), data["matrix"])[0]
    hits = []
    for i in scores.argsort()[::-1][:k]:
        if scores[i] > 0:
            book, label = data["meta"][i]
            hits.append({"book": book, "page": label, "score": float(scores[i]),
                         "text": data["chunks"][i]})
    return hits


# ---------- optional LLM synthesis ----------
def _llm(prompt, system):
    """Return model text, or None if no backend is configured."""
    if os.environ.get("ANTHROPIC_API_KEY"):
        try:
            import anthropic
        except ImportError:
            sys.exit("Anthropic key set but package missing:  pip install anthropic")
        client = anthropic.Anthropic()
        r = client.messages.create(
            model=os.environ.get("RAG_MODEL", "claude-haiku-4-5-20251001"),
            max_tokens=1200, system=system,
            messages=[{"role": "user", "content": prompt}])
        return r.content[0].text
    model = os.environ.get("OLLAMA_MODEL")
    if model:
        host = os.environ.get("OLLAMA_HOST", "http://localhost:11434")
        # Local CPU inference is slow to START (the model loads into RAM on the first call)
        # and to GENERATE. 120s was too tight cold; default to 10 min, override via env.
        timeout = int(os.environ.get("OLLAMA_TIMEOUT", "600"))
        body = json.dumps({"model": model, "system": system, "prompt": prompt,
                           "stream": False, "keep_alive": "30m"}).encode()
        try:
            req = urllib.request.Request(f"{host}/api/generate", data=body,
                                         headers={"Content-Type": "application/json"})
            with urllib.request.urlopen(req, timeout=timeout) as resp:
                return json.loads(resp.read())["response"]
        except urllib.error.URLError as e:
            reason = getattr(e, "reason", e)
            if "timed out" in str(reason).lower():
                sys.exit(f"Ollama didn't answer within {timeout}s. First call on CPU can be "
                         f"slow while the model loads - try again (it stays warm), or set a "
                         f"bigger OLLAMA_TIMEOUT, or use a smaller model (ollama pull llama3.2:3b).")
            sys.exit(f"Couldn't reach Ollama at {host} ({reason}). Is Ollama running?")
        except Exception as e:
            sys.exit(f"Ollama call failed ({e}).")
    return None


def _context(hits):
    return "\n\n".join(f"[{h['book']} {h['page']}]\n{h['text'].strip()}" for h in hits)


def _show_passages(hits):
    print("\n(No LLM configured - showing the passages to read yourself. Set "
          "ANTHROPIC_API_KEY or OLLAMA_MODEL to get written answers.)\n")
    for h in hits:
        snippet = " ".join(h["text"].split())[:300]
        print(f"[{h['book']} {h['page']}]  (relevance {h['score']:.2f})\n  {snippet}...\n")


SYSTEM = ("You are a precise study tutor. Use ONLY the provided excerpts from the user's "
          "own books. Cite sources inline as [book p.N]. If the excerpts do not cover the "
          "question, say so plainly. Explain in your own words - do not reproduce long verbatim "
          "passages. Keep it clear and grounded.")


def _synthesize(hits, task):
    if not hits:
        print("No relevant passages found. Try different words or re-index.")
        return
    answer = _llm(f"Excerpts from my books:\n\n{_context(hits)}\n\n{task}", SYSTEM)
    if answer is None:
        _show_passages(hits)
    else:
        print("\n" + answer.strip() + "\n")
        print("Sources: " + ", ".join(sorted({f"{h['book']} {h['page']}" for h in hits})) + "\n")


def cmd_ask(q):
    _synthesize(retrieve(q), f"Answer this question grounded in the excerpts: {q}")


def cmd_summarize(topic):
    _synthesize(retrieve(topic),
                f"Summarize what these excerpts say about '{topic}' as a tight briefing "
                "with a few bullet points.")


def cmd_lesson(topic):
    _synthesize(retrieve(topic),
                f"Write a short lesson on '{topic}' from these excerpts: a plain-language "
                "explanation, 3-5 key points, and 3 quiz questions with answers. Ground every "
                "claim in the excerpts and cite pages.")


def cmd_search(q):
    _show_passages(retrieve(q))


# ---------- fetch: the free texts named in free_sources.json ----------
def load_sources(path=None):
    """The free-text manifest. Every entry says where it comes from and its license."""
    return json.loads(Path(path or SOURCES).read_text(encoding="utf-8"))["sources"]


def _get(url, opener):
    req = urllib.request.Request(url, headers={"User-Agent": "elite-lab-study-books"})
    with opener(req, timeout=120) as resp:
        return resp.read()


def _safe_name(name):
    """A plain file name: no folders, no '..', nothing hidden."""
    base = Path(name.replace("\\", "/")).name
    if not base or base.startswith(".") or base in {"..", "."}:
        raise ValueError(f"unsafe file name: {name!r}")
    return base


def _save(dest, name, data):
    name = _safe_name(name)
    if name.lower().endswith(".pdf") and not data.startswith(b"%PDF"):
        raise ValueError(f"{name}: the server did not send a PDF (got an HTML page?)")
    tmp = dest / (name + ".part")
    tmp.write_bytes(data)
    tmp.replace(dest / name)
    return name


def _github_files(src, opener):
    """(name, raw url) for each file in one folder of a public GitHub repo."""
    api = (f"https://api.github.com/repos/{src['repo']}/contents/{src['path']}"
           f"?ref={src.get('ref', 'main')}")
    entries = json.loads(_get(api, opener))
    patterns = src.get("include", "*")
    if isinstance(patterns, str):
        patterns = [patterns]
    return [(e["name"], e["download_url"]) for e in entries
            if e.get("type") == "file"
            and any(fnmatch.fnmatch(e["name"], p) for p in patterns)]


def fetch(refresh=False, opener=urllib.request.urlopen, sources=None, books=None):
    """Download each free source into books/free/<name>/. Returns {name: status}.

    A source that finished before is skipped unless refresh=True; one cut off part way is
    downloaded again. One failed source is reported and the rest still run."""
    books = Path(books or BOOKS)
    report = {}
    for src in sources if sources is not None else load_sources():
        dest = books / "free" / _safe_name(src["name"])
        # _SOURCE.txt is written last, so a download cut off half way is retried.
        # Like every name starting with _, it is never indexed.
        if (dest / "_SOURCE.txt").exists() and not refresh:
            report[src["name"]] = "already here (fetch --refresh to download again)"
            continue
        dest.mkdir(parents=True, exist_ok=True)
        try:
            if src["kind"] == "github":
                files = _github_files(src, opener)
            elif src["kind"] == "url":
                files = [(f["file"], f["url"]) for f in src["files"]]
            else:
                raise ValueError(f"unknown kind {src['kind']!r}")
            saved = [_save(dest, name, _get(url, opener)) for name, url in files]
            (dest / "_SOURCE.txt").write_text(
                f"{src['title']}\n{src['home']}\nLicense: {src['license']}\n"
                f"Files: {len(saved)}\n", encoding="utf-8")
            report[src["name"]] = f"{len(saved)} file(s)"
        except Exception as e:   # keep going: one dead link must not stop the shelf
            report[src["name"]] = f"FAILED: {e}"
    return report


def cmd_fetch(refresh=False):
    for name, status in fetch(refresh=refresh).items():
        print(f"  {name:28} {status}")
    print("\nNow re-index:  python study_books.py index")


# ---------- eval: does retrieval find the right book? ----------
def _matches(hit, expect):
    if expect["source"].lower() not in hit["book"].lower():
        return False
    words = [w.lower() for w in expect.get("contains", [])]
    return not words or any(w in hit["text"].lower() for w in words)


def score_question(hits, expect):
    """rank: 1-based position of the first right passage, or None.
    on_target: how many of the returned passages come from the expected source."""
    rank = next((i for i, h in enumerate(hits, 1) if _matches(h, expect)), None)
    on_target = sum(expect["source"].lower() in h["book"].lower() for h in hits)
    return {"rank": rank, "on_target": on_target, "returned": len(hits)}


def run_eval(questions, retrieve_fn=None, k=TOPK):
    retrieve_fn = retrieve_fn or retrieve
    rows = []
    for q in questions:
        hits = retrieve_fn(q["q"], k)
        row = {"id": q["id"], "tag": q.get("tag", "core"), "q": q["q"],
               **score_question(hits, q["expect"]),
               "top": [h["book"] for h in hits]}
        rows.append(row)
    summary = {}
    for tag in sorted({r["tag"] for r in rows}):
        rs = [r for r in rows if r["tag"] == tag]
        summary[tag] = {
            "questions": len(rs),
            "hit_at_k": sum(r["rank"] is not None for r in rs),
            "first_place": sum(r["rank"] == 1 for r in rs),
            "on_target_share": round(sum(r["on_target"] for r in rs)
                                     / max(1, sum(r["returned"] for r in rs)), 3),
        }
    return {"k": k, "summary": summary, "rows": rows}


def cmd_eval(as_json=False):
    spec = json.loads(EVAL.read_text(encoding="utf-8"))
    result = run_eval(spec["questions"], k=spec.get("k", TOPK))
    if as_json:
        print(json.dumps(result, indent=2))
        return
    for r in result["rows"]:
        mark = f"#{r['rank']}" if r["rank"] else "miss"
        print(f"  {mark:>4}  {r['on_target']}/{r['returned']} on target  [{r['tag']}] {r['id']}")
    for tag, s in result["summary"].items():
        print(f"\n{tag}: right passage in the top {result['k']} for {s['hit_at_k']}/"
              f"{s['questions']}, first place {s['first_place']}, "
              f"passages from the right source {s['on_target_share']:.0%}")


if __name__ == "__main__":
    cmds = {"index": lambda a: build(), "search": cmd_search, "ask": cmd_ask,
            "summarize": cmd_summarize, "lesson": cmd_lesson}
    if len(sys.argv) >= 2 and sys.argv[1] == "fetch":
        cmd_fetch(refresh="--refresh" in sys.argv[2:])
    elif len(sys.argv) >= 2 and sys.argv[1] == "eval":
        cmd_eval(as_json="--json" in sys.argv[2:])
    elif len(sys.argv) >= 2 and sys.argv[1] in cmds:
        if sys.argv[1] == "index":
            build()
        elif len(sys.argv) >= 3:
            cmds[sys.argv[1]](" ".join(sys.argv[2:]))
        else:
            print(f"Usage: python study_books.py {sys.argv[1]} \"your text\"")
    else:
        print(__doc__)
