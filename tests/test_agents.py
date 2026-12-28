"""Pārbauda visu ceļu bez interneta: viltoti avoti, SQL izpilda SQLite."""
import datetime as dt, json, re, sqlite3, sys, urllib.parse
from pathlib import Path
import pytest
sys.path.insert(0, str(Path(__file__).parent.parent))
import agents as A

DIENA = dt.date(2026, 12, 24)
def rss(*r):
    return ("<rss><channel>" + "".join(f"<item><title>{A.e(t)}</title><link>{A.e(l)}</link><pubDate>{d}</pubDate><source url='x'>{s}</source><description>{A.e(ap)}</description></item>" for t, l, d, s, ap in r) + "</channel></rss>").encode()
PD = "Wed, 23 Dec 2026 10:00:00 GMT"

class Atb:
    def __init__(s, saturs, url=""): s.content = saturs if isinstance(saturs, bytes) else saturs.encode(); s.url = url
    def json(s): return json.loads(s.content)

class Pasaule:
    def __init__(s):
        s.db = sqlite3.connect(":memory:"); s.db.row_factory = sqlite3.Row
        s.google, s.lapas, s.lvc, s.kluda = {}, {}, [], set()
        c = s.db.execute
        c('CREATE TABLE "ped26"(' + ",".join(f'"{x}"' for x in [*A.P.values(), *A.CENA.values()]) + ")")
        c('CREATE TABLE "rez26"(' + ",".join(f'"{x}"' for x in A.L.values()) + ")")
        c('CREATE TABLE "ur"(regcode, name, address, updated_at)'); c('CREATE TABLE "am"(id, at_legal_entity_registration_number, name, position, birth_date)')
        c('CREATE TABLE "fs"(id, legal_entity_registration_number, year, employees, rounded_to_nearest, source_type)'); c('CREATE TABLE "is"(statement_id, net_turnover, net_income)')
        c("INSERT INTO ur VALUES(41203000663,'SIA \"VIA\"','Starta iela 5','x')"); c("INSERT INTO am VALUES(1,'41203000663','Jānis Paraugs','valdes loceklis','1970-01-01')")
        c("INSERT INTO fs VALUES(7,41203000663,2025,149,'ONES','UGP')"); c("INSERT INTO \"is\" VALUES(7,50000000,1200000)")
    def bid(s, i, n, c, r, cena, t="20.12.2026", dn="1"): s.db.execute("INSERT INTO ped26 VALUES(?,?,?,?,?,?,?,?,?,?)", (i, n, "Rīgas dome", dn, "d", c, r, t, "Cena", cena))
    def lig(s, i, c, r, sm, did, vv="Nē"): s.db.execute("INSERT INTO rez26 VALUES(?,?,?,?,?,?,?,?)", (i, "1", c, r, sm, "", did, vv))
    def get(s, url, params=None, reizes=3):
        p = params or {}
        if any(k in url for k in s.kluda): raise A.requests.ConnectionError("nav")
        if "news.google" in url: return Atb(rss(*[x for k, v in s.google.items() if k in p["q"] for x in v]))
        if "bing.com" in url: return Atb(rss())
        if url.endswith("/feed/"): return Atb(rss(*s.lvc))
        if url.startswith(A.API):
            d = url[len(A.API):]
            if d == "package_show": r = {"resources": [{"name": "dati_2026.csv", "id": "ped26" if "atversanu" in p["id"] else "rez26", "datastore_active": True}]}
            elif d == "package_search": r = {"results": [{"title": "Reģistrs", "name": "uz", "resources": [{"name": n, "id": n, "datastore_active": True} for n in ("ur", "am", "fs", "is")]}]}
            elif d == "datastore_search": r = {"fields": [{"id": x[1]} for x in s.db.execute(f'PRAGMA table_info("{p["resource_id"]}")')]}
            else:
                q = re.sub(r'("[^"]+")::text', r"CAST(\1 AS TEXT)", p["sql"]).replace("ILIKE", "LIKE")
                r = {"records": [dict(x) for x in s.db.execute(q)]}
            return Atb(json.dumps({"success": True, "result": r}))
        return Atb(s.lapas.get(url, "<a href='/par'>Par mums</a>"), url)

@pytest.fixture
def pas(monkeypatch):
    p = Pasaule(); monkeypatch.setattr(A, "lejupielade", p.get); monkeypatch.setattr(A.time, "sleep", lambda *_: None)
    monkeypatch.setattr(A.SES, "get", lambda *a, **k: type("R", (), {"text": ""})())
    p.pasts = []; monkeypatch.setattr(A, "sutit", lambda t, h: p.pasts.append((t, h)) or True)
    return p
def ier(tmp): return json.loads((tmp / "data/jaunumi.json").read_text("utf-8"))

