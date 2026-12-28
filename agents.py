"""Reizi dienā apkopo jaunumus par ceļu būves uzņēmumiem no uznemumi.yaml.

Avoti: ziņu meklētāji, Latvijas Valsts ceļu ziņas, EIS piedāvājumi un līgumi (data.gov.lv),
Uzņēmumu reģistra atvērtie dati un uzņēmumu mājaslapas.
"""
import datetime as dt, difflib, email.utils, hashlib, html, json, os, re, smtplib, sys, time, urllib.parse, urllib.robotparser
import xml.etree.ElementTree as ET
from email.message import EmailMessage
from pathlib import Path
from zoneinfo import ZoneInfo

import requests, yaml
from bs4 import BeautifulSoup

SAKNE = Path(__file__).parent
API = "https://data.gov.lv/dati/api/3/action/"
EIS = "https://www.eis.gov.lv/EKEIS/Supplier/Procurement/"
UA = "Mozilla/5.0 (compatible; celu-buvnieki/1.0)"
VEIDI = {"zina": "Ziņas", "ligums": "Līgumi", "piedavajums": "Piedāvājumi iepirkumos", "registrs": "Uzņēmumu reģistrs", "majaslapa": "Mājaslapas"}
SES = requests.Session()
SES.headers.update({"User-Agent": UA, "Accept-Language": "lv,en;q=0.5"})


def log(*a): print(*a, flush=True)
def sodien(): return dt.datetime.now(ZoneInfo("Europe/Riga")).date()


def lejupielade(url, params=None, reizes=3):
    for i in range(reizes):
        try:
            r = SES.get(url, params=params, timeout=90)
            if r.status_code in (429, 500, 502, 503, 504) and i < reizes - 1: raise requests.ConnectionError(f"HTTP {r.status_code}")
            r.raise_for_status()
            return r
        except (requests.ConnectionError, requests.Timeout):
            if i == reizes - 1: raise
            time.sleep(5 * (i + 1))


# ---------- palīgi ----------
def tirs(s):
    s = str("" if s is None else s).strip()
    if s.startswith('="'): s = s[2:-1]
    return re.sub(r"\s+", " ", s.replace("''", '"')).strip()

def skaitlis(s):
    s = re.sub(r"[\s\u00a0]", "", str(s or ""))
    if "," in s and "." in s: s = s.replace(",", "") if s.rfind(".") > s.rfind(",") else s.replace(".", "")
    s = s.replace(",", ".")
    return float(s) if re.fullmatch(r"-?\d+(\.\d+)?", s) else None

def eur(x): return f"{x:,.2f}".replace(",", " ").replace(".", ",") + " €"
def regnr(s): return re.sub(r"\D", "", tirs(s).split(".")[0])
def datums_lv(s):
    m = re.search(r"(\d\d)\.(\d\d)\.(\d{4})", s or "")
    return f"{m[3]}-{m[2]}-{m[1]}" if m else ""
def atsl(*a): return hashlib.sha1("|".join(map(str, a)).encode()).hexdigest()[:16]
def iss(s, n): return s if len(s) <= n else s[:n - 1].rstrip() + "…"

def ieraksts(id, veids, kods, virsraksts, teksts="", saite="", avots="", datums=""):
    return dict(id=id, veids=veids, kods=kods, virsraksts=virsraksts, teksts=teksts, saite=saite, avots=avots, datums=datums)


class Konteksts:
    """Konfigurācija un tas, ko agents jau ir redzējis."""
    def __init__(self, konf, stav, diena):
        self.uzn, self.iest = konf["uznemumi"], konf["iestatijumi"]
        self.rss = konf.get("rss_pilnteksts") or []
        self.stav, self.diena = stav, diena
        self.redz = stav.setdefault("redzets", {})
        self.reg = {r: u["kods"] for u in self.uzn for r in u["reg"]}
        self.regnos = {r: n for u in self.uzn for r, n in u["reg"].items()}

    def pirmais(self, avots): return avots not in self.stav.setdefault("saktie", [])
    def beigts(self, avots):
        if self.pirmais(avots): self.stav["saktie"].append(avots)
    def jauns(self, id):
        if id in self.redz: return False
        self.redz[id] = str(self.diena)
        return True
    def svaigs(self, datums):
        """Pirmajā reizē vecos notikumus tikai iegaumē, bet neziņo."""
        return bool(datums) and datums >= str(self.diena - dt.timedelta(days=self.iest["pirma_reize_dienas"]))


# ---------- ziņas ----------
def lasi_rss(saturs):
    for it in ET.fromstring(saturs).iter("item"):
        g = lambda t: (it.findtext(t) or "").strip()
        try: d = str(email.utils.parsedate_to_datetime(g("pubDate")).astimezone(ZoneInfo("Europe/Riga")).date())
        except (TypeError, ValueError): d = ""
        yield dict(virsraksts=html.unescape(g("title")), saite=g("link"), datums=d, avots=g("source"),
                   teksts=BeautifulSoup(html.unescape(g("description")), "html.parser").get_text(" ", strip=True))

