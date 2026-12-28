# EIS iepirkumu rezultāti

- `index.html`: lapa ar piedāvājumiem, zemākajām cenām, asfalta tonnām, virsmas apstrādi un Excel eksportu.
- `savac.py`: EIS pielikumos atrod darbu apjomu sarakstus un atjauno `data/das/`.
- `arhivs.py`: 2019.–2025. gada dalībnieki un līgumi no data.gov.lv CSV failiem → `data/arh/GGGG-MM.json`.
- `cenas.py`: 2019.–2025. gada cenas no EIS atvēršanas kopsavilkumiem.
- `data/das/GGGG.json`: nolasītie AADT, asfalta tonnas, šķembas, caurtekas, virsmas apstrāde, reciklētais, apmales, betona bruģis un cenas. Lapā no tiem rāda tikai asfaltu, virsmas apstrādi un cenas.
- `data/rindas/GGGG/`: sarakstu rindas (nosaukums, mērvienība, daudzums; bez cenām), lai jaunus rādītājus varētu aprēķināt bez EIS pārlasīšanas.
- `.github/workflows/savac.yml`: līdz 200 iepirkumiem dienā (ar roku palaistie ieskaitīti); ja EIS nav sasniedzams, mēģina vēl trīs reizes tajā pašā dienā. Var palaist arī ar roku. Ja EIS prasa CAPTCHA, savācējs beidz darbu un to neapiet.

## Uzstādīšana
1. Izveidojiet GitHub repozitoriju un ielieciet tajā visus failus, arī mapi `.github`.
2. Settings → Pages → Deploy from a branch → `main`, `/ (root)`.
3. Actions → "Savākt darbu apjomu sarakstus" → Run workflow. Viena palaišana ilgst līdz 45 minūtēm; ja viss nepagūst, turpina nākamajā.

GitHub Pages privātam repozitorijam vajag maksas plānu. Bez tā repozitorijs jāveido publisks (tajā ir tikai publiski EIS dati).

Iestatījumi (vides mainīgie): `NO_GADA`, `LAIKS_MIN`, `MAX_MB`.
- Saite `#grafiks`: aktuālā gada līgumi ar CPV 45, kopsumma un 3 lielākie ieguvēji.
- Līguma datums un darbu ilgums (plānotais izpildes termiņš) ir no data.gov.lv; 2019.–2025. gadam tos `arhivs.py` ieraksta arhīvā.
