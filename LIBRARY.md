# Build your own library + a free local AI tutor

> **Doc status: reference** · answers: *How do I set up the local AI tutor over my own books?* · [doc map](README.md#doc-map)

This guide sets up a private study system: a shelf of books *you own*, searched locally,
with a free AI model running **on your own laptop** — no account, no internet, nothing
leaves your machine. You end up able to ask your books questions in plain English from the
terminal.

It's powered by `study_books.py` (a small local RAG — retrieve relevant pages, then let a
model explain them, grounded in the text and citing `[book p.N]`).

> **The rule, up front:** only index books you **legally own**. The `books/` folder is
> gitignored and **never committed** — your library stays on your disk. This repo ships
> only original and open-licensed material, never book text.

---

## Part 1 — What to put on the shelf

A small shelf of current books beats a big shelf of old ones: the tutor hands the model only
the top six passages, so every book on the shelf competes for those six slots. The shelf
leans Windows on purpose (that's where the course and the PowerShell module live), with one
operating-systems anchor for the Linux side.

### Free & open — `python study_books.py fetch` downloads these
`free_sources.json` names each one with its home page and license; `fetch` puts them in
`books/free/<name>/` (gitignored like the rest of `books/`).
- **PowerShell `about_*` topics** (PowerShell 7.6) — Microsoft's own reference, CC-BY-4.0.
- **OWASP Top 10 for LLM Applications 2025** — CC-BY-SA-4.0.
- **OWASP Top 10 for Agentic Applications 2026** — CC-BY-SA-4.0.
- **OWASP Cheat Sheet Series**, a defensive selection — AI agent security, prompt injection,
  logging, secrets, authorization and injection defense. CC-BY-SA-4.0.
- **NIST SP 800-82 Rev. 3** — security for operational technology (plants and control systems).
- **NIST AI 100-1** — the AI Risk Management Framework.
- **OSTEP**, the security chapters — free to read from the authors.

### Worth owning
- **Windows Security Internals** — James Forshaw (2024). The core book.
- **Windows Internals, 7th ed., Part 1 & 2** — Russinovich et al.
- **Learn PowerShell Scripting in a Month of Lunches, 2nd ed.** — Petty, Jones, Hicks (2024):
  manifests, Pester and signing, the same ground as the PowerShell module.
- **Threat Modeling: Designing for Security** — Adam Shostack.
- **Practical Threat Detection Engineering** — Roberts, Hazelwood (2023).
- **Attacking Network Protocols** — James Forshaw. Protocol analysis, despite the title.
- **Blue Team Field Manual** and **The Art of Software Security Assessment**.

### Parked, not indexed
Put a book in `books/_parked/` to keep it on disk but out of the index: any folder whose name
starts with `_` or `.` is skipped. Dated, Python 2 or attack-first books go there; elite-lab
stays defensive.

Only index books you legally own, or the free texts above.

---

## Part 2 — Run a free AI model on your laptop (Ollama)

**Ollama** runs open models locally. One-time setup:

```powershell
winget install Ollama.Ollama      # install (Windows). macOS/Linux: see ollama.com
# close and reopen your terminal so `ollama` is on PATH
ollama pull llama3.1              # download the model (~4.7 GB). This is your local AI.
```

Verify it's alive:

```powershell
ollama run llama3.1 "say hello in one line"
```

If that talks back, you have a working AI model on your own hardware. (It needs roughly
8 GB of free RAM. Tight on memory? `ollama pull llama3.2:3b` is smaller and lighter.)

> Prefer a stronger model and don't mind it leaving your machine? Set `ANTHROPIC_API_KEY`
> instead and `study_books.py` uses Claude automatically. Local-first is the default here
> because your library should stay yours.

---

## Part 3 — Index your library

Put the files you own in `books/` (PDF, TXT, or MD), then build the search index **once**:

```powershell
pip install pypdf scikit-learn        # one-time: the PDF reader + the search math
mkdir books                           # if it doesn't exist yet
#   ... copy your PDFs into books\ ...
python study_books.py index          # or:  elite study index
```

It prints how many pages it indexed. Think of this exactly like a database index: you pay
the cost once, and every question afterward is a fast lookup. **Re-run `index` whenever you
add or change a book** — otherwise the new one won't be searchable.

Fetch the free texts, then index again:

```powershell
python study_books.py fetch           # or:  elite study fetch      (--refresh to download again)
python study_books.py index
```

### Measure the shelf, don't guess

`tutor_eval.json` holds questions with a known home: which book should answer each one.
`eval` runs them and reports, per tag, how often the right passage lands in the top six, how
often it comes first, and what share of the returned passages come from the right book:

```powershell
python study_books.py eval            # or:  elite study eval       (--json for the detail)
```

Run it before and after any change to the shelf or the search settings, and keep the change
only if the numbers say so. The first time we did, on 2026-11-29, parking seventeen dated
books barely moved the core questions (passages from the right book went from 73% to 75%;
first place from 7 of 10 to 6 of 10): the real competition was between the two Windows books,
which both stayed. Adding the PowerShell docs then pulled "job objects" toward PowerShell's
own background jobs, the same word with a different meaning. Each surprise like that is a new
question for the set.

---

## Part 4 — Ask your books questions (in the terminal)

Point it at your local model, then ask:

```powershell
$env:OLLAMA_MODEL = "llama3.1"        # tell it to use your local AI (this terminal session)
elite study ask "how does an access check work?"
```

Four ways to interrogate the shelf:

```powershell
elite study ask       "why is a SYN scan stealthier than a connect scan?"
elite study summarize "the Windows object manager"
elite study lesson    "processes and threads"      # explanation + key points + quiz
elite study search    "access token"               # just show the raw pages, no model
```

(`elite study ...` is the same as `python study_books.py ...` — use whichever you like.
`elite study index` rebuilds the index after you add books.)

Every answer cites the pages it used (`[book p.N]`) so you can jump to the source and read
it yourself — the model points you *into* the book, it doesn't replace it.

**No model configured?** Every command still works — it falls back to showing you the most
relevant passages to read. The model is the bonus, not the engine.

---

## How it fits together

pypdf reads the words out of your PDFs, scikit-learn turns them into a searchable
index and finds the right pages, and Ollama runs the model that explains those pages.
[TOOLS.md](TOOLS.md#how-the-study-stack-fits-together) has the diagram and says why
each library was chosen.

Private by construction: your books, your index, and your model all live on your disk.