def test_pilns_cikls(pas, tmp_path):
    pas.bid(1, "Ielas pārbūve", "''VIA'' SIA", "41203000663", "100000.50"); pas.bid(1, "Ielas pārbūve", "''Vianova'' SIA", "40103387753", "90000"); pas.bid(1, "Ielas pārbūve", "Cits SIA", "111", "95000")
    pas.bid(2, "Vecs", "''CTB'' SIA", "42103019682", "5", t="01.03.2026"); pas.bid(3, "Mežs", "''VIA Mežs'' SIA", "40003684202", "5")
    pas.lig(9, "''CTB'' SIA", "42103019682", "1000", "55")
    pas.google["SIA VIA"] = [("Rīgā remontē ielu - LSM", "https://g/1", PD, "LSM", "")]
    assert A.palaist(tmp_path, DIENA) == 0
    x = ier(tmp_path); t = {(i["veids"], i["kods"]): i["teksts"] for i in x}
    assert t["piedavajums", "F"] == "100 000,50 €, 3. zemākā cena no 3" and t["piedavajums", "G"].endswith("1. zemākā cena no 3")
    assert "virsrakstā nav minēts" in t["zina", "F"] and len(x) == 3 and len(pas.pasts) == 1
    h = (tmp_path / "docs/index.html").read_text("utf-8"); assert '"net_turnover":50000000' in h and '"lig":1000' in h

    # nākamā diena bez izmaiņām: nekā jauna, e-pasta nav
    assert A.palaist(tmp_path, DIENA + dt.timedelta(1)) == 0 and len(ier(tmp_path)) == 3 and len(pas.pasts) == 1

    # izmaiņas visos avotos
    pas.lig(1, "PA ''VIA un VIANOVA''", "999", "2 500,00", "56"); pas.db.execute('UPDATE rez26 SET "Aktuala_liguma_summa"=1500 WHERE "Iepirkuma_ID"=9')
    pas.db.execute("UPDATE ur SET address='Jaunā iela 1'"); pas.db.execute("DELETE FROM am"); pas.db.execute("INSERT INTO am VALUES(2,'41203000663','Anna Jaunā','valdes loceklis','1980-01-01')")
    pas.lapas["https://binders.lv/"] = "<a href='/par'>Par</a><a href='/projekti/tilts'>Jauns tilts</a>"
    pas.lvc = [("Atjauno šoseju", "https://lvceli.lv/1", PD, "", "")]; pas.lapas["https://lvceli.lv/1"] = "<article>Sākums. Būvdarbus veic SIA “Vianova” par 5 milj. eiro. Beigas.</article>"
    A.palaist(tmp_path, DIENA + dt.timedelta(2)); n = ier(tmp_path)[3:]; tx = [i["teksts"] for i in n]
    assert "CTB\" SIA: līguma summa mainīta no 1 000,00 € uz 1 500,00 €" in " ".join(tx)
    assert {i["kods"] for i in n if i["veids"] == "ligums"} == {"E", "F", "G"}
    assert "adrese: Starta iela 5 → Jaunā iela 1" in tx and any("Anna Jaunā" in s for s in tx) and any("Jānis Paraugs" in s for s in tx)
    assert not any("1970" in s or "1980" in s for s in tx) and any(i["virsraksts"] == "Jauns tilts" and i["kods"] == "B" for i in n)
    assert any(s == "Būvdarbus veic SIA “Vianova” par 5 milj. eiro." for s in tx)

def test_kluda_avota_neko_nepazaude(pas, tmp_path):
    A.palaist(tmp_path, DIENA); pas.bid(5, "X", "SC GRUPA SIA", "48503000026", "7", t="24.12.2026"); pas.kluda = {"data.gov"}
    assert A.palaist(tmp_path, DIENA + dt.timedelta(1)) == 1
    pas.kluda = set(); assert A.palaist(tmp_path, DIENA + dt.timedelta(2)) == 0 and [i["kods"] for i in ier(tmp_path)] == ["A"]

def test_epasta_kluda_nosuta_velak(pas, tmp_path, monkeypatch):
    pas.bid(5, "X", "SC GRUPA SIA", "48503000026", "7"); labs = A.sutit
    def slikts(*_): raise OSError("nav")
    monkeypatch.setattr(A, "sutit", slikts); assert A.palaist(tmp_path, DIENA) == 1
    monkeypatch.setattr(A, "sutit", labs); assert A.palaist(tmp_path, DIENA + dt.timedelta(1)) == 0 and "(1)" in pas.pasts[0][0]

@pytest.mark.parametrize("teksts,kodi", [("SIA \"VIA\" un SIA \"Vianova\"", "FG"), ("SIA “VIA Mežs”", ""), ("Rīga via Tallina", ""), ("AS “A.C.B.” un “ACBR”", "D"), ("Limbažu ceļos", "B"), ("SIA CEĻU BŪVNIECĪBAS SABIEDRĪBA “IGATE”", "C"), ("viaplay CTBX", ""), ("SIA „SC GRUPA”", "A")])
def test_nosaukumi(teksts, kodi):
    k = A.yaml.safe_load((A.SAKNE / "uznemumi.yaml").read_text("utf-8")); assert "".join(u["kods"] for u in k["uznemumi"] if re.search(u["vards"], teksts)) == kodi
