"""First-turn latency: time and tokens from sending `/improve <prompt>` to the confirmation question.

Usage: python tests/eval_latency.py [--agent opencode|claude|codex] [--runs 10] [--case add-top-option] [-j 1] [--out DIR]

Runs one card case's message N times, each in a fresh session (OpenCode on a free model by default) and a
fresh copy of the practice project, through the driver, and reports the median and the worst of the wall
time and of the tokens, split as far as Claude Code's JSON output allows. Runs go one at a time by
default so they don't slow each other down. With --agent claude (Claude credits: only when the maintainer approves a
run by name) the sessions use the full configuration (Options(lean=False)) so the number describes what
the user waits for; on OpenCode the number describes the free model in the sandbox, not real use.
"""

import argparse
import statistics
import sys
import time
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

import check_card
import claude_session as cs
import drivers
import eval_cases
import output_root

REPO = Path(__file__).resolve().parent.parent


def median_and_worst(values):
    return statistics.median(values), max(values)


SHELLS = ("Bash", "PowerShell", "shell")  # Claude Code's shells, and OpenCode's


def classify(tool_calls):
    """Calls that read the skill's own files (loading it), apart from every other call (looking the prompt up),
    whether the read went through Read or a shell `cat`; and how many calls went through a shell."""
    def touches_skill(call):
        inp = call.get("input", {})
        target = inp.get("file_path") or inp.get("path") or inp.get("command") or inp.get("name") or ""
        if call.get("name") == "skill":
            return str(target).split(":")[-1] == "improve"
        return ".claude/skills/improve/" in str(target).replace("\\", "/")
    skill = sum(1 for c in tool_calls if touches_skill(c))
    return {"skill_reads": skill, "lookups": len(tool_calls) - skill,
            "shell_calls": sum(1 for c in tool_calls if c.get("name") in SHELLS)}


EXPLAIN = """\
What the numbers include
- Wall: measured by the driver around the `claude -p` process, so it is everything the user waits for: starting
  Claude Code (Node start-up, settings, the session's system prompt), expanding the skill, every model
  request, every tool call (reading the skill's references and looking up the project), and writing the interpretation.
- Start-up and exit = wall minus Claude Code's own `duration_ms` (the turn as Claude Code timed it).
- Model time = `duration_api_ms`, the time spent waiting on API requests within the turn.
- Tools and other = `duration_ms` minus `duration_api_ms`: running the tool calls and Claude Code's own work
  between requests. The JSON gives no per-tool timing, so skill loading and look-ups are counted (calls),
  not timed apart: "skill reads" are calls that read the skill's own files (with Read or a shell `cat`),
  "look-ups" every other tool call. "Shell calls" are the Bash or PowerShell ones: on this machine each one
  took 4 to 35 s (varying by run) against about 1 s for a Read, so they explain most of a slow response's tool time.
- Tokens = input + output + cache read + cache write over every request of the turn. Most of it is the system
  prompt and the expanded skill re-read from cache on each request, so tokens grow with the number of requests
  (turns), not with the response length. The skill's own text arrives inside the first request; the JSON can't
  split it from the system prompt.
- Median and worst over {n} runs. The worst of {n} is one draw from the tail; treat it as "a slow response can take
  this long", not as a bound.
"""


def options():
    """Claude Code: the user's full configuration (real use). Other drivers: their own defaults."""
    return cs.Options(lean=False) if cs.__name__ == "claude_session" else cs.Options()


def run_one(message, practice, i):
    sandbox = cs.new_sandbox(practice)
    try:
        step = drivers.with_backoff(cs, cs.start, message, sandbox, options())
    finally:
        cs.remove_sandbox(sandbox)
    calls = classify(step.tool_calls)
    is_card = not check_card.understand(check_card.visible(step))
    # OpenCode and Codex report no API time; it then shows as 0 and "tools and other" holds the whole turn.
    return {"run": i, "wall": step.wall_s, "cc": step.duration_ms / 1000,
            "api": getattr(step, "duration_api_ms", 0) / 1000,
            "turns": getattr(step, "num_turns", 0), "tokens": step.tokens, "usage": step.usage, "cost": step.cost_usd,
            "card": is_card, **calls}