def norm(s): return re.sub(r"[^a-zā-ž0-9]+", " ", s.lower()).strip()

def lidzigs(ctx, kods, virsraksts):
    """Vai šim uzņēmumam pēdējās divās nedēļās jau ir ļoti līdzīgs virsraksts (viena relīze vairākos portālos)."""
    n = norm(virsraksts); v = ctx.stav.setdefault("virsraksti", [])
    rob = str(ctx.diena - dt.timedelta(days=14)); v[:] = [x for x in v if x[0] >= rob]
    if any(k == kods and difflib.SequenceMatcher(None, n, t).ratio() > .85 for _, k, t in v): return True
    v.append([str(ctx.diena), kods, n])
    return False

def zinas_google(ctx):
    dienas = ctx.iest["pirma_reize_dienas" if ctx.pirmais("google") else "zinu_dienas"]; out = []
    for u in ctx.uzn:
        for q in u["zinas"]:
            r = lejupielade("https://news.google.com/rss/search", dict(q=f"{q} when:{dienas}d", hl="lv", gl="LV", ceid="LV:lv"))
            for z in lasi_rss(r.content):
                t = z["virsraksts"]
                if z["avots"] and t.endswith(" - " + z["avots"]): t = t[:-len(z["avots"]) - 3]
                if z["datums"] < str(ctx.diena - dt.timedelta(days=dienas + 1)): continue
                if not ctx.jauns(atsl("z", u["kods"], norm(t))) or lidzigs(ctx, u["kods"], t): continue
                # RSS dod tikai virsrakstu, tāpēc pasaka, ja uzņēmums tajā nav minēts
                pask = "" if re.search(u["vards"], t) else "Uzņēmums virsrakstā nav minēts; rakstu atrada meklētājs."
                out.append(ieraksts(atsl("z", u["kods"], norm(t)), "zina", u["kods"], t, pask, z["saite"], z["avots"] or "Google News", z["datums"]))
            time.sleep(1)
    return out

def zinas_bing(ctx):
    out = []
    for u in ctx.uzn:
        for q in u["zinas"]:
            r = lejupielade("https://www.bing.com/news/search", dict(q=q, format="rss", setlang="lv", cc="lv"))
            for z in lasi_rss(r.content):
                # Bing mēdz atgriezt nesaistītas ziņas, tāpēc nosaukumam jābūt virsrakstā vai aprakstā
                if not re.search(u["vards"], z["virsraksts"] + " " + z["teksts"]) or not ctx.svaigs(z["datums"]): continue
                if not re.search(r"ceļ|asfalt|būv|tilt|iel(a|u|as)\b|iepirkum", z["virsraksts"] + " " + z["teksts"], re.I): continue
                qs = urllib.parse.parse_qs(urllib.parse.urlparse(z["saite"]).query)
                saite = qs.get("url", [z["saite"]])[0]
                if not ctx.jauns(atsl("z", u["kods"], norm(z["virsraksts"]))) or lidzigs(ctx, u["kods"], z["virsraksts"]): continue
                out.append(ieraksts(atsl("z", u["kods"], norm(z["virsraksts"])), "zina", u["kods"], z["virsraksts"], iss(z["teksts"], 300), saite,
                                    urllib.parse.urlparse(saite).netloc.removeprefix("www."), z["datums"]))
            time.sleep(1)
    return out

def teikums(teksts, rx):
    m = re.search(rx, teksts)
    if not m: return ""
    robezas = [x.end() for x in re.finditer(r"(?<=[a-zā-ž0-9)”\"])[.!?]\s(?=[A-ZĀ-Ž“„\"])", teksts)]   # "5 milj. eiro" nav teikuma beigas
    a = max([x for x in robezas if x <= m.start()] + [m.start() - 200, 0])
    b = min([x for x in robezas if x >= m.end()] + [len(teksts)])
    return iss(teksts[a:b].strip(), 400)

def zinas_rss(ctx):
    out = []
    for av in ctx.rss:
        for z in lasi_rss(lejupielade(av["adrese"]).content):
            if ("r" + z["saite"]) in ctx.redz: continue
            if not ctx.svaigs(z["datums"]): ctx.jauns("r" + z["saite"]); continue
            s = BeautifulSoup(lejupielade(z["saite"]).content, "html.parser")
            for x in s(["script", "style", "nav", "header", "footer", "aside"]): x.decompose()
            teksts = re.sub(r"\s+", " ", (s.find("article") or s.find("main") or s.body or s).get_text(" "))
            ctx.jauns("r" + z["saite"])
            for u in ctx.uzn:
                t = teikums(z["virsraksts"] + ". " + teksts, u["vards"])
                if not t: continue
                lidzigs(ctx, u["kods"], z["virsraksts"])       # iegaumē, lai pārpublicējumi neatkārtotos
                if ctx.jauns(atsl("z", u["kods"], norm(z["virsraksts"]))):
                    out.append(ieraksts(atsl("z", u["kods"], norm(z["virsraksts"])), "zina", u["kods"], z["virsraksts"], t, z["saite"], av["nosaukums"], z["datums"]))
            time.sleep(1)
    return out


