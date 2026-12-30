"""Savāc darbu apjomu sarakstus no EIS pielikumiem un saglabā AADT un asfalta tonnas failā data/das.js.
Katru iepirkumu apstrādā vienu reizi; kļūdas gadījumā mēģina vēl divas reizes nākamajās dienās."""
import datetime as dt, gzip, html, io, json, os, re, shutil, subprocess, sys, tempfile, time, unicodedata, urllib.parse, urllib.request, zipfile
from pathlib import Path
import openpyxl
import arhivs, cenas

NO_GADA = int(os.getenv("NO_GADA", "2019"))          # no kura termiņa gada vākt
LAIKS_MIN = float(os.getenv("LAIKS_MIN", "110"))     # vienas palaišanas laika limits
MAX_MB = int(os.getenv("MAX_MB", "600"))             # lielākus pielikumus izlaiž
BLIVUMS = 2.5                                        # asfalta blīvums, t/m3
API = os.getenv("API", "https://data.gov.lv/dati/api/3/action/")
EIS = os.getenv("EIS", "https://www.eis.gov.lv/EKEIS")
MAX_IEP = int(os.getenv("MAX_IEP", "150"))   # iepirkumi dienā, automātiski un ar roku kopā, lai nepārslogotu EIS
PAUZE = float(os.getenv("PAUZE", "1"))               # pauze starp lejupielādēm, s
OUT = Path(os.getenv("OUT", Path(__file__).parent / "data"))
LVC = "40003344207"
CV = 1                                               # cenu nolasīšanas versija
# daudzdaļu iepirkumi, kuros visas daļas ir vienā failā: vienreiz jāpārlasa, lai daļu noteiktu pēc lapas nosaukuma
PARLASI = set("""MNP 2026/01|JNP 2026/17|JNP 2026/57|JNP 2026/70|SKS 2026/03|AMD 2026/18|ĶNP 2026/31|VNP 2026/053AK|LNP 2026/42|AMD 2026/88|DAP 2026/6|KAP 2026/002B|RDĪD 2026/21|JNP 2026/53""".split("|"))
VERSIJA = 16                                          # palielina, kad uzlabo nolasīšanu: tukšos iepirkumus apstrādā no jauna
LASA = 14        # EIS pārlasa tikai par šo vecākus ierakstus; jaunākos pārrēķina no saglabātajām rindām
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

def dala(nr, nos):
    """{daļas numurs: nosaukums} vai {}"""
    try: return {int(float(nr)): nos or ""}
    except (TypeError, ValueError): return {}
def iepirkumi():
    res = {}
    for r in api("package_show", id="iepirkumu-piedavajumu-atversanu-datu-grupa")["resources"]:
        m = re.search(r"20\d\d", r["name"])
        if m and r.get("datastore_active") and int(m[0]) >= max(NO_GADA, arhivs.LIDZ + 1):
            sql = ('SELECT DISTINCT "Iepirkuma_ID" id,"Iepirkuma_identifikacijas_numurs" nr,"Iepirkuma_nosaukums" n,"Pasutitaja_registracijas_numurs" pr,'
                   '"CPV_kods_galvenais_prieksmets" cpv,"Piedavajumu_iesniegsanas_termins_datums" t,"Iepirkuma_dalas_numurs" dn,"Iepirkuma_dalas_nosaukums" dt FROM "%s" WHERE "CPV_kods_galvenais_prieksmets" LIKE \'45%%\'' % r["id"])
            for x in api("datastore_search_sql", sql=sql)["records"]:
                y = res.setdefault(str(int(float(x["id"]))), x); y.setdefault("dalas", {}).update(dala(x["dn"], x["dt"])); y["t"] = x["t"]
    # izsludinātie, kuriem termiņš pagājis, bet piedāvājumu atvēršanas datos to nav (bez apspriedēm ar piegādātājiem)
    sod = dt.date.today().strftime("%Y%m%d")
    for r in api("package_show", id=arhivs.IZSL)["resources"]:
        m = re.search(r"20\d\d", r["name"])
        if not (m and r.get("datastore_active") and int(m[0]) >= arhivs.LIDZ): continue
        sql = ('SELECT DISTINCT "Iepirkuma_ID" id,"Iepirkuma_identifikacijas_numurs" nr,"Iepirkuma_nosaukums" n,"Pasutitaja_registracijas_numurs" pr,"CPV_kods_galvenais_prieksmets" cpv,"Piedavajumu_iesniegsanas_datums" t,'
               '"Iepirkuma_dalas_nr" dn,"Iepirkuma_dalas_nosaukums" dt,"Proceduras_veids" pv FROM "%s" WHERE "CPV_kods_galvenais_prieksmets" LIKE \'45%%\'' % r["id"])
        for x in api("datastore_search_sql", sql=sql)["records"]:
            i = str(int(float(x["id"]))); x["t"] = arhivs.datums(x["t"]); k = x["t"][6:] + x["t"][3:5] + x["t"][:2]
            if (i in res and not res[i].get("izs")) or not k or int(k[:4]) <= arhivs.LIDZ or k >= sod or (x.get("pv") or "").lower().startswith("apspriede"): continue
            y = res.setdefault(i, {**x, "izs": 1, "dalas": {}}); y["dalas"].update(dala(x["dn"], x["dt"]))
    for f in sorted((OUT / "arh").glob("20*.json")):
        if int(f.name[:4]) < NO_GADA: continue
        for x in json.loads(f.read_text("utf-8"))["b"]:
            if x["cpv"].startswith("45"): res[x["id"]] = x; x["dalas"] = {k: v for q in x["l"] for k, v in dala(q[0], q[1]).items()}
    out = []
    for i, x in res.items():
        d = re.search(r"(\d\d)\.(\d\d)\.(\d{4})", x["t"] or "")
        if not d or int(d[3]) < NO_GADA: continue
        lvc = str(x["pr"]).split(".")[0] == LVC
        if lvc or re.match(r"45233|45221", x["cpv"]) or CELI.search(x["n"] or ""):
            out.append(dict(id=i, cpv=x["cpv"] or "", nr=x["nr"], n=x["n"], lvc=lvc, d=d[3] + d[2] + d[1], dalas=x.get("dalas") or {}))
    return sorted(out, key=lambda x: (x["lvc"], bool(re.match("45233(1|2[0-7]|000)", x["cpv"])), x["d"]), reverse=True)

# ---------- saraksta nolasīšana ----------
def cl(s): return re.sub(r"\s+", " ", str("" if s is None else s)).strip()
def num(s):
    if isinstance(s, (int, float)): return float(s)
    s = re.sub(r"\s", "", str(s or "")).replace(",", ".")
    return float(s) if re.fullmatch(r"\d+(\.\d+)?", s) else None
def aadt(s):
    """'9478 / 15839 (2045. gads)' -> 9478; 'A9 - 5234; P98 - 1500' -> 5234 (vairākiem ceļiem lielākais)"""
    t = cl(s); celi = re.findall(r"\b[APV]\s?\d{1,4}\b", t)
    t = re.sub(r"\b[APV]\s?\d{1,4}\b", " ", t); t = re.sub(r"\(?\b(19|20)\d\d\.?\s*g\w*\.?\)?", " ", t); t = re.sub(r"\d+[.,]\d+\s*-\s*\d+[.,]\d+\s*km", " ", t)
    v = [round(float(re.sub(r"\s", "", x).replace(",", "."))) for x in re.findall(r"\d{1,3}(?:\s\d{3})+(?!\d)|\d+(?:[.,]\d+)?", t)]
    return (max(v) if len(set(celi)) > 1 else v[0]) or None if v else None
