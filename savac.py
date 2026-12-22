"""Savāc darbu apjomu sarakstus no EIS pielikumiem un saglabā AADT un asfalta tonnas failā data/das.js.
Katru iepirkumu apstrādā vienu reizi; kļūdas gadījumā mēģina vēl divas reizes nākamajās dienās."""
import datetime as dt, io, json, os, re, subprocess, sys, tempfile, time, urllib.parse, urllib.request, zipfile
from pathlib import Path
import openpyxl

NO_GADA = int(os.getenv("NO_GADA", "2026"))          # no kura termiņa gada vākt
LAIKS_MIN = float(os.getenv("LAIKS_MIN", "100"))     # vienas palaišanas laika limits
MAX_MB = int(os.getenv("MAX_MB", "600"))             # lielākus pielikumus izlaiž
BLIVUMS = 2.5                                        # asfalta blīvums, t/m3
API = os.getenv("API", "https://data.gov.lv/dati/api/3/action/")
EIS = os.getenv("EIS", "https://www.eis.gov.lv/EKEIS/Supplier/Procurement/")
OUT = Path(os.getenv("OUT", Path(__file__).parent / "data"))
LVC = "40003344207"
CELI = re.compile(r"autoceļ|ceļa|ceļu|iel(a|as|u|ām)\b|segum|asfalt|brauktuv|stāvlaukum|velo|ietv|satiksm", re.I)
MAXB = MAX_MB * 1024 * 1024

def log(*a): print(*a, flush=True)

# ---------- iepirkumu saraksts ----------
def api(act, **p):
    for i in range(3):
        try:
            rq = urllib.request.Request(API + act + "?" + urllib.parse.urlencode(p), headers={"User-Agent": "eis-rezultati/1.0"})
            with urllib.request.urlopen(rq, timeout=120) as r:
                j = json.load(r)
            if j.get("success"): return j["result"]
            raise RuntimeError(j.get("error"))
        except Exception:
            if i == 2: raise
            time.sleep(10)

def iepirkumi():
    res = {}
    for r in api("package_show", id="iepirkumu-piedavajumu-atversanu-datu-grupa")["resources"]:
        m = re.search(r"20\d\d", r["name"])
        if m and r.get("datastore_active") and int(m[0]) >= NO_GADA:
            sql = ('SELECT DISTINCT "Iepirkuma_ID" id,"Iepirkuma_identifikacijas_numurs" nr,"Iepirkuma_nosaukums" n,"Pasutitaja_registracijas_numurs" pr,'
                   '"CPV_kods_galvenais_prieksmets" cpv,"Piedavajumu_iesniegsanas_termins_datums" t FROM "%s" WHERE "CPV_kods_galvenais_prieksmets" LIKE \'45%%\'' % r["id"])
            for x in api("datastore_search_sql", sql=sql)["records"]: res[str(int(float(x["id"])))] = x
    out = []
    for i, x in res.items():
        d = re.search(r"(\d\d)\.(\d\d)\.(\d{4})", x["t"] or "")
        if not d or int(d[3]) < NO_GADA: continue
        lvc = str(x["pr"]).split(".")[0] == LVC
        if lvc or re.match(r"45233|45221", x["cpv"]) or CELI.search(x["n"] or ""):
            out.append(dict(id=i, nr=x["nr"], n=x["n"], lvc=lvc, d=d[3] + d[2] + d[1]))
    return sorted(out, key=lambda x: (x["lvc"], x["d"]), reverse=True)

# ---------- saraksta nolasīšana ----------
def cl(s): return re.sub(r"\s+", " ", str("" if s is None else s)).strip()
def num(s):
    if isinstance(s, (int, float)): return float(s)
    s = re.sub(r"\s", "", str(s or "")).replace(",", ".")
    return float(s) if re.fullmatch(r"\d+(\.\d+)?", s) else None
def n1(s):
    m = re.search(r"\d+(\.\d+)?", re.sub(r"\s", "", str(s or "")).replace(",", "."))
    return round(float(m[0])) if m else None
def lv(x): return f"{x:,.0f}".replace(",", " ")

ASF = re.compile(r"asfalt|(^|\s)(AC|SMA)\s?\d", re.I)
NE = re.compile(r"demont|frēz|bedr|plais|zāģ|griez|savienoj|apstrād|gruntē|ģeo|uzlaušan|pārvietošan", re.I)
JA = re.compile(r"būvniec|izbūv|ieklāš|labošan|izlīdzin|uzklāš|remont|ierīkoš", re.I)
BIEZ = re.compile(r"(\d+(?:[.,]\d+)?)\s*(cm|mm)(?![²2a-zā-ž])", re.I)

