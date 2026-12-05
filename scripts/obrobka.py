#!/usr/bin/env python3
"""
Обробка кандидатів дисциплінарного дайджесту. Автор: В'ячеслав Плескач

  dysk    — імпортувати реєстри, зібрані через Chrome (тека на Google Диску), у data/kandydaty.jsonl
  teksty  — завантажити тексти для кандидатів зі статусом new (cache/teksty/); старі рішення з JCR
            і документи, закриті для хмари, позначаються автоматично
  paket   — підготувати пакети уривків для Claude (robota/paket_NN.json), з оцінкою токенів
  zapys   — прийняти результати Claude (robota/rezultaty_*.json, а також rezultaty_chrome_*.json з Диска)
            → data/rishennia.jsonl
  stan    — підсумок за статусами і джерелами
  zvit    — звіт про витрати з data/vytraty.csv

Статуси кандидатів:
  new       — чекає тексту й обробки в хмарі;
  chrome    — документ закритий для хмарних запитів: текст і резюме готує Chrome-завдання;
  excluded  — відсіяно автоматично (процесуальне, старе рішення, не стосується судді) з причиною;
  rejected  — відхилено під час обробки (з причиною);
  done      — у дайджесті.

Приклад:
  python3 -I scripts/obrobka.py dysk --dir /tmp/dysk --run R
  python3 -I scripts/obrobka.py teksty --run R
  python3 -I scripts/obrobka.py paket --run R --size 15
  (Claude читає robota/paket_*.json і пише robota/rezultaty_*.json за Інструкцією_обробки.md)
  python3 -I scripts/obrobka.py zapys --run R
"""
import argparse
import csv
import io
import json
import re
import sys
import urllib.parse
import zipfile
from collections import Counter, defaultdict
from datetime import date
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
from common import (CACHE, DATA, ROOT, VYTRATY, blocked, est_tokens, fetch, log_cost, now_iso, pdf_to_text,  # noqa: E402
                    read_jsonl, safe_name, strip_html, write_jsonl)
from sources import SOURCES  # noqa: E402
from us_sources import US_SOURCES  # noqa: E402

KANDYDATY = DATA / "kandydaty.jsonl"
RISHENNIA = DATA / "rishennia.jsonl"
TEKSTY = CACHE / "teksty"
ROBOTA = ROOT / "robota"

BODY = dict(SOURCES, **US_SOURCES)
BODY.update({
    "LT-TGT": "Литва — Суд честі суддів (Teisėjų garbės teismas)",
    "LT-TEDK": "Литва — Комісія з етики та дисципліни суддів (Teisėjų etikos ir drausmės komisija)",
    "US-NY": "США, Нью-Йорк — State Commission on Judicial Conduct",
    "US-TN": "США, Теннессі — Board of Judicial Conduct",
    "US-MD": "США, Мериленд — Commission on Judicial Disabilities / Supreme Court of Maryland",
    "US-NH": "США, Нью-Гемпшир — Judicial Conduct Committee",
    "US-LA": "США, Луїзіана — Supreme Court (Judiciary Commission)",
})
# джерела, документи яких закриті для хмарних запитів: текст і резюме — у Chrome-завданні
CHROME_ONLY = {"LT-TGT", "LT-TEDK", "US-NY", "US-TN", "US-MD", "US-NH", "US-NJ", "US-KS"}

