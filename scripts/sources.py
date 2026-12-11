"""
Збирачі кандидатів: рішення у дисциплінарних (і, для Фінляндії, кримінальних) справах щодо суддів.
Автор: В'ячеслав Плескач

Кожна функція collect_XX(since, until) повертає список кандидатів:
  id, src, body, date, number, kind_orig, title_orig, url, doc_url, lang, prefilter, reason, text_inline, source
prefilter:  judge     — за формальними ознаками це рішення щодо судді;
            check     — потрібна перевірка змісту (судді чи інша професія, рішення по суті чи процесуальне);
            excluded  — відсіяно (зберігається для журналу, на обробку не йде).

Лише звичайні HTTP-запити. Якщо сайт показує перевірку браузера або блокує запит, збирач повертає
порожній список і помилку: обхідних шляхів не шукати.
"""
import html
import http.cookiejar
import json
import re
import urllib.parse
import urllib.request
from datetime import date

from common import UA, blocked, fetch, iso, one_line, strip_html, to_date

SOURCES = {
    "CZ": "Чехія — Вищий адміністративний суд (дисциплінарні сенати щодо суддів, реєстр Kss)",
    "LV-TDK": "Латвія — Дисциплінарна колегія суддів (Tiesnešu disciplinārkolēģija)",
    "LV-DT": "Латвія — Дисциплінарний суд при Верховному суді (Disciplinārtiesa)",
    "SK": "Словаччина — Вищий адміністративний суд (дисциплінарні сенати)",
    "CA-ON": "Канада, Онтаріо — Судова рада Онтаріо (Ontario Judicial Council)",
    "RS": "Сербія — Висока судова рада (дисциплінарні органи)",
    "FI": "Фінляндія — Верховний суд (прецеденти щодо суддів, зокрема кримінальні)",
    "LT-TGT": "Литва — Суд честі суддів (Teisėjų garbės teismas)",
    "LT-TEDK": "Литва — Комісія з етики та дисципліни суддів (Teisėjų etikos ir drausmės komisija)",
}


def cand(src, number, d, title, url, doc_url="", kind="", prefilter="check", reason="", text="", source="",
         lang="", **extra):
    rid = f"{src}:{re.sub(r'\s+', ' ', number).strip()}"
    c = {"id": rid, "src": src, "body": SOURCES.get(src, src), "date": iso(d) if not isinstance(d, str) else d,
         "number": number.strip(), "kind_orig": kind, "title_orig": one_line(title)[:800], "url": url,
         "doc_url": doc_url or url, "lang": lang, "prefilter": prefilter, "reason": reason,
         "text_inline": text, "source": source or "офіційний сайт"}
    c.update(extra)
    return c


def in_range(d, since, until):
    return d is not None and since <= d <= until


def links(page: str):
    for href, label in re.findall(r'<a[^>]+href="([^"]+)"[^>]*>(.*?)</a>', page, re.S | re.I):
        yield html.unescape(href), one_line(label)


# --------------------------------------------------------------- Чехія: NSS, реєстр Kss
CZ_BASE = "https://vyhledavac.nssoud.cz/"
CZ_REG_KSS = "51"          # ідентифікатор реєстру Kss у довіднику пошуковика
_P_REG = "vyhledavaciSekce[0].vyhledavaciPodminka[2].vyhledavaciPodminkaHodnota[1].HodnotaCiselnikPolozky"
_P_FROM = "vyhledavaciSekce[1].vyhledavaciPodminka[0].vyhledavaciPodminkaHodnota[0].HodnotaDatumACasOd"
_P_TO = "vyhledavaciSekce[1].vyhledavaciPodminka[0].vyhledavaciPodminkaHodnota[0].HodnotaDatumACasDo"