# ---------- data.gov.lv ----------
def api(darb, **p):
    j = lejupielade(API + darb, p).json()
    if not j.get("success"): raise RuntimeError(f"data.gov.lv: {j.get('error')}")
    return j["result"]

def sql(q):
    r = api("datastore_search_sql", sql=q)
    if r.get("records_truncated"): raise RuntimeError("data.gov.lv atgrieza nepilnus datus")
    return r["records"]

def gada_resursi(paka, gadi):
    out = {}
    for r in api("package_show", id=paka)["resources"]:
        m = re.search(r"20\d\d", r["name"])
        if m and int(m[0]) in gadi and r.get("datastore_active"): out[int(m[0])] = r["id"]
    return out

APV = re.compile(r"apvien|pilnsab|\b(PA|PS|KS)\b|\bun\b|&|/|,|\w[-–]\w|\+", re.I)
def kuri(ctx, nosaukums, reg):
    """Uzņēmumu kodi, kam pieder piedāvājums: pēc reģ. nr. vai kā apvienības dalībniekam."""
    k = {ctx.reg[reg]} if reg in ctx.reg else set()
    if APV.search(nosaukums):
        k |= {u["kods"] for u in ctx.uzn if re.search(u.get("apvieniba_vards") or u["vards"], nosaukums)}
    return k

def nosac(ctx, reg_k, nos_k):
    q = lambda s: s.replace("'", "''")
    regs = " OR ".join(f"\"{reg_k}\"::text LIKE '%{r}%'" for r in ctx.reg)
    vardi = " OR ".join(f"\"{nos_k}\" ILIKE '%{q(v)}%'" for u in ctx.uzn for v in u["apvieniba"])
    return f"({regs} OR {vardi})"

P = dict(id="Iepirkuma_ID", n="Iepirkuma_nosaukums", p="Pasutitaja_nosaukums", dn="Iepirkuma_dalas_numurs", dt="Iepirkuma_dalas_nosaukums",
         c="Pretendenta_nosaukums", cr="Pretendenta_registracijas_numurs", t="Piedavajumu_iesniegsanas_termins_datums")
CENA = dict(f="Fin_prasiba", s="Piedavajums_fin_prasibai")
L = dict(id="Iepirkuma_ID", dn="Iepirkuma_dalas_nr", c="Uzvaretaja_nosaukums", cr="Uzvaretaja_registracijas_numurs", s="Aktuala_liguma_summa",
         lid="Saistita_liguma_ID", did="Noslegta_liguma_dok_ID", vv="Ligums_ir_vispariga_vienosanas")
def kol(d): return ",".join(f'"{v}" "{k}"' for k, v in d.items())
def iep_id(x): return str(x).split(".")[0]

def cenas(rindas):
    """{daļa: {pretendents: cena}}; ja pretendentam daļā ir vairākas cenas, tās nav salīdzināmas un daļu izlaiž."""
    d = {}
    for r in rindas:
        x = skaitlis(tirs(r.get("s")))
        d.setdefault(tirs(r["dn"]), {}).setdefault((tirs(r["c"]), regnr(r["cr"])), set()).add(x)
    return {k: {c: next(iter(v)) for c, v in p.items()} for k, p in d.items() if all(len(v) == 1 for v in p.values())}

