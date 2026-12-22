"""Pagaidu izpēte: vecāko gadu CSV uzbūve un EIS atvēršanas kopsavilkumu forma."""
import csv, io, json, re, subprocess, sys, tempfile, time, urllib.request
from collections import Counter
from pathlib import Path
import savac as S
O = Path("data/izpete"); O.mkdir(parents=True, exist_ok=True); csv.field_size_limit(10**8)
out = []; P = lambda *a: (out.append(" ".join(map(str, a))), print(*a, flush=True))
eis = S.Eis()
for pk in ("iepirkumu-piedavajumu-atversanu-datu-grupa", "iepirkumu-rezultatu-datu-grupa"):
    for r in S.api("package_show", id=pk)["resources"]:
        y = int(re.search(r"20\d\d", r["name"])[0])
        if not 2019 <= y <= 2025: continue
        f = Path(tempfile.gettempdir()) / r["name"]
        try: urllib.request.urlretrieve(r["url"], f)
        except Exception as e: P("CSV", r["name"], "KĻŪDA", e); continue
        raw = f.read_bytes(); enc = "utf-8-sig"
        try: t = raw.decode(enc)
        except UnicodeDecodeError: enc = "cp1257"; t = raw.decode(enc, "replace")
        dl = max(",;\t|", key=t[:3000].count)
        rows = list(csv.DictReader(io.StringIO(t), delimiter=dl))
        P(f"== {r['name']} {len(raw)//1024}K {enc} {dl!r} rindas {len(rows)}"); P("  ", list(rows[0].keys())); P("  ", json.dumps(rows[len(rows)//2], ensure_ascii=False)[:2500])
        if "atver" not in pk: continue
        P("   termiņa gadi", Counter((x.get("Piedavajumu_iesniegsanas_termins_datums") or "")[-5:].strip('"') for x in rows).most_common(5), "iepirkumi", len({x["Iepirkuma_ID"] for x in rows}))
        ce = [x for x in rows if re.match("45233|45221", x.get("CPV_kods_galvenais_prieksmets") or "") and x.get("Pretendenta_nosaukums")]
        izv, redz = [], set()
        for lvc in (True, False):
            for lots in ("Jā", "Nē"):
                for x in ce:
                    if ((S.LVC in (x.get("Pasutitaja_registracijas_numurs") or "")) == lvc) and x.get("Ir_dalijums_dalas") == lots and x["Iepirkuma_ID"] not in redz:
                        redz.add(x["Iepirkuma_ID"]); izv.append(x["Iepirkuma_ID"]); break
        for i in izv:
            i = re.sub(r"\D", "", i)
            try:
                docs = S.masivs(eis.lapa(i), "ActualDocuments_items") or []
                P(f"   [{y}] {i}", [(d.get("TypeTitle"), d.get("Title")) for d in docs][:14])
                for d in docs:
                    if not re.search(r"atvēršan|finanšu piedāvājumu", (d.get("TypeTitle") or "") + (d.get("Title") or ""), re.I): continue
                    for n, g in enumerate(eis.datnes(i, d)):
                        q = Path(tempfile.gettempdir()) / "x"; k = eis.lejup(i, d, g, q); nos = g.get("Title") or ""
                        P("       ", d.get("TypeTitle"), "|", d.get("Title"), "|", nos, k)
                        if nos.lower().endswith(".pdf"): b = subprocess.run(["pdftotext", "-layout", str(q), "-"], capture_output=True).stdout.decode("utf-8", "replace")
                        elif nos.lower().endswith(".docx"):
                            import docx; dd = docx.Document(str(q)); b = "\n".join(p.text for p in dd.paragraphs) + "\nTABULAS\n" + "\n".join(" | ".join(c.text for c in rr.cells) for tt in dd.tables for rr in tt.rows)
                        else: b = q.read_bytes()[:4000].decode("utf-8", "replace")
                        (O / f"{y}_{i}_{re.sub(r'[^A-Za-z]', '', S.cl(d.get('TypeTitle')))[:14]}_{n}.txt").write_text(nos + "\n" + b[:30000], "utf-8")
                    time.sleep(.5)
            except Exception as e: P("   KĻŪDA", i, type(e).__name__, str(e)[:200])
        del rows, t, raw
(O / "zurnals.txt").write_text("\n".join(out), "utf-8")
