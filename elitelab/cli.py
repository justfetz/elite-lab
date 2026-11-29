"""Command-line interface for elite-lab."""
import argparse
import sys

from . import __version__, progress
from .content import load_modules, get_module
from .drills import DRILLS
from .lab import HANDLERS as LAB_HANDLERS
from .ui import run_lessons, run_quiz, show_tools, show_all_tools, ask


def cmd_list(modules, args):
    p = progress.load()
    print("\nModules (elite learn <name>):\n")
    for key, mod in modules.items():
        def plural(n, word):
            return f"{n} {word}" + ("" if n == 1 else "s")
        bits = []
        if mod["lessons"]:
            bits.append(plural(len(mod["lessons"]), "lesson"))
        if mod["quiz"]:
            bits.append("quiz")
        if mod["tools"]:
            bits.append(plural(len(mod["tools"]), "tool"))
        best = p.get(key, {}).get("best")
        score = f"  [best {best}%]" if best is not None else ""
        print(f"  {key:<16} {mod['title']:<30} {', '.join(bits)}{score}")
    print(f"\nDrills (elite drill <name>): {', '.join(DRILLS)}")
    print("Tools briefings: elite tools <module>")
    print("Progress: elite progress\n")


def cmd_learn(modules, args):
    run_lessons(get_module(modules, args.module))


def cmd_quiz(modules, args):
    run_quiz(get_module(modules, args.module), record_fn=progress.record_quiz)


def cmd_tools(modules, args):
    if not args.module:
        show_all_tools(modules)
    else:
        show_tools(get_module(modules, args.module))


def cmd_drill(modules, args):
    DRILLS[args.kind]()


def cmd_progress(modules, args):
    p = progress.load()
    if not p:
        print("\nNo quizzes taken yet. Start with:  elite learn networking\n")
        return
    print()
    for key, mod in modules.items():
        e = p.get(key)
        if e:
            print(f"  {key:<16} best {e['best']}%  over {e['attempts']} attempt(s)")
    print()


def cmd_reset(modules, args):
    if ask("Clear all progress? [y/N] ").lower() == "y":
        progress.save({})
        print("Cleared.")


def build_parser(modules):
    keys = list(modules)
    p = argparse.ArgumentParser(prog="elite", description="Learn networking, Windows internals and security tooling.")
    p.add_argument("--version", action="version", version=f"elite-lab {__version__}")
    sub = p.add_subparsers(dest="command")
    sub.add_parser("list", help="show all modules and progress")
    for name, help_ in [("learn", "read a module's lessons"),
                        ("quiz", "quiz yourself on a module")]:
        sp = sub.add_parser(name, help=help_)
        sp.add_argument("module", choices=keys)
    # tools: no module = the whole arsenal; a module = that group's full briefings
    tp = sub.add_parser("tools", help="list every tool, or one module's briefings")
    tp.add_argument("module", nargs="?", choices=keys,
                    help="omit to list all tools; name a module for its full briefings")
    sp = sub.add_parser("drill", help="endless practice")
    sp.add_argument("kind", choices=list(DRILLS))
    sub.add_parser("progress", help="show quiz scores")
    sub.add_parser("reset", help="clear progress")

    # ask: the in-tool tutor
    ap = sub.add_parser("ask", help="ask a question; answers from the course (and your books)")
    ap.add_argument("query", nargs="+", help='e.g. elite ask "how does an access check work"')

    # study: your own books (local RAG via study_books.py)
    stp = sub.add_parser("study", help='your own books: elite study ask "..." (see LIBRARY.md)')
    stp.add_argument("study_action", choices=["ask", "summarize", "lesson", "search", "index",
                                                    "fetch", "eval"],
                     help="ask / summarize / lesson / search your indexed books, (re)index, "
                          "fetch the free texts, or eval retrieval")
    stp.add_argument("text", nargs="*", help="the question or topic")
    stp.add_argument("--refresh", action="store_true", help="fetch: download again")
    stp.add_argument("--json", action="store_true", help="eval: print the full result as JSON")

    # status / help: the home screen - where am I, what's next, what's available
    sub.add_parser("status", help="home screen: your progress, next move, and what's available")
    sub.add_parser("help", help="same as 'status' - your 'you are here' home screen")
    sub.add_parser("map", help="the territory: the company, its surface, and how it all connects")
    sub.add_parser("catalog", help="the full list of materials: modules, missions, tools, books, docs")
    cp = sub.add_parser("cheat", help="instant command reference for a tool (e.g. elite cheat grep)")
    cp.add_argument("tool", nargs="?", help="grep, curl, awk, find, john, nmap ... (omit to list)")

    # path: the guided campaign
    sub.add_parser("path", help="guided campaign through the missions, with your progress")

    # scenario: the incident chains (break -> detect -> fix, end to end)
    scp = sub.add_parser("scenario", help="incident chains: break, detect, and fix one incident end to end")
    scp.add_argument("scenario_id", nargs="?", help="omit to list; name one to walk it")

    # doctor: environment check
    sub.add_parser("doctor", help="check what tools/libraries are installed and what's needed")

    # review: the spaced-repetition coach
    sub.add_parser("review", help="what to redo now: weak spots + stale mastery")

    # engage: the connected company engagement (open sandbox)
    ep = sub.add_parser("engage", help="assess Lakefront Paper & Container Co. as one connected engagement")
    ep.add_argument("engage_action", nargs="?", choices=["recon"],
                    help="'recon' to reveal the surface; omit for the target board")

    # run: command a real tool, learn the lesson
    rp = sub.add_parser("run", help="run a real security tool and get a taught debrief")
    rp.add_argument("toolargs", nargs=argparse.REMAINDER,
                    help="tool and its args, e.g. nmap 127.0.0.1")

    # lab: HTB-style missions
    lab = sub.add_parser("lab", help="missions: goal, flag, hints, checker")
    lsub = lab.add_subparsers(dest="lab_action")
    lsub.add_parser("list", help="list missions")
    lsub.add_parser("status", help="your mission progress")
    for name in ("start", "hint", "restart"):
        q = lsub.add_parser(name)
        q.add_argument("mission")
    q = lsub.add_parser("submit")
    q.add_argument("mission")
    q.add_argument("flag")
    return p