def piedavajumi(ctx):
    out, gadi, skaits = [], {ctx.diena.year, ctx.diena.year - 1}, {}
    for gads, rid in sorted(gada_resursi("iepirkumu-piedavajumu-atversanu-datu-grupa", gadi).items()):
        lauki = {f["id"] for f in api("datastore_search", resource_id=rid, limit=0)["fields"]}
        k = P | (CENA if CENA["s"] in lauki else {})
        atr = {}
        for r in sql(f'SELECT {kol(k)} FROM "{rid}" WHERE {nosac(ctx, P["cr"], P["c"])}'):
            for kods in kuri(ctx, tirs(r["c"]), regnr(r["cr"])): atr.setdefault((iep_id(r["id"]), kods), []).append(r)
        for (i, kods), rr in atr.items():
            if datums_lv(rr[0]["t"])[:4] == str(ctx.diena.year): skaits.setdefault(kods, set()).add(i)
        jauni = {}
        for (i, kods), rr in atr.items():
            ja = ctx.jauns(f"p{i}{kods}")
            if ja and ctx.svaigs(datums_lv(rr[0]["t"])): jauni.setdefault(i, []).append(kods)
        for i, kodi in jauni.items():
            # visi pretendenti šajā iepirkumā, lai parādītu vietu pēc cenas
            visi = sql(f'SELECT {kol(k)} FROM "{rid}" WHERE "Iepirkuma_ID"::text IN (\'{i}\',\'{i}.0\')') or atr[i, kodi[0]]
            c = cenas(visi)
            for kods in sorted(kodi):
                rr = atr[i, kods]; dalas = sorted({tirs(r["dn"]) for r in rr}, key=lambda x: (len(x), x)); t = []
                for dn in dalas:
                    savi = {(tirs(r["c"]), regnr(r["cr"])) for r in rr if tirs(r["dn"]) == dn}
                    for sv in sorted(savi):
                        citi = c.get(dn, {}); sava = citi.get(sv)
                        g = f"{iep_id(dn)}. daļa: " if dn and len(dalas) > 1 else ""
                        kas = f"{sv[0]} – " if sv[1] not in ctx.reg else (f"{ctx.regnos[sv[1]]} – " if len(savi) > 1 or len([x for x in ctx.uzn if x['kods'] == kods][0]["reg"]) > 1 else "")
                        n = len({(tirs(r["c"]), regnr(r["cr"])) for r in visi if tirs(r["dn"]) == dn})
                        if sava and all(citi.values()): t.append(f"{g}{kas}{eur(sava)}, {1 + sum(x < sava for x in citi.values())}. zemākā cena no {n}")
                        else: t.append(f"{g}{kas}cena nav nolasāma, pretendenti: {n}")
                if len(t) > 6: t = t[:6] + [f"un vēl {len(t) - 6}"]
                out.append(ieraksts(f"p{i}{kods}", "piedavajums", kods, tirs(rr[0]["n"]), "\n".join(t), EIS + i, tirs(rr[0]["p"]), datums_lv(rr[0]["t"])))
    if not skaits and not out: log("  piedāvājumu šogad nav atrasts")
    ctx.stav["piedavajumi_gada"] = {k: len(v) for k, v in skaits.items()}
    return out

def ligumi(ctx):
    out, gadi, sumas = [], {ctx.diena.year, ctx.diena.year - 1}, {}
    pirmais, zin = ctx.pirmais("ligumi"), ctx.stav.setdefault("ligumi", {})
    ped = gada_resursi("iepirkumu-piedavajumu-atversanu-datu-grupa", gadi)
    rez = gada_resursi("iepirkumu-rezultatu-datu-grupa", gadi)
    if not rez: raise RuntimeError("nav atrasts neviens līgumu fails")
    atr = {}
    for gads, rid in sorted(rez.items()):
        for r in sql(f'SELECT {kol(L)} FROM "{rid}" WHERE {nosac(ctx, L["cr"], L["c"])}'):
            for kods in kuri(ctx, tirs(r["c"]), regnr(r["cr"])):
                i, x = iep_id(r["id"]), skaitlis(tirs(r["s"]))
                dok = iep_id(tirs(r["lid"]) or tirs(r["did"]))
                a = f"l{i}|{dok}|{regnr(r['cr'])}|{kods}" if dok else f"l{i}|{tirs(r['dn'])}|{regnr(r['cr'])}|{kods}"
                atr[a] = dict(i=i, kods=kods, c=tirs(r["c"]), reg=regnr(r["cr"]), s=x, vv=tirs(r["vv"]).lower() in ("jā", "ja", "true", "1"), gads=gads)
    for a, v in atr.items():
        if v["gads"] == ctx.diena.year and v["s"] and not v["vv"]: sumas[v["kods"]] = sumas.get(v["kods"], 0) + v["s"]
    main = {a: v for a, v in atr.items() if a not in zin or (v["s"] and zin[a] and abs(v["s"] - zin[a]) > .01)}
    nos = {}
    ids = sorted({v["i"] for v in main.values()}) if not pirmais else []
    for n in range(0, len(ids), 50):
        sar = ",".join(f"'{x}','{x}.0'" for x in ids[n:n + 50])
        for rid in ped.values():
            for r in sql(f'SELECT DISTINCT "Iepirkuma_ID" "id","Iepirkuma_nosaukums" "n","Pasutitaja_nosaukums" "p" FROM "{rid}" WHERE "Iepirkuma_ID"::text IN ({sar})'):
                nos[iep_id(r["id"])] = tirs(r["n"]), tirs(r["p"])
    for a, v in main.items():
        bija = zin.get(a)
        zin[a] = v["s"]
        if pirmais: continue         # līgumam datos nav noslēgšanas datuma, tāpēc pirmajā reizē tikai iegaumē
        n, p = nos.get(v["i"], (f"Iepirkums {v['i']}", ""))
        s = eur(v["s"]) if v["s"] else "summa nav norādīta"
        if a in atr and bija: t = f"{v['c']}: līguma summa mainīta no {eur(bija)} uz {s}"
        else: t = f"{v['c']}: {'vispārīgā vienošanās, griesti ' if v['vv'] else 'jauns līgums, '}{s}"
        out.append(ieraksts(atsl(a, v["s"]), "ligums", v["kods"], n, t, EIS + v["i"], p, str(ctx.diena)))
    ctx.stav["ligumi_gada"] = {k: round(v, 2) for k, v in sumas.items()}
    return out


