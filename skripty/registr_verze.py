# -*- coding: utf-8 -*-
"""Původní cena smluv, u kterých město po dodatku přepsalo cenu v záznamu – z nejstarší verze záznamu v Registru smluv.

Proč (report z 30. 11. 2026): API Hlídače vrací jen platnou verzi záznamu. Když město po dodatku vepíše do původní
        smlouvy novou cenu, vezme ji výpočet jako původní a dodatky přičte znovu (most Kpt. Jaroše v Kopřivnici:
        +25,8 % místo +34,5 %; odkanalizování Vlčovic a Mniší 156,0 místo 147,3 mil. Kč).
Které smlouvy: kandidáti, jejichž platná verze byla zveřejněna až po podpisu některého navázaného dodatku.
Jak:    stránka smlouvy v registru (smlouvy.gov.cz/smlouva/<ID verze>) vypisuje všechny verze záznamu; stáhne se
        stránka platné verze a u víceverzových záznamů i stránka verze č. 1 (cena bez DPH a s DPH, datum zveřejnění).
Kam:    data/rs_verze/rs_verze.jsonl.gz – stejný tvar jako data/rs_api2, platny = "0"; rs_kohorta.py ho čte spolu
        s ostatními sběry a jako původní cenu vezme nejstarší verzi. Průběh: data/rs_verze/_stav.json (jde přerušit).
Šetrnost: jedna stránka za 5 s přes curl (Python na pracovním PC neprojde TLS); při HTTP 429 hned konec (30. 11. 2026
        přišlo 429 po zhruba 400 stránkách tempem jedna za 2 s), po třech jiných chybách po sobě taky. Pokračuje se později
        – hotové smlouvy se přeskočí.
Zdroj:  Registr smluv (smlouvy.gov.cz), u každého záznamu odkaz na verzi.
Použití: python -I skripty/registr_verze.py [nejvýš smluv]
"""
import csv
import gzip
import html
import json
import re
import subprocess
import sys
import time
from collections import defaultdict
from pathlib import Path

sys.stdout.reconfigure(encoding="utf-8")
KOREN = Path(__file__).resolve().parent.parent
CIL = KOREN / "data" / "rs_verze"
CIL.mkdir(parents=True, exist_ok=True)
STAV = CIL / "_stav.json"
MAX = int(sys.argv[1]) if len(sys.argv) > 1 else 10 ** 6
PAUZA = 5.0
REGISTR = "https://smlouvy.gov.cz/smlouva/"


class Limit(Exception):
    pass


def nacti(c):
    with open(KOREN / c, encoding="utf-8-sig", newline="") as f:
        return list(csv.DictReader(f, delimiter=";"))


def stahni(idv):
    """Stránka záznamu v registru jako text; None při chybě."""
    r = subprocess.run(["curl", "-sS", "-m", "40", "-A", "dodatky-staveb (analyza dodatku stavebnich smluv mest)",
                        "-w", "~~%{http_code}", REGISTR + idv], capture_output=True)
    time.sleep(PAUZA)
    telo, _, kod = r.stdout.decode("utf-8", "replace").rpartition("~~")
    if kod == "429":
        raise Limit()                       # registr žádá zpomalit: neobcházet, skončit a pokračovat později
    return telo if kod == "200" and "Verze záznamu" in telo else None


def cislo(text):
    """„4 414 760,73 CZK“ -> 4414760.73; chybějící -> ''."""
    m = re.search(r"-?[\d\s ]+(?:,\d+)?", text or "")
    if not m or not re.search(r"\d", m.group(0)):
        return ""
    return str(float(re.sub(r"[\s ]", "", m.group(0)).replace(",", ".")))


def pole(txt, nazev):
    m = re.search(re.escape(nazev) + r":\s*(.{0,60}?)\s{2,}", txt)
    return m.group(1).strip() if m else ""


def text_stranky(t):
    return re.sub(r"[ \t]+", " ", html.unescape(re.sub(r"<[^>]+>", "  ", t)))


# ---------- kandidáti: platná verze zveřejněná až po podpisu navázaného dodatku ----------
K = {r["ids"]: r for r in nacti("data/cr_api/kohorta_2022-2026.csv")}
dod = defaultdict(list)
hodnoty = defaultdict(list)                  # (datum podpisu, hodnota) navázaných dodatků – pro kontrolu přepisu
for d in nacti("data/cr_api/dodatky_2022-2026.csv"):
    if d["vazba"] == "navazany":
        dod[d["ids_smlouvy"]].append(d["datum"])
        if d["hodnota"]:
            hodnoty[d["ids_smlouvy"]].append((d["datum"], float(d["hodnota"])))
