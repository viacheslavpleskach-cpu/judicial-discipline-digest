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


# ------------------------------------------------------------------ спільний збирач за налаштуваннями
MONTHS_EN = r"January|February|March|April|May|June|July|August|September|October|November|December|Jan\.?|Feb\.?|Mar\.?|Apr\.?|Jun\.?|Jul\.?|Aug\.?|Sept?\.?|Oct\.?|Nov\.?|Dec\.?"


MON_NUM = {m: i for i, m in enumerate(["jan", "feb", "mar", "apr", "may", "jun", "jul", "aug", "sep", "oct", "nov", "dec"], 1)}


def guess_date(text: str, href: str, year_rx=None):
    """Дата з тексту поруч із посиланням або з імені файлу; повертає (date|рядок року|None, точна?)."""
    m = re.search(r"(\d{1,2})/(\d{1,2})/(\d{4})", text)
    if m:
        try:
            return date(int(m.group(3)), int(m.group(1)), int(m.group(2))), True
        except ValueError:
            pass
    m = re.search(rf"({MONTHS_EN})\s+(\d{{1,2}}),?\s+(\d{{4}})", text)
    if m:
        mon = MON_NUM.get(m.group(1).lower().rstrip(".")[:3])
        try:
            if mon:
                return date(int(m.group(3)), mon, int(m.group(2))), True
        except ValueError:
            pass
    fn = urllib.parse.unquote(href)
    m = re.search(r"(20\d{2})[.\-_](\d{2})[.\-_](\d{2})", fn)
    if m:
        try:
            return date(int(m.group(1)), int(m.group(2)), int(m.group(3))), True
        except ValueError:
            pass
    if year_rx:
        m = re.search(year_rx, text + " " + fn)
        if m:
            y = int(m.group(1))
            return str(y + (2000 if y < 50 else 1900) if y < 100 else y), False
    m = re.search(r"/(20\d{2})/", fn)
    if m:
        return m.group(1), False
    return None, False


def collect_generic(src, cfg, since, until):
    page = _get(cfg["url"])
    m = re.search(r"(?s)<main.*?</main>", page)
    body = m.group(0) if m and not cfg.get("whole_page") else page
    parts = re.split(r'(<a[^>]+href=["\'][^"\'#]+["\'][^>]*>.*?</a>)', body, flags=re.S | re.I)
    out, seen = [], set()
    for i, part in enumerate(parts):
        mm = re.match(r'<a[^>]+href=["\']([^"\'#]+)["\'][^>]*>(.*?)</a>', part, re.S | re.I)
        if not mm:
            continue
        href, label = html.unescape(mm.group(1)), one_line(mm.group(2))
        if not re.search(cfg["href"], href, re.I):
            continue
        if cfg.get("keep") and not re.search(cfg["keep"], label + " " + href, re.I):
            continue
        if cfg.get("skip") and re.search(cfg["skip"], label + " " + href, re.I):
            continue
        url = urllib.parse.urljoin(cfg["url"], href)
        if url in seen:
            continue
        seen.add(url)
        after = one_line(" ".join(parts[i + 1:i + 2]))[:200]
        if cfg.get("date_before"):           # дата стоїть у рядку таблиці перед посиланням
            after = one_line(parts[i - 1] if i else "")[-200:]
        d, exact = guess_date(label + " " + after, href, cfg.get("year"))
        if d is None:
            continue
        dd = d if isinstance(d, date) else date(int(d), 12, 31)
        lookback = cfg.get("lookback", 0)     # для номерів за роком подання скарги, а не рішення
        if not in_range(dd, since, until) and not (isinstance(d, str) and since.year - lookback <= int(d) <= until.year):
            continue
        num = re.search(cfg["number"], label + " " + after + " " + href) if cfg.get("number") else None
        number = num.group(0) if num else urllib.parse.unquote(href.rsplit("/", 1)[-1])[:80]
        out.append(_ucand(src, number, d, label, cfg["url"], url, cfg.get("kind", "public decision"),
                          judge=label[:150], date_approx=not exact))
    return out