def collect_CZ(since, until):
    cj = http.cookiejar.CookieJar()
    op = urllib.request.build_opener(urllib.request.HTTPCookieProcessor(cj))
    op.addheaders = [("User-Agent", UA)]
    page = op.open(CZ_BASE, timeout=90).read().decode("utf-8", "ignore")
    form = re.search(r'<form id="findform".*?</form>', page, re.S)
    if not form:
        raise RuntimeError("форму пошуку NSS не знайдено")
    fields = []
    for m in re.finditer(r"<(input|select|textarea)\b[^>]*>", form.group(0)):
        tag = m.group(0)
        n = re.search(r'name="([^"]+)"', tag)
        if not n:
            continue
        name = html.unescape(n.group(1))
        typ = (re.search(r'type="([^"]+)"', tag) or [None, ""])[1]
        v = re.search(r'value="([^"]*)"', tag)
        v = html.unescape(v.group(1)) if v else ""
        if typ in ("checkbox", "radio") and "checked" not in tag:
            continue
        if typ == "submit" and name != "btSubmit":
            continue
        if name == _P_REG:
            v = "Kss"
        elif name == _P_FROM:
            v = since.strftime("%d.%m.%Y")
        elif name == _P_TO:
            v = until.strftime("%d.%m.%Y")
        fields.append((name, v))
    fields.append((_P_REG + "Selected", CZ_REG_KSS))
    req = urllib.request.Request(CZ_BASE, data=urllib.parse.urlencode(fields).encode(),
                                 headers={"Content-Type": "application/x-www-form-urlencoded"})
    res = op.open(req, timeout=120).read().decode("utf-8", "ignore")
    total = re.search(r"Počet nalezených záznamů:\s*(\d+)", strip_html(res))
    out = []
    for row in re.findall(r"<tr[^>]*>(.*?)</tr>", res, re.S)[1:]:
        cells = [one_line(c) for c in re.findall(r"<td[^>]*>(.*?)</td>", row, re.S)]
        if len(cells) < 7:
            continue
        doc = re.search(r"/DokumentOriginal/Html/(\d+)", row)
        d = to_date(cells[2])
        number = re.sub(r"\s*-\s*\d+$", "", cells[3])           # «11 Kss 3/2024 - 100» → «11 Kss 3/2024»
        if not doc or not in_range(d, since, until):
            continue
        url = CZ_BASE.rstrip("/") + "/DokumentOriginal/Html/" + doc.group(1)
        out.append(cand("CZ", cells[3], d, f"{cells[4]}; {cells[5]}; výrok: {cells[6]}", url, url,
                        kind=cells[5], prefilter="judge", reason=f"реєстр Kss; {cells[6]}", lang="cs",
                        case=number, outcome_orig=cells[6]))
    if total and int(total.group(1)) > len(out) and int(total.group(1)) > 20:
        # пошуковик показує сторінками; для дисциплінарного реєстру обсяг малий, тож попереджаємо
        print(f"  CZ: на сайті {total.group(1)} записів, прочитано {len(out)} — перевірити пагінацію")
    return out


# --------------------------------------------------------------- Латвія: Дисциплінарна колегія
LV_TDK = "https://tieslietupadome.lv/lv/tiesnesu-disciplinarkolegija"


def collect_LV_TDK(since, until):
    st, page = fetch(LV_TDK)
    if st != 200 or blocked(page):
        raise RuntimeError(f"HTTP {st}")
    out = []
    for href, label in links(page):
        m = re.match(r"(\d{2}\.\d{2}\.\d{4})\.?\s*Lēmums\s*Nr\.?\s*(D-\d+/\d{4})", label)
        if not m:
            continue
        d = to_date(m.group(1))
        if not in_range(d, since, until):
            continue
        url = urllib.parse.urljoin(LV_TDK, href.split("?")[0])
        out.append(cand("LV-TDK", m.group(2), d, f"Tiesnešu disciplinārkolēģijas lēmums Nr. {m.group(2)}",
                        LV_TDK, url, kind="lēmums", prefilter="judge",
                        reason="перша інстанція; рішення публікуються з іменем судді і видаляються через рік",
                        lang="lv", personal_data="names_published_1y"))
    return out


# --------------------------------------------------------------- Латвія: Disciplinārtiesa
LV_DT = "https://www.at.gov.lv/lv/par-augstako-tiesu/disciplinartiesa/disciplinartiesas-lemumi"


def collect_LV_DT(since, until):
    st, page = fetch(LV_DT, pause=5, retries=4)
    if st != 200 or blocked(page) or "bobcmn" in page:
        raise RuntimeError(f"HTTP {st}")
    out = []
    for row in re.findall(r"<tr[^>]*>(.*?)</tr>", page, re.S):
        cells = re.findall(r"<t[dh][^>]*>(.*?)</t[dh]>", row, re.S)
        if len(cells) < 4:
            continue
        d = to_date(one_line(cells[0]))
        number = one_line(cells[1])
        if not re.match(r"DT-\d+/\d{4}", number) or not in_range(d, since, until):
            continue
        subject, result = one_line(cells[2]), one_line(cells[3])
        files = [(urllib.parse.urljoin(LV_DT, h), l) for h, l in links(row) if "/Disciplinartiesa/" in h]
        anon = [u for u, l in files if "neanonim" not in l.lower()]
        disc = re.search(r"disciplinār", subject, re.I)
        out.append(cand("LV-DT", number, d, f"{subject} — {result}", LV_DT, (anon or [u for u, _ in files] or [LV_DT])[0],
                        kind="lēmums", prefilter="judge" if disc and not re.search(r"prokuror", subject, re.I) else "check",
                        reason="апеляція на рішення колегії" if disc else "не дисциплінарна справа? (кваліфікаційна колегія, призначення, прокурори)",
                        lang="lv", outcome_orig=result))
    return out