def karta(n, u, q):
    """None = nav asfalta kārta; (tonnas vai None, apraksts)"""
    if not n or not q or q <= 0 or not ASF.search(n) or NE.search(n) or not JA.search(n): return None
    u = u.lower().replace("²", "2").replace("³", "3").strip(". ")
    x = None
    if u in ("t", "tn", "tonnas"): x = q
    elif u == "m3": x = q * BLIVUMS
    elif u == "m2":
        m = BIEZ.search(n)
        if m: x = q * float(m[1].replace(",", ".")) / (100 if m[2].lower() == "cm" else 1000) * BLIVUMS
    return x, n

def lapa(rows, fails):
    h, hr, c = {}, None, {}
    for i, r in enumerate(rows):
        a, t = cl(r[0]) if r else "", [cl(x) for x in r]
        v = next((x for x in t[1:] if x), "")
        for k, p in dict(road=r"ceļa numurs", name=r"ceļa nosaukums", **{"from": r"km no", "to": r"km līdz"}, hr=r"AADT\s*j?\s*,?\s*kravas", ar=r"AADT\s*$").items():
            if re.match(p, a, re.I): h[k] = v
        if any(re.search(r"mērvien", x, re.I) for x in t) and any(re.search(r"apjoms|daudzums", x, re.I) for x in t):
            hr = i
            for j, x in enumerate(t):
                if re.search(r"nosaukums", x, re.I): c.setdefault("n", j)
                elif re.search(r"mērvien", x, re.I): c.setdefault("u", j)
                elif re.search(r"apjoms|daudzums", x, re.I): c.setdefault("q", j)
            break
    if hr is None or len(c) < 3: return None
    s, det, miss = 0, [], []
    for r in rows[hr + 1:]:
        if len(r) <= max(c.values()): continue
        n, u, q = cl(r[c["n"]]), cl(r[c["u"]]), num(r[c["q"]])
        k = karta(n, u, q)
        if not k: continue
        if k[0] is None: miss.append(n)
        else:
            s += k[0]
            det.append(re.sub(" būvniecība", "", n, flags=re.I) + f": {lv(q)} {u}" + ("" if u.lower() == "t" else f" ≈ {lv(k[0])} t"))
    if not (h.get("ar") or s or miss): return None
    return dict(file=fails, road=re.sub(r"\s", "", h.get("road", "")).upper(), name=h.get("name", ""), **{"from": h.get("from", ""), "to": h.get("to", "")},
                aadt=n1(h.get("ar")), ar=h.get("ar", ""), heavy=n1(h.get("hr")), t=round(s), det=det, miss=miss)

def xlsx(buf, f):
    wb = openpyxl.load_workbook(io.BytesIO(buf), data_only=True, read_only=True)
    out = []
    for ws in wb.worksheets:
        if ws.sheet_state != "visible": continue
        ws.reset_dimensions()
        p = lapa([list(r) for r in ws.iter_rows(values_only=True, max_row=6000, max_col=40)], f)
        if p: out.append(p)
    return out

def xls(buf, f):
    import xlrd
    return [p for s in xlrd.open_workbook(file_contents=buf).sheets() if (p := lapa([s.row_values(i) for i in range(s.nrows)], f))]

def pdf(buf, f):
    """Rezerves variants: teksta PDF ar LVC formu. Rezultātu atzīmē kā pārbaudāmu."""
    t = subprocess.run(["pdftotext", "-layout", "-l", "60", "-", "-"], input=buf, capture_output=True, timeout=120).stdout.decode("utf-8", "ignore")
    if not re.search(r"darb\w+ (apjomu|daudzumu) sarakst", t, re.I): return []
    g = lambda p: cl(m[1]) if (m := re.search(p, t, re.I | re.M)) else ""
    s, det = 0, []
    for l in t.splitlines():
        m = re.search(r"([A-ZĀ-Ž][^\n]*?)\s{2,}.*?\b(m2|m²|m3|m³|t)\s+(\d[\d ]*(?:[.,]\d+)?)", l)
        k = m and karta(cl(m[1]), m[2], num(m[3]))
        if k and k[0]: s += k[0]; det.append(f"{cl(m[1])}: {cl(m[3])} {m[2]} ≈ {lv(k[0])} t")
    ar = g(r"^\s*AADT\s{2,}(\S.*)$")
    if not (ar or s): return []
    return [dict(file=f, road=g(r"^\s*Ceļa numurs\s+(\S+)").upper(), name=g(r"^\s*Ceļa nosaukums\s+(.+)$"), **{"from": g(r"^\s*Km no\s+(.+)$"), "to": g(r"^\s*Km līdz\s+(.+)$")},
                 aadt=n1(ar), ar=ar, heavy=n1(g(r"^\s*AADTj?\s*,?\s*kravas\s+(.+)$")), t=round(s), det=det, miss=[], pdf=1)]