# домени з посилань JCR → код джерела і орган (штати без власного збирача)
JCR_DOMAINS = {
    "cjc.state.wa.us": ("US-WA", "США, Вашингтон — Commission on Judicial Conduct"),
    "courts.wa.gov": ("US-WA", "США, Вашингтон — Supreme Court"),
    "njcourts.gov": ("US-NJ", "США, Нью-Джерсі — Advisory Committee on Judicial Conduct / Supreme Court"),
    "ccjd.colorado.gov": ("US-CO", "США, Колорадо — Commission on Judicial Discipline"),
    "courts.state.co.us": ("US-CO", "США, Колорадо — Supreme Court"),
    "uscourts.gov": ("US-FED", "США, федеральні суди — Judicial Councils / Judicial Conference"),
    "cdn.ca9.uscourts.gov": ("US-FED", "США, федеральні суди — Judicial Council of the Ninth Circuit"),
    "ca10.uscourts.gov": ("US-FED", "США, федеральні суди — Judicial Council of the Tenth Circuit"),
    "ca11.uscourts.gov": ("US-FED", "США, федеральні суди — Judicial Council of the Eleventh Circuit"),
    "sccourts.org": ("US-SC", "США, Південна Кароліна — Supreme Court"),
    "wicourts.gov": ("US-WI", "США, Вісконсин — Supreme Court / Judicial Commission"),
    "courts.ca.gov": ("US-CA2", "США, Каліфорнія — суди штату (Supreme Court)"),
    "scjc.state.tx.us": ("US-TX2", "США, Техас — State Commission on Judicial Conduct (старий домен)"),
    "txcourts.gov": ("US-TX2", "США, Техас — суди штату"),
    "courts.mo.gov": ("US-MO", "США, Міссурі — Supreme Court / Commission on Retirement, Removal and Discipline"),
    "courts.michigan.gov": ("US-MI", "США, Мічиган — Supreme Court / Judicial Tenure Commission"),
    "kscourts.org": ("US-KS", "США, Канзас — Commission on Judicial Conduct / Supreme Court"),
    "kscourts.gov": ("US-KS", "США, Канзас — Commission on Judicial Conduct / Supreme Court"),
    "jcc.utah.gov": ("US-UT", "США, Юта — Judicial Conduct Commission"),
    "acjc.alaska.gov": ("US-AK", "США, Аляска — Commission on Judicial Conduct"),
    "courts.alaska.gov": ("US-AK", "США, Аляска — Supreme Court"),
    "opinions.arcourts.gov": ("US-AR2", "США, Арканзас — Supreme Court"),
    "courts.maine.gov": ("US-ME", "США, Мен — Supreme Judicial Court"),
    "cjc.maine.gov": ("US-ME", "США, Мен — Committee on Judicial Responsibility and Disability"),
    "courts.delaware.gov": ("US-DE", "США, Делавер — Supreme Court / Court on the Judiciary"),
    "oscn.net": ("US-OK", "США, Оклахома — Court on the Judiciary / Supreme Court"),
    "lawlibrary.nmcourts.gov": ("US-NM2", "США, Нью-Мексико — Supreme Court"),
    "judicialconduct.wyo.gov": ("US-WY", "США, Вайомінг — Commission on Judicial Conduct and Ethics"),
    "appellatepublic.kycourts.net": ("US-KY2", "США, Кентуккі — Supreme Court"),
    "appellate.nccourts.org": ("US-NC2", "США, Північна Кароліна — Supreme Court"),
    "acis.flcourts.gov": ("US-FL", "США, Флорида — Supreme Court / Judicial Qualifications Commission"),
    "gasupreme.us": ("US-GA2", "США, Джорджія — Supreme Court"),
    "cjdt.dc.gov": ("US-DC", "США, округ Колумбія — Commission on Judicial Disabilities and Tenure"),
    "mncourts.gov": ("US-MN2", "США, Міннесота — Supreme Court"),
    "judicialperformance.ms.gov": ("US-MS", "США, Міссісіпі — Commission on Judicial Performance"),
    "courts.ms.gov": ("US-MS", "США, Міссісіпі — Supreme Court"),
    "courts.mt.gov": ("US-MT", "США, Монтана — Supreme Court / Judicial Standards Commission"),
    "media.ark.org": ("US-AR2", "США, Арканзас — Supreme Court"),
}

COUNTRY = {"CZ": "Чехія", "LV": "Латвія", "SK": "Словаччина", "CA": "Канада", "RS": "Сербія", "FI": "Фінляндія",
           "LT": "Литва", "US": "США"}
LANG = {"cs": "чеська", "lv": "латиська", "sk": "словацька", "en": "англійська", "sr": "сербська", "fi": "фінська",
        "lt": "литовська", "sv": "шведська"}