# --------------------------------------------------------------- Словаччина: NSSR
SK_API = "https://www.nssud.sk/wp-json/wp/v2/posts"
SK_CAT = 13   # рубрика «Disciplinárne rozhodnutia»


def collect_SK(since, until):
    out, page, seen = [], 1, set()
    while page < 10:
        q = urllib.parse.urlencode({"categories": SK_CAT, "per_page": 50, "page": page,
                                    "after": f"{since.isoformat()}T00:00:00", "before": f"{until.isoformat()}T23:59:59",
                                    "_fields": "date,link,title,content"})
        st, txt = fetch(f"{SK_API}?{q}")
        if st == 400 and page > 1:
            break
        if st != 200:
            raise RuntimeError(f"HTTP {st}")
        items = json.loads(txt)
        if not items:
            break
        for x in items:
            title = one_line(x["title"]["rendered"])
            body = strip_html(x["content"]["rendered"])
            marks = re.findall(r"sp\.\s*zn\.\s*([0-9]+\s*D[a-z]*\s*/\s*\d+\s*/\s*\d{4})", body)
            number = re.sub(r"\s+", "", marks[0]) if marks else x["link"].rstrip("/").rsplit("/", 1)[-1][:60]
            lead = title + " " + body[:600]
            other = re.search(r"prokurát|exekútor|notár", title, re.I)
            judge = re.search(r"sudc|sudky|sudca|predsed\w*\s+(?:\w+\s+){0,3}súdu", title, re.I)
            pre = "excluded" if other and not judge else ("judge" if judge else "check")
            d = to_date(x["date"][:10])
            doc = ""
            m = re.match(r"(\d+)Do/(\d+)/(\d{4})", number)
            if m:   # повний текст апеляційних рішень лежить у медіатеці під іменем «41Do22023.pdf»
                doc = f"https://www.nssud.sk/wp-content/uploads/{m.group(1)}Do{m.group(2)}{m.group(3)}.pdf"
            if number in seen:            # кілька повідомлень про ту саму справу (напр. рішення і конституційна скарга)
                number = f"{number} ({iso(d)})"
            seen.add(number)
            out.append(cand("SK", number, d, title, x["link"], doc or x["link"], kind="tlačové komuniké",
                            prefilter=pre, reason="прокурор / виконавець / нотаріус" if pre == "excluded" else
                            "повідомлення суду про дисциплінарне рішення", text=body[:20000], lang="sk",
                            case_marks=sorted(set(re.sub(r"\s+", "", s) for s in marks))))
        page += 1
    return out


# --------------------------------------------------------------- Онтаріо: OJC
ON_PAGE = "https://www.ontariocourts.ca/ocj/conduct/ojc/hearings/public-hearing-decisions/"
ON_KEEP = re.compile(r"decision|disposition|reasons|summary|compensation", re.I)
ON_SKIP = re.compile(r"interim|exhibit|adjournment|ruling", re.I)


def collect_CA_ON(since, until):
    st, page = fetch(ON_PAGE)
    if st != 200 or blocked(page):
        raise RuntimeError(f"HTTP {st}")
    m = re.search(r"(?s)<main.*?</main>", page)
    body = m.group(0) if m else page
    out, current, years = [], "", (0, 0)
    for mm in re.finditer(r'<(h[2-5])[^>]*>(.*?)</\1>|<a[^>]+href="([^"]+\.pdf)"[^>]*>(.*?)</a>', body, re.S | re.I):
        if mm.group(1):
            head = one_line(mm.group(2))
            y = re.findall(r"(20\d{2}|19\d{2})", head)
            if "Proceedings regarding" in head:
                current = re.sub(r"^\W*\+?-?\s*Proceedings regarding\s*", "", head)
                current = re.sub(r"\s*\(.*?\)\s*$", "", current)
                years = (int(y[0]), int(y[-1])) if y else (0, 0)
            elif "Procedural" in head:
                current = ""
            continue
        href, label = html.unescape(mm.group(3)), one_line(mm.group(4))
        if not current or not ON_KEEP.search(label) or ON_SKIP.search(label):
            continue
        if years[1] and years[1] < since.year:
            continue
        url = urllib.parse.urljoin(ON_PAGE, href)
        dm = re.search(r"(\d{1,2})[-\s](January|February|March|April|May|June|July|August|September|October|November|December)[-\s](\d{4})",
                       urllib.parse.unquote(href), re.I)
        d = to_date(f"{dm.group(1)} {dm.group(2)} {dm.group(3)}") if dm else None
        out.append(cand("CA-ON", f"{current} — {label}", d or str(years[1] or ""), f"{current}: {label}", ON_PAGE, url,
                        kind=label, prefilter="judge", reason="рішення колегії OJC за результатами публічного слухання",
                        lang="en", judge=current))
    return out


