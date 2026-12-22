"""EIS ģenerētais "finanšu piedāvājumu apkopojums" (PROPFIS .docx) -> cenas pa daļām un dalībniekiem."""
import io, re

def cenas(buf):
    """[[daļa, dalībnieks, 'dd.mm.gggg HH:MM', {lauks: summa}], ...]"""
    import docx
    out, dala, lab, ip = [], "", {}, None
    for t in docx.Document(io.BytesIO(buf)).tables:
        for r in t.rows:
            c = [x.text.strip() for x in r.cells]
            g = next((x for x in c if x), "")
            if m := re.match(r"Daļai Nr\.?\s*(\d+)", g): dala, lab, ip = m[1], {}, None; continue
            if any(re.fullmatch(r"(Pretendents|Kandidāts|Piegādātājs|Dalībnieks)", x) for x in c):
                ip = next(i for i, x in enumerate(c) if re.fullmatch(r"(Pretendents|Kandidāts|Piegādātājs|Dalībnieks)", x))
                lab = {i: re.sub(r"\s+", " ", x) for i, x in enumerate(c) if i > ip and x and x != c[ip] and not re.match(r"Iesniegšanas", x)}; continue
            if ip is None or ip >= len(c) or not c[ip]: continue
            laiks = next((m for x in c[ip:] if (m := re.search(r"(\d\d\.\d\d\.\d{4})\D+(\d\d:\d\d)", x))), None)
            if not laiks: continue
            p, bij = {}, set()
            for i, l in lab.items():
                if i >= len(c) or l in bij: continue
                bij.add(l)
                if m := re.search(r"(?:^|[^A-Z])(?:EUR)?\s*(\d[\d\s\u00a0]*(?:[.,]\d+)?)", c[i]) if not re.search(r"\b(USD|GBP|SEK|PLN)\b", c[i]) else None:
                    v = float(re.sub(r"[\s\u00a0]", "", m[1]).replace(",", "."))
                    if v > 0: p[l] = v
            out.append([dala, re.sub(r"\s*\(Personu apvienība\)", "", c[ip].split("\n")[0]).strip(), f"{laiks[1]} {laiks[2]}", p])
    return out
