"""Runs every evaluation case and writes evaluation/RESULTS.md (pass/fail per case, plus what still fails).

    python evaluation/run_eval.py            # rules mode (no key needed), or model mode if a key is set
    python evaluation/run_eval.py --rules    # force rules mode even if a key exists

It uses the same validation, storage, pipeline and chat code as the HTTP service, but loads data directly
(no network) so the run takes seconds. HTTP behaviour is covered separately by tests/test_api_e2e.py.
"""
from __future__ import annotations

import argparse
import json
import os
import pathlib
import statistics
import sys
import tempfile
import time

HERE = pathlib.Path(__file__).resolve().parent
sys.path.insert(0, str(HERE.parent))

from app import config, db, llm_client, pipeline  # noqa: E402
from evaluation import harness  # noqa: E402

SAMPLE = json.loads((HERE.parent / "feed" / "data.json").read_text(encoding="utf-8"))


def fresh_db() -> None:
    config.DB_PATH = tempfile.mktemp(suffix=".db")


# ---------------------------------------------------------------------------------------------------------
def run_article_case(case: dict) -> list:
    """Returns a list of failure strings (empty = pass)."""
    fresh_db()
    rejected = harness.load(SAMPLE["companies"], case["articles"])
    exp, fails = case["expect"], []
    with db.connect() as conn:
        if "rejected" in exp and sorted(rejected) != sorted(exp["rejected"]):
            fails.append("rejected %s, expected %s" % (sorted(rejected), sorted(exp["rejected"])))
        for ticker, wanted in exp.get("timeline", {}).items():
            actual = pipeline.timeline(conn, ticker)
            if len(actual) != len(wanted):
                fails.append("%s: %d events %s, expected %d" % (ticker, len(actual), [(e["event_type"], e["status"], e["value"]) for e in actual], len(wanted)))
                continue
            for w in wanted:
                if not any(all(a.get(k) == v if k != "article_ids" else set(a[k]) == set(v) for k, v in w.items()) for a in actual):
                    fails.append("%s: no event matching %s; got %s" % (ticker, w, [{k: a[k] for k in ("event_type", "status", "value", "article_ids")} for a in actual]))
        for ticker, by_article in exp.get("sentiment", {}).items():
            rows = {r["article_id"]: r for r in pipeline.sentiment(conn, ticker)}
            for aid, label in by_article.items():
                got = rows.get(aid, {}).get("sentiment")
                if got != label:
                    fails.append("%s/%s sentiment %s, expected %s" % (ticker, aid, got, label))
        for ticker, ids in exp.get("absent_sentiment", {}).items():
            rows = {r["article_id"] for r in pipeline.sentiment(conn, ticker)}
            for aid in ids:
                if aid in rows:
                    fails.append("%s wrongly has sentiment from %s" % (ticker, aid))
        for key, want in (("quote_contains", True), ("quote_not_contains", False)):
            for ticker, by_article in exp.get(key, {}).items():
                rows = {r["article_id"]: r for r in pipeline.sentiment(conn, ticker)}
                for aid, text in by_article.items():
                    quote = rows.get(aid, {}).get("quote", "")
                    if (text in quote) != want:
                        fails.append("%s/%s quote %r %s %r" % (ticker, aid, quote, "lacks" if want else "contains", text))
    return fails