GENERIC = {
    "US-MN": {"url": "https://www.bjs.state.mn.us/board-and-panel-public-reprimands", "href": r"/file/",
              "keep": r"reprimand|censure|suspen|removal", "date_before": True, "kind": "Public reprimand (Board on Judicial Standards)"},
    "US-IN": {"url": "https://www.in.gov/courts/ojar/jd-process/disciplinary-opinions", "href": r"\.pdf|opinion\?Id=",
              "keep": r"In the Matter", "year": r"\b(\d{2})S-JD-", "number": r"\d{2}S-JD-\d+",
              "kind": "Indiana Supreme Court: judicial discipline opinion/order"},
    "US-AR": {"url": "https://jddc.arkansas.gov/commission-final-actions/", "href": r"\.pdf",
              "keep": r"^Judge", "kind": "Judicial Discipline & Disability Commission: final action"},
    "US-NC": {"url": "https://www.nccourts.gov/commissions/judicial-standards-commission/disciplinary-decisions-and-orders",
              "href": r"/assets/inline-files/", "skip": r"form|rules|jsc\d{2}-",
              "year": r"(?:^|[^\d])(20\d{2})(?:[^\d]|$)", "kind": "Supreme Court of North Carolina: judicial discipline order"},
    "US-KY": {"url": "https://kycourts.gov/Courts/Pages/Judicial-Conduct-Commission.aspx", "href": r"JCC(?:%20|\s)Actions",
              "skip": r"formal\s*proceedings", "whole_page": True, "kind": "Judicial Conduct Commission: order"},
    "US-GA": {"url": "https://gajqc.gov/", "href": r"/wp-content/uploads/",
              "keep": r"supreme court|disposition|reprimand|removal|suspen|censure|order|opinion",
              "skip": r"press release|public statement|candidate|annual report|rules|appointed",
              "kind": "Judicial Qualifications Commission / Supreme Court of Georgia"},
    "US-IL": {"url": "https://jib.illinois.gov/complaints-filed-with-the-courts-commission/orders-complaints.html",
              "href": r"\.pdf", "keep": r"\bCC\b", "year": r"\b(\d{2})\s*CC\s*\d", "number": r"\d{2}\s*CC\s*\d+",
              "lookback": 3, "kind": "Illinois Courts Commission: order (рік у номері — рік подання скарги)"},
}


def _make(src):
    return lambda since, until: collect_generic(src, GENERIC[src], since, until)


for _src in GENERIC:
    US_COLLECTORS[_src] = _make(_src)

US_SOURCES.update({
    "US-MN": "США, Міннесота — Board on Judicial Standards",
    "US-IN": "США, Індіана — Commission on Judicial Qualifications / Supreme Court",
    "US-IL": "США, Іллінойс — Courts Commission",
    "US-AR": "США, Арканзас — Judicial Discipline & Disability Commission",
    "US-NC": "США, Північна Кароліна — Supreme Court (Judicial Standards Commission)",
    "US-KY": "США, Кентуккі — Judicial Conduct Commission",
    "US-GA": "США, Джорджія — Judicial Qualifications Commission",
})


# ------------------------------------------------------------------ Нью-Мексико (WordPress REST API)
NM_API = "https://www.nmjsc.org/wp-json/wp/v2/posts"
NM_CATS = {25: "Disciplinary opinion (Supreme Court)", 26: "Public censure", 27: "Stipulation agreement / temporary suspension"}


def collect_US_NM(since, until):
    out, page = [], 1
    while page <= 5:
        q = urllib.parse.urlencode({"per_page": 100, "page": page, "categories": ",".join(map(str, NM_CATS)),
                                    "_fields": "date,link,title,categories"})
        st, txt = fetch(f"{NM_API}?{q}")
        if st == 400 and page > 1:
            break
        if st != 200:
            raise RuntimeError(f"HTTP {st}")
        import json
        items = json.loads(txt)
        if not items:
            break
        for x in items:
            title = one_line(x["title"]["rendered"])
            years = re.findall(r"(19\d{2}|20\d{2})", title)   # дата публікації на сайті — дата перенесення, не рішення
            if not years or not (since.year <= int(years[-1]) <= until.year):
                continue
            kind = NM_CATS.get((x.get("categories") or [0])[0], "decision")
            out.append(_ucand("US-NM", title[:80], years[-1], title, x["link"], x["link"], kind, judge=title[:120],
                              date_approx=True))
        page += 1
    return out


US_COLLECTORS["US-NM"] = collect_US_NM
US_SOURCES["US-NM"] = "США, Нью-Мексико — Judicial Standards Commission / Supreme Court"


# ------------------------------------------------------------------ Огайо
# Рішення щодо суддів ухвалює Верховний суд Огайо за доповіддю Board of Professional Conduct.
# Пошук Reporter of Decisions: суд = Supreme Court of Ohio, тема «Judges», роки з–по.
# Беремо «Judges—Misconduct» і «Judges—Alleged misconduct»; відводи (Affidavits of disqualification) — ні.
OH_URL = "https://www.supremecourt.ohio.gov/rod/docs/"


def _us_mdy(s):
    m = re.search(r"(\d{1,2})/(\d{1,2})/(\d{4})", s or "")
    return date(int(m[3]), int(m[1]), int(m[2])) if m else None