def lv(x): return f"{x:,.0f}".replace(",", " ")

ASF = re.compile(r"asfalt|(^|\s)(AC|SMA)\s?\d", re.I)
NE = re.compile(r"hidroizol|demont|frēz|bedr|plais|zāģ|griez|savienoj|apstrād|gruntē|ģeo|uzlaušan|pārvietošan|šuv|platform|skatak|remontzon", re.I)
JA = re.compile(r"būvniec|izbūv|atjaunoš|ieklāš|labošan|izlīdzin|uzklāš|remont|ierīkoš", re.I)
FRAK = re.compile(r"\d+(,\d+)?\s*/\s*\d+(,\d+)?\s*(mm)?", re.I)   # frakcija 0/45mm nav biezums
BIEZ = re.compile(r"(\d+(?:[.,]\d+)?)\s*(cm|mm)(?![²2a-zā-ž])", re.I)

PAPILD = re.compile(r"\s*(?:[,;(+]|\bun\b|\bar\b|\bieskaitot\b|\bt\.\s?sk\.?|\btai skaitā)\s*(?:[^,;(]{0,60}?)(?:gruntē|šuv|griez|zāģ|savienoj).*$", re.I)
def karta(n, u, q, bez_verba=False):
    """None = nav asfalta kārta; (tonnas vai None, apraksts)"""
    if n: n = PAPILD.sub("", n) if ASF.search(PAPILD.sub("", n)) else n     # "... būvniecība 4 cm, gruntēšana": papilddarbs kārtu neizslēdz
    if bez_verba and n and re.search(r"[Aa]sfalts\s?[-–]\s?[A-ZĀ-Ž][a-zā-ž]{3}", n): return None     # ceļa nosaukums "Asfalts-Galvāni"
    if not n or not q or q <= 0 or not ASF.search(n) or NE.search(n) or bool(JA.search(n)) == bez_verba: return None
    if bez_verba and NE2.search(n) or RC.search(n) or re.search(r"minerālm|nesaist|salizt|ierakum|šķemb(?!u mast)", n[:ASF.search(n).start()], re.I): return None
    u = u.lower().replace("²", "2").replace("³", "3").replace(" ", "").strip(".")
    if u not in ("t", "tn", "tonnas", "tonna", "m3", "kub.m", "m2", "kv.m"): return None
    x = None
    if u in ("t", "tn", "tonnas", "tonna"): x = q
    elif u in ("m3", "kub.m"): x = q * BLIVUMS
    elif u in ("m2", "kv.m"):
        b = [float(m[1].replace(",", ".")) / (100 if m[2].lower() == "cm" else 1000) for m in BIEZ.finditer(FRAK.sub(' ', n))]
        if b: x = q * b[0] * BLIVUMS
    return x, n

NE2 = re.compile(r"nojauk|izlauz|noņem|utiliz|transport|izved|emulsij|salaidum|malu|drup|atgūt|reciklē|pamatn|šķemb|ģeorež|ģeotekst|uzmav|lūk|aku ", re.I)
G_N, G_U, G_Q = re.compile(r"nosaukum|apraksts|darb\w* veid|izmaks\w* veid", re.I), re.compile(r"mērv|mēra vien|^vien(ība|\.)?$", re.I), re.compile(r"apjom|daudz|^skaits$", re.I)
def galvene(rows, i):
    """Kolonnas pēc galvenes, kas var būt arī divās vai trīs rindās."""
    c = {}
    for r in rows[i:i + 3]:
        for j, x in enumerate(r):
            x = cl(x).replace("- ", "").replace("-", "")
            if not x or len(x) > 60: continue
            if G_U.search(x): c.setdefault("u", j)
            elif G_Q.search(x): c.setdefault("q", j)
            elif G_N.search(x): c.setdefault("n", j)
    return c if len(c) == 3 and len(set(c.values())) == 3 else None

