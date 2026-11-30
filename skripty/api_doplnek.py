# -*- coding: utf-8 -*-
"""Doplňkový sběr přes API Hlídače státu: stavby, které plný sběr (api_sber.py) nemá.

Proč (30. 11. 2026): na stránce chyběly velké akce.
   1) Hlídač část stavebních smluv neřadí do oboru stavebnictví (ZŠ Dr. Milady Horákové, 32,7 mil. Kč).
   2) Smlouvy podepsané před rokem 2022 se nesbíraly, ani když od roku 2022 měly dodatky
      (Revitalizace centra města III, 98,5 mil. Kč, smlouva 2020, dodatky 2023–2026).
Co stahuje pro každé město:
   a) smlouvy 2022+ nad 1 mil. Kč, které Hlídač do stavebnictví NEřadí, a ponechá ty se stavebním slovem v předmětu,
   b) dodatky 2022+ zařazené do stavebnictví (jakékoli ceny) -> čísla jejich původních smluv, které ještě nemáme,
   c) z těch původní smlouvy podepsané před rokem 2022 nad 1 mil. Kč (stavebnictví, nebo stavební slovo),
   d) ke všem nově nalezeným smlouvám všechny navázané dodatky bez ohledu na datum.
Kam:      data/rs_api3/rs_<IČO>.jsonl.gz, tentýž tvar jako data/rs_api2; záznam mimo obor Hlídače nese "obor": "jine".
          rs_kohorta.py čte obě složky najednou (data/rs_api2,data/rs_api3). Hotové město se přeskočí.
Šetrnost a úplnost: stejné funkce jako api_sber.py (jeden dotaz za 4 s, stránkování se stabilním řazením a kontrolou
          proti `total`, po třech chybách nebo odmítnutí konec; limit se neobchází).
Použití:  python -I skripty/api_doplnek.py [nejvýš_měst] [--jen=IČO] [--pockej=MIN] [--konec-pri-limitu]
"""
import csv
import gzip
import html
import json
import sys
import time
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import api_sber as sber  # noqa: E402   (stránkování, kontrola úplnosti, převod záznamu, čtení parametrů)
from obor import RE_STAVBA, bezdia  # noqa: E402

KOREN = sber.KOREN
ZAKLAD = sber.CIL                       # data/rs_api2: co už máme
CIL = KOREN / "data" / "rs_api3"
CIL.mkdir(parents=True, exist_ok=True)
sber.LOG = CIL / "_sber.log"            # sber.log() píše sem
STARSI = f"podepsano:[1990-01-01 TO {sber.OD_ROKU - 1}-12-31]"
DAVKA_RODICU, DAVKA_DODATKU = 100, 25   # kolik čísel smluv v jednom dotazu (spojených OR)


def idsm(r):
    return str((r.get("identifikator") or {}).get("idSmlouvy") or "")


def stavebni_slovo(r):
    return bool(RE_STAVBA.search(bezdia(html.unescape(r.get("predmet") or ""))))


def davky(polozky, n):
    s = sorted(polozky)
    return (s[i:i + n] for i in range(0, len(s), n))


def nebo(ids):
    return "(" + " OR ".join(ids) + ")"