def collect_US_OH(since, until):
    page = _get(OH_URL)
    form = {n: html.unescape(v) for n, v in
            re.findall(r'<input type="hidden" name="([^"]+)" id="[^"]*" value="([^"]*)"', page)}
    p = "ctl00$MainContent$"
    form.update({p + "ddlCourt": "0", p + "ddlDecidedYearMin": str(since.year), p + "ddlDecidedYearMax": str(until.year),
                 p + "ddlCounty": "", p + "tbTopics": "Judges", p + "ddlRowsPerPage": "200", p + "btnSubmit": "Submit",
                 p + "tbQueryText": "", p + "tbCaseNumber": "", p + "tbAuthor": "", p + "tbWebCiteYear": "",
                 p + "tbWebCiteNumber": "", p + "tbCitation": ""})
    st, res = fetch(OH_URL, data=urllib.parse.urlencode(form).encode(),
                    headers={"Content-Type": "application/x-www-form-urlencoded"})
    if st != 200 or "This search returned" not in res:
        raise RuntimeError(f"HTTP {st} (пошук Огайо)")
    if re.search(r"Page\$2|>\s*2\s*</a>", res):
        raise RuntimeError("понад 200 результатів — потрібне гортання")
    out = []
    for row in re.findall(r"(?s)<tr[^>]*>(.*?)</tr>", res):
        cells = re.findall(r"(?s)<td[^>]*>(.*?)</td>", row)
        if len(cells) < 8:
            continue
        caption, caseno, topics = one_line(cells[0]), one_line(cells[1]), one_line(cells[2])
        if not re.match(r"Judges—(?:Alleged\s+)?misconduct", topics, re.I):
            continue
        d = _us_mdy(one_line(cells[5]))
        if not in_range(d, since, until):
            continue
        webcite = one_line(cells[7])
        href = re.search(r"href='([^']+\.pdf)'", cells[0]) or re.search(r'href="([^"]+\.pdf)"', cells[0])
        doc = html.unescape(href.group(1)) if href else ""
        sanction = topics.split("—")[-1].rstrip(".")
        out.append(_ucand("US-OH", webcite or caseno, d.isoformat(), f"{caption} ({webcite}) — {topics}", doc, doc,
                          "Supreme Court opinion", judge=caption, case_no=caseno, sanction=sanction))
    return out


US_COLLECTORS["US-OH"] = collect_US_OH
US_SOURCES["US-OH"] = "США, Огайо — Supreme Court (Board of Professional Conduct)"


# ------------------------------------------------------------------ Пенсильванія
# Court of Judicial Discipline: перелік справ за роком порушення, на сторінці справи — документи з датою в назві.
# Документи по суті (Opinion, Opinion and Order, Order Imposing Sanction, Judgment) — «judge»;
# «Order» / «Order of Court» без уточнення — «check» (може бути й остаточним, визначає обробка);
# тимчасові відсторонення, процесуальні накази й документи сторін — не беремо.
PA_BASE = "https://www.pacourts.us"
PA_LIST = PA_BASE + "/courts/court-of-judicial-discipline/court-cases"
PA_KEEP = re.compile(r"^(?:Per Curiam\s+)?(?:Opinion|Memorandum Opinion|Order and Opinion|Order Imposing|"
                     r"Sanction Order|Order of Sanction|Order and Judgment|Judgment|Final Order|Decision|"
                     r"Order (?:Accepting|Approving)\s+(?:the\s+)?(?:Stipulation|Agreement)|Order of Court Imposing)", re.I)
PA_SKIP = re.compile(r"Respondent|Board[’'`s]*\s|Motion|Brief|Memorandum of Law|Transcript|Witness|Exhibit|Petition|"
                     r"Concerning|Scheduling|Hearing Order|Pretrial|Pre-Trial|Interim|Suspended Without Pay|"
                     r"Ending Suspension|Continuance|conference judge|Appearance|Complaint|Denying", re.I)
PA_ORDER = re.compile(r"^Order(?: of Court)?\b", re.I)
PA_DATE = re.compile(r"([A-Za-z]+)\.?\s+(\d{1,2}),\s*(\d{4})")


