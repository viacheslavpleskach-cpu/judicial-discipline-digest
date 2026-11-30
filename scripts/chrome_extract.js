// chrome_extract.js — витягання тексту документів (PDF, DOCX, HTML) у самому Chrome,
// без зовнішніх бібліотек. Автор: В'ячеслав Плескач.
// Застосування (javascript_tool, на сторінці ТОГО САМОГО сайту, що й документи):
//   1) вставити весь цей файл як код → "ready";
//   2) window.__S([[id, url], ...], 2500, 1200, ["ключова фраза", ...]) → "started";
//   3) окремими викликами: window._r.done; потім window._r.out[id] = {st, kind, n, ratio, t: [порції ≤950 символів]}
//      (виводити по одній-дві порції за виклик: результат javascript_tool обрізається, адреси з «?» блокуються).
// ratio < 0.4 або n < 300 — скан чи шрифт без відображення в Unicode: такий документ відкласти (postpone), не вгадувати.
// Нічого не обходить: лише fetch() того самого сайту зі звичайної вкладки.
function __mk() {
const inflate = async (bytes, fmt) => {
const ds = new DecompressionStream(fmt);
const w = ds.writable.getWriter(); w.write(bytes).catch(() => {}); w.close().catch(() => {});
const chunks = []; const r = ds.readable.getReader(); let tot = 0;
try { for (;;) { const {done, value} = await r.read(); if (done) break; chunks.push(value); tot += value.length; } } catch (e) {}
const out = new Uint8Array(tot); let o = 0; for (const c of chunks) { out.set(c, o); o += c.length; } return out;
};
const latin = b => { let s = ""; for (let i = 0; i < b.length; i += 8192) s += String.fromCharCode.apply(null, b.subarray(i, i + 8192)); return s; };
const a85 = b => { const s = latin(b).replace(/\s/g, ""); const e = s.indexOf("~>"); const t = e >= 0 ? s.slice(0, e) : s;
const out = []; let g = [];
for (const ch of t) { if (ch === "z" && !g.length) { out.push(0, 0, 0, 0); continue; } const c = ch.charCodeAt(0) - 33; if (c < 0 || c > 84) continue; g.push(c);
if (g.length === 5) { let v = 0; for (const x of g) v = v * 85 + x; out.push(v >>> 24 & 255, v >>> 16 & 255, v >>> 8 & 255, v & 255); g = []; } }
if (g.length) { const n = g.length; while (g.length < 5) g.push(84); let v = 0; for (const x of g) v = v * 85 + x; out.push(...[v >>> 24 & 255, v >>> 16 & 255, v >>> 8 & 255, v & 255].slice(0, n - 1)); }
return new Uint8Array(out); };
async function pdf(buf) {
const u = new Uint8Array(buf), s = latin(u), streams = [];
let i = 0;
for (;;) {
const k = s.indexOf("stream", i); if (k < 0) break;
if (s.slice(k - 3, k) === "end") { i = k + 6; continue; }
let st = k + 6; if (s[st] === "\r") st++; if (s[st] === "\n") st++;
const e = s.indexOf("endstream", st); if (e < 0) break;
const dict = s.slice(Math.max(0, k - 400), k);
const raw = u.subarray(st, e);
let data = raw;
const dd = dict.slice(dict.lastIndexOf("<<"));
if (/ASCII85Decode/.test(dd)) data = a85(data);
if (/FlateDecode/.test(dd)) data = await inflate(data, "deflate");
streams.push(latin(data)); i = e + 9;
}
const map = {};
const hx = h => { let r = ""; for (let j = 0; j < h.length; j += 4) r += String.fromCharCode(parseInt(h.substr(j, 4), 16)); return r; };
for (const t of streams) {
if (!/begincmap|beginbf/.test(t)) continue;
for (const m of t.matchAll(/beginbfchar([\s\S]*?)endbfchar/g))
for (const p of m[1].matchAll(/<([0-9A-Fa-f]+)>\s*<([0-9A-Fa-f]+)>/g)) { map[p[1].toUpperCase()] = hx(p[2]); }
for (const m of t.matchAll(/beginbfrange([\s\S]*?)endbfrange/g))
for (const p of m[1].matchAll(/<([0-9A-Fa-f]+)>\s*<([0-9A-Fa-f]+)>\s*(<[0-9A-Fa-f]+>|\[[^\]]*\])/g)) {
const a = parseInt(p[1], 16), b = parseInt(p[2], 16), L = p[1].length;
if (b - a > 5000) continue;
if (p[3][0] === "<") { const base = parseInt(p[3].slice(1, -1), 16);
for (let c = a; c <= b; c++) map[c.toString(16).toUpperCase().padStart(L, "0")] = String.fromCharCode(base + c - a); }
else { const arr = [...p[3].matchAll(/<([0-9A-Fa-f]+)>/g)];
arr.forEach((x, n) => map[(a + n).toString(16).toUpperCase().padStart(L, "0")] = hx(x[1])); }
}
}
const m2 = {}, m4 = {};
for (const k in map) (k.length === 4 ? m4 : m2)[k] = map[k];
const viaMap = (codes, m) => { let r = "", hit = 0; for (const c of codes) { const v = m[c]; if (v !== undefined) { r += v; hit++; } }
return [r, codes.length ? hit / codes.length : 0]; };
const best = bytes => {            // bytes: рядок з кодами 0–255
const c2 = [...bytes].map(ch => ch.charCodeAt(0).toString(16).toUpperCase().padStart(2, "0"));
const c4 = []; for (let j = 0; j + 1 < bytes.length; j += 2) c4.push(((bytes.charCodeAt(j) << 8) | bytes.charCodeAt(j + 1)).toString(16).toUpperCase().padStart(4, "0"));
const score = t => t.length ? (t.match(/[\p{Script=Latin}\p{N} .,;:()'"\-–—“”’]/gu) || []).length / t.length : 0;
const cands = [[bytes, 0.5 + 0.5 * score(bytes)]];
if (bytes.length % 2 === 0 && c4.length) { const [r, cov] = viaMap(c4, m4); if (cov >= 0.8) cands.push([r, cov * score(r)]); }
if (c2.length) { const [r, cov] = viaMap(c2, m2); if (cov >= 0.8) cands.push([r, cov * score(r) + 0.01]); }
cands.sort((a, b) => b[1] - a[1]);
return cands[0][0];
};
const decHex = h => { h = h.replace(/\s/g, ""); if (h.length % 2) h += "0"; let b = "";
for (let j = 0; j < h.length; j += 2) b += String.fromCharCode(parseInt(h.substr(j, 2), 16)); return best(b); };
const decLit = x => best(x.replace(/\\(\d{1,3}|.)/g, (m, c) => /^\d/.test(c) ? String.fromCharCode(parseInt(c, 8) & 255) :
({n: "\n", r: "", t: " ", b: "", f: ""}[c] ?? c)));
let out = "";
for (const t of streams) {
if (t.indexOf("BT") < 0 || !/\/[^\s\/]+\s+-?[\d.]+\s+Tf/.test(t)) continue;
for (const bt of t.matchAll(/BT([\s\S]*?)ET/g)) {
const body = bt[1];
for (const op of body.matchAll(/(\[(?:[^\]\\]|\\.)*\])\s*TJ|(\((?:[^()\\]|\\.|\((?:[^()\\]|\\.)*\))*\))\s*(?:Tj|'|")|(<[0-9A-Fa-f\s]+>)\s*(?:Tj|'|")|(T\*|-?[\d.]+\s+-?[\d.]+\s+T[dD])/g)) {
if (op[1]) { for (const p of op[1].matchAll(/\(((?:[^()\\]|\\.|\((?:[^()\\]|\\.)*\))*)\)|<([0-9A-Fa-f\s]+)>|(-?[\d.]+)/g)) {
if (p[1] !== undefined) out += decLit(p[1]); else if (p[2] !== undefined) out += decHex(p[2]); else if (parseFloat(p[3]) < -200) out += " "; } }
else if (op[2]) out += decLit(op[2].slice(1, -1));
else if (op[3]) out += decHex(op[3].slice(1, -1));
else if (op[4]) { const m = op[4].match(/(-?[\d.]+)\s+T[dD]$/); out += (op[4] === "T*" || (m && Math.abs(parseFloat(m[1])) > 1e-6)) ? "\n" : " "; }
}
out += "\n";
}
}
return out;
}
async function docx(buf) {
const u = new Uint8Array(buf), dv = new DataView(buf);
let e = -1; for (let j = u.length - 22; j >= Math.max(0, u.length - 70000); j--) if (dv.getUint32(j, true) === 0x06054b50) { e = j; break; }
if (e < 0) return "";
let p = dv.getUint32(e + 16, true); const n = dv.getUint16(e + 10, true); const dec = new TextDecoder();
for (let k = 0; k < n; k++) {
const method = dv.getUint16(p + 10, true), csize = dv.getUint32(p + 20, true), nl = dv.getUint16(p + 28, true),
xl = dv.getUint16(p + 30, true), cl = dv.getUint16(p + 32, true), off = dv.getUint32(p + 42, true);
const name = dec.decode(u.subarray(p + 46, p + 46 + nl));
if (name === "word/document.xml") {
const ln = dv.getUint16(off + 26, true), lx = dv.getUint16(off + 28, true), st = off + 30 + ln + lx;
const data = method === 8 ? await inflate(u.subarray(st, st + csize), "deflate-raw") : u.subarray(st, st + csize);
const x = dec.decode(data);
return x.replace(/<w:tab\/>/g, " ").replace(/<\/w:p>/g, "\n").replace(/<[^>]+>/g, "")
.replace(/&amp;/g, "&").replace(/&lt;/g, "<").replace(/&gt;/g, ">").replace(/&quot;/g, '"').replace(/&apos;/g, "'");
}
p += 46 + nl + xl + cl;
}
return "";
}
const clean = t => t.replace(/[\u0000-\u0008\u000b-\u001f\ufffd]/g, "").replace(/[ \t ]+/g, " ").replace(/\s*\n\s*/g, "\n").replace(/\n+/g, " ").trim();
async function one(url, head, tail) {
try {
let r = await fetch(url, {credentials: "include", headers: {"Accept": "application/pdf,*/*"}});
if (!r.ok) { await new Promise(z => setTimeout(z, 1500)); r = await fetch(url, {credentials: "include", headers: {"Accept": "application/pdf,*/*"}}); }
if (!r.ok) return {st: r.status};
const buf = await r.arrayBuffer(), u = new Uint8Array(buf.slice(0, 8)), sig = latin(u);
let kind, t;
if (sig.startsWith("%PDF")) { kind = "pdf"; t = await pdf(buf); }
else if (sig.startsWith("PK")) { kind = "docx"; t = await docx(buf); }
else { kind = "html"; const d = new DOMParser().parseFromString(new TextDecoder().decode(buf), "text/html");
d.querySelectorAll("script,style,nav,header,footer,noscript").forEach(x => x.remove());
const main = d.querySelector("main,article,#content,.content") || d.body; t = main ? main.innerText || main.textContent : "";
const links = [...d.querySelectorAll("a[href]")].map(a => a.getAttribute("href")).filter(h => /\.pdf|\.docx?|document|order|reprimand/i.test(h)).slice(0, 15);
t = t + (links.length ? "\n[LINKS] " + links.join(" ") : ""); }
t = clean(t || "");
const letters = (t.match(/[A-Za-zĄČĘĖĮŠŲŪŽąčęėįšųūž]/g) || []).length;
return {st: 200, kind, n: t.length, ratio: t.length ? +(letters / t.length).toFixed(2) : 0,
text: t.length <= head + tail ? t : t.slice(0, head) + "\n[…]\n" + t.slice(-tail)};
} catch (e) { return {st: 0, err: String(e).slice(0, 120)}; }
}
return async (items, head = 5000, tail = 2500) => {
const res = {};
for (const [id, url] of items) res[id] = await one(url, head, tail);
return res;
};
}
window.__X = __mk();
window.__C = (o) => { const r = {}; for (const [k, v] of Object.entries(o)) { if (!v.text) { r[k] = v; continue; } const ch = []; for (let i = 0; i < v.text.length; i += 950) ch.push(v.text.slice(i, i + 950)); r[k] = {st: v.st, kind: v.kind, n: v.n, ratio: v.ratio, t: ch}; } return r; };
window.__F = async (items, head = 2500, tail = 1200, keys = [], ctx = 700) => {
  const full = await window.__X(items, 1e8, 0); const out = {};
  for (const [id] of items) { const v = full[id]; if (!v.text) { out[id] = v; continue; }
    const t = v.text; let parts = [t.slice(0, head)]; let lastEnd = head;
    for (const k of keys) { const re = new RegExp(k, "i"); const m = re.exec(t.slice(head)); if (m) { const p = head + m.index; const a = Math.max(lastEnd, p - ctx), b = Math.min(t.length, p + ctx); if (b > a) { parts.push(t.slice(a, b)); lastEnd = b; } } }
    if (t.length - tail > lastEnd) parts.push(t.slice(t.length - tail)); else if (t.length > lastEnd) parts.push(t.slice(lastEnd));
    out[id] = {st: v.st, kind: v.kind, n: v.n, ratio: v.ratio, text: parts.join(" […] ")}; }
  return window.__C(out);
};
// Асинхронний запуск без очікування: виклик довший за 45 с обривається.
// window.__S(items, head, tail, keys) → потім перевіряти window._r.done і читати window._r.out[id].t[i].
window.__S = (items, head = 2500, tail = 1200, keys = [], ctx = 700) => {
  window._r = {done: false, out: null, err: null};
  window.__F(items, head, tail, keys, ctx).then(o => { window._r.out = o; window._r.done = true; })
    .catch(e => { window._r.err = String(e).slice(0, 200); window._r.done = true; });
  return "started";
};
"ready";