def mesto_doplnek(ico):
    """Vrátí (záznamy k uložení, počty pro log)."""
    with gzip.open(ZAKLAD / f"rs_{ico}.jsonl.gz", "rt", encoding="utf-8") as f:
        mame = {json.loads(x)["ids"] for x in f}
    # a) smlouvy mimo obor stavebnictví se stavebním slovem v předmětu
    jine = sber.vse(f"icoPlatce:{ico} AND cena:>999999 AND {sber.OBDOBI} AND NOT oblast:stav")
    nove = {}                                           # idSmlouvy -> (záznam API, obor)
    for r in jine.values():
        if not r.get("navazanyZaznam") and stavebni_slovo(r) and idsm(r) not in mame:
            nove[idsm(r)] = (r, "jine")
    # b) čísla původních smluv, na které se od roku 2022 váží stavební dodatky a které nemáme
    dodatky = sber.vse(f"icoPlatce:{ico} AND navazanyZaznam:[1 TO *] AND oblast:stav AND {sber.OBDOBI}")
    rodice = {str(r.get("navazanyZaznam")) for r in dodatky.values() if r.get("navazanyZaznam")} - mame - {idsm(r) for r in jine.values()}
    # c) z nich starší smlouvy nad 1 mil. Kč; druhý dotaz řekne, které z nálezů Hlídač řadí do stavebnictví
    starsich = 0
    for davka in davky(rodice, DAVKA_RODICU):
        dotaz = f"icoPlatce:{ico} AND cena:>999999 AND idSmlouvy:{nebo(davka)} AND {STARSI}"
        nalez = sber.vse(dotaz)
        if not nalez:
            continue
        stavebni = {idsm(r) for r in sber.vse(f"{dotaz} AND oblast:stav").values()}
        for r in nalez.values():
            i = idsm(r)
            if r.get("navazanyZaznam") or not (i in stavebni or stavebni_slovo(r)):
                continue
            nove[i] = (r, "" if i in stavebni else "jine")
            starsich += 1
    # d) všechny dodatky nově nalezených smluv (i podepsané před rokem 2022)
    navazane = {}
    for davka in davky(nove, DAVKA_DODATKU):
        navazane.update(sber.vse(f"navazanyZaznam:{nebo(davka)}"))
    zaznamy = {}
    for r, obor in nove.values():
        zaznamy[r["id"]] = dict(sber.prevod(r), obor=obor) if obor else sber.prevod(r)
    for i, r in navazane.items():
        zaznamy.setdefault(i, sber.prevod(r))
    return zaznamy, (len(nove) - starsich, len(jine), starsich, len(rodice), len(navazane))


def main():
    with open(KOREN / "data" / "obce.csv", encoding="utf-8-sig", newline="") as f:
        mesta = [r for r in csv.DictReader(f, delimiter=";") if r.get("kategorie") in sber.KATEGORIE]
    mesta.sort(key=lambda r: (sber.KATEGORIE.index(r["kategorie"]), r["nazev"]))
    if sber.JEN:
        mesta = [m for m in mesta if m["ico"] == sber.JEN]
    sber.log(f"START doplňku: měst {len(mesta)}, hotových {sum(1 for m in mesta if (CIL / f'rs_{m['ico']}.jsonl.gz').exists())}")
    hotovo, volani_pri_cekani = 0, -1000
    if sber.POCKEJ:
        sber.log(f"čekám {sber.POCKEJ} minut před prvním dotazem")
        time.sleep(sber.POCKEJ * 60)
    try:
        for m in mesta:
            cil = CIL / f"rs_{m['ico']}.jsonl.gz"
            if cil.exists() or not (ZAKLAD / f"rs_{m['ico']}.jsonl.gz").exists():
                continue
            if hotovo >= sber.MAX_MEST:
                break
            while True:
                v0 = sber.volani
                try:
                    zaznamy, (n_jine, vsech_jine, n_starsi, n_rodicu, n_dod) = mesto_doplnek(m["ico"])
                    break
                except sber.Limit:
                    # limit tarifu se neobchází (stejně jako v api_sber.py)
                    if sber.volani - volani_pri_cekani < 30 and not (sber.KONEC_PRI_LIMITU and volani_pri_cekani < 0):
                        raise sber.Stop(f"limit API i po čekání (celkem {sber.volani} volání) – nejspíš denní, pokračovat další den")
                    if sber.KONEC_PRI_LIMITU:
                        raise sber.Stop(f"limit API po {sber.volani} voláních – konec kusu")
                    sber.log(f"limit API po {sber.volani} voláních, čekám {sber.CEKANI_NA_LIMIT // 60} minut")
                    time.sleep(sber.CEKANI_NA_LIMIT)
                    volani_pri_cekani = sber.volani
            docasny = cil.with_suffix(".part")
            with gzip.open(docasny, "wt", encoding="utf-8") as out:
                for z in zaznamy.values():
                    out.write(json.dumps(z, ensure_ascii=False) + "\n")
            docasny.replace(cil)
            hotovo += 1
            sber.log(f"{m['nazev']} ({m['kategorie']}): jiný obor {n_jine} z {vsech_jine} | starší {n_starsi} z {n_rodicu} prověřených "
                     f"| dodatků {n_dod}, volání {sber.volani - v0} (celkem {sber.volani})")
    except sber.Stop as e:
        sber.log(f"STOP: {e}")
    sber.log(f"KONEC: měst v tomto běhu {hotovo}, volání {sber.volani}, nezískaných záznamů {sber.chybi_celkem}")


if __name__ == "__main__":
    main()