def collect_US_PA(since, until):
    page = _get(PA_LIST)
    cases = []
    for href, label in links(page):
        m = re.search(r"(\d+)\s*JD\s*(\d{2,4})\b", label)
        if not m:
            continue
        y = int(m[2]) + (2000 if len(m[2]) == 2 else 0)
        if y < since.year - 3 or y > until.year:      # рішення по суті зазвичай через 1–2 роки після порушення
            continue
        cases.append((urllib.parse.urljoin(PA_BASE, href), label, f"{m[1]} JD {y}"))
    out, seen = [], set()
    for url, label, jd in cases:
        cp = _get(url)
        judge = re.sub(r"\s*-?\s*(?:No\.?\s*)?\d+\s*JD.*$", "", label).strip(" -,")
        for href, title in links(cp):
            if "/Storage/media/pdfs/" not in href:
                continue
            title = title.replace("‌", "").strip()
            core = re.sub(r"^[A-Za-z]+\.?\s+\d{1,2},\s*\d{4}\s*-\s*", "", title)   # формат «Nov. 6, 2025 - Order»
            if PA_SKIP.search(core):
                continue
            if PA_KEEP.search(core):
                pre = "judge"
            elif PA_ORDER.search(core):
                pre = "check"
            else:
                continue
            d = None
            dm = PA_DATE.search(title)
            if dm and dm[1][:3].lower() in MON_NUM:
                d = date(int(dm[3]), MON_NUM[dm[1][:3].lower()], int(dm[2]))
            if d is None:
                pm = re.search(r"/pdfs/(\d{4})(\d{2})(\d{2})/", href)
                d = date(int(pm[1]), int(pm[2]), int(pm[3])) if pm else None
            if not in_range(d, since, until):
                continue
            doc = urllib.parse.urljoin(PA_BASE, href)
            if doc in seen:
                continue
            seen.add(doc)
            c = _ucand("US-PA", f"{jd} {d.isoformat()}", d.isoformat(), f"{judge}, {jd} — {title}", url, doc,
                       core.split("(")[0].strip(), judge=judge, case_no=jd)
            if pre == "check":
                c.update(prefilter="check", reason="наказ суду без назви виду — чи остаточний, визначає обробка")
            out.append(c)
    return out


US_COLLECTORS["US-PA"] = collect_US_PA
US_SOURCES["US-PA"] = "США, Пенсильванія — Court of Judicial Discipline"


# ------------------------------------------------------------------ Мериленд
# З 11.12.2026 сторінка публічних дій Комісії доступна звичайному запиту (до того її збирало Chrome-завдання).
# Ідентифікатор — як у реєстрі Chrome-завдання: «US-MD:<останній сегмент шляху файлу>», тож дублів немає.
# Дат рішень на сторінці немає: рік — з номера справи CJD чи зі шляху постанови Верховного суду (/coa/РРРР/),
# дата приблизна (date_approx), тому період since/until не застосовується — беруться всі остаточні документи з 2024 року.
MD_PAGE = "https://www.mdcourts.gov/cjd/publicactions"
MD_FROM_YEAR = 2024
MD_FINAL = re.compile(r"^(Findings of Fact|(Public )?Reprimand$|Order\b)", re.I)


def collect_US_MD(since, until):
    page = _get(MD_PAGE)
    body = (re.search(r'(?s)<div[^>]+field--name-body.*?</article>', page) or [page])[0]
    out = []
    # кожна справа — пункт верхнього списку: «CJD 2024-033, … Прізвище, Ім'я» і вкладений список документів
    for m in re.finditer(r'(?s)<li[^>]*>\s*([^<]*CJD[^<]*?)<ol>(.*?)</ol>', body):
        head = one_line(m.group(1))
        cases = re.findall(r"(\d{4})-\d{3}", head)
        name = re.sub(r"^.*?(?:CJD[\s\d,&\-–.etal]*)", "", head).strip(" ,;&")
        for href, label in re.findall(r'<a[^>]+href="([^"]+)"[^>]*>(.*?)</a>', m.group(2), re.S):
            label = one_line(label)
            if not MD_FINAL.search(label) or re.search(r"Notice", label, re.I):
                continue
            url = urllib.parse.urljoin(MD_PAGE, html.unescape(href))
            path = urllib.parse.unquote(urllib.parse.urlsplit(url).path)
            fn = path.rsplit("/", 1)[-1]
            yr = re.search(r"/coa/(\d{4})/", path) or re.search(r"cjd(\d{4})", fn, re.I)
            year = int(yr.group(1)) if yr else (int(cases[0]) if cases else 0)
            if year < MD_FROM_YEAR:
                continue
            c = _ucand("US-MD", fn, str(year), f"{name} ({head.split(name)[0].strip(' ,')}) — {label}", MD_PAGE, url,
                       label, judge=name, date_approx=True, case_no=", ".join(re.findall(r"\d{4}-\d{3}", head)))
            out.append(c)
    if not out and "CJD" not in body:
        raise RuntimeError("перелік справ на сторінці не знайдено — можливо, змінилася розмітка")
    return out


US_COLLECTORS["US-MD"] = collect_US_MD
US_SOURCES["US-MD"] = "США, Мериленд — Commission on Judicial Disabilities / Supreme Court of Maryland"
