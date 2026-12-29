"""Show what monitoring recorded: cost, speed, reading, mistakes and quality.

Free: it only reads saved data.

Usage:
    uv run -m snemovna.report                    # all runs, and a report on the last one
    uv run -m snemovna.report <run>              # one run; "ask" is every question from snemovna.ask
    uv run -m snemovna.report <before> <after>   # two runs side by side, only the questions they share

Answers differ each time, also without a change in the code. A small difference between two runs proves nothing.
"""

import argparse
from collections.abc import Iterable
from pathlib import Path
from statistics import mean, median

from pydantic import TypeAdapter

from snemovna.download import PROJECT_DIR
from snemovna.judge import CHECKS
from snemovna.judge_answers import JudgedAnswer
from snemovna.trace import PRICES, Trace, TraceStore

ANSWERS_DIR = PROJECT_DIR / "data" / "answers"
MOST_SHOWN = 3


def load_judged(run: str, folder: Path = ANSWERS_DIR) -> list[JudgedAnswer]:
    """What the judge said about the run. Empty if nobody asked it."""
    path = folder / run / "verdicts.json"
    return TypeAdapter(list[JudgedAnswer]).validate_json(path.read_bytes()) if path.exists() else []


def dollars_of(trace: Trace) -> float | None:
    """None if we don't know the price of some request, because a sum without it would look too cheap."""
    prices = [call.dollars for call in trace.calls]
    return None if None in prices else sum(prices)


def share(count: int, total: int) -> str:
    return f"{count} of {total}"


def join(values: Iterable[str]) -> str:
    return ", ".join(sorted(set(values)))


def cost_parts(traces: list[Trace]) -> dict[str, float]:
    """How much of the price each kind of token makes, from our price list."""
    parts = {"new text": 0.0, "from cache": 0.0, "writing": 0.0}
    for trace in traces:
        price = PRICES.get(trace.model.split("/")[-1])
        if price is None:
            return {}
        for call in trace.calls:
            normal = call.input_tokens - call.cached_tokens - call.cache_write_tokens
            parts["new text"] += normal * price.input + call.cache_write_tokens * price.cache_write
            parts["from cache"] += call.cached_tokens * price.cache_read
            parts["writing"] += call.output_tokens * price.output  # with thinking
    total = sum(parts.values())
    return {name: dollars / total for name, dollars in parts.items()} if total else {}


def measure(traces: list[Trace], judged: list[JudgedAnswer]) -> dict[str, str]:
    """The rows of the report: name and value."""
    total = len(traces)
    prices = [dollars_of(trace) for trace in traces]
    parts = cost_parts(traces)
    answered = [trace for trace in traces if trace.answer is not None]
    corrected = [trace for trace in answered if trace.mistakes and not trace.gave_up]
    scored = [item for item in judged if item.judgement]

    rows = {
        "code": join(trace.version for trace in traces),
        "model": join(trace.model for trace in traces),
        "answers": str(total),
        "COST": "",
        "per 1,000 answers": "unknown" if None in prices else f"${mean(prices) * 1000:.2f}",
        **{f"  {name}": f"{parts[name]:.0%}" if parts else "unknown" for name in ("new text", "from cache", "writing")},
        "SPEED": "",
        "typical answer": f"{median(trace.seconds for trace in traces):.1f} s",
        "slowest answer": f"{max(trace.seconds for trace in traces):.1f} s",
        "  waiting for the LLM": f"{mean(sum(call.seconds for call in trace.calls) for trace in traces):.1f} s on average",
        "  our lookups": f"{mean(sum(step.seconds for step in trace.lookups) for trace in traces):.1f} s on average",
        "READING (average)": "",
        "lookups": f"{mean(len(trace.lookups) for trace in traces):.1f}",
        "sources read": f"{mean(len(trace.read) for trace in traces):.1f}",
        "sources cited": f"{mean(len(trace.cited) for trace in traces):.1f}",
        "SAFETY": "",
        "mistake corrected": share(len(corrected), total),
        "refused": share(sum(trace.refused for trace in traces), total),
        "gave up": share(sum(trace.gave_up for trace in traces), total),
        "cut off": share(sum(not trace.is_complete for trace in answered), total),
        "failed": share(total - len(answered), total),
        "QUALITY (judge)": "" if scored else "not judged",
    }
    if scored:
        rows["good"] = share(sum(item.is_good for item in scored), len(scored))
        rows |= {f"  {name}": share(sum(name not in item.failed for item in scored), len(scored)) for name in CHECKS}
        if len(scored) < len(judged):
            rows["  not judged"] = str(len(judged) - len(scored))
    return rows