SRC_LANG = {"CZ": "cs", "LV": "lv", "SK": "sk", "CA": "en", "RS": "sr", "FI": "fi", "LT": "lt", "US": "en"}
# скільки символів уривка подавати (голова + хвіст): дисциплінарні рішення — висновки й стягнення наприкінці
BUDGET = {"default": (6000, 4000), "US-NY": (5000, 5000), "US-CA": (6000, 5000), "CZ": (6000, 5000),
          "FI": (6000, 4000), "LV-TDK": (5000, 3000), "SK": (6000, 4000)}

SANCTIONS = ["звільнення з посади", "пропозиція звільнити", "примусова відставка", "зупинення повноважень",
             "пониження / обмеження", "штраф / зменшення винагороди", "осуд (censure)", "догана",
             "попередження / зауваження", "інше стягнення", "відставка або угода не обіймати посаду",
             "тимчасове відсторонення", "кримінальне покарання", "порушення встановлено, стягнення не визначено",
             "без стягнення", "закриття справи"]

# Категорії порушень (Інструкція_обробки.md, розд. 3а); у полі kategorii перша — основна
KATEGORII = ["затримки, невиконання службових обов'язків", "процесуальні порушення, права сторін",
             "поведінка в засіданні, зневажливі висловлювання", "упередженість, конфлікт інтересів, самовідвід",
             "одностороннє спілкування, втручання у справи", "використання посади у своїх інтересах чи близьких",
             "ставлення до працівників і колег, домагання", "публічні висловлювання, соцмережі, політика",
             "несумісність, адвокатська практика, фінанси, декларації",
             "позаслужбова поведінка, правопорушення", "неправдивість, неспівпраця з дисциплінарним органом",
             "обставини не розкрито"]


def kategorii(r):
    """Перевіряє kategorii з результату: лише значення з переліку, без повторів, основна — перша."""
    out = []
    for k in r.get("kategorii") or []:
        k = str(k).strip()
        if k not in KATEGORII:
            print(f"  {r['id']}: невідома категорія «{k}» — пропущено")
        elif k not in out:
            out.append(k)
    if not out:
        print(f"  {r['id']}: категорію порушення не вказано")
    return out


def country_of(src):
    return COUNTRY.get(src.split("-")[0], src)


def load():
    return {c["id"]: c for c in read_jsonl(KANDYDATY)}


def save(base):
    write_jsonl(KANDYDATY, sorted(base.values(), key=lambda c: (c["src"], str(c.get("date") or ""), c["id"])))


def mk(src, number, d, title, url, doc_url="", kind="", prefilter="judge", reason="", lang="", **extra):
    num = re.sub(r"\s+", " ", number).strip()
    rid = f"{src}:{num}"
    c = {"id": rid, "src": src, "body": extra.pop("body", BODY.get(src, src)), "date": d or "", "number": number.strip(),
         "kind_orig": kind, "title_orig": re.sub(r"\s+", " ", title or "")[:800], "url": url, "doc_url": doc_url or url,
         "lang": lang or SRC_LANG.get(src.split("-")[0], ""), "prefilter": prefilter, "reason": reason,
         "text_inline": "", "source": extra.pop("source", "реєстр Chrome-завдання (Google Диск)")}
    c.update(extra)
    return c


def path_of(u):
    return urllib.parse.unquote(urllib.parse.urlsplit(u).path)