def run_chat_case(case: dict, latencies: list) -> list:
    fresh_db()
    harness.load(SAMPLE["companies"], SAMPLE["articles"])
    fails = []
    for i, turn in enumerate(case["turns"], 1):
        session = "%s-%s" % (case["id"], turn.get("session", "default"))
        started = time.perf_counter()
        r = harness.ask(session, turn["msg"])
        latencies.append((time.perf_counter() - started) * 1000)
        problems = []
        if r["intent"] != turn["intent"]:
            problems.append("intent %s, expected %s" % (r["intent"], turn["intent"]))
        if "tickers" in turn and r["tickers"] != turn["tickers"]:
            problems.append("tickers %s, expected %s" % (r["tickers"], turn["tickers"]))
        if "tickers_set" in turn and set(r["tickers"]) != set(turn["tickers_set"]):
            problems.append("tickers %s, expected set %s" % (r["tickers"], turn["tickers_set"]))
        if "confirm" in turn and r["needs_confirmation"] != turn["confirm"]:
            problems.append("needs_confirmation %s, expected %s" % (r["needs_confirmation"], turn["confirm"]))
        for text in turn.get("contains", []):
            if text.lower() not in r["reply"].lower():
                problems.append("reply lacks %r" % text)
        for text in turn.get("not_contains", []):
            if text.lower() in r["reply"].lower():
                problems.append("reply contains %r" % text)
        if turn.get("ids_nonempty") and not r["article_ids"]:
            problems.append("article_ids empty")
        if problems:
            fails.append("turn %d %r: %s | reply: %s" % (i, turn["msg"], "; ".join(problems), r["reply"][:140]))
    return fails


# ---------------------------------------------------------------------------------------------------------
def main() -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("--rules", action="store_true", help="force rules mode")
    args = parser.parse_args()
    if args.rules:
        config.EXTRACTOR = "rules"
    mode = pipeline.extraction_mode()
    articles = json.loads((HERE / "article_cases.json").read_text(encoding="utf-8"))
    chats = json.loads((HERE / "chat_cases.json").read_text(encoding="utf-8"))

    a_results = [(c, run_article_case(c)) for c in articles]
    latencies: list = []
    c_results = []
    for c in chats:
        if c.get("needs_model") and mode != "llm":
            c_results.append((c, None))       # cannot be run without a key; reported as skipped, not as a pass
        else:
            c_results.append((c, run_chat_case(c, latencies)))

    a_pass = sum(1 for _, f in a_results if f == [])
    c_pass = sum(1 for _, f in c_results if f == [])
    c_skip = sum(1 for _, f in c_results if f is None)
    lines = ["# Evaluation results", "",
             "Mode: **%s**%s. Generated by `python evaluation/run_eval.py`; do not edit by hand." %
             (mode, "" if mode == "rules" else " (model %s)" % llm_client.model_name()), "",
             "| Suite | Cases | Passed | Failed | Skipped |", "|---|---|---|---|---|",
             "| Article cases | %d | %d | %d | 0 |" % (len(a_results), a_pass, len(a_results) - a_pass),
             "| Chat cases (%d messages) | %d | %d | %d | %d |" % (sum(len(c["turns"]) for c in chats), len(c_results), c_pass,
                                                                  len(c_results) - c_pass - c_skip, c_skip), ""]
    if latencies:
        lines += ["Chat latency over %d messages (%s mode, in-process): median %.1f ms, p95 %.1f ms, max %.1f ms." %
                  (len(latencies), mode, statistics.median(latencies), sorted(latencies)[int(len(latencies) * 0.95) - 1], max(latencies)), ""]
    lines += ["## Article cases", "", "| ID | Case | Result |", "|---|---|---|"]
    for c, f in a_results:
        lines.append("| %s | %s | %s |" % (c["id"], c["name"], "PASS" if not f else "**FAIL**"))
    lines += ["", "## Chat cases", "", "| ID | Case | Result |", "|---|---|---|"]
    for c, f in c_results:
        lines.append("| %s | %s | %s |" % (c["id"], c["name"], "SKIPPED (needs a model key)" if f is None else "PASS" if not f else "**FAIL**"))
    failing = [(c, f) for c, f in a_results + c_results if f]
    lines += ["", "## What still fails (details)", ""]
    if not failing:
        lines.append("Nothing failed in this run.")
    for c, f in failing:
        lines.append("### %s: %s" % (c["id"], c["name"]))
        lines += ["- " + x for x in f] + [""]
    out = HERE / "RESULTS.md"
    out.write_text("\n".join(lines).rstrip() + "\n", encoding="utf-8")
    print("\n".join(lines[:12]))
    print("... full report: %s" % out)
    return 1 if failing else 0


if __name__ == "__main__":
    sys.exit(main())