# ---------- šķembas m3, caurtekas m, virsmas apstrāde m2, reciklētais m3, apmales m, betona bruģis m2 ----------
JV = re.compile(JA.pattern + r"|nomaiņ|montāž|uzstād|pagarin|pārbūv|iestrād|iebūv|būvēš|uzpild|atjaunoš|pastiprin|papildin", re.I)
RC = re.compile(r"recikl|aukst\w* pārstrād|\bCB?TM\b|\bCBGM|aukstā veidā", re.I)
RC_NE = re.compile(r"pārvieto|frēzēšana(?!.*reciklēš)|novāk|aizvāk|demont|nojauk|transport|izved|piegād|pievienoš\w* recikl|^\W*(jaun\w* )?minerālm.*pievieno|saistviela(s|i)?\b.*\b(piegāde|patēriņ)|utiliz|gruntē|kopšan", re.I)
RC_IZ = re.compile(r"^(?!.*(būvn|izbūv|reciklēšan)).*(planēš|pievešan|izlīdzināšan)", re.I)   # tikai starpdarbs, ne kārta
RC_KL = re.compile(r"recikl[ēe]t\w* (maisīj|materiāl).*(būvn|izbūv|ieklāš)|^\W*recikl[ēe]ts maisījums", re.I)
RC_PA = re.compile(r"aukst\w* pārstrād|reciklēšan", re.I)
VA = re.compile(r"virsm\w*\s+(\w+\s+){0,2}apstrād|\bVA[AG]K?\d?\b", re.I)
VA_NE = re.compile(r"novāk|aizvāk|beton|smilšu|spārn|caurtek|impregn|hidrofob|tilt|balst|metāl|tēraud|kok[au]|krāsoš|bedr|plais|sien|kāpn|laidum|bruģ|demont|nojauk|frēz", re.I)
CT = re.compile(r"caurtek", re.I)
CT_NE = re.compile(r"novāk|aizpild|saīsin|aizvāk|demont|nojauk|tīrīš|remont|šuv|virsm|betonē|nostipr|gal\w* (atbalst|sien|betonē|uzga)|uzgaļ|skalo|pagaidu|apsek|rakš|būvbedr|izolāc|gultn|grāv|tranšej|marķ|pamat\w* (izbūv|ierīk|būvn)|segum|zīm|margu|barjer|hermēt|bojājum\w* novērš", re.I)
SK = re.compile(r"minerālmat|šķemb|nesaistīt", re.I)
SK_NE = re.compile(r"iesēdum|izstrād|atdalīš|cementa jav|laukakm.*uz .*(šķemb|minerālm)|^betona? .*uz |novāk|augu zem|aizvāk|demont|nojauk|izlauz|noņem|mastik|krāvum|gabion|virsm\w* .*apstrād|piesūcin|gruntē|ierakum|rakšan|klātn|salizt|drenējoš|planēš|frēz|pārvieto|utiliz|izved|zem (apg|balst|stab)|bedr|bojājum|betonēš|ģeo", re.I)
AP = re.compile(r"apmal|bortakme|borta akme", re.I)
AP_NE = re.compile(r"PVC|novāk|izņem|koriģ|aizvāk|demont|nojauk|noņem|zāģ|griez|šuv|krāsoš|tīrīš|mazgāš|utiliz|izved|remont|(gar|pie|zem|līdz) (\w+ )?apm|apma\w+ (betona )?pamat|caurul|kabe|rakš|frēz|hermēt|karnīz|korekcij|bojājum", re.I)
BR = re.compile(r"bruģ|\bnostal\w*|\bpri[zsc]ma\b|plātnīšu segum|betona plātņu segum|taktil\w* (plāk|plātn|segum)", re.I)
BR_NE = re.compile(r"novāk|aizvāk|demont|nojauk|noņem|izjauk|zem (\w+ )?(bruģ|plātn)|remont|tīrīš|mazgāš|šuv|apstrād|utiliz|izved|transport|zāģ|griez|frēz|ģeo|bruģ\w* (seguma )?pamat|izlīdzinoš|krāsoš|bojājum", re.I)
# tikai betona bruģis: bez laukakmens, dabīgā akmens un nogāžu/tekņu nostiprinājuma (NN-9)
BR_AK = re.compile(r"laukakm|dabīg\w* (\(\w+\) )?(\w+ )?akme|dabīg\w* bruģ|kalt\w*\)? akme|granīta (\w+ )?(bruģ|akme|kub)|(?<!betona )\bakmens bruģ|nogāz|tekn|\bNN ?-? ?\d|nostiprin|gultn|grāv|krast|konus", re.I)
JB = re.compile(JV.pattern + r"|bruģēš|bruģējum|nostiprin|likšan", re.I)
RAD = ("sk", "ct", "va", "rc", "ap", "br")
def citi(n, u, q):
    """(rādītājs, daudzums vai None, vai rindā ir darbības vārds) vai None"""
    if not n or not q or q <= 0: return None
    u = u.lower().replace("²", "2").replace("³", "3").replace(" ", "").strip(".")
    m3, m2, m = u in ("m3", "kub.m"), u in ("m2", "kv.m"), u in ("m", "tek.m", "t.m", "tm")
    def tilpums():
        if m3: return q
        b = BIEZ.search(FRAK.sub(' ', n))
        return q * float(b[1].replace(",", ".")) / (100 if b[2].lower() == "cm" else 1000) if b else None
    if RC.search(n): return ("rc", tilpums(), True) if (m3 or m2) and not RC_NE.search(re.sub(r"un transportēšan\w*", "", n, flags=re.I)) and not RC_IZ.search(n) else None
    if VA.search(n) and not VA_NE.search(n): return ("va", q, True) if m2 else None
    if m and CT.search(n): return None if CT_NE.search(n) else ("ct", q, bool(JV.search(n)))
    if m and AP.search(n): return None if AP_NE.search(n) else ("ap", q, bool(JV.search(n)))
    a, b = SK.search(n), BR.search(n)
    if m2 and b and not (a and a.start() < b.start()) and not re.match(r"\W*pamat", n, re.I): return None if BR_NE.search(re.sub(r"izmantojot (iepriekš )?demont\w+", "", n, flags=re.I)) or BR_AK.search(n) else ("br", q, bool(JB.search(n)))
    if (m3 or m2) and (a := SK.search(n)) and not SK_NE.search(n) and (not re.search("profilēš", n, re.I) or re.search("būvn|izbūv|uzpild", n, re.I)) and not ((c := CT.search(n)) and c.start() < a.start()) and not ((b := ASF.search(n)) and b.start() < a.start()):
        return "sk", tilpums(), bool(JV.search(n))
    return None

def citi_kopa(rindas):
    """Tāmēs materiālu rindas (bez darbības vārda) skaita tikai tad, ja nav pašu darbu rindu, lai neskaitītu divreiz."""
    g = {k: [] for k in RAD}
    for n, u, q in rindas:
        if k := citi(n, u, q): g[k[0]].append((n, u, q, k[1], k[2]))
    out, det, nb = {}, {}, []
    # reciklēšana vairākos tvērienos apstrādā vienu un to pašu slāni: skaita tikai lielāko tvērienu
    tv = {}
    for x in g["rc"]:
        if m := re.search(r"(\d)\s*\.?\s*(?:tvērien|gājien)", x[0], re.I): tv.setdefault(m[1], []).append(x)
    if len(tv) > 1:
        lab = max(tv.values(), key=lambda l: sum(x[3] or 0 for x in l))
        g["rc"] = [x for x in g["rc"] if not any(x in l for l in tv.values()) or x in lab]
    # ja ir gan pārstrāde, gan reciklētā maisījuma kārtas būvniecība, tas ir viens materiāls: skaita ieklāto kārtu
    kl = [x for x in g["rc"] if RC_KL.search(x[0]) and x[3]]
    par = [x for x in g["rc"] if RC_PA.search(x[0]) and x not in kl] if kl else []
    if sum(x[3] for x in kl) < sum(x[3] or 0 for x in par) / 2: par = []   # ieklāta tikai neliela daļa: tie ir atsevišķi darbi
    g["rc"] = [x for x in g["rc"] if x not in par]
    for k, l in g.items():
        w = [x for x in l if x[4]] or [x for x in l if x[1].lower().replace("²", "2").startswith("m2") and x[3]] or l
        nb += [x[0] for x in w if x[3] is None]; w = [x for x in w if x[3] is not None]
        out[k] = round(sum(x[3] for x in w), 1 if k in ("ct", "ap") else 0)
        if out[k] == int(out[k]): out[k] = int(out[k])
        if w: det[k] = [f"{x[0]}: {lv(x[2])} {x[1]}" + (f" ≈ {lv(x[3])} m³" if x[3] != x[2] else "") for x in w]
    if par: det["rc"] += [f"Nav ieskaitīts, jo skaitīta ieklātā kārta: {x[0]}: {lv(x[2])} {x[1]}" for x in par]
    return {**out, "d2": det, **({"nb": nb} if nb else {})}
def ir(p): return bool(p["t"] or any(p.get(k) for k in RAD))

MV = {"m", "m2", "m²", "m3", "m³", "t", "tn", "gab", "gb", "gab.", "kpl", "kpl.", "kompl", "kompl.", "km", "kg", "tek.m", "obj", "obj."}
def pec_satura(rows):
    """Ja galveni neatpazīst: mērvienību kolonna, blakus tai daudzums, pa kreisi garākais teksts. Atdod (kolonnas, pirmā rinda)."""
    sk = {}
    for i, r0 in enumerate(rows):
        for j, x in enumerate(r0):
            if isinstance(x, str) and cl(x).lower() in MV: sk.setdefault(j, []).append(i)
    if not sk: return None
    u = max(sk, key=lambda j: len(sk[j])); rr = sk[u]
    if len(rr) < 4 or u == 0: return None
    q = next((j for j in (u + 1, u + 2, u - 1) if sum(j < len(rows[i]) and num(rows[i][j]) is not None for i in rr) >= .6 * len(rr)), None)
    if q is None: return None
    n = max((j for j in range(u) if j != q), key=lambda j: sum(len(cl(rows[i][j])) for i in rr), default=None)
    return None if n is None or sum(len(cl(rows[i][n])) for i in rr) < 8 * len(rr) else (dict(n=n, u=u, q=q), rr[0] - 1)