# ------------------------------------------------------------------ dysk
def from_drive(d: Path):
    out = []
    def rd(name):
        p = d / f"reiestr_{name}.json"
        return json.loads(p.read_text(encoding="utf-8")) if p.exists() else []
    for src in ("LT-TGT", "LT-TEDK"):
        for x in rd(src):
            if not x.get("dystsyplinarne"):
                continue
            t = x.get("nazva") or x.get("rusis") or x.get("vyd")
            out.append(mk(src, f"{x['nr']} {x['data']}", x["data"], f"{x.get('vyd', '')}: {t}", x["fail"],
                          kind=x.get("rusis", ""), prefilter="judge", reason=x.get("rusis", ""),
                          related=x.get("poviazani", [])))
    for x in rd("US-NY"):
        fn = path_of(x["fail"]).rsplit("/", 1)[-1]
        dm = re.search(r"(\d{4})\.(\d{2})\.(\d{2})", fn)
        dd = f"{dm[1]}-{dm[2]}-{dm[3]}" if dm else (x.get("data") or str(x.get("rik") or ""))
        out.append(mk("US-NY", fn.removesuffix(".pdf"), dd,
                      f"{x['suddia']}, {x.get('sud', '')} ({x.get('okrug', '')}) — {x.get('rezultat', '')}: "
                      f"{x.get('stiahnennia', '')}", x["fail"], kind=x.get("rezultat", ""), judge=x["suddia"],
                      sanction_orig=x.get("stiahnennia", ""), date_approx=not dm))
    for src in ("US-TN", "US-MD", "US-NH"):
        for x in rd(src):
            p = path_of(x["fail"])
            out.append(mk(src, p.rsplit("/", 1)[-1], x.get("data") or str(x.get("rik") or ""), x["nazva"], x["fail"],
                          kind=x.get("vyd", ""), judge=x.get("suddia", ""), date_approx=not x.get("data"),
                          case_no=x.get("nomer_spravy", "")))
    for x in rd("US-LA"):
        out.append(mk("US-LA", f"{x['nomer']} {path_of(x.get('fail') or '').rsplit('/', 1)[-1]}".strip(),
                      x.get("data_vypusku", ""), f"{x['nazva']} — {x.get('rezultat', '')}", x.get("fail") or "",
                      kind=x.get("vyd", ""), judge=x.get("suddia", ""), result_orig=x.get("rezultat", ""),
                      prefilter="check" if x.get("vyd") == "interim" else "judge", release=x.get("vypusk", ""),
                      date_approx=True))
    for issue in rd("US-JCR"):
        for u in issue.get("posylannia_dlia_obrobky", []):
            host = urllib.parse.urlsplit(u).netloc.lower().removeprefix("www.")
            src, body = JCR_DOMAINS.get(host, ("US-JCR", f"США — орган за посиланням з JCR ({host})"))
            for dom, v in JCR_DOMAINS.items():
                if host.endswith("." + dom):
                    src, body = v
            out.append(mk(src, host + path_of(u), "", f"Посилання з {issue['title']}", u, prefilter="check",
                          reason="документ, на який посилається JCR: потрібно визначити, чи це рішення 2024+ щодо судді",
                          body=body, source=f"Judicial Conduct Reporter (випуск {issue['id']})", jcr_issue=issue["id"]))
    return out


def cmd_dysk(a):
    base = load()
    n = Counter()
    for c in from_drive(Path(a.dir)):
        if c["id"] in base:
            continue
        c["collected_at"] = now_iso()
        c["status"] = "chrome" if c["src"] in CHROME_ONLY else "new"
        base[c["id"]] = c
        n[c["status"]] += 1
    save(base)
    log_cost(a.run, "dysk", "", "", prymitka=f"імпорт з Диска: {dict(n)}")
    print(f"Імпортовано з Диска: {dict(n)}")


# ------------------------------------------------------------------ teksty
def docx_text(raw: bytes) -> str:
    try:
        with zipfile.ZipFile(io.BytesIO(raw)) as z:
            xml = z.read("word/document.xml").decode("utf-8", errors="ignore")
    except (zipfile.BadZipFile, KeyError):
        return ""
    xml = re.sub(r"</w:p>", "\n", xml)
    return strip_html(xml)


