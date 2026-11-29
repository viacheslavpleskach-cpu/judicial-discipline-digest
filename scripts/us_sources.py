"""
Збирачі для органів штатів США (доступних з хмари). Автор: В'ячеслав Плескач

Той самий формат кандидатів, що й у sources.py. Коди джерел — «US-<штат>».
Беруться лише публічні рішення щодо суддів (стягнення, остаточні рішення); закриття скарг
без стягнення і процесуальні документи відсіюються.
"""
import html
import re
import urllib.parse
from datetime import date

from common import blocked, fetch, one_line, strip_html, to_date
from sources import cand, in_range, links

US_SOURCES = {
    "US-CA": "США, Каліфорнія — Commission on Judicial Performance",
    "US-AZ": "США, Аризона — Commission on Judicial Conduct",
    "US-TX": "США, Техас — State Commission on Judicial Conduct",
    "US-NV": "США, Невада — Commission on Judicial Discipline",
    "US-WV": "США, Західна Вірджинія — Judicial Investigation Commission",
    "US-AL": "США, Алабама — Court of the Judiciary",
}


def _get(url, **kw):
    st, page = fetch(url, **kw)
    if st != 200 or blocked(page) or re.search(r"Pardon Our Interruption|leastFactor", page[:20000]):
        raise RuntimeError(f"HTTP {st} {url}")
    return page


def _ucand(src, number, d, title, url, doc, kind, judge="", **extra):
    c = cand(src, number, d, title, url, doc, kind=kind, prefilter="judge", lang="en",
             reason=f"публічне рішення: {kind}", judge=judge, **extra)
    c["body"] = US_SOURCES[src]
    return c


# ------------------------------------------------------------------ Каліфорнія
CA_PAGE = "https://cjp.ca.gov/decisions_by_type_of_discipline/"


def collect_US_CA(since, until):
    page = _get(CA_PAGE)
    m = re.search(r"(?s)<main.*?</main>|<div[^>]+id=\"main-content\".*", page)
    body = m.group(0) if m else page
    out, kind = [], ""
    for mm in re.finditer(r'<(h[2-5]|strong)[^>]*>(.*?)</\1>|<a[^>]+href="([^"]+\.pdf)"[^>]*>(.*?)</a>', body, re.S | re.I):
        if mm.group(1):
            head = one_line(mm.group(2))
            if head and len(head) < 80 and not re.search(r"\d{4}", head):
                kind = head
            continue
        href, label = html.unescape(mm.group(3)), one_line(mm.group(4))
        up = re.search(r"/uploads/sites/40/(\d{4})/(\d{2})/", href)
        fn = urllib.parse.unquote(href.rsplit("/", 1)[-1])
        dm = re.search(r"(\d{1,2})[-_.](\d{1,2})[-_.](\d{2})(?:\D|$)", fn)
        d = None
        if dm:
            try:
                d = date(2000 + int(dm.group(3)), int(dm.group(1)), int(dm.group(2)))
            except ValueError:
                d = None
        if d is None and up:
            d = date(int(up.group(1)), int(up.group(2)), 1)
        if not in_range(d, since, until):
            continue
        url = urllib.parse.urljoin(CA_PAGE, href)
        out.append(_ucand("US-CA", fn.rsplit(".", 1)[0], d, f"{label}: {kind}", CA_PAGE, url, kind or "decision",
                          judge=label.title(), date_approx=not bool(dm)))
    return out


# ------------------------------------------------------------------ Аризона
AZ_YEAR = "https://azcjc.azcourts.gov/PublicDecisions/{y}.aspx"
AZ_KEEP = {"REM": "Removal", "SUS": "Suspension", "CEN": "Censure", "REP": "Reprimand", "PDS": "Other public disposition"}


def collect_US_AZ(since, until):
    out = []
    for y in range(since.year, until.year + 1):
        try:
            page = _get(AZ_YEAR.format(y=y))
        except RuntimeError:
            continue
        for part in re.split(r'<div id="grid', page)[1:]:
            code = part[:3]
            if code not in AZ_KEEP:
                continue
            for row in re.findall(r"<tr[^>]*>\s*<td class=\"reg3\">(.*?)</tr>", part, re.S):
                cells = [one_line(c) for c in re.findall(r"(?:^|<td[^>]*>)(.*?)</td>", row, re.S)]
                href = re.search(r"href=['\"]([^'\"]+\.pdf)", row, re.I)
                if not href or len(cells) < 4:
                    continue
                number, judge, disp = cells[0], cells[1], cells[3]
                url = urllib.parse.urljoin("https://azcjc.azcourts.gov/", href.group(1))
                out.append(_ucand("US-AZ", number, str(y), f"{judge}: {disp}", AZ_YEAR.format(y=y), url,
                                  AZ_KEEP[code], judge=judge, outcome_orig=disp, date_approx=True))
    return out


# ------------------------------------------------------------------ Техас
TX_FY = "https://www.scjc.texas.gov/discipline/public-sanctions/fy{y}/"