# ---------- Uzņēmumu reģistrs ----------
SLEPT = re.compile(r"^_|identity|birth|^uri$|hash|updated_at|^sepa|^addressid$|^atvk$|_id$|^latvian_", re.I)   # tehniski un personas kodu lauki
LAUKI = dict(name="nosaukums", address="adrese", regtype_text="reģistrs", type_text="veids", registered="reģistrēts", terminated="izslēgts", closed="slēgts",
             position="amats", governing_body="institūcija", rights_of_representation_type="pārstāvības tiesības", registered_on="reģistrēts", date_from="no", date_to="līdz",
             number_of_shares="daļu skaits", share_nominal_value="daļas vērtība", year="gads", employees="darbinieki", currency="valūta", amount="summa",
             legal_entity_registration_number="reģ. nr.", at_legal_entity_registration_number="uzņēmumā ar reģ. nr.", regcode="reģ. nr.", index="indekss",
             forename="vārds", surname="uzvārds", nationality="valstiskā piederība", residence="dzīvesvietas valsts", entity_type="subjekts")
REGK = re.compile(r"^(regcode|.*registration_number)$", re.I)

def rinda_teksta(r):
    return "; ".join(f"{LAUKI.get(k, k.replace('_', ' '))}: {iss(str(v), 120)}" for k, v in r.items() if v not in (None, "") and not REGK.match(k) and k != "id")

def saskano(jaunas, vecas):
    """Savieno vienu un to pašu ierakstu, ja portālā mainījies tā id vai ierakstam id vispār nav (piemēram, pamatdatu tabulā)."""
    firma = lambda a: a.split("|")[0]
    for a in [a for a in jaunas if a not in vecas]:
        kand = [b for b in vecas if b not in jaunas and firma(b) == firma(a)]
        b = next((b for b in kand if {**vecas[b], "id": 0} == {**jaunas[a], "id": 0}), None)
        if b is None and "id" not in jaunas[a] and len(kand) == 1 and sum(firma(x) == firma(a) and x not in vecas for x in jaunas) == 1:
            if 2 * sum(vecas[kand[0]].get(k) == v for k, v in jaunas[a].items()) >= len(jaunas[a]): b = kand[0]
        if b: vecas[a] = {**vecas.pop(b), **({"id": jaunas[a]["id"]} if "id" in jaunas[a] else {})}

def registrs(ctx):
    out, tab = [], ctx.stav.setdefault("registrs", {})
    pakas = api("package_search", fq="organization:ur", rows=200)["results"]
    if not pakas: raise RuntimeError("nav atrasta neviena Uzņēmumu reģistra datu kopa")
    kluda, fin = 0, {}
    sar = ",".join(f"'{r}'" for r in ctx.reg)
    for pk in pakas:
        for rs in pk["resources"]:
            if not rs.get("datastore_active"): continue
            try:
                lauki = [f["id"] for f in api("datastore_search", resource_id=rs["id"], limit=0)["fields"]]
                rk = [x for x in lauki if REGK.match(x)]
                if not rk:
                    if "statement_id" in lauki: fin[rs["id"]] = lauki
                    continue
                rindas = sql(f'SELECT * FROM "{rs["id"]}" WHERE ' + " OR ".join(f'"{x}"::text IN ({sar})' for x in rk))
            except Exception as e:
                kluda += 1; log(f"  {pk['title']} / {rs['name']}: {e}"); continue
            if "employees" in lauki and "year" in lauki: ctx.stav["parskati"] = parskati(ctx, rindas, rk[0])
            jaunas = {}
            for r in rindas:
                savs = next((regnr(r[x]) for x in rk if regnr(r[x]) in ctx.reg), None)
                if not savs: continue
                t = {k: str(v).split("T")[0] for k, v in r.items() if v not in (None, "") and not SLEPT.search(k)}
                a = str(r["id"]) if r.get("id") else atsl(json.dumps(t, sort_keys=True))
                jaunas[f"{savs}|{a}"] = t
            vecas = tab.get(rs["id"])
            tab[rs["id"]] = jaunas
            if vecas is None: continue                      # pirmajā reizē iegaumē pašreizējo stāvokli
            if vecas and not jaunas: tab[rs["id"]] = vecas; log(f"  {rs['name']}: portālā dati pazuduši, izlaižu"); continue
            v = f"{pk['title']}" + ("" if rs["name"] == pk["title"] else f" ({rs['name']})")
            def liec(a, kas, t):
                reg = a.split("|")[0]
                out.append(ieraksts(atsl(rs["id"], a, kas, t, ctx.diena), "registrs", ctx.reg[reg], f"{ctx.regnos[reg]}: {kas}", t,
                                    f"https://data.gov.lv/dati/lv/dataset/{pk['name']}", v, str(ctx.diena)))
            saskano(jaunas, vecas)
            for a, t in jaunas.items():
                if a not in vecas: liec(a, "jauns ieraksts reģistrā", rinda_teksta(t))
                elif t != vecas[a]:
                    # salīdzina tikai kopīgos laukus, lai jauna kolonna portālā neizskatītos pēc izmaiņām
                    m = [f"{LAUKI.get(k, k.replace('_', ' '))}: {vecas[a].get(k, '–')} → {t.get(k, '–')}" for k in {**vecas[a], **t} if vecas[a].get(k) != t.get(k) and k in lauki]
                    if m: liec(a, "mainīts ieraksts", "; ".join(m))
            for a, t in vecas.items():
                if a not in jaunas and a.split("|")[0] in ctx.reg: liec(a, "ieraksts vairs nav reģistrā", rinda_teksta(t))
    if not tab: raise RuntimeError("neizdevās nolasīt nevienu Uzņēmumu reģistra tabulu")
    if kluda: log(f"  nenolasītas tabulas: {kluda}")
    finanses(ctx, fin)
    return out