def ocr_pdf(raw: bytes, lang: str = "eng", first: int = 5, last: int = 4) -> str:
    """OCR сканованого PDF: перші й останні сторінки (у дисциплінарних рішеннях висновок і стягнення — наприкінці)."""
    import subprocess
    import tempfile
    with tempfile.TemporaryDirectory() as td:
        pdf = Path(td) / "d.pdf"
        pdf.write_bytes(raw)
        try:
            info = subprocess.run(["pdfinfo", str(pdf)], capture_output=True, text=True, timeout=60).stdout
            pages = int((re.search(r"Pages:\s+(\d+)", info) or [0, 0])[1])
        except (OSError, subprocess.TimeoutExpired, ValueError):
            return ""
        want = sorted(set(list(range(1, min(first, pages) + 1)) + list(range(max(1, pages - last + 1), pages + 1))))
        out = []
        for i, pg in enumerate(want):
            if i and pg != want[i - 1] + 1:
                out.append(f"[…сторінки {want[i - 1] + 1}–{pg - 1} не розпізнавалися…]")
            base = Path(td) / f"p{pg}"
            try:
                subprocess.run(["pdftoppm", "-r", "200", "-gray", "-f", str(pg), "-l", str(pg), "-png", str(pdf),
                                str(base)], capture_output=True, timeout=120)
                img = next(Path(td).glob(f"p{pg}*.png"), None)
                if not img:
                    continue
                r = subprocess.run(["tesseract", str(img), "-", "-l", lang], capture_output=True, text=True, timeout=180)
                out.append(r.stdout)
                img.unlink()
            except (OSError, subprocess.TimeoutExpired):
                continue
        return "\n".join(out)


def get_text(c) -> tuple:
    u = c.get("doc_url") or c.get("url")
    if not u:
        return "", "немає посилання"
    u = urllib.parse.quote(u, safe=":/?&=%#+,;@~()!$'*[]")      # пробіли й не-ASCII у шляхах
    try:
        st, raw = fetch(u, binary=True, pause=1.5)
    except Exception as e:                                       # одна погана адреса не зупиняє решту
        return "", f"помилка: {type(e).__name__}"
    if st != 200 or not raw:
        return "", f"HTTP {st}"
    if raw[:5] == b"%PDF-":
        t = pdf_to_text(raw)
        letters = sum(ch.isalpha() and ch.isascii() for ch in t)
        words = len(re.findall(r"\b(?:the|and|of|to|judge|court)\b", t, re.I))
        garbled = len(t) > 500 and (letters / max(len(t), 1) < 0.45 or words < len(t) / 2000)
        pages = t.count("\f") + 1                                 # pdftotext розділяє сторінки \f
        sparse = pages >= 3 and len(re.sub(r"\s+", "", t)) / pages < 250   # текстовий шар лише на частині сторінок
        if (len(re.sub(r"\s+", "", t)) < 300 or garbled or sparse) and c.get("lang", "en") == "en":   # скан або зіпсоване кодування
            return ocr_pdf(raw), "pdf (OCR, вибіркові сторінки)"
        return t, "pdf"
    if raw[:2] == b"PK":
        return docx_text(raw), "docx"
    t = raw.decode("utf-8", errors="ignore")
    if blocked(t) or re.search(r"Pardon Our Interruption|leastFactor|Request Rejected", t[:20000]):
        return "", "заблоковано"
    m = re.search(r"<main[^>]*>(.*?)</main>|<article[^>]*>(.*?)</article>", t, re.S | re.I)
    return strip_html((m.group(1) or m.group(2)) if m else t), "html"


MON = {m: i for i, m in enumerate(["january", "february", "march", "april", "may", "june", "july", "august",
                                    "september", "october", "november", "december"], 1)}


def latest_date(text: str):
    """Найпізніша дата англійською в тексті (для документів з JCR без дати)."""
    best = None
    for m in re.finditer(r"\b(January|February|March|April|May|June|July|August|September|October|November|December)"
                         r"\s+(\d{1,2}),?\s+(\d{4})\b", text):
        try:
            d = date(int(m[3]), MON[m[1].lower()], int(m[2]))
        except ValueError:
            continue
        if d <= date.today() and (best is None or d > best):
            best = d
    for m in re.finditer(r"\b(\d{1,2})/(\d{1,2})/(20\d{2})\b", text):
        try:
            d = date(int(m[3]), int(m[1]), int(m[2]))
        except ValueError:
            continue
        if d <= date.today() and (best is None or d > best):
            best = d
    return best