def format_table(names: list[str], columns: list[dict[str, str]]) -> str:
    labels = list(dict.fromkeys(label for column in columns for label in column))
    lines = [("", *names), *((label, *(column.get(label, "-") for column in columns)) for label in labels)]
    widths = [max(len(line[number]) for line in lines) for number in range(len(names) + 1)]
    return "\n".join("  ".join(text.ljust(width) for text, width in zip(line, widths)).rstrip() for line in lines)


def worth_a_look(traces: list[Trace]) -> str:
    """The most expensive and the slowest answers, and all that failed, gave up or were refused."""
    known = [(dollars, trace) for trace in traces if (dollars := dollars_of(trace)) is not None]
    lines = ["Most expensive:"]
    lines += [f"  ${dollars:.4f}  {trace.question}" for dollars, trace in sorted(known, key=lambda pair: -pair[0])[:MOST_SHOWN]]
    lines.append("Slowest:")
    lines += [f"  {trace.seconds:6.1f} s  {trace.question}" for trace in sorted(traces, key=lambda trace: -trace.seconds)[:MOST_SHOWN]]
    if bad := [trace for trace in traces if trace.error or trace.gave_up]:
        lines.append("Without an answer:")
        lines += [f"  {trace.question} ({trace.error or '; '.join(trace.mistakes)})" for trace in bad]
    if refused := [trace for trace in traces if trace.refused]:
        lines.append("Refused:")
        lines += [f"  {trace.question}" for trace in refused]
    return "\n".join(lines)


def compare(names: list[str], runs: list[list[Trace]], judged: list[list[JudgedAnswer]]) -> str:
    """Two runs side by side. Other questions cost something else, so only the shared ones count."""
    shared = {trace.question for trace in runs[0]} & {trace.question for trace in runs[1]}
    if not shared:
        return "These runs have no question in common, so they can't be compared."
    columns = [
        measure([t for t in traces if t.question in shared], [item for item in verdicts if item.answer.question in shared])
        for traces, verdicts in zip(runs, judged)
    ]
    left_out = len({trace.question for traces in runs for trace in traces} - shared)
    note = f"{len(shared)} shared questions" + (f", {left_out} left out because only one run has them" if left_out else "")
    return f"{note}\n\n{format_table(names, columns)}"


def main() -> None:
    parser = argparse.ArgumentParser(description="Show what monitoring recorded.")
    parser.add_argument("runs", nargs="*", help="no run, one, or two to compare")
    names = parser.parse_args().runs
    if len(names) > 2:
        parser.error("give two runs at most")

    store = TraceStore()
    known = store.runs()
    if not known:
        print("Nothing is recorded yet. Ask something with: uv run -m snemovna.ask")
        return
    if unknown := [name for name in names if name not in known]:
        parser.error(f"there is no run {', '.join(unknown)}. Recorded: {', '.join(known)}")
    if not names:
        print("\n".join(f"{name}  {count} answers" for name, count in known.items()) + "\n")
        names = [list(known)[-1]]

    runs, judged = [store.load(name) for name in names], [load_judged(name) for name in names]
    if len(names) == 2:
        print(compare(names, runs, judged))
    else:
        print(format_table(names, [measure(runs[0], judged[0])]))
        print(f"\n{worth_a_look(runs[0])}")


if __name__ == "__main__":
    main()