zaznam = {}
for slozka in ("rs_api2", "rs_api3"):
    for s in (KOREN / "data" / slozka).glob("rs_*.jsonl.gz"):
        with gzip.open(s, "rt", encoding="utf-8") as f:
            for x in f:
                r = json.loads(x)
                if r["ids"] in K and r["idv"] == K[r["ids"]]["idv"]:
                    zaznam[r["ids"]] = r
kandidati = sorted(ids for ids, r in zaznam.items() if any(d and d < r["cas"][:10] for d in dod[ids]))
stav = json.loads(STAV.read_text(encoding="utf-8")) if STAV.exists() else {}
print(f"kandidátů {len(kandidati)}, hotových {sum(1 for i in kandidati if i in stav)}")

chyby, nove = 0, 0
for ids in kandidati:
    if ids in stav:
        continue
    if nove >= MAX:
        break
    r = zaznam[ids]
    try:
        t = stahni(r["idv"])
    except Limit:
        print("STOP: registr vrátil HTTP 429 – pokračovat později")
        break
    if t is None:
        chyby += 1
        print(f"  chyba u {r['idv']}")
        if chyby >= 3:
            print("STOP: tři chyby po sobě")
            break
        continue
    chyby = 0
    verze = re.findall(r'Verze smlouvy:</span>\s*<span class="value">(\d+)</span>.*?href="/smlouva/(\d+)"', t, re.S)
    stara = min(verze, key=lambda v: int(v[0])) if len(verze) > 1 else None
    vysledek = {"platna": r["idv"], "verzi": len(verze)}
    if stara and stara[1] != r["idv"]:
        try:
            t1 = stahni(stara[1])
        except Limit:
            print("STOP: registr vrátil HTTP 429 – pokračovat později")
            break
        if t1 is None:
            chyby += 1
            continue
        txt = text_stranky(t1)
        vysledek.update({"idv": stara[1], "bez": cislo(pole(txt, "Hodnota bez DPH")), "s": cislo(pole(txt, "Hodnota vč. DPH")),
                         "cas": "-".join(reversed(pole(txt, "Zveřejnění")[:10].split(".")))})
    stav[ids] = vysledek
    nove += 1
    STAV.write_text(json.dumps(stav, ensure_ascii=False), encoding="utf-8")
    if "idv" in vysledek:
        print(f"  {ids} | verzí {len(verze)} | verze 1 {vysledek['idv']}: bez DPH {vysledek['bez'] or '–'} (platná {r['bez'] or r['s']}) | {r['predmet'][:50]}")

# ---------- které starší verze použít ----------
# Jen potvrzený přepis po dodatku: platná cena = cena verze 1 + součet některých dodatků podepsaných před zveřejněním
# platné verze (most Kpt. Jaroše: 4,41 + 0,57 + 0,92 = 5,90 mil.; odkanalizování: 119,34 + dodatek č. 4 = 128,08 mil.).
# Bez té shody může být verze 1 překlep opravený v další verzi (Děčín: 35 mil. místo 3,5 mil.) – pak zůstává platná cena.
# Snížení ceny se nepoužije: hodnota dodatku nemá znaménko, takže by výpočet méněpráce přičetl.
def prepis_potvrzen(ids, v):
    z = zaznam[ids]
    zaklad = "bez" if v["bez"] and z["bez"] else "s"
    if not (v[zaklad] and z[zaklad]):
        return False
    rozdil = float(z[zaklad]) - float(v[zaklad])
    pred = [h for d, h in hodnoty[ids] if d and d < z["cas"][:10]][:12]       # nejvýš 12 dodatků (2^12 kombinací)
    if rozdil <= 0 or not pred:
        return False
    tol = max(0.01 * rozdil, 2000)
    for maska in range(1, 1 << len(pred)):
        if abs(sum(h for i, h in enumerate(pred) if maska >> i & 1) - rozdil) <= tol:
            return True
    return False


# ---------- zápis potvrzených starších verzí ve tvaru sběru ----------
docasny = CIL / "rs_verze.jsonl.part"
n, nepotvrzeno = 0, []
with gzip.open(docasny, "wt", encoding="utf-8") as out:
    for ids, v in stav.items():
        if "idv" not in v or ids not in zaznam or not (v["bez"] or v["s"]):
            continue
        if not prepis_potvrzen(ids, v):
            nepotvrzeno.append(ids)
            continue
        z = dict(zaznam[ids], idv=v["idv"], cas=v["cas"] or zaznam[ids]["cas"], platny="0", bez=v["bez"], s=v["s"],
                 zdroj=REGISTR + v["idv"])
        out.write(json.dumps(z, ensure_ascii=False) + "\n")
        n += 1
docasny.replace(CIL / "rs_verze.jsonl.gz")
print(f"hotovo: zpracováno {len(stav)} z {len(kandidati)} | víceverzových s cenou {n + len(nepotvrzeno)}"
      f" | potvrzený přepis po dodatku, použito: {n} | bez shody s dodatky, ponechána platná cena: {len(nepotvrzeno)}")