IZL, PARI = [], []      # PARI: saraksti, kuros nekas neatbilst; glabā, lai vēlāk var pārrēķināt
DALA = re.compile(r"(?<![\d.,])(\d{1,2})\s*[._-]*\s*(?:iepirkuma\s+)?(?:priekšmeta\s+)?da[ļl](?:a|as|ai|u|_|\b)|\bda[ļl]a[\s._-]*(?:nr\.?\s*)?(\d{1,2})(?![\d,]|\.\d)", re.I)
def virsr_dala(*teksti):
    """Daļas numurs no lapas nosaukuma vai virsraksta; None, ja nav vai minētas vairākas."""
    for t in teksti:
        if re.search(r"\d\s*\.?\s*(?:un|,|-|–|/)\s*\d{1,2}\s*\.?\s*da[ļl]", cl(t), re.I): return None
        n = {int(m[1] or m[2]) for m in DALA.finditer(cl(t))} - {0}
        if n: return n.pop() if len(n) == 1 else None
def lapa(rows, fails, virsr=""):
    h, hr, c = {}, None, None
    for i, r in enumerate(rows[:400]):
        a, t = cl(r[0]) if r else "", [cl(x) for x in r]
        v = next((x for x in t[1:] if x), "")
        for k, p in dict(road=r"ceļa numurs", name=r"ceļa nosaukums", **{"from": r"km no", "to": r"km līdz"}, hr=r"AADT\s*j?\s*,?\s*kravas", ar=r"AADT\s*$").items():
            if re.match(p, a, re.I): h[k] = v
        if any(G_U.search(x.replace("-", "")) for x in t if len(x) < 60) and (c := galvene(rows, i)): hr = i; break
    if hr is None:
        if not (z := pec_satura(rows)): return None
        c, hr = z
    R = [[cl(r[c["n"]])[:300], cl(r[c["u"]])[:20], q] for r in rows[hr + 1:] if len(r) > max(c.values()) and (q := num(r[c["q"]])) and re.search(r"[^\W\d]", cl(r[c["n"]]))]
    p = rekini(h, R, fails)
    ld = virsr_dala(virsr, " | ".join(cl(x) for q in rows[:max(hr, 0)] for x in q if isinstance(x, str) and len(x) < 250)); ld = {"ld": ld} if ld else {}
    if p: p["_r"] = dict(h=h, r=R); p.update(ld)
    elif len(R) > 2 and len(PARI) < 40: PARI.append(dict(file=fails, h=h, r=R, **ld))
    return p

def rekini(h, R, fails):
    """No galvenes un rindām [nosaukums, mērvienība, daudzums] aprēķina visus rādītājus."""
    s, det, miss, bez = 0, [], [], []
    def pieliec(k, u, q):
        nonlocal s
        s += k[0]; det.append(re.sub(" būvniecība", "", k[1], flags=re.I) + f": {lv(q)} {u}" + ("" if u.lower() == "t" else f" ≈ {lv(k[0])} t"))
    for n, u, q in R:
        k = karta(n, u, q)
        if k:
            if k[0] is None: miss.append(n)
            else: pieliec(k, u, q)
        elif (k := karta(n, u, q, True)) and k[0]: bez.append((k, u, q))
        elif ASF.search(n): IZL.append(f"{n[:110]} | {u} | {lv(q)}")
    apr = 0
    if not s and bez:   # tāmes bez darbības vārda: kārtas m2; materiālu rindas (t) tikai tad, ja kārtu nav, lai neskaitītu divreiz
        m2 = [x for x in bez if x[1].lower().replace("²", "2").startswith("m2")]
        for x in m2 or bez: pieliec(*x)
        apr = 1
    c2 = citi_kopa(R)
    if not re.match(r"[APV]\s*\d", h.get("road", ""), re.I): h = {k: v for k, v in h.items() if k in ("ar", "hr") and aadt(v)}
    if not (aadt(h.get("ar")) or s or miss or any(c2[k] for k in RAD)): return None
    return dict(file=fails, road=re.sub(r"^([APV])0+(?=\d)", r"\1", re.sub(r"\s", "", h.get("road", "")).upper()), name=h.get("name", ""), **{"from": h.get("from", ""), "to": h.get("to", "")},
                aadt=aadt(h.get("ar")), ar=h.get("ar", ""), heavy=aadt(h.get("hr")), hr=h.get("hr", ""), t=round(s), det=det, miss=miss, **c2, **({"apr": 1} if apr else {}))

def dalas_nr(faili, dalas):
    """{fails: daļas numurs} pēc nosaukuma: "2.dala_DDS…", "tāme_1.daļai…", "daļa 3" vai "7.3.pielikums…"."""
    if len(faili) < 2: return {}
    a = {}
    for f in faili:
        n = Path(f).name
        if m := re.search(r"(?<!\d)(\d{1,2})[\s._-]{0,3}da[lļ]", n, re.I) or re.search(r"da[lļ]a[\s._-]{0,3}(\d{1,2})(?!\d)", n, re.I): a[f] = int(m[1])
    if len(set(a.values())) > 1 and (not dalas or set(a.values()) <= dalas): return a
    m = {f: re.match(r"\W*[A-Za-z]{0,3}(\d{1,2})\.(\d{1,2})(?!\d)", Path(f).name) for f in faili}
    if dalas and all(m.values()) and len({k[1] for k in m.values()}) == 1:
        b = {f: int(k[2]) for f, k in m.items()}
        if len(set(b.values())) > 1 and set(b.values()) <= dalas: return b
    return {}
VISP = re.compile(r"asfal|darb|daudz|apjom|saraks|tame|pielik|piedav|finan|nolik|tehn|specif|iepirk|veidn|forma|grozi|labot|preciz|konsol|segum|remont|buvni|parbuv|atjaun|izbuv|izmaks|novad|pagas|pilse|iela|cela|celu|orien|gadam|publi|projek|kopsa")
def saknes(t):
    t = "".join(k for k in unicodedata.normalize("NFD", t.lower()) if not unicodedata.combining(k))
    return {w[:max(5, len(w) - 2)][:7] for w in re.findall(r"[a-z]{5,}", t) if not VISP.match(w)}
def dala_pec_nosaukuma(f, dalas):
    """Daļa pēc faila nosaukuma: "3_daļa…", "I-dala…" vai ielas/vietas vārds, kas ir tikai vienas daļas nosaukumā."""
    if len(dalas or {}) < 2: return None
    n = {int(k) for k in re.findall(r"(?<!\d)(\d{1,2})[\s._-]{0,3}da[lļ]", f, re.I)} | {["I", "II", "III", "IV", "V", "VI", "VII", "VIII"].index(k) + 1 for k in re.findall(r"(?<![A-Za-z])(I{1,3}|IV|VI{0,3})[\s._-]{1,3}da[lļ]", f)}
    if n: return n.pop() if len(n) == 1 and n <= set(dalas) else None
    a = saknes(re.sub(r"\.\w{2,5}(?=/|$)", " ", f)); b = {k: a & saknes(v) for k, v in dalas.items()}
    kop = set.intersection(*b.values()); b = [k for k, v in b.items() if v - kop]
    return b[0] if len(b) == 1 else None