# --------------------------------------------------------------- Сербія: ВСС
RS_PAGE = "https://vss.sud.rs/disciplinski-organi"


def collect_RS(since, until):
    st, page = fetch(RS_PAGE)
    if st != 200 or blocked(page):
        raise RuntimeError(f"HTTP {st}")
    heads = [(m.start(), one_line(m.group(1))) for m in re.finditer(r"<h[1-4][^>]*>(.*?)</h[1-4]>", page, re.S)]
    out = []
    for m in re.finditer(r'href="(/api/documents/preview/[^"]+)"', page):
        sec = [t for p, t in heads if p < m.start()]
        sec = sec[-1] if sec else ""
        if "База одлука" not in sec:
            continue
        path = html.unescape(m.group(1))
        name = urllib.parse.unquote(path.rsplit("/", 1)[-1])
        y = re.findall(r"(20\d{2})", name)
        if not y or int(y[0]) < since.year or int(y[0]) > until.year:
            continue
        url = "https://vss.sud.rs" + urllib.parse.quote(path)
        out.append(cand("RS", name, f"{y[0]}", f"{sec}: {name}", RS_PAGE, url, kind="одлука",
                        prefilter="judge", reason=sec, lang="sr"))
    return out


# --------------------------------------------------------------- Фінляндія: Finlex, KKO
FI_BASE = "https://www.finlex.fi"
FI_KEYWORDS = ["Tuomari", "Tuomarin muu kuin oikeuden puheenjohtajana tai jäsenenä tekemä virkarikos (virkavirhe)"]


def fi_parse(page: str):
    chunks = re.findall(r'self\.__next_f\.push\(\[1,"(.*?)"\]\)', page, re.S)
    s = "".join(json.loads('"' + c + '"') for c in chunks)
    texts = [json.loads('"' + t + '"') for t in re.findall(r'"children":"((?:[^"\\]|\\.){30,})"', s)]
    kw = re.findall(r'"_6siPnG_bold","children":"([^"]+)"', s)
    junk = ("Finlex on", "Voit antaa", "Korkeimman oikeuden verkkosivuilla", "404", "Palaa ", "Hakemaasi",
            "10 Finlexin", "Maa- ja", "Oikeusministeriön asetus")
    body = [re.sub(r"\s+", " ", t).strip() for t in texts if not t.startswith(junk)]
    return list(dict.fromkeys(kw)), "\n".join(body)


def collect_FI(since, until):
    found = set()
    for kw in FI_KEYWORDS:
        url = f"{FI_BASE}/fi/oikeuskaytanto/korkein-oikeus/ennakkopaatokset/asiasanat/{urllib.parse.quote(kw)}"
        st, page = fetch(url)
        if st != 200 or blocked(page):
            raise RuntimeError(f"HTTP {st} ({kw})")
        found.update(re.findall(r"/fi/oikeuskaytanto/korkein-oikeus/ennakkopaatokset/(\d{4})/(\d+)", page))
    out = []
    for y, n in sorted(found, key=lambda x: (int(x[0]), int(x[1]))):
        if int(y) < since.year or int(y) > until.year:
            continue
        url = f"{FI_BASE}/fi/oikeuskaytanto/korkein-oikeus/ennakkopaatokset/{y}/{n}"
        st, page = fetch(url)
        if st != 200:
            continue
        t = re.search(r"<title>(.*?)</title>", page)
        title = html.unescape(t.group(1)) if t else f"KKO:{y}:{n}"
        d = to_date(title.split("|")[1]) if "|" in title else None
        if not in_range(d, since, until):
            continue
        kws, text = fi_parse(page)
        crim = any(k.lower().startswith(("virkarikos", "tjänstebrott")) for k in kws)
        out.append(cand("FI", f"KKO:{y}:{n}", d, f"KKO:{y}:{n} — asiasanat: {', '.join(kws[:8])}", url, url,
                        kind="ennakkopäätös", prefilter="check",
                        reason="кримінальна відповідальність судді (virkarikos)" if crim else
                        "ключове слово «Tuomari»: перевірити, чи йдеться про відповідальність судді",
                        text=text[:60000], lang="fi", keywords=kws))
    return out