def parskati(ctx, rindas, rk):
    """Jaunākais gada pārskats katram uzņēmumam."""
    p = {}
    for r in rindas:
        reg, g = regnr(r[rk]), int(float(r["year"] or 0))
        if reg in ctx.reg and g >= p.get(reg, {}).get("gads", 0):
            if "kons" in str(r.get("source_type", "")).lower() and g == p.get(reg, {}).get("gads"): continue
            p[reg] = dict(gads=g, darbinieki=r.get("employees"), id=str(r.get("id", "")).split(".")[0], reiz=1000 if "THOUS" in str(r.get("rounded_to_nearest", "")).upper() else 1)
    return p

def finanses(ctx, fin):
    p = ctx.stav.get("parskati") or {}
    ids = {v["id"]: r for r, v in p.items() if v["id"]}
    for rid, lauki in fin.items():
        kas = [k for k in ("net_turnover", "net_income") if k in lauki]
        if not kas or not ids: continue
        try:
            for r in sql(f'SELECT "statement_id",{",".join(chr(34) + k + chr(34) for k in kas)} FROM "{rid}" WHERE "statement_id"::text IN ({",".join(chr(39) + i + chr(39) for i in ids)})'):
                v = p[ids[str(r["statement_id"]).split(".")[0]]]
                for k in kas:
                    x = skaitlis(r[k])
                    if x is not None: v[k] = x * v["reiz"]
        except Exception as e: log(f"  finanšu dati: {e}")


# ---------- mājaslapas ----------
SVARIGAS = re.compile(r"jaunum|aktu[aā]l|zi[nņ]as|news|projekt|vakanc|karjer|objekt|blog|darbs", re.I)
def saites(url):
    r = lejupielade(url, reizes=2); s = BeautifulSoup(r.content, "html.parser")
    dom = urllib.parse.urlparse(r.url).netloc.removeprefix("www."); out = {}
    for a in s.find_all("a", href=True):
        try: u = urllib.parse.urlparse(urllib.parse.urljoin(r.url, a["href"].strip()))
        except ValueError: continue
        if u.scheme not in ("http", "https") or u.netloc.removeprefix("www.") != dom: continue
        if re.search(r"\.(jpe?g|png|webp|gif|svg|css|js|ics)$|/wp-(admin|login)|/(feed|page)/", u.path, re.I): continue
        k = f"https://{u.netloc}{u.path.rstrip('/') or '/'}" + (f"?{u.query}" if re.search(r"(^|&)(id|p|lapa|page_id)=", u.query) else "")
        t = re.sub(r"\s+", " ", a.get_text(" ", strip=True) or a.get("title") or "")
        if len(t) > len(out.get(k, "")) or k not in out: out[k] = t
    return out