VARDS = re.compile(r"DAS|DDS|apjom|daudzum|tāme|tame|sarakst|izmaks", re.I)
def staiga(src, vards, dz=0):
    """Pārmeklē arhīvu (arī arhīvu arhīvā) un atdod atrastos sarakstus."""
    out = []; ext = vards.lower().rsplit(".", 1)[-1]
    try:
        if ext in ("xlsx", "xlsm"): return xlsx(src if isinstance(src, bytes) else src.read_bytes(), vards)
        if ext == "xls": return xls(src if isinstance(src, bytes) else src.read_bytes(), vards)
        if ext == "pdf": return pdf(src if isinstance(src, bytes) else src.read_bytes(), vards) if VARDS.search(vards) else []
        if dz > 5: return []
        if ext in ("zip", "edoc", "asice"):
            with zipfile.ZipFile(io.BytesIO(src) if isinstance(src, bytes) else src) as z:
                for i in z.infolist():
                    if i.is_dir() or i.file_size > MAXB or not re.search(r"\.(xlsx|xlsm|xls|zip|edoc|asice|7z|rar|pdf)$", i.filename, re.I): continue
                    b = i.filename.replace("\\", "/").rsplit("/", 1)[-1]
                    if b.startswith("~$") or b.lower().endswith(".pdf") and not VARDS.search(b): continue
                    for p in staiga(z.read(i), b, dz + 1): out.append({**p, "path": i.filename + "/" + p.get("path", "")})
        elif ext in ("7z", "rar"):
            with tempfile.TemporaryDirectory() as d:
                a = Path(d) / ("a." + ext); a.write_bytes(src if isinstance(src, bytes) else src.read_bytes())
                subprocess.run(["7z", "x", "-y", f"-o{d}/x", str(a)], capture_output=True, timeout=600)
                for q in (Path(d) / "x").rglob("*"):
                    if q.is_file() and not q.is_symlink() and q.stat().st_size < MAXB: out += staiga(q, q.name, dz + 1)
    except Exception as e: log("    nevar nolasīt", vards, type(e).__name__, str(e)[:100])
    return out

def atlasi(l):
    """Izmet dublikātus: vienam posmam patur jaunāko sarakstu."""
    best = {}
    for p in l:   # l sakārtots no vecākā uz jaunāko dokumentu; xlsx ir svarīgāks par pdf
        k = (p.get("lot"), p["road"], re.sub(r"\s", "", p["from"]), re.sub(r"\s", "", p["to"]))
        if k in best and p.get("pdf") and not best[k].get("pdf"): continue
        if not p["road"] and k in best and best[k]["t"] > p["t"]: continue   # bez ceļa numura: lielākais, nevis summa
        best[k] = p
    r = list(best.values())
    if any(p["road"] for p in r): r = [p for p in r if p["road"]]
    return r

# ---------- EIS ----------
IKONA = ".grid-document-file-download-icon"
def dokumenti(pg):
    return pg.evaluate("""s=>[...document.querySelectorAll('tr')].filter(r=>r.querySelector(s)).map(r=>[...r.cells].map(c=>c.innerText.trim()))""", IKONA)