def collect_US_TX(since, until):
    out = []
    for fy in range(since.year, until.year + 2):            # фінансовий рік починається у вересні
        try:
            page = _get(TX_FY.format(y=fy))
        except RuntimeError:
            continue
        for row in re.findall(r"<tr[^>]*>(.*?)</tr>", page, re.S):
            cells = [one_line(c) for c in re.findall(r"<td[^>]*>(.*?)</td>", row, re.S)]
            href = re.search(r'href="([^"]+\.pdf)"', row, re.I)
            if len(cells) < 5 or not href:
                continue
            judge, issued, court, numbers, action = cells[:5]
            d = None
            dm = re.match(r"(\d{1,2})/(\d{1,2})/(\d{2,4})", issued)
            if dm:
                yy = int(dm.group(3))
                d = date(yy + 2000 if yy < 100 else yy, int(dm.group(1)), int(dm.group(2)))
            if not in_range(d, since, until):
                continue
            url = urllib.parse.urljoin(TX_FY.format(y=fy), html.unescape(href.group(1)))
            out.append(_ucand("US-TX", f"{numbers} ({judge})", d, f"{judge}, {court}: {action}", TX_FY.format(y=fy),
                              url, action, judge=judge, court=court))
    return out


# ------------------------------------------------------------------ Невада
NV_YEAR = "https://judicial.nv.gov/discipline-commission/commission-decisions/{y}-decisions/"


def collect_US_NV(since, until):
    out, seen = [], set()
    for y in range(since.year, until.year + 1):
        try:
            page = _get(NV_YEAR.format(y=y))
        except RuntimeError:
            continue
        for href, label in links(page):
            if not href.lower().endswith(".pdf") or "/Discipline/" not in href or not re.search(r"Case No", label):
                continue
            url = urllib.parse.urljoin(NV_YEAR.format(y=y), href)
            if url in seen:
                continue
            seen.add(url)
            fn = urllib.parse.unquote(href.rsplit("/", 1)[-1])
            dm = re.search(r"(\d{4})\.(\d{2})\.(\d{2})", fn)
            d = date(int(dm.group(1)), int(dm.group(2)), int(dm.group(3))) if dm else None
            if d is not None and not in_range(d, since, until):
                continue
            kind = "Stipulation and Order" if "Stipulation" in fn else ("Findings, Conclusions and Discipline" if "Findings" in fn
                                                                         else ("Formal Statement of Charges" if "Charges" in fn else "decision"))
            if "Charges" in kind or "Notice" in fn:
                continue                                    # обвинувачення і повідомлення — не рішення
            number = re.search(r"Case Nos?\.\s*(.+)$", label)
            out.append(_ucand("US-NV", number.group(1) if number else fn, d or str(y), f"{label}: {kind}",
                              NV_YEAR.format(y=y), url, kind, judge=label.split(" - ")[0], date_approx=d is None))
    return out


# ------------------------------------------------------------------ Західна Вірджинія
WV_PAGE = "https://www.courtswv.gov/legal-community/judicial-investigation/admonishments"


def collect_US_WV(since, until):
    page = _get(WV_PAGE, retries=3, pause=3)
    out = []
    for href, label in links(page):
        if not href.lower().endswith(".pdf") or "pubfilesmnt" not in href:
            continue
        ym = re.search(r"pubfilesmnt/(\d{4})-(\d{2})/", href)
        d = date(int(ym.group(1)), int(ym.group(2)), 1) if ym else None
        if not in_range(d, since, until):
            continue
        url = urllib.parse.urljoin(WV_PAGE, href)
        num = re.search(r"Complaint\s*(?:No\.?)?\s*([\d\-]+)", label, re.I)
        out.append(_ucand("US-WV", num.group(1) if num else urllib.parse.unquote(href.rsplit("/", 1)[-1])[:-4], d,
                          label, WV_PAGE, url, "Public admonishment", judge=re.sub(r"^In the Matter of:?\s*,?\s*", "", label)[:120],
                          date_approx=True))
    return out


# ------------------------------------------------------------------ Алабама
AL_PAGES = ["https://judicial.alabama.gov/appellate/judiciary", "https://judicial.alabama.gov/Appellate/JudiciaryArchive"]
AL_FINAL = re.compile(r"final judgment|judgment of the court|final order|opinion|order of removal|order of suspension|censure", re.I)


def collect_US_AL(since, until):
    out, seen = [], set()
    for p in AL_PAGES:
        try:
            page = _get(p)
        except RuntimeError:
            continue
        for href, label in links(page):
            if "/docs/judiciary/" not in href or not AL_FINAL.search(label + " " + href):
                continue
            url = urllib.parse.urljoin(p, href)
            if url in seen:
                continue
            seen.add(url)
            dm = re.match(r"(\d{2})/(\d{2})/(\d{4})", label)
            d = date(int(dm.group(3)), int(dm.group(1)), int(dm.group(2))) if dm else None
            if d is None:
                fm = re.search(r"(20\d{2})(\d{2})(\d{2})", href)
                d = date(int(fm.group(1)), int(fm.group(2)), int(fm.group(3))) if fm else None
            if not in_range(d, since, until):
                continue
            case = re.search(r"COJ\s*-?(\d+)", href, re.I)
            out.append(_ucand("US-AL", f"COJ {case.group(1)} — {label[10:].strip()[:60]}" if case else label[:80], d, label,
                              p, url, "Court of the Judiciary: final judgment", case=f"COJ {case.group(1)}" if case else ""))
    return out


US_COLLECTORS = {
    "US-CA": collect_US_CA, "US-AZ": collect_US_AZ, "US-TX": collect_US_TX, "US-NV": collect_US_NV,
    "US-WV": collect_US_WV, "US-AL": collect_US_AL,
}