def pa_dalam(l, nosauk=None):
    """Katrai daļai sava tāme: ja visi faili pielikti visām daļām (vai nevienai), piesaista pēc numura faila nosaukumā."""
    kur = {}
    for p in l: kur.setdefault(p["file"], set()).add(p.get("lot"))
    dalas = {k for v in kur.values() for k in v if k}
    nr = dalas_nr([f for f, v in kur.items() if len(v - {None}) > 1 or v == {None}], dalas)
    for f, v in kur.items():
        if f not in nr and (len(v - {None}) > 1 or v == {None}) and (k := dala_pec_nosaukuma(f, nosauk)): nr[f] = k
    ld = {}      # viens fails visām daļām: daļu nosaka lapas nosaukums vai virsraksts
    for p in l:
        if p.get("ld") and p["file"] not in nr and (len(kur[p["file"]] - {None}) > 1 or kur[p["file"]] == {None}): ld.setdefault(p["file"], set()).add(p["ld"])
    ld = {f for f, v in ld.items() if (v <= dalas if dalas else len(v) > 1)}
    if not nr and not ld: return [{a: b for a, b in p.items() if a != "ld"} for p in l]
    out, redz = [], set()
    for p in l:
        k = nr.get(p["file"]) or p.get("ld") if p["file"] in ld or p["file"] in nr else None
        p = {a: b for a, b in p.items() if a != "ld"}
        if not k: out.append(p); continue
        s = json.dumps({a: b for a, b in p.items() if a not in ("lot", "_r")}, sort_keys=True, ensure_ascii=False)
        if p.get("lot") in (k, None) or k not in kur[p["file"]]:
            z = (p["file"], s, p.get("lot") and k in kur[p["file"]])
            if p.get("lot") not in (k, None) and z in redz: continue
            redz.add(z); out.append({**p, "lot": k})
    return out

def rindu_fails(x): return OUT / "rindas" / x["d"][:4] / f"{x['id']}.json.gz"
def saglaba_rindas(x, l):
    """Saraksta rindas (bez cenām) paliek datubāzē: jaunam rādītājam EIS vairs nav jāpārlasa."""
    a = [dict(file=p["file"], **{k: p[k] for k in ("lot",) if k in p}, **p.pop("_r")) for p in l if "_r" in p] + PARI
    if not a: return
    f = rindu_fails(x); f.parent.mkdir(parents=True, exist_ok=True)
    f.write_bytes(gzip.compress(json.dumps(a, ensure_ascii=False, separators=(",", ":")).encode(), 9, mtime=0))
def parrekini(x):
    """Pārrēķina no saglabātajām rindām; None, ja to nav."""
    f = rindu_fails(x)
    if not f.exists(): return None
    out = []
    for a in json.loads(gzip.decompress(f.read_bytes())):
        if p := rekini(a["h"], a["r"], a["file"]): out.append({**p, **{k: a[k] for k in ("lot", "ld") if k in a}})
    return pa_dalam(out, x.get("dalas"))

def xlsx_xml(buf, f):
    """Rezerves lasītājs failiem, ko openpyxl neatver (bojāti stili u.c.)."""
    import xml.etree.ElementTree as ET
    N = "{http://schemas.openxmlformats.org/spreadsheetml/2006/main}"; out = []
    with zipfile.ZipFile(io.BytesIO(buf)) as z:
        nn = z.namelist(); sst = [] if "xl/sharedStrings.xml" not in nn else ["".join(t.text or "" for t in si.iter(N + "t")) for si in ET.fromstring(z.read("xl/sharedStrings.xml")).iter(N + "si")]
        for w in sorted(x for x in nn if re.fullmatch(r"xl/worksheets/sheet\d+\.xml", x)):
            rows = []
            for r0 in ET.fromstring(z.read(w)).iter(N + "row"):
                v = [None] * 40
                for k in r0.iter(N + "c"):
                    j = 0
                    for ch in re.match(r"[A-Z]+", k.get("r") or "A")[0]: j = j * 26 + ord(ch) - 64
                    x = k.find(N + "v"); t = k.get("t")
                    if j > 40: continue
                    if t == "inlineStr": v[j - 1] = "".join(q.text or "" for q in k.iter(N + "t"))
                    elif x is not None and x.text: v[j - 1] = sst[int(x.text)] if t == "s" else x.text if t in ("str", "e") else float(x.text)
                rows.append(v)
            if p := lapa(rows[:6000], f): out.append(p)
    return out

def xlsx(buf, f):
    try: wb = openpyxl.load_workbook(io.BytesIO(buf), data_only=True, read_only=True)
    except Exception: return xlsx_xml(buf, f)
    out = []
    for ws in wb.worksheets:
        if ws.sheet_state != "visible": continue
        ws.reset_dimensions()
        p = lapa([list(r) for r in ws.iter_rows(values_only=True, max_row=6000, max_col=40)], f, ws.title)
        if p: out.append(p)
    return out

def docx(buf, f):
    import docx as dx
    from docx.table import Table
    out, v, d = [], "", dx.Document(io.BytesIO(buf))
    for el in d.element.body.iterchildren():
        if el.tag.endswith("}p"):
            t = cl("".join(q.text or "" for q in el.iter() if q.tag.endswith("}t")))
            if len(t) < 250 and virsr_dala(t): v = t      # tuvākais virsraksts virs tabulas
        if not el.tag.endswith("}tbl"): continue
        p = lapa([[c.text for c in r.cells] for r in Table(el, d).rows], f, v)
        if p: out.append(p)
    return out

def xls(buf, f):
    import xlrd
    return [p for s in xlrd.open_workbook(file_contents=buf).sheets() if (p := lapa([s.row_values(i) for i in range(s.nrows)], f, s.name))]

def pdf(buf, f):
    """Rezerves variants: teksta PDF ar LVC formu. Rezultātu atzīmē kā pārbaudāmu."""
    t = subprocess.run(["pdftotext", "-layout", "-l", "60", "-", "-"], input=buf, capture_output=True, timeout=120).stdout.decode("utf-8", "ignore")
    if not re.search(r"darb\w+ (apjomu|daudzumu) sarakst", t, re.I): return []
    g = lambda p: cl(m[1]) if (m := re.search(p, t, re.I | re.M)) else ""
    s, det, R = 0, [], []
    for l in t.splitlines():
        m = re.search(r"([A-ZĀ-Ž][^\n]*?)\s{2,}.*?\b(m2|m²|m3|m³|t|m)\s+(\d[\d ]*(?:[.,]\d+)?)", l)
        if m and num(m[3]): R.append([cl(m[1]), m[2], num(m[3])])
        k = m and karta(cl(m[1]), m[2], num(m[3]))
        if k and k[0]: s += k[0]; det.append(f"{cl(m[1])}: {cl(m[3])} {m[2]} ≈ {lv(k[0])} t")
    ar = g(r"^\s*AADT\s{2,}(\S.*)$")
    c2 = citi_kopa(R)
    if not (ar or s or any(c2[k] for k in RAD)): return []
    return [dict(file=f, road=g(r"^\s*Ceļa numurs\s+(\S+)").upper(), name=g(r"^\s*Ceļa nosaukums\s+(.+)$"), **{"from": g(r"^\s*Km no\s+(.+)$"), "to": g(r"^\s*Km līdz\s+(.+)$")},
                 aadt=aadt(ar), ar=ar, heavy=aadt(g(r"^\s*AADTj?\s*,?\s*kravas\s+(.+)$")), t=round(s), det=det, miss=[], **c2, pdf=1)]

