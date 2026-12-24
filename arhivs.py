"""Vecāko gadu (2019.-2025.) datubāze: no data.gov.lv CSV failiem izveido data/arh/GGGG-MM.json."""
import csv, datetime as dt, json, re, tempfile, urllib.request
from collections import defaultdict
from pathlib import Path
csv.field_size_limit(10**8)
NO, LIDZ = 2019, 2025
KA = dict(id="Iepirkuma_ID", nr="Iepirkuma_identifikacijas_numurs", n="Iepirkuma_nosaukums", p="Pasutitaja_nosaukums", pr="Pasutitaja_registracijas_numurs", st="Iepirkuma_statuss",
          dn="Iepirkuma_dalas_numurs", dt="Iepirkuma_dalas_nosaukums", dst="Iepirkuma_dalas_statuss", c="Pretendenta_nosaukums", cr="Pretendenta_registracijas_numurs",
          td="Pretendenta_piedavajuma_iesniegsanas_datums", ti="Pretendenta_piedavajuma_iesniegsanas_laiks", t="Piedavajumu_iesniegsanas_termins_datums", h="Piedavajumu_iesniegsanas_termins_laiks",
          v="Precu_vai_pakalpojumu_sniegsanas_vieta", cpv="CPV_kods_galvenais_prieksmets")
KR = dict(id="Iepirkuma_ID", dn="Iepirkuma_dalas_nr", c="Uzvaretaja_nosaukums", cr="Uzvaretaja_registracijas_numurs", s="Aktuala_liguma_summa", lid="Saistita_liguma_ID", did="Noslegta_liguma_dok_ID", vv="Ligums_ir_vispariga_vienosanas")
PAPILDU = dict(ld="Liguma_dok_noslegsanas_datums", ia="Liguma_izpilde_no", ib="Liguma_izpilde_lidz")   # var iztrūkt
_T = ("lanotais_liguma_darbibas_termina_termina_veids", "lanotais_liguma_darbibas_termins", "lanota_liguma_darbibas_termina_mervieniba", "lanota_liguma_izpilde_no", "lanota_liguma_izpilde_lidz")
KT = {f"v{i}": "P" + x for i, x in enumerate(_T)} | {f"d{i}": "Dalas_p" + x for i, x in enumerate(_T)} | dict(dn="Iepirkuma_dalas_nr")
IZSL = "izsludinato-iepirkumu-datu-grupa"
SHEMA = "s2"   # mainot arhīva uzbūvi, visi gadi tiek pārbūvēti

def datums(s):
    """ISO vai dd.mm.gggg -> dd.mm.gggg"""
    if m := re.match(r"(\d{4})-(\d\d)-(\d\d)", s or ""): return f"{m[3]}.{m[2]}.{m[1]}"
    return m[0] if (m := re.match(r"\d\d\.\d\d\.\d{4}", s or "")) else ""
def termins(r, p):
    """[skaits, mērvienība, no, līdz] vai None"""
    t, u, a, b = r[p + "1"], r[p + "2"], datums(r[p + "3"]), datums(r[p + "4"])
    try: t = float(t.replace(",", ".")) if t else 0
    except ValueError: t = 0
    t = int(t) if t == int(t) else t
    return [t, u, "", ""] if t > 0 and u else [0, "", a, b] if b else None

def lauks(s):
    s = (s or "").strip()
    if s.startswith('="'): s = s[2:-1].replace("'", "''")
    return re.sub(r"\s+", " ", s).strip()

def rindas(path, kol, papildu={}):
    with open(path, encoding="utf-8-sig", errors="replace", newline="") as f:
        g = f.read(5000); dl = max(",;\t", key=g.split("\n")[0].count); f.seek(0)
        rd = csv.reader(f, delimiter=dl); hd = [x.strip().lstrip("\ufeff") for x in next(rd)]
        ix = {k: hd.index(v) for k, v in kol.items()}; m = max(ix.values()); iy = {k: hd.index(v) if v in hd else -1 for k, v in papildu.items()}
        for r in rd:
            if len(r) > m: yield {k: lauks(r[i]) for k, i in ix.items()} | {k: lauks(r[i]) if 0 <= i < len(r) else "" for k, i in iy.items()}