def cmd_teksty(a):
    base = load()
    TEKSTY.mkdir(parents=True, exist_ok=True)
    since = date.fromisoformat(a.since)
    todo = [c for c in base.values() if c.get("status") == "new" and (not a.sources or c["src"] in a.sources)
            and (not a.ids or c["id"] in a.ids)]
    n = Counter()
    for c in todo:
        p = TEKSTY / (safe_name(c["id"]) + ".txt")
        if p.exists() and p.stat().st_size > 300 and not a.retry:
            t, how = p.read_text(encoding="utf-8"), "кеш"
        else:
            # рік у шляху посилання JCR раніший за період — не завантажувати
            if c.get("jcr_issue"):
                ys = [int(y) for y in re.findall(r"(?<!\d)(19\d{2}|20[0-2]\d)(?!\d)", path_of(c["doc_url"]))]
                if ys and max(ys) < since.year:
                    c["status"], c["reject_reason"] = "excluded", f"старе рішення ({max(ys)}), цитується в JCR"
                    n["старе (за шляхом)"] += 1
                    continue
            t, how = get_text(c)
            if how == "заблоковано" or how in ("HTTP 403", "HTTP 401"):
                c["status"], c["text_status"] = "chrome", how
                n["закрито для хмари → chrome"] += 1
                continue
            p.write_text(t, encoding="utf-8")
            log_cost(a.run, "tekst", c["src"], c["id"], symvoly=len(t), prymitka=how)
        c["text_status"] = f"{how}, {len(t)} симв."
        if len(t.strip()) < 200:
            n["без тексту"] += 1
            continue
        if c.get("jcr_issue"):
            d = latest_date(t[:20000] + "\n" + t[-8000:])
            if d and d < since:
                c["status"], c["reject_reason"] = "excluded", f"старе рішення (остання дата в тексті {d}), цитується в JCR"
                n["старе (за текстом)"] += 1
                continue
            if d:
                c["date"], c["date_approx"] = d.isoformat(), True
        n["з текстом"] += 1
        if sum(n.values()) % 25 == 0:
            save(base)
    save(base)
    print(f"Опрацьовано: {len(todo)}; {dict(n)}")


# ------------------------------------------------------------------ paket
def excerpt(c) -> str:
    p = TEKSTY / (safe_name(c["id"]) + ".txt")
    t = p.read_text(encoding="utf-8") if p.exists() else ""
    t = re.sub(r"[ \t]+", " ", re.sub(r"\n\s*\n+", "\n", t)).strip()
    head, tail = BUDGET.get(c["src"], BUDGET["default"])
    if len(t) > head + tail + 500:
        t = t[:head] + "\n[…пропущено " + str(len(t) - head - tail) + " символів…]\n" + t[-tail:]
    pre = (c.get("text_inline") or "")[:3000]
    return (pre + "\n---\n" + t).strip() if pre and pre not in t else t


FIELDS = ("id", "src", "body", "number", "date", "date_approx", "kind_orig", "title_orig", "url", "doc_url",
          "prefilter", "reason", "lang", "judge", "sanction_orig", "result_orig", "case_no")


def cmd_paket(a):
    base = load()
    ROBOTA.mkdir(exist_ok=True)
    for old in ROBOTA.glob("paket_*.json"):
        old.unlink()
    todo = [c for c in base.values() if c.get("status") == "new" and (not a.sources or c["src"] in a.sources)
            and (not a.ids or c["id"] in a.ids) and (TEKSTY / (safe_name(c["id"]) + ".txt")).exists()]
    todo.sort(key=lambda c: (c["src"], str(c.get("date") or "")))
    if a.limit:
        todo = todo[:a.limit]
    packs, cur = [], []
    for c in todo:
        cur.append({k: c.get(k, "") for k in FIELDS} | {"excerpt": excerpt(c)})
        if len(cur) >= a.size:
            packs.append(cur)
            cur = []
    if cur:
        packs.append(cur)
    total = 0
    for i, p in enumerate(packs, 1):
        path = ROBOTA / f"paket_{i:02d}.json"
        path.write_text(json.dumps(p, ensure_ascii=False, indent=1), encoding="utf-8")
        for x in p:
            log_cost(a.run, "paket", x["src"], x["id"], text=x["excerpt"], prymitka=f"пакет {i:02d}")
            total += est_tokens(x["excerpt"])
    print(f"Пакетів: {len(packs)}, кандидатів: {len(todo)}, оцінка вхідних токенів уривків: ~{total:,}".replace(",", " "))


