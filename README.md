# Ceļu būvnieki

Katru dienu ap plkst. 18:00 apkopo jaunumus par SC Grupu, Binders (t.sk. Limbažu ceļi), CBS Igate (t.sk. Ceļu būvniecības sabiedrība Igate, Igates Betons), ACBR (t.sk. A.C.B.), CTB, VIA un VIANOVA. Ja ir kas jauns, nosūta e-pastu un papildina pārskata lapu.

## Uzstādīšana

1. Izveido GitHub repozitoriju un augšupielādē visu šīs mapes saturu, arī slēpto mapi `.github`.
2. **Settings → Secrets and variables → Actions → New repository secret**:
   - `GMAIL_LIETOTAJS`: Gmail adrese, no kuras sūtīt;
   - `GMAIL_PAROLE`: Google konta *lietotnes parole* (16 zīmes, nevis parastā parole);
   - `SANEMEJI`: saņēmēju adreses, atdalītas ar komatu. Ja nav norādīts, sūta uz to pašu Gmail adresi.
3. **Actions → Ceļu būvnieki → Run workflow**. Darba kopsavilkumā redzams, kuri avoti nolasīti.
4. Pārskata lapai: **Settings → Pages → Deploy from a branch → `main`, `/docs`**. Bezmaksas kontā Pages darbojas tikai publiskam repozitorijam. Privātā var lejupielādēt un atvērt `docs/index.html`.

## Avoti

| Avots | Ko ziņo |
|---|---|
| Google un Bing ziņas | raksti, kuros minēts uzņēmums |
| Latvijas Valsts ceļu ziņas | teikums, kurā minēts uzņēmums (piemēram, līgumcena) |
| EIS dati portālā data.gov.lv | jauni piedāvājumi ar cenu un vietu pēc cenas; jauni līgumi un līguma summas izmaiņas |
| Uzņēmumu reģistra dati portālā data.gov.lv | izmaiņas (amatpersonas, dalībnieki, adrese u. c.), jauni gada pārskati |
| Uzņēmumu mājaslapas | jaunas sadaļas, raksti un projekti |

Pirmajā reizē rāda ziņas un piedāvājumus par pēdējām 30 dienām. Līgumus, reģistra datus un mājaslapas pirmajā reizē tikai iegaumē un par izmaiņām ziņo no nākamās reizes.

## Pielāgošana

- **Uzņēmumi un meklējumi:** `uznemumi.yaml`. Jaunu uzņēmumu pievieno, nokopējot esošu ierakstu.
- **E-pasts arī dienās bez jaunumiem:** `sutit_ari_tuksu: true` turpat.
- **Laiks:** abas `cron` rindas failā `.github/workflows/agents.yml` un tās pašas vērtības solī "Vai šis ir īstais laiks".

## Ja kaut kas nedarbojas

Ja avotu nevar nolasīt, pārējie turpina darbu, un nākamajā dienā to mēģina vēlreiz. Pēc trim neveiksmēm pēc kārtas avots ir pieminēts nākamajā e-pastā. Ja neizdodas nosūtīt e-pastu vai nolasīt visas ziņas vai visus valsts datus, darbs beidzas ar kļūdu un GitHub par to paziņo; nenosūtītie jaunumi aiziet nākamajā reizē.

Testi: `pip install pytest && python -m pytest`