def atjauno(api, out, log=print):
    """Pārbūvē tos gadus, kuriem portālā ir jaunāki dati (2025. gadu arī reizi nedēļā, jo līgumi vēl tiek slēgti)."""
    out.mkdir(parents=True, exist_ok=True); fi = out / "index.json"; st = json.loads(fi.read_text()) if fi.exists() else {}
    fa, fr, fi2 = {}, {}, {}
    for pk, d in (("iepirkumu-piedavajumu-atversanu-datu-grupa", fa), ("iepirkumu-rezultatu-datu-grupa", fr), (IZSL, fi2)):
        for r in api("package_show", id=pk)["resources"]:
            if m := re.search(r"20\d\d", r["name"]): d[int(m[0])] = r
    ned = dt.date.today().strftime("%G-%V")
    atz = {y: f"{fa[y]['last_modified']}|{fr.get(y, {}).get('last_modified')}" + (f"|{ned}" if y == LIDZ else "") + "|" + SHEMA for y in range(NO, LIDZ + 1) if y in fa}
    vajag = [y for y in atz if st.get(str(y)) != atz[y]]
    if not vajag: return False
    log("Arhīvs: pārbūvēju gadus", vajag)
    with tempfile.TemporaryDirectory() as td:
        def lej(r):
            q = Path(td) / r["name"]
            if not q.exists(): urllib.request.urlretrieve(r["url"], q)
            return q
        # termiņš var būt blakus gada failā
        ip, redz = defaultdict(dict), set()
        for y in sorted({z for v in vajag for z in (v, v + 1) if z in fa and z <= LIDZ}):
            for r in rindas(lej(fa[y]), KA):
                m = re.fullmatch(r"(\d\d)\.(\d\d)\.(\d{4})", r["t"])
                if not m or int(m[3]) not in vajag or not r["id"]: continue
                e = ip[m[3] + "-" + m[2]].setdefault(r["id"], {k: r[k] for k in ("id", "nr", "n", "p", "pr", "st", "t", "h", "v", "cpv")} | {"l": {}})
                L = e["l"].setdefault(r["dn"], [r["dn"], r["dt"], r["dst"], []])
                b = [r["c"], r["cr"], r["td"], r["ti"]]
                if r["c"] and (k := (r["id"], r["dn"], *b)) not in redz: redz.add(k); L[3].append(b)
        kur = {i: m for m, d in ip.items() for i in d}; w = defaultdict(list); rw = set()
        for y in sorted(z for z in fr if z >= min(vajag)):
            for r in rindas(lej(fr[y]), KR, PAPILDU):
                k = tuple(r.values())
                if r["id"] in kur and k not in rw: rw.add(k); w[kur[r["id"]]].append([r["id"], r["dn"], r["c"], r["cr"], r["s"], r["lid"], r["did"], int(r["vv"] == "Jā"), datums(r["ld"]), datums(r["ia"]), datums(r["ib"])])
        for y in sorted(z for z in fi2 if min(vajag) - 2 <= z <= max(vajag) + 1):   # plānotais izpildes termiņš
            try:
                for r in rindas(lej(fi2[y]), dict(id="Iepirkuma_ID"), KT):
                    if r["id"] not in kur: continue
                    e = ip[kur[r["id"]]][r["id"]]
                    if z := termins(r, "v"): e["il"] = z
                    if r["dn"] and (z := termins(r, "d")): e.setdefault("ild", {})[r["dn"]] = z
            except Exception as x: log("  izsludināto dati", y, type(x).__name__, str(x)[:100])
        log("  ar izpildes termiņu:", sum("il" in e or "ild" in e for d in ip.values() for e in d.values()))
        for m, d in ip.items():
            (out / f"{m}.json").write_text(json.dumps(dict(b=[e | {"l": list(e["l"].values())} for e in d.values()], w=w[m]), ensure_ascii=False, separators=(",", ":")), "utf-8")
        for y in vajag: log(f"  {y}: iepirkumi {sum(len(d) for m, d in ip.items() if m[:4] == str(y))}, piedāvājumi {sum(len(L[3]) for m, d in ip.items() if m[:4] == str(y) for e in d.values() for L in e['l'].values())}, līgumi {sum(len(v) for m, v in w.items() if m[:4] == str(y))}")
    st.update({str(y): atz[y] for y in vajag}); fi.write_text(json.dumps(st)); return True