# ------------------------------------------------------------------ zapys
def record(r, c, old, run):
    src = c["src"]
    anon = src.startswith("LV-")          # Латвія: колегія видаляє рішення через рік — без імен на сторінці
    rec = {"id": r["id"], "src": src, "country": country_of(src), "body": c.get("body") or BODY.get(src, src),
           "date": r.get("date") or c.get("date"), "date_approx": bool(r.get("date_approx", False)),
           "number": r.get("number") or c["number"], "kind_uk": r.get("kind_uk", ""),
           "judge": "" if anon else r.get("judge", ""), "judge_position_uk": r.get("judge_position_uk", ""),
           "title_uk": r["title_uk"], "misconduct_uk": r.get("misconduct_uk", ""),
           "sanction": r["sanction"], "sanction_uk": r.get("sanction_uk", ""), "summary_uk": r["summary_uk"],
           "keywords_uk": r.get("keywords_uk", []), "kategorii": kategorii(r),
           "url": r.get("url") or c.get("url"),
           "doc_url": r.get("doc_url") or c.get("doc_url"), "lang": c.get("lang", ""),
           "lang_name": LANG.get(c.get("lang", ""), ""), "source": c.get("source", ""), "note": r.get("note", ""),
           "anonymized": anon, "added": old.get("added") or date.today().isoformat(),
           "added_run": old.get("added_run") or run, "words": len(r["summary_uk"].split())}
    return rec


def cmd_zapys(a):
    base = load()
    rish = {r["id"]: r for r in read_jsonl(RISHENNIA)}
    files = sorted(ROBOTA.glob("rezultaty_*.json"))
    files += [Path(f) for f in a.file.split(",") if f and Path(f).resolve() not in {x.resolve() for x in files}]
    done_files = []
    inc = exc = post = 0
    for f in files:
        for r in json.loads(Path(f).read_text(encoding="utf-8")):
            c = base.get(r["id"])
            if not c:
                print("  невідомий id:", r["id"])
                continue
            log_cost(a.run, "rezultat", c["src"], r["id"], text=json.dumps(r, ensure_ascii=False))
            if r.get("decision") == "postpone":
                c["postponed"] = r.get("exclude_reason", "")
                post += 1
                continue
            if r.get("decision") != "include":
                c["status"], c["reject_reason"] = "rejected", r.get("exclude_reason", "")
                exc += 1
                continue
            if r.get("sanction") not in SANCTIONS:
                print(f"  {r['id']}: невідоме стягнення «{r.get('sanction')}» → «інше стягнення»")
                r["sanction"] = "інше стягнення"
            rish[r["id"]] = record(r, c, rish.get(r["id"], {}), a.run)
            c["status"] = "done"
            inc += 1
        if Path(f).parent == ROBOTA:
            done_files.append(Path(f))
    write_jsonl(RISHENNIA, sorted(rish.values(), key=lambda r: (str(r.get("date") or ""), r["id"]), reverse=True))
    save(base)
    for f in done_files:                       # перейменовуємо лише після збереження бази
        f.rename(f.with_suffix(".prijnato"))
    print(f"Прийнято в дайджест: {inc}; відхилено: {exc}; відкладено: {post}; у базі рішень: {len(rish)}")


# ------------------------------------------------------------------ stan, zvit
def cmd_stan(a):
    base = load()
    by = defaultdict(Counter)
    for c in base.values():
        by[c["src"]][c.get("status", "?")] += 1
    sts = ["new", "chrome", "excluded", "rejected", "done"]
    print(f"{'джерело':<9}" + "".join(f"{s:>10}" for s in sts))
    tot = Counter()
    for src in sorted(by):
        print(f"{src:<9}" + "".join(f"{by[src][s]:>10}" for s in sts))
        tot.update(by[src])
    print(f"{'разом':<9}" + "".join(f"{tot[s]:>10}" for s in sts))