VARDS = re.compile(r"DAS|DDS|apjom|daudzum|tāme|tame|sarakst|izmaks", re.I)
SATURS = []
def staiga(src, vards, dz=0):
    """Pārmeklē arhīvu (arī arhīvu arhīvā) un atdod atrastos sarakstus."""
    out = []; ext = vards.lower().rsplit(".", 1)[-1]
    try:
        if ext in ("xlsx", "xlsm"): return xlsx(src if isinstance(src, bytes) else src.read_bytes(), vards)
        if ext == "docx": return docx(src if isinstance(src, bytes) else src.read_bytes(), vards) if VARDS.search(vards) or re.search(r"pielik|specif|nolik|finan", vards, re.I) else []
        if ext == "xls": return xls(src if isinstance(src, bytes) else src.read_bytes(), vards)
        if ext == "pdf": return pdf(src if isinstance(src, bytes) else src.read_bytes(), vards) if VARDS.search(vards) else []
        if dz > 5: return []
        if ext in ("zip", "edoc", "asice"):
            with zipfile.ZipFile(io.BytesIO(src) if isinstance(src, bytes) else src) as z:
                for i in z.infolist():
                    if not i.is_dir() and "META-INF" not in i.filename and i.filename != "mimetype": SATURS.append(f"{'  ' * dz}{i.filename} [{i.file_size // 1024}K]")
                    if i.is_dir() or i.file_size > MAXB or not re.search(r"\.(xlsx|xlsm|xls|docx|zip|edoc|asice|7z|rar|pdf)$", i.filename, re.I): continue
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
    pr = [p for p in l if p.get("pr")]
    if pr:   # EIS prasībās katra datne ir atsevišķs saraksts (piem., ceļš un būves): patur visas, izmet tikai pilnīgi vienādas
        out, redz = [], set()
        for p in pr:
            k = (p.get("lot"), p.get("ld"), p["road"], p["from"], p["ar"], p["t"], tuple(p["det"]), json.dumps(p.get("d2"), sort_keys=True), "" if p["det"] or p.get("d2") else p["file"])
            if k not in redz: redz.add(k); out.append(p)
        return out
    best = {}
    for p in l:   # l sakārtots no vecākā uz jaunāko dokumentu; xlsx ir svarīgāks par pdf
        k = (p.get("lot"), p.get("ld"), p["road"], re.sub(r"\s", "", p["from"]), re.sub(r"\s", "", p["to"]))
        if k in best and p.get("pdf") and not best[k].get("pdf"): continue
        if not p["road"] and k in best and (best[k]["t"], best[k].get("sk", 0)) > (p["t"], p.get("sk", 0)): continue   # bez ceļa numura: lielākais, nevis summa
        best[k] = p
    r = list(best.values())
    if any(p["road"] for p in r): r = [p for p in r if p["road"]]
    return r

# ---------- EIS ----------
class NavSasniedzams(Exception): pass
class Atteikums(Exception): pass          # EIS lapa atveras, bet dokumentus neizsniedz

IZLAIST = re.compile(r"^\s*(iepirkuma .*)?līgum|vienošan|protokol|ziņojum|apkopojum|atbild|skaidrojum|vēsturisk|ESPD|lēmum|piedāvājumu atvēršan", re.I)
PRIO = re.compile(r"priekšmeta.*prasīb|apjom|daudzum|tām|DAS|nolikum|uzaicin", re.I)

APJ = re.compile(r"DAS|DDS|apjom|daudzum|tāme|tame|izmaks", re.I)

def masivs(t, var):
    i = t.find(f"var {var} = ")
    if i < 0: return None
    try: a = json.JSONDecoder().raw_decode(t[i + len(var) + 7:])[0]
    except ValueError: return None
    return a if isinstance(a, list) else []

class Eis:
    def __init__(self):
        import requests
        from requests.adapters import HTTPAdapter
        from urllib3.util.retry import Retry
        self.rq = requests; self.s = requests.Session(); self.tok = ""
        ad = HTTPAdapter(max_retries=Retry(total=3, connect=3, read=1, backoff_factor=float(os.getenv("ATKARTOT", "8")), status_forcelist=[429, 500, 502, 503, 504], allowed_methods=None, raise_on_status=False))
        self.s.mount("https://", ad); self.s.mount("http://", ad)
        self.s.headers.update({"User-Agent": "Mozilla/5.0 (compatible; eis-rezultati; +https://github.com/gatissc/eis-rezultati)", "Accept-Language": "lv"})

    def lapa(self, pid):
        try: r = self.s.get(f"{EIS}/Supplier/Procurement/{pid}", timeout=(20, 90))
        except (self.rq.ConnectionError, self.rq.Timeout) as e: raise NavSasniedzams(type(e).__name__)
        r.raise_for_status()
        for tag in re.findall(r"<input[^>]+>", r.text):
            if '__RequestVerificationToken' in tag and (m := re.search(r'value="([^"]+)"', tag)): self.tok = html.unescape(m[1])
        return r.text

    def _datnes(self, pid, d):
        body = dict(Id=d.get("Id"), FileId=None, DocumentLinkTypeCode=d.get("DocumentLinkTypeCode") or "PRCDOC", ParentObjectTypeCode="", ParentId=None,
                    ParentIdentifier=None, ProcurementIdentifier=str(pid), StageIdentifier=None)
        r = self.s.post(f"{EIS}/Document/ViewDocument", json=body, timeout=(20, 90),
                        headers={"X-Requested-With": "XMLHttpRequest", "Referer": f"{EIS}/Supplier/Procurement/{pid}", "__RequestVerificationToken": self.tok})
        r.raise_for_status()
        a = masivs(r.text, "ViewDocumentModel_Files_items")
        if a is None: self.pedeja = cl(re.sub(r"<script.*?</script>|<style.*?</style>|<[^>]+>", " ", r.text, flags=re.S))[:200]
        return a

    def datnes(self, pid, d):
        a = self._datnes(pid, d)
        if a is None: raise Atteikums(self.pedeja)   # parasti CAPTCHA pēc daudziem dokumentiem: neapejam, beidzam darbu
        return a

    def lejup(self, pid, d, f, kur):
        with self.s.get(f"{EIS}/Document/DownloadDocumentFile", params=dict(Id=d.get("Id") or f.get("DocumentId"), FileId=f.get("Id"),
                        DocumentLinkTypeCode=d.get("DocumentLinkTypeCode") or "PRCDOC", ProcurementIdentifier=str(pid)), timeout=(20, 240), stream=True) as r:
            r.raise_for_status(); n = int(r.headers.get("content-length") or 0)
            if n > MAXB: return n
            n = 0
            with open(kur, "wb") as o:
                for c in r.iter_content(1 << 18):
                    n += len(c)
                    if n > MAXB: return n
                    o.write(c)
        return n