# --------------------------------------------------------------- Литва: Суд честі суддів і Комісія з етики та дисципліни
# З 11.12.2026 сайт віддає ці сторінки звичайному запиту (до того — лише браузеру, тому Литву збирало Chrome-завдання).
# Ідентифікатор кандидата — той самий, що й у даних з реєстрів Chrome-завдання: «<код>:<Nr> <РРРР-ММ-ДД>», тож дублів немає.
LT_BASE = "https://www.teismai.lt"
LT_LISTS = {
    "LT-TGT": "/lt/teismu-savivalda/teiseju-garbes-teismas/sprendimai/179",
    "LT-TEDK": "/lt/teismu-savivalda/teiseju-etikos-ir-drausmes-komisija/sprendimai/184",
}
LT_MAX_PAGES = 20          # 10 записів на сторінку; списки впорядковано від новіших


def _lt_items(page: str):
    for blk in re.split(r'<div class="oneLegislation">', page)[1:]:
        top = re.search(r'<div class="leg_top">.*?<a class="leg_link" href="([^"]+)"[^>]*>(.*?)</a>', blk, re.S)
        if not top:
            continue
        vyd = one_line((re.search(r'<span class="ddoc_t">(.*?)</span>', top.group(2), re.S) or [None, ""])[1])
        opys = one_line((re.search(r'<div class="hidden">\s*<p>(.*?)</p>', blk, re.S) or [None, ""])[1])
        seps = [one_line(s) for s in re.findall(r'<span class="sep">(.*?)</span>', blk, re.S)]
        f = {k: v for k, v in (s.split(":", 1) for s in seps if ":" in s)}
        nr, rusis, data = f.get("Nr.", "").strip(), f.get("Rūšis", "").strip(), f.get("Data", "").strip()
        assoc = blk.split('<div class="assocs">', 1)[1] if '<div class="assocs">' in blk else ""
        related = [LT_BASE + html.unescape(h) if h.startswith("/") else html.unescape(h)
                   for h in re.findall(r'<a class="leg_link" href="([^"]+)"', assoc)]
        fail = html.unescape(top.group(1))
        yield {"nr": nr, "data": data, "vyd": vyd, "rusis": rusis, "nazva": opys,
               "fail": LT_BASE + fail if fail.startswith("/") else fail, "poviazani": related}


def _lt_collect(src, since, until):
    st, page = fetch(LT_BASE + LT_LISTS[src])
    if st != 200 or blocked(page) or "oneLegislation" not in page:
        raise RuntimeError(f"HTTP {st}: перелік недоступний або показано перевірку браузера")
    pager = re.search(r'href="(/lt/teismu-savivalda/[^"]+?)/p\d+"', page)
    out, stop = [], False
    for n in range(LT_MAX_PAGES):
        if n:
            if not pager:
                break
            st, page = fetch(LT_BASE + pager.group(1) + f"/p{n * 10}")
            if st != 200 or blocked(page):
                raise RuntimeError(f"HTTP {st}: сторінка /p{n * 10} недоступна")
        items = list(_lt_items(page))
        if not items:
            break
        for x in items:
            d = to_date(x["data"].replace(".", "-"))
            if d and d < since:
                stop = True
                continue
            if not in_range(d, since, until) or not x["nr"]:
                continue
            if src == "LT-TGT":
                disc = bool(re.search(r"drausmės|LAT nutartis", x["rusis"], re.I))
                if re.search(r"garbės gynimo", x["rusis"], re.I):
                    disc = False
            else:
                disc = True
            title = f"{x['vyd']}: {x['nazva'] or x['rusis'] or x['vyd']}"
            out.append(cand(src, f"{x['nr']} {d.isoformat()}", d, title, x["fail"], x["fail"], kind=x["rusis"],
                            prefilter="judge" if disc else "excluded",
                            reason=x["rusis"] if disc else f"не дисциплінарне: {x['rusis']}",
                            lang="lt", related=x["poviazani"]))
        if stop:
            break
    return out


def collect_LT_TGT(since, until):
    return _lt_collect("LT-TGT", since, until)


def collect_LT_TEDK(since, until):
    return _lt_collect("LT-TEDK", since, until)


COLLECTORS = {
    "CZ": collect_CZ, "LV-TDK": collect_LV_TDK, "LV-DT": collect_LV_DT, "SK": collect_SK,
    "CA-ON": collect_CA_ON, "RS": collect_RS, "FI": collect_FI,
    "LT-TGT": collect_LT_TGT, "LT-TEDK": collect_LT_TEDK,
}