def render(rows, message, n):
    opts = options()
    config = "full configuration" if cs.__name__ == "claude_session" else f"{cs.__name__} sandbox settings"
    out = [f"First-turn latency · `{message[:80]}` · model {opts.model} · effort {opts.effort or 'default'} · {config} · {n} runs", "",
           "| run | wall s | start-up s | model s | tools+other s | requests | skill reads | look-ups | shell calls | tokens | "
           "in | out | cache read | cache write | $ | valid first turn |", "|" + "---|" * 16]
    for r in rows:
        u = r["usage"]
        out.append(f"| {r['run']} | {r['wall']:.1f} | {r['wall'] - r['cc']:.1f} | {r['api']:.1f} | "
                   f"{r['cc'] - r['api']:.1f} | {r['turns']} | {r['skill_reads']} | {r['lookups']} | {r['shell_calls']} | {r['tokens']} | "
                   f"{u.get('input_tokens', 0)} | {u.get('output_tokens', 0)} | {u.get('cache_read_input_tokens', 0)} | "
                   f"{u.get('cache_creation_input_tokens', 0)} | {r['cost']:.2f} | {'yes' if r['card'] else 'NO'} |")
    out += ["", "| measure | median | worst |", "|---|---|---|"]
    for label, values, fmt in (
            ("wall s", [r["wall"] for r in rows], "{:.1f}"),
            ("  start-up and exit s", [r["wall"] - r["cc"] for r in rows], "{:.1f}"),
            ("  model s", [r["api"] for r in rows], "{:.1f}"),
            ("  tools and other s", [r["cc"] - r["api"] for r in rows], "{:.1f}"),
            ("tokens", [r["tokens"] for r in rows], "{:.0f}"),
            ("  cache read", [r["usage"].get("cache_read_input_tokens", 0) for r in rows], "{:.0f}"),
            ("  cache write", [r["usage"].get("cache_creation_input_tokens", 0) for r in rows], "{:.0f}"),
            ("  output", [r["usage"].get("output_tokens", 0) for r in rows], "{:.0f}"),
            ("requests", [r["turns"] for r in rows], "{:.0f}"),
            ("shell calls", [r["shell_calls"] for r in rows], "{:.0f}"),
            ("cost $", [r["cost"] for r in rows], "{:.2f}")):
        med, worst = median_and_worst(values)
        out.append(f"| {label} | {fmt.format(med)} | {fmt.format(worst)} |")
    out += ["", f"Interpretations: {sum(r['card'] for r in rows)}/{len(rows)} passed the first-turn checks. "
                f"Total cost ${sum(r['cost'] for r in rows):.2f}.", "", EXPLAIN.format(n=n)]
    return "\n".join(out)


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--agent", choices=sorted(drivers.DRIVERS), default=drivers.DEFAULT)
    parser.add_argument("--runs", type=int, default=10)
    parser.add_argument("--case", default="add-top-option", help="card case folder under evals/cards/")
    parser.add_argument("-j", "--concurrency", type=int, default=1)
    parser.add_argument("--out", help="report folder inside your home folder (default: evals/results/latency-<time>)")
    args = parser.parse_args(argv)
    sys.stdout.reconfigure(encoding="utf-8")
    out, refused = output_root.verified(args.out or REPO / "evals" / "results" /
                                        time.strftime("latency-%Y%m%d-%H%M%S"))
    if refused:  # checked before any session starts
        print(refused)
        return 2
    global cs
    cs = drivers.load(args.agent)
    case = eval_cases.load_card(REPO / "evals" / "cards" / args.case)
    practice = eval_cases.practice_files()
    began = time.monotonic()
    with ThreadPoolExecutor(max_workers=args.concurrency) as pool:
        rows = list(pool.map(lambda i: run_one(case.message, practice, i), range(1, args.runs + 1)))
    report = render(rows, case.message, args.runs) + f"\nWhole measurement: {time.monotonic() - began:.0f} s."
    out.write("report.md", report + "\n")
    print(report)
    print(f"\nReport: {out / 'report.md'}")
    return 0 if all(r["card"] for r in rows) else 1


if __name__ == "__main__":
    sys.exit(main())