DIAG = [2]
def self_diag(): DIAG[0] -= 1; return DIAG[0] >= 0

def nolasi_cenas(eis, x, docs):
    """2019.-2025. gadam cenu portālā nav; tās ir EIS ģenerētajā apkopojumā. None = neizdevās."""
    out, sl = [], 0
    for d in docs:
        if not re.search(r"finanšu piedāvājumu (apkopojum|kopsavilkum)|financial proposal", (d.get("TypeTitle") or "") + "|" + (d.get("Title") or ""), re.I): continue
        try:
            for f in eis.datnes(x["id"], d):
                if not re.search(r"\.docx$", cl(f.get("Title")), re.I): continue
                with tempfile.TemporaryDirectory() as td:
                    q = Path(td) / "c"; eis.lejup(x["id"], d, f, q); out += cenas.cenas(q.read_bytes())
        except Atteikums: raise
        except Exception as e: sl += 1; log("    cenas: KĻŪDA", type(e).__name__, str(e)[:120])
    return None if sl and not out else out

def galvu_logs(buf, nos):
    """Ja izklājlapā sarakstu neatrod, žurnālā ieraksta tās uzbūvi (bez skaitļiem), lai lasītāju var papildināt."""
    try:
        if nos.lower().endswith("xls"): return
        for ws in openpyxl.load_workbook(io.BytesIO(buf), data_only=True, read_only=True).worksheets[:8]:
            ws.reset_dimensions(); g = []
            for r0 in ws.iter_rows(values_only=True, max_row=25, max_col=12):
                t = [cl(v)[:26] if isinstance(v, str) else "#" if v is not None else "" for v in r0]
                if sum(bool(v) for v in t) > 2: g.append("|".join(t))
            log("      lapa", ws.title, ws.sheet_state, "::", " // ".join(g[:4])[:420])
    except Exception as e: log("      uzbūvi nevar nolasīt", type(e).__name__)

def viens(eis, x, das=True, cen=False):
    t = eis.lapa(x["id"]); docs = masivs(t, "ActualDocuments_items")
    if docs is None: raise RuntimeError("EIS lapā nav dokumentu saraksta")
    x["cenas"] = nolasi_cenas(eis, x, [d for d in docs if not d.get("IsRecalled")]) if cen else None
    if not das: return [], 0
    docs = [d for d in docs if not d.get("IsRecalled") and not IZLAIST.search(d.get("Title") or "")]
    docs.sort(key=lambda d: (not re.search(r"priekšmeta.*prasīb", d.get("Title") or "", re.I), not PRIO.search(d.get("Title") or ""), d.get("Id") or 0))
    sar, kl = [], 0; SATURS.clear(); PARI.clear()
    for d in docs:
        vards = cl(d.get("Title"))
        if not x["lvc"] and re.search(r"būvprojekt|rasēj", vards, re.I) and any(p["t"] for p in sar): continue
        prasibas = bool(re.search(r"priekšmeta.*prasīb", vards, re.I))
        if not prasibas and any(p.get("pr") for p in sar): break      # saraksts jau ir; projekta arhīvus nelejupielādē
        try: ff = eis.datnes(x["id"], d)
        except Atteikums: raise
        except Exception as e: kl += 1; log("    KĻŪDA", vards[:60], type(e).__name__, str(e)[:120]); continue
        for f in ff:
            pilns = cl(f.get("Title")) or "datne"          # EIS veidnēm: "Darbu apjomu saraksta veidne (DAS.xlsx)"
            SATURS.append("* " + vards[:40] + " / " + pilns)
            nos = m[1] if (m := re.search(r"\(((?:[^()]|\([^()]*\))*\.\w{2,5})\)\s*$", pilns)) else pilns
            # pašvaldībām saraksts mēdz būt "Finanšu piedāvājums (….xlsx)", tāpēc izklājlapas atver visas
            if prasibas and not (APJ.search(pilns) or re.search(r"\.xls[xm]?$", nos, re.I) or re.search(r"finan\w* *_?pied|cenu? pied", pilns, re.I)): continue
            if not re.search(r"\.(xlsx|xlsm|xls|docx|zip|edoc|asice|7z|rar|pdf)$", nos, re.I): continue
            if nos.lower().endswith(".pdf") and not VARDS.search(nos): continue
            try:
                with tempfile.TemporaryDirectory() as td:
                    q = Path(td) / "f"; n = eis.lejup(x["id"], d, f, q)
                    if n > MAXB: log(f"    izlaists, par lielu: {nos}"); continue
                    gal = q.read_bytes()[:3000] if n < 1e6 else b"PK"
                    if nos.lower().endswith(("xlsx", "docx", "zip")) and not gal.startswith(b"PK") and self_diag():
                        log("      ieraksts:", json.dumps(f, ensure_ascii=False)[:1500]); log("      dokuments:", json.dumps(d, ensure_ascii=False)[:900])
                        log("      atbilde:", n, "B", cl(re.sub(r"<script.*?</script>|<style.*?</style>|<[^>]+>", " ", gal.decode("utf-8", "replace"), flags=re.S))[:600])
                    at = staiga(q, nos); q_buf = q.read_bytes() if n < 5e6 else b""
                log(f"    {vards[:50]} / {nos[:60]} ({n / 1048576:.1f} MB): saraksti {len(at)}")
                if x["lvc"] and at and not sum(p["t"] for p in at):
                    for q0 in IZL[:14]: log("      izslēgts:", q0)
                if not at and re.search(r"\.xls[xm]?$", nos, re.I): galvu_logs(q_buf, nos)
                IZL.clear()
                for p in at:
                    m = re.search(r"(\d+)\s*\.\s*(?:iepirkuma\s+)?da[ļl]", vards + " / " + nos + " / " + (cel := p.pop("path", "")), re.I)
                    if m: p["lot"] = int(m[1])
                    elif k := dala_pec_nosaukuma(cel + nos, x.get("dalas")): p["lot"] = k
                    p["dd"] = d.get("Id") or 0
                    if prasibas and (ir(p) or p["road"]): p["pr"] = 1
                    sar.append(p)
            except Exception as e: kl += 1; log("    KĻŪDA", nos[:60], type(e).__name__, str(e)[:120])
            time.sleep(PAUZE)
    if not any(p["t"] for p in sar) and x["lvc"]:
        w = [q for q in SATURS if q.startswith("*") or VARDS.search(q.rsplit("/", 1)[-1])]
        for q in (w if len(w) > 12 else SATURS)[:30]: log("      ·", q[:170])
    sar.sort(key=lambda p: p.pop("dd"))
    l = atlasi(sar)
    for p in l: p.pop("pr", None)
    l = pa_dalam(l, x.get("dalas")); saglaba_rindas(x, l)
    for p in l: p.pop("_r", None)
    return l, kl

def ielade():
    """Datubāze: data/das/GGGG.json (pēc termiņa gada). Vecais kopējais das.json tiek sadalīts."""
    return {f.stem: json.loads(f.read_text("utf-8"))["ip"] for f in (OUT / "das").glob("20*.json")}