def viens(pg, x):
    pg.goto(EIS + x["id"], wait_until="domcontentloaded", timeout=90000)
    pg.wait_for_selector(IKONA, state="attached", timeout=60000); pg.wait_for_timeout(1500)
    dls = []; pg.on("download", lambda d: dls.append(d))
    pg.context.on("page", lambda q: q.on("download", lambda d: dls.append(d)))   # ja lejupielāde atveras jaunā cilnē
    sar, kluda, redz = [], 0, set()
    for _ in range(10):
        docs = dokumenti(pg)
        for k, c in enumerate(docs):
            veids, vards = c[0], c[3] if len(c) > 3 else ""
            dkey = "|".join(c)
            if dkey in redz or not veids.lower().startswith("iepirkuma dokument") or re.search(r"priekšmeta.*prasības, \d+\.versija", vards, re.I): continue
            redz.add(dkey)
            try:
                dls.clear(); pg.evaluate("([s,k])=>[...document.querySelectorAll('tr')].filter(r=>r.querySelector(s))[k].querySelector(s).click()", [IKONA, k])
                gaida = time.time() + 180
                while not dls:
                    if time.time() > gaida: raise TimeoutError("lejupielāde nesākās")
                    pg.wait_for_timeout(300)
                dl = dls[0]
                with tempfile.TemporaryDirectory() as td:
                    f = Path(td) / "f"; dl.save_as(f); mb = f.stat().st_size / 1048576
                    dl.delete()
                    at = staiga(f, dl.suggested_filename) if f.stat().st_size <= MAXB else []
                log(f"    {vards[:60]} ({dl.suggested_filename}, {mb:.1f} MB): saraksti {len(at)}")
                when = re.search(r"(\d\d)\.(\d\d)\.(\d{4}) ?(\S*)", c[2] if len(c) > 2 else "")
                for p in at:
                    m = re.search(r"(\d+)\s*\.\s*(?:iepirkuma\s+)?daļ", vards + " / " + p.pop("path", ""), re.I)
                    if m: p["lot"] = int(m[1])
                    p["dd"] = when[3] + when[2] + when[1] + when[4] if when else ""
                    sar.append(p)
            except Exception as e:
                kluda += 1; log("    KĻŪDA", vards[:60], type(e).__name__, str(e)[:160].replace("\n", " "))
            time.sleep(1.5)
        nx = pg.locator("[id$=footer-next-page]:visible:enabled")
        if not nx.count(): break
        nx.last.click(); pg.wait_for_timeout(2500)
        if dokumenti(pg) == docs: break
    sar.sort(key=lambda p: p.pop("dd"))
    return atlasi(sar), kluda

def saglaba(db):
    OUT.mkdir(parents=True, exist_ok=True)
    db["laiks"] = dt.datetime.now(dt.timezone.utc).strftime("%Y-%m-%dT%H:%MZ")
    t = json.dumps(db, ensure_ascii=False, separators=(",", ":"), sort_keys=True)
    for n, s in (("das.json", t), ("das.js", "window.EIS_DAS=" + t.replace("<", "\\u003c") + ";")):
        q = OUT / (n + ".tmp"); q.write_text(s, "utf-8"); q.replace(OUT / n)

def main():
    from playwright.sync_api import sync_playwright
    f = OUT / "das.json"; db = json.loads(f.read_text("utf-8")) if f.exists() else {"ip": {}}
    visi = iepirkumi(); ip = db["ip"]
    rinda = [x for x in visi if x["id"] not in ip or ip[x["id"]]["s"] == "err" and ip[x["id"]]["m"] < 3]
    log(f"Ceļu iepirkumi: {len(visi)}, jāapstrādā: {len(rinda)}")
    beigas = time.time() + LAIKS_MIN * 60; ok = err = 0
    with sync_playwright() as p:
        b = p.chromium.launch()
        for n, x in enumerate(rinda):
            if time.time() > beigas: log("Laika limits. Pārējie nākamajā reizē:", len(rinda) - n); break
            log(f"[{n + 1}/{len(rinda)}] {x['nr']} {x['n'][:80]}")
            ctx = b.new_context(accept_downloads=True, locale="lv-LV"); m = ip.get(x["id"], {}).get("m", 0) + 1
            try: l, kl = viens(ctx.new_page(), x)
            except Exception as e: l, kl = [], 1; log("    KĻŪDA", type(e).__name__, str(e)[:200].replace("\n", " "))
            finally: ctx.close()
            s = "ok" if l else "err" if kl else "nav"
            ip[x["id"]] = dict(nr=x["nr"], s=s, m=m, l=l); ok += s == "ok"; err += s == "err"
            log(f"    -> {s}", "; ".join(f"{q['road']} {q['from']}-{q['to']} AADT {q['aadt']} {q['t']} t" for q in l))
            saglaba(db)
            if n == 4 and err == 5: log("Pirmie pieci iepirkumi neizdevās; pārtraucu."); break
        b.close()
    saglaba(db); log(f"Gatavs. Atrasti: {ok}, kļūdas: {err}")
    return 1 if err and not ok and err == min(len(rinda), 5) else 0

if __name__ == "__main__": sys.exit(main())