def viena_lapa(ctx, u, adr):
    p = urllib.parse.urlparse(adr); rp = urllib.robotparser.RobotFileParser()
    try: rp.parse(SES.get(f"{p.scheme}://{p.netloc}/robots.txt", timeout=30).text.splitlines())
    except requests.RequestException: rp.parse([])
    if not rp.can_fetch(UA, adr): raise RuntimeError("robots.txt neatļauj")
    visas = saites(adr)
    if not visas: raise RuntimeError("lapā nav nevienas saites (iespējams, saturu veido JavaScript)")
    for s in [s for s, t in visas.items() if SVARIGAS.search(urllib.parse.urlparse(s).path + " " + t) and not s.lower().endswith(".pdf")][:8]:
        if not rp.can_fetch(UA, s): continue
        time.sleep(1)
        try:
            for k, t in saites(s).items(): visas.setdefault(k, t)
        except requests.RequestException: pass
    zin = ctx.stav.setdefault("lapas", {}); sak = adr in zin; bija = set(zin.get(adr, []))
    jaunas = {k: t for k, t in visas.items() if k not in bija}
    zin[adr] = sorted(bija | set(visas))
    if not sak or not jaunas: return []
    if len(jaunas) > 12:
        return [ieraksts(atsl(adr, ctx.diena), "majaslapa", u["kods"], f"Mājaslapā {len(jaunas)} jaunas saites (varbūt pārveidota lapa)", "", adr, p.netloc, str(ctx.diena))]
    return [ieraksts(atsl(k), "majaslapa", u["kods"], t or urllib.parse.unquote(urllib.parse.urlparse(k).path.strip("/").split("/")[-1]) or k, "Jauna sadaļa vai raksts mājaslapā", k, p.netloc, str(ctx.diena)) for k, t in jaunas.items()]


# ---------- izvade ----------
def e(s): return html.escape(str(s), quote=True)

def epasts_html(ctx, jauni, bridin):
    o = ['<div style="font-family:Arial,sans-serif;font-size:15px;line-height:1.45;color:#1d2327;max-width:720px">']
    if not jauni: o.append("<p>Šodien jaunumu nav.</p>")
    for u in ctx.uzn:
        sav = [x for x in jauni if x["kods"] == u["kods"]]
        if not sav: continue
        o.append(f'<h2 style="font-size:19px;margin:26px 0 4px;padding-bottom:4px;border-bottom:2px solid #1d2327">{e(u["nosaukums"])}</h2>')
        for v, nos in VEIDI.items():
            gr = sorted((x for x in sav if x["veids"] == v), key=lambda x: x["datums"], reverse=True)
            if not gr: continue
            o.append(f'<h3 style="font-size:15px;margin:14px 0 4px;color:#555">{nos}</h3>')
            for x in gr[:25]:
                ap = " · ".join(filter(None, [x["avots"], ".".join(reversed(x["datums"].split("-")))]))
                t = f'<br>{e(x["teksts"]).replace(chr(10), "<br>")}' if x["teksts"] else ""
                o.append(f'<p style="margin:0 0 11px"><a href="{e(x["saite"])}" style="color:#0b57a4">{e(iss(x["virsraksts"], 220))}</a>{t}<br><span style="color:#666;font-size:13px">{e(ap)}</span></p>')
            if len(gr) > 25: o.append(f"<p>Vēl {len(gr) - 25} ieraksti ir pārskata lapā.</p>")
    klus = [u["nosaukums"] for u in ctx.uzn if not any(x["kods"] == u["kods"] for x in jauni)]
    if jauni and klus: o.append(f'<p style="color:#666">Bez jaunumiem: {e(", ".join(klus))}.</p>')
    if bridin: o.append(f'<p style="color:#8a4b00">Avoti, ko vairākas dienas neizdodas nolasīt: {e("; ".join(bridin))}.</p>')
    return "".join(o) + "</div>"

def sutit(tema, saturs):
    no, par = os.getenv("GMAIL_LIETOTAJS", "").strip(), os.getenv("GMAIL_PAROLE", "").replace(" ", "")
    kam = [x.strip() for x in re.split(r"[,;\s]+", os.getenv("SANEMEJI", "")) if x.strip()] or [no]
    if not no or not par: log("E-pasts nav nosūtīts: nav GMAIL_LIETOTAJS vai GMAIL_PAROLE."); return False
    m = EmailMessage(); m["Subject"], m["From"], m["To"] = tema, no, ", ".join(kam)
    m.set_content(BeautifulSoup(re.sub(r"<br>|</p>|</h\d>", "\n", saturs), "html.parser").get_text()); m.add_alternative(saturs, subtype="html")
    with smtplib.SMTP_SSL("smtp.gmail.com", 465, timeout=60) as s: s.login(no, par); s.send_message(m)
    log(f"E-pasts nosūtīts, saņēmēji: {len(kam)}"); return True