def saglaba(db, gads):
    (OUT / "das").mkdir(parents=True, exist_ok=True); f = OUT / "das" / f"{gads}.json"; q = f.with_suffix(".tmp")
    q.write_text(json.dumps(dict(laiks=dt.datetime.now(dt.timezone.utc).strftime("%Y-%m-%dT%H:%MZ"), ip=db[gads]), ensure_ascii=False, separators=(",", ":"), sort_keys=True), "utf-8"); q.replace(f)

def publice():
    """Ik pēc 10 minūtēm ieliek līdz šim nolasīto repozitorijā, lai tas uzreiz redzams lapā."""
    if os.getenv("GITHUB_ACTIONS") != "true": return
    g = ["git", "-c", "user.name=eis-rezultati", "-c", "user.email=actions@users.noreply.github.com"]
    try:
        subprocess.run(g + ["add", "data"], check=True, capture_output=True, timeout=60)
        if subprocess.run(g + ["diff", "--cached", "--quiet"], timeout=60).returncode == 0: return
        for a in (["commit", "-m", "Atjaunoti darbu apjomu dati"], ["pull", "--rebase"], ["push"]): subprocess.run(g + a, check=True, capture_output=True, timeout=120)
        log("    (dati publicēti)")
    except Exception as e: subprocess.run(["git", "rebase", "--abort"], capture_output=True); log("    publicēt neizdevās, mēģinās vēlāk:", type(e).__name__)

def main():
    shutil.rmtree(OUT / "izpete", ignore_errors=True)   # pagaidu izpētes faili
    if arhivs.atjauno(api, OUT / "arh", log): publice()
    db = ielade(); visi = iepirkumi(); vecs = OUT / "das.json"
    if vecs.exists():
        ip = json.loads(vecs.read_text("utf-8"))["ip"]
        for x in visi:
            if x["id"] in ip: db.setdefault(x["d"][:4], {}).setdefault(x["id"], ip[x["id"]])
        for g in db: saglaba(db, g)
        vecs.unlink(); (OUT / "das.js").unlink(missing_ok=True); log("Datubāze sadalīta pa gadiem"); publice()
    def vajag_das(x, e): return e is None or e["v"] < LASA or e["nr"] in PARLASI and e.get("dl") != 2 or (e["s"] == "err" or e.get("kl")) and e["m"] < 3
    def vajag_cen(x, e): return int(x["d"][:4]) <= arhivs.LIDZ and (e is None or e.get("cv", 0) < CV and e.get("cm", 0) < 3)
    rinda, par = [], 0
    for x in visi:   # jauna versija: ja saraksta rindas jau ir datubāzē, pārrēķina bez EIS
        e = db.get(x["d"][:4], {}).get(x["id"])
        if e and e["v"] < VERSIJA and not e.get("kl") and (l := parrekini(x)) is not None: l += [p for p in e["l"] if p.get("pdf")]; e.update(l=l, v=VERSIJA, s="ok" if l else "nav"); par += 1
    if par:
        for g in db: saglaba(db, g)
        log("Pārrēķināti no saglabātajām rindām:", par)
    for x in visi:
        e = db.setdefault(x["d"][:4], {}).get(x["id"]); a, b = vajag_das(x, e), vajag_cen(x, e)
        if a or b: rinda.append((x, a, b))
    sv = (dt.date.today() - dt.timedelta(days=45)).strftime("%Y%m%d"); rinda.sort(key=lambda q: (q[0]["nr"] not in PARLASI, q[0]["d"] < sv))   # svaigākie vispirms
    log(f"Ceļu iepirkumi: {len(visi)}, jāapstrādā: {len(rinda)}")
    df = OUT / "diena.json"; sod = dt.date.today().isoformat(); di = json.loads(df.read_text()) if df.exists() else {}
    if di.get("d") != sod: di = dict(d=sod, n=0, captcha=0)
    def diena(**k): di.update(k); df.write_text(json.dumps(di))
    if di["captcha"]: log("EIS šodien jau prasīja CAPTCHA; turpinās rīt."); return 0
    lim = MAX_IEP - di["n"]
    if lim <= 0: log("Šodienas apjoms jau nolasīts."); return 0
    beigas = time.time() + LAIKS_MIN * 60; ok = err = nav = nc = 0; eis = Eis(); pub = time.time()
    for n, (x, a, b) in enumerate(rinda):
        if n >= lim: log("Dienas apjoms sasniegts. Pārējie nākamajās dienās:", len(rinda) - n); break
        if time.time() > beigas: log("Laika limits. Pārējie nākamajā reizē:", len(rinda) - n); break
        log(f"[{n + 1}/{len(rinda)}] {x['d'][:4]} {x['nr']} {x['n'][:80]}")
        try: l, kl = viens(eis, x, a, b)
        except NavSasniedzams as e:
            nav += 1; log("    EIS nav sasniedzams:", e)
            if nav >= 2: log("Beidzu; nākamā palaišana turpinās."); break
            continue
        except Atteikums as e:
            diena(captcha=1); log("    EIS dokumentus vairs neizsniedz (CAPTCHA vai ierobežojums):", e); log("Beidzu; nākamā palaišana turpinās."); break
        except Exception as e: l, kl, x["cenas"] = [], 1, None; log("    KĻŪDA", type(e).__name__, str(e)[:200])
        nav = 0; g = x["d"][:4]; e = dict(db[g].get(x["id"]) or dict(nr=x["nr"], s="nav", v=0, m=0, l=[]))
        if a:
            if kl and not l and e["l"]: l = e["l"]   # neizdevās: vecos datus nezaudē
            s = "ok" if l else "err" if kl else "nav"
            e.update(s=s, v=VERSIJA, m=(e.get("m", 0) if e.get("v") == VERSIJA else 0) + 1, l=l, kl=kl, dl=2); ok += s == "ok"; err += s == "err"
            log(f"    -> {s}", "; ".join(f"{q['road']} {q['from']}-{q['to']} AADT {q['aadt']} {q['t']} t, šķembas {q.get('sk')}, caurtekas {q.get('ct')}, virsma {q.get('va')}, recikl. {q.get('rc')}, apmales {q.get('ap')}, bruģis {q.get('br')}" for q in l))
        if b:
            e["cm"] = e.get("cm", 0) + 1
            if x["cenas"] is not None: e["cv"] = CV; e["c"] = x["cenas"]; nc += bool(x["cenas"]); log(f"    -> cenas: {len(x['cenas'])}")
        db[g][x["id"]] = e; saglaba(db, g); diena(n=di["n"] + 1)
        if time.time() - pub > 600: publice(); pub = time.time()
        if n == 4 and err == 5: log("Pirmie pieci iepirkumi neizdevās; pārtraucu."); return 1
    log(f"Gatavs. Saraksti: {ok}, cenas: {nc}, kļūdas: {err}"); return 0

def svaigs():
    """Rindā gaidījusi palaišana sākas ar vecu kopiju; paņem jaunāko un sāk no jauna."""
    if os.getenv("GITHUB_ACTIONS") != "true" or os.getenv("SVAIGS"): return
    subprocess.run(["git", "fetch", "-q", "origin", "main"], check=True); subprocess.run(["git", "reset", "-q", "--hard", "FETCH_HEAD"], check=True)
    os.environ["SVAIGS"] = "1"; os.execv(sys.executable, [sys.executable] + sys.argv)

if __name__ == "__main__": svaigs(); sys.exit(main())