def _welcome():
    """The front door is the story, not a table of contents."""
    from . import progress
    from .missions import load_missions
    missions = load_missions()
    solved = sum(1 for mid in missions if progress.lab_state(mid)["solved"])
    reconned = progress.load().get("engagement", {}).get("reconned", False)
    print("\n  elite-lab -- you're the security team at Lakefront Paper & Container Co.")
    print("  Your job: find and fix every way the company can be broken.\n")
    if not reconned:
        print("  First time? Check your setup, then see your home screen:")
        print("      elite doctor     # what's installed / what (if anything) to download")
        print("      elite status     # where you are, what's next, what's available\n")
    else:
        print(f"  Progress: {solved}/{len(missions)} targets cleared.")
        print("  Pick up where you left off:")
        print("      elite status     # home screen: progress, next move, the full map")
        print("      elite review     # what to redo / do next\n")
    print("  Lost at any point?  elite status  is your 'you are here'.  Full list:  elite -h\n")


def main(argv=None):
    argv = sys.argv[1:] if argv is None else argv
    modules = load_modules()
    parser = build_parser(modules)
    handlers = {"list": cmd_list, "learn": cmd_learn, "quiz": cmd_quiz,
                "tools": cmd_tools, "drill": cmd_drill,
                "progress": cmd_progress, "reset": cmd_reset}
    args = parser.parse_args(argv)
    if not args.command:
        _welcome()
        return
    if args.command == "lab":
        action = args.lab_action or "list"
        LAB_HANDLERS[action](args)
        return
    if args.command == "run":
        from .runner import run as run_tool
        run_tool(args)
        return
    if args.command == "path":
        LAB_HANDLERS["campaign"](args)
        return
    if args.command == "scenario":
        from .scenario import scenario
        scenario(args)
        return
    if args.command == "ask":
        from .ask import ask as ask_tutor
        ask_tutor(" ".join(args.query))
        return
    if args.command == "engage":
        from .engage import engage
        engage(args)
        return
    if args.command in ("status", "help"):
        from .status import status
        status(args)
        return
    if args.command == "map":
        from .map import status_map
        status_map(args)
        return
    if args.command == "catalog":
        from .catalog import catalog
        catalog(args)
        return
    if args.command == "cheat":
        from .cheat import cheat
        cheat(args)
        return
    if args.command == "study":
        from .study import study
        study(args)
        return
    if args.command == "review":
        from .review import review
        review(args)
        return
    if args.command == "doctor":
        from .doctor import doctor
        doctor(args)
        return
    handlers[args.command](modules, args)
