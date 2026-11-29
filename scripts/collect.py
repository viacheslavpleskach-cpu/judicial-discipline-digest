#!/usr/bin/env python3
"""
Збір кандидатів з усіх джерел за період → data/kandydaty.jsonl
Автор: В'ячеслав Плескач

  python3 -I scripts/collect.py --since 2024-01-01 --until 2026-11-29 [--sources CZ,US-TX] --run RUN_ID

Кандидат, що вже є в базі, не перезаписується (статус обробки зберігається); оновлюються лише
службові поля, якщо збирач повернув новіші дані. Підсумок — у консолі та у data/vytraty.csv (етап «zbir»).
"""
import argparse
import sys
import time
import traceback
from datetime import date
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
from common import DATA, log_cost, now_iso, read_jsonl, write_jsonl  # noqa: E402
import sources  # noqa: E402
import us_sources  # noqa: E402

COLLECTORS = dict(sources.COLLECTORS, **us_sources.US_COLLECTORS)

KANDYDATY = DATA / "kandydaty.jsonl"


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--since", required=True)
    ap.add_argument("--until", default=date.today().isoformat())
    ap.add_argument("--sources", default="")
    ap.add_argument("--run", default=now_iso()[:16].replace(":", ""))
    a = ap.parse_args()
    since, until = date.fromisoformat(a.since), date.fromisoformat(a.until)
    wanted = [c.strip().upper() for c in a.sources.split(",") if c.strip()] or list(COLLECTORS)

    base = {c["id"]: c for c in read_jsonl(KANDYDATY)}
    report = []
    for code in wanted:
        if code not in COLLECTORS:
            continue
        t0 = time.time()
        try:
            got = COLLECTORS[code](since, until)
            err = ""
        except Exception as e:  # один суд не зупиняє інші
            got, err = [], f"{type(e).__name__}: {e}"
            traceback.print_exc(limit=2)
        added = 0
        for c in got:
            c["collected_at"] = now_iso()
            if c["id"] in base:
                old = base[c["id"]]
                for k in ("doc_url", "url", "text_inline", "title_orig"):
                    if c.get(k) and not old.get(k):
                        old[k] = c[k]
                continue
            c["status"] = "new" if c["prefilter"] != "excluded" else "excluded"
            base[c["id"]] = c
            added += 1
        by = {p: sum(1 for c in got if c["prefilter"] == p) for p in ("judge", "check", "excluded")}
        report.append((code, len(got), added, by, round(time.time() - t0), err))
        log_cost(a.run, "zbir", code, "", symvoly=sum(len(c.get("text_inline") or "") for c in got),
                 prymitka=f"знайдено {len(got)}, нових {added}, judge {by['judge']}, check {by['check']}, "
                          f"excluded {by['excluded']}{', ПОМИЛКА ' + err if err else ''}")

    write_jsonl(KANDYDATY, sorted(base.values(), key=lambda c: (c["src"], str(c.get("date") or ""), c["id"])))
    print(f"\nПеріод {since} — {until}")
    print(f"{'джерело':<8}{'знайдено':>9}{'нових':>7}{'судді':>7}{'перев.':>8}{'відсіяно':>10}{'сек':>6}  помилка")
    for code, n, added, by, sec, err in report:
        print(f"{code:<8}{n:>9}{added:>7}{by['judge']:>7}{by['check']:>8}{by['excluded']:>10}{sec:>6}  {err}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