def lapa(ctx, arhivs, sakne):
    uzn = []
    for u in ctx.uzn:
        fir = [dict(reg=r, n=n, **{k: v for k, v in (ctx.stav.get("parskati") or {}).get(r, {}).items() if k not in ("id", "reiz")}) for r, n in u["reg"].items()]
        uzn.append(dict(kods=u["kods"], n=u["nosaukums"], firmas=fir, lig=ctx.stav.get("ligumi_gada", {}).get(u["kods"]), pied=ctx.stav.get("piedavajumi_gada", {}).get(u["kods"])))
    d = dict(atj=dt.datetime.now(ZoneInfo("Europe/Riga")).strftime("%d.%m.%Y %H:%M"), gads=ctx.diena.year, uzn=uzn, veidi=VEIDI,
             avoti=ctx.stav.get("avoti", {}), ier=sorted(arhivs, key=lambda x: (x["atrasts"], x["datums"]), reverse=True)[:3000])
    js = json.dumps(d, ensure_ascii=False, separators=(",", ":")).replace("<", "\\u003c")
    (sakne / "docs").mkdir(exist_ok=True)
    (sakne / "docs" / "index.html").write_text((SAKNE / "sablons.html").read_text("utf-8").replace("/*DATI*/null", js), "utf-8")


def palaist(sakne=SAKNE, diena=None):
    diena = diena or sodien()
    konf = yaml.safe_load((SAKNE / "uznemumi.yaml").read_text("utf-8"))
    (sakne / "data").mkdir(exist_ok=True)
    fs, fj = sakne / "data" / "stavoklis.json", sakne / "data" / "jaunumi.json"
    stav = json.loads(fs.read_text("utf-8")) if fs.exists() else {}
    arhivs = json.loads(fj.read_text("utf-8")) if fj.exists() else []
    ctx = Konteksts(konf, stav, diena)
    darbi = [("lvceli", "Latvijas Valsts ceļi", zinas_rss), ("google", "Google ziņas", zinas_google), ("bing", "Bing ziņas", zinas_bing),
             ("piedavajumi", "EIS piedāvājumi", piedavajumi), ("ligumi", "EIS līgumi", ligumi), ("registrs", "Uzņēmumu reģistrs", registrs)]
    for u in ctx.uzn:
        for a in u.get("majaslapas") or []:
            darbi.append((a, urllib.parse.urlparse(a).netloc, lambda c, u=u, a=a: viena_lapa(c, u, a)))
    jauni, av, neizd = [], stav.setdefault("avoti", {}), []
    for kods, nos, f in darbi:
        kopija = json.dumps(stav)          # ja avots pusceļā kļūdās, neko neiegaumē, lai nākamreiz nepazustu
        try:
            r = f(ctx); ctx.beigts(kods); jauni += r
            av[nos] = dict(kl=0, pedeja=str(diena)); log(f"{nos}: {len(r)} jaunumi")
        except Exception as ex:
            stav.clear(); stav.update(json.loads(kopija)); ctx.redz = stav["redzets"]; av = stav["avoti"]
            a = av.setdefault(nos, dict(kl=0, pedeja="")); a["kl"] += 1; neizd.append(kods); log(f"{nos}: KĻŪDA {type(ex).__name__}: {iss(str(ex), 300)}")
    zin = {x["id"] for x in arhivs}
    for x in jauni:
        if x["id"] not in zin: zin.add(x["id"]); arhivs.append(x | dict(atrasts=str(diena), nosutits=False))
    gaida = [x for x in arhivs if not x["nosutits"]]
    bridin = [n for n, a in av.items() if a["kl"] >= ctx.iest["bridinat_pec"]]
    kl = None
    if gaida or ctx.iest["sutit_ari_tuksu"]:
        tema = f"Ceļu būvnieki {diena:%d.%m.%Y}: " + (f"jaunumi ({len(gaida)})" if gaida else "jaunumu nav")
        try:
            if sutit(tema, epasts_html(ctx, gaida, bridin)):
                for x in gaida: x["nosutits"] = True
        except Exception as ex: kl = f"E-pastu neizdevās nosūtīt: {type(ex).__name__}: {ex}"; log(kl)
    rob = str(diena - dt.timedelta(days=800))
    stav["redzets"] = {k: v for k, v in ctx.redz.items() if v >= rob}
    fs.write_text(json.dumps(stav, ensure_ascii=False, separators=(",", ":")), "utf-8")
    fj.write_text(json.dumps(arhivs, ensure_ascii=False, indent=0), "utf-8")
    lapa(ctx, arhivs, sakne)
    kops = f"Jaunumi: {len(jauni)}. Avoti ar kļūdu: {', '.join(n for n, a in av.items() if a['kl']) or 'nav'}."
    log(kops)
    if os.getenv("GITHUB_STEP_SUMMARY"):
        with open(os.environ["GITHUB_STEP_SUMMARY"], "a", encoding="utf-8") as g:
            g.write(kops + "\n\n| Avots | Stāvoklis |\n|---|---|\n" + "".join(f"| {n} | {'kārtībā' if not a['kl'] else 'kļūda, reizes pēc kārtas: ' + str(a['kl'])} |\n" for n, a in av.items()))
    visi_zinu = {"google", "bing"} <= set(neizd)
    visi_dati = {"piedavajumi", "ligumi", "registrs"} <= set(neizd)
    return 1 if kl or visi_zinu or visi_dati else 0


if __name__ == "__main__": sys.exit(palaist())