def cmd_zvit(a):
    if not VYTRATY.exists():
        print("Немає даних про витрати")
        return
    rows = list(csv.DictReader(VYTRATY.open(encoding="utf-8"), delimiter=";"))
    if a.run:
        rows = [r for r in rows if r["run_id"] == a.run]
    agg = defaultdict(lambda: [0, 0, 0])
    for r in rows:
        k = (r["etap"], r["sud"])
        agg[k][0] += 1
        agg[k][1] += int(r["symvoly"] or 0)
        agg[k][2] += int(r["tokeny_oc"] or 0)
    print(f"{'етап':<10}{'джерело':<9}{'записів':>8}{'символів':>12}{'токенів (оц.)':>15}")
    tot = defaultdict(int)
    for (etap, sud), (n, s, t) in sorted(agg.items()):
        print(f"{etap:<10}{sud:<9}{n:>8}{s:>12}{t:>15}")
        tot[etap] += t
    print("Разом за етапами (оцінка токенів):", dict(tot))
    print("Примітка: «paket» ≈ вхідні токени уривків; «rezultat» ≈ вихідні токени Claude; службові токени сесії "
          "не входять — фактичну суму див. у звіті запуску.")

# ------------------------------------------------------------------ sajt
PUBLIC = ["id", "country", "jurisdiction", "body", "date", "date_approx", "number", "kind_uk", "judge",
          "judge_position_uk", "title_uk", "misconduct_uk", "sanction", "sanction_uk", "summary_uk", "keywords_uk",
          "kategorii", "url", "doc_url", "lang_name", "source", "note", "anonymized", "added", "added_run"]


def cmd_sajt(a):
    """docs/dani.json для спільної сторінки (вкладка «Дисциплінарна практика» в constitutional-courts-digest)."""
    rows = []
    for r in read_jsonl(RISHENNIA):
        r = dict(r, jurisdiction=(r.get("body") or "").split(" — ")[0] or r.get("country", ""))
        if r.get("anonymized") or str(r.get("src", r["id"])).startswith("LV-"):
            r["judge"] = ""                       # Латвія — без імен суддів
        rows.append({k: r.get(k) for k in PUBLIC})
    rows.sort(key=lambda r: (str(r.get("date") or ""), r["id"]), reverse=True)
    meta = {"updated": date.today().isoformat(), "since": a.since, "count": len(rows),
            "last_run": max((r.get("added_run") or "" for r in rows), default=""),
            "repo": "https://github.com/viacheslavpleskach-cpu/judicial-discipline-digest"}
    out = Path(a.out) if a.out else ROOT / "docs" / "dani.json"
    out.parent.mkdir(parents=True, exist_ok=True)
    out.write_text(json.dumps({"meta": meta, "rishennia": rows}, ensure_ascii=False, separators=(",", ":")),
                   encoding="utf-8")
    print(f"{out}: {len(rows)} рішень, останній запуск {meta['last_run']}")


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("cmd", choices=["dysk", "teksty", "paket", "zapys", "stan", "zvit", "sajt"])
    ap.add_argument("--dir", default="/tmp/dysk")
    ap.add_argument("--file", default="", help="zapys: додаткові файли результатів через кому (напр. з Диска)")
    ap.add_argument("--ids", default="", help="лише ці id через |")
    ap.add_argument("--run", default=now_iso()[:16].replace(":", ""))
    ap.add_argument("--sources", default="")
    ap.add_argument("--size", type=int, default=15)
    ap.add_argument("--limit", type=int, default=0)
    ap.add_argument("--retry", action="store_true", help="teksty: повторно завантажити й кандидатів без тексту")
    ap.add_argument("--since", default="2024-01-01")
    ap.add_argument("--out", default="", help="sajt: шлях до dani.json (типово docs/dani.json)")
    a = ap.parse_args()
    a.sources = [x.strip().upper() for x in a.sources.split(",") if x.strip()]
    a.ids = set(x for x in a.ids.split("|") if x)
    {"dysk": cmd_dysk, "teksty": cmd_teksty, "paket": cmd_paket, "zapys": cmd_zapys, "stan": cmd_stan,
     "zvit": cmd_zvit, "sajt": cmd_sajt}[a.cmd](a)


if __name__ == "__main__":
    main()
