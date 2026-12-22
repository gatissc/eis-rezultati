# EIS iepirkumu rezultāti

- `index.html`: lapa ar piedāvājumiem, zemākajām cenām, AADT, asfalta tonnām un Excel eksportu.
- `savac.py`: katru nakti EIS pielikumos atrod darbu apjomu sarakstus un atjauno `data/das.js`.
- `.github/workflows/savac.yml`: palaišana pēc grafika (03:40 UTC) vai ar roku.

## Uzstādīšana
1. Izveidojiet GitHub repozitoriju un ielieciet tajā visus failus, arī mapi `.github`.
2. Settings → Pages → Deploy from a branch → `main`, `/ (root)`.
3. Actions → "Savākt darbu apjomu sarakstus" → Run workflow. Viena palaišana ilgst līdz 100 minūtēm; ja viss nepagūst, turpina nākamajā.

GitHub Pages privātam repozitorijam vajag maksas plānu. Bez tā repozitorijs jāveido publisks (tajā ir tikai publiski EIS dati).

Iestatījumi (vides mainīgie): `NO_GADA`, `LAIKS_MIN`, `MAX_MB`.
