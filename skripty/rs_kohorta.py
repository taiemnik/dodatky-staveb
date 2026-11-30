# -*- coding: utf-8 -*-
"""Celostátní „lehký“ průchod: stavební smlouvy měst (sídla ORP) a jejich dodatky – jen z metadat registru.

Co dělá:
  1) načte přefiltrované měsíční exporty (rs_*.jsonl = jen záznamy, kde je stranou obec),
  2) složí verze téhož záznamu (ID smlouvy) -> jedna „smlouva“ + historie verzí,
  3) vybere kohortu: stavební práce, objednatel = město se sídlem ORP, podpis v daném roce, cena >= práh,
  4) ke každé smlouvě dohledá dodatky třemi cestami:
       a) navázaný záznam (pole navazanyZaznam = ID původní smlouvy)        -> „navázaný“
       b) samostatný záznam bez vazby, shoda města + dodavatele + čísla/předmětu -> „odhadnutý“
       c) příloha s „dodatek“ v názvu u pozdější verze původního záznamu      -> „přiložený“
  5) změnu ceny bere JEN z metadat (hodnota dodatku, změna hodnoty mezi verzemi) – texty nečte.
     Proto je výsledek orientační: říká, kolik se dá zjistit bez čtení dodatků.
Vstup:   python rs_kohorta.py <složka s rs_*.jsonl[,další složka]> <obce.csv> <výstupní složka> [rok=2023] [práh bez DPH=1000000]
         [--obor-od-hlidace]  data z API: obor určil Hlídač; navíc se berou smlouvy starší než první rok, které
         od něj měly navázaný dodatek (sloupec „starsi“)
Výstup:  kohorta_<rok>.csv (smlouva = řádek), dodatky_<rok>.csv; souhrny na obrazovku
"""
import csv
import glob
import gzip
import html
import json
import os
import re
import sys
from collections import Counter, defaultdict
from datetime import date
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))      # obor.py leží vedle (režim -I složku skriptu nepřidá)
from obor import RE_NESTAVBA, RE_STAVBA, bezdia, stavba_mimo_obor, stavba_podle_hlidace     # noqa: E402

sys.stdout.reconfigure(encoding="utf-8")
# --obor-od-hlidace: vstupem je sběr přes API, kde obor stavebnictví určil Hlídač -> jen se vylučuje (viz RE_NENI_STAVBA)
OBOR_OD_HLIDACE = "--obor-od-hlidace" in sys.argv
ARGS = [a for a in sys.argv[1:] if not a.startswith("--")]
slozka, obce_csv, cil = ARGS[0], ARGS[1], ARGS[2]
ROK = ARGS[3] if len(ARGS) > 3 else "2023"      # jeden rok („2023“) nebo rozsah („2022-2026“)
ROK_OD, ROK_DO = (ROK.split("-") + [ROK])[:2]
PRAH = float(ARGS[4]) if len(ARGS) > 4 else 1_000_000
os.makedirs(cil, exist_ok=True)


def f(x):
    try:
        return float(x)
    except (TypeError, ValueError):
        return None


with open(obce_csv, encoding="utf-8-sig", newline="") as fh:
    OBCE = {r["ico"]: r for r in csv.DictReader(fh, delimiter=";")}
# Které typy měst do rozboru patří (sloupec „kategorie“ doplňuje kategorie_mest.py). Malé obce a Praha ne.
KATEGORIE = {"statutární město", "obec III. typu", "obec II. typu"}

RE_DODATEK = re.compile(r"\bdodat(ek|ku|kem|ky|cich)?\b|\bdodatek|dodatek")
STOP = set("smlouva smlouve smlouvy dilo dila dodatek dodatku ke k na o c cislo ze dne sod stavby stavba akce akci "
           "realizace realizaci zhotoveni v ve a s pro mesto mesta ul ulice ulici etapa".split())


def tokeny(p):
    return {w for w in re.findall(r"[a-z0-9]{3,}", p) if w not in STOP}


# ---------- 1) + 2) načtení a složení verzí ----------
verze = defaultdict(list)
mesice = []
vstupy = []                                  # (měsíc nebo IČO, soubor) ze všech složek oddělených čárkou
for jedna in slozka.split(","):
    soubory = {os.path.basename(s)[3:-len(".jsonl.gz")]: s for s in glob.glob(os.path.join(jedna, "rs_*.jsonl.gz"))}
    soubory.update({os.path.basename(s)[3:-len(".jsonl")]: s for s in glob.glob(os.path.join(jedna, "rs_*.jsonl"))})   # rozbalený má přednost
    vstupy += sorted(soubory.items())
videno = set()                               # tatáž verze záznamu může přijít z obou sběrů -> jednou
for mesic, soubor in vstupy:
    mesice.append(mesic)
    # exporty leží zabalené (.gz), čteme je rovnou – nic se nemusí rozbalovat na disk
    with (gzip.open(soubor, "rt", encoding="utf-8") if soubor.endswith(".gz") else open(soubor, encoding="utf-8")) as fh:
        for radek in fh:
            r = json.loads(radek)
            if (r["ids"], r["idv"]) not in videno:
                videno.add((r["ids"], r["idv"]))
                verze[r["ids"]].append(r)
print("měsíců:", len(mesice), mesice[0], "až", mesice[-1], "| záznamů (verzí):", sum(len(v) for v in verze.values()),
      "| smluv (ID smlouvy):", len(verze))


def hodnota(r):
    """Cena bez DPH; když je jen s DPH, vrátí ji a označí základ."""
    b, s = f(r["bez"]), f(r["s"])
    if b:
        return b, "bez"
    if s:
        return s, "s"
    return None, ""


smlouvy = {}
for ids, vs in verze.items():
    vs.sort(key=lambda r: int(r["idv"]))
    platne = [r for r in vs if r["platny"] == "1"]
    posl = platne[-1] if platne else vs[-1]            # aktuální stav záznamu
    prvni = vs[0]                                       # nejstarší verze v okně (původní smlouva)
    obecni = [s for s in posl["strany"] if s["ico"] in OBCE]
    jine = [s for s in posl["strany"] if s["ico"] not in OBCE]
    if not obecni:
        continue
    pn = bezdia(posl["predmet"])
    h_prvni, zaklad_prvni = hodnota(prvni)
    h_posl, zaklad_posl = hodnota(posl)
    try:                                               # kolik dnů po podpisu byla zveřejněna platná verze záznamu
        dni_zv = (date.fromisoformat(posl["cas"][:10]) - date.fromisoformat(posl["datum"][:10])).days
    except ValueError:
        dni_zv = 0
    # „pozdní příloha“: verze zveřejněná 14+ dní po první, která má víc příloh než předchozí.
    # Zachytí dodatek přiložený pod nic neříkajícím názvem souboru (např. „2900_1.pdf“).
    pozdni = 0
    for a, b in zip(vs, vs[1:]):
        dni = (date.fromisoformat(b["cas"][:10]) - date.fromisoformat(prvni["cas"][:10])).days
        if dni >= 14 and len(b["prilohy"]) > len(a["prilohy"]):
            pozdni += 1
    smlouvy[ids] = {
        "ids": ids, "idv": posl["idv"], "mesto_ico": obecni[0]["ico"], "mesto": OBCE[obecni[0]["ico"]]["nazev"],
        "dodavatel_ico": jine[0]["ico"] if jine else "", "dodavatel": jine[0]["nazev"] if jine else "",
        "predmet": html.unescape(posl["predmet"]), "pn": pn, "datum": posl["datum"], "cislo": posl["cislo"],
        "h_prvni": h_prvni, "h_posl": h_posl, "zaklad": zaklad_prvni or zaklad_posl, "navaz": posl["navaz"],
        "n_verzi": len(vs), "pozdni_prilohy": pozdni, "platny": bool(platne), "dni_do_zverejneni": dni_zv,
        "prvni_cas": prvni["cas"][:10], "posl_cas": posl["cas"][:10],
        "prilohy": posl["prilohy"],
        "je_dodatek": bool(posl["navaz"]) or bool(re.search(r"dodat(ek|ku|kem|ky)", pn)),
        "je_stavba": (stavba_mimo_obor(pn) if posl.get("obor") == "jine" else stavba_podle_hlidace(pn)) if OBOR_OD_HLIDACE
        else bool(RE_STAVBA.search(pn)) and not RE_NESTAVBA.search(pn),
    }
print("smluv s obcí jako stranou:", len(smlouvy),
      "| z toho záznamy-dodatky:", sum(1 for s in smlouvy.values() if s["je_dodatek"]),
      "| s vyplněným navázaným záznamem:", sum(1 for s in smlouvy.values() if s["navaz"]))

# ---------- 3) kohorta ----------
# data z API: starší smlouva patří do kohorty, když od ROK_OD měla navázaný dodatek (např. stavba podepsaná 2020, dodatky 2023)
zive = {s["navaz"] for s in smlouvy.values() if s["navaz"] and s["platny"] and s["datum"][:4] >= ROK_OD} if OBOR_OD_HLIDACE else set()
kohorta = {ids: s for ids, s in smlouvy.items()
           if not s["je_dodatek"] and s["je_stavba"] and s["platny"] and (ROK_OD <= s["datum"][:4] <= ROK_DO or (ids in zive and s["datum"][:4] < ROK_OD))
           and OBCE[s["mesto_ico"]].get("kategorie") in KATEGORIE and (s["dodavatel_ico"] or OBOR_OD_HLIDACE)
           and s["h_prvni"] and s["h_prvni"] >= PRAH}
print(f"KOHORTA {ROK}: stavební smlouvy měst (statutární, III. a II. typ), cena >= {PRAH:,.0f} Kč: {len(kohorta)}"
      f" | měst: {len({s['mesto_ico'] for s in kohorta.values()})}")
for kat in sorted(KATEGORIE):
    v_kat = [s for s in kohorta.values() if OBCE[s["mesto_ico"]]["kategorie"] == kat]
    vsech = sum(1 for o in OBCE.values() if o.get("kategorie") == kat)
    print(f"   {kat}: {len(v_kat)} smluv | měst se smlouvou {len({s['mesto_ico'] for s in v_kat})} z {vsech}")

# ---------- 4) dodatky ----------
dod_nav = defaultdict(list)          # a) navázané
for s in smlouvy.values():
    if s["navaz"] and s["platny"]:
        dod_nav[s["navaz"]].append(s)
# b) kandidáti bez vazby: klíč město + dodavatel
dod_volne = defaultdict(list)
for s in smlouvy.values():
    if s["je_dodatek"] and not s["navaz"] and s["platny"] and s["dodavatel_ico"]:
        dod_volne[(s["mesto_ico"], s["dodavatel_ico"])].append(s)


# c2) „navazující zakázky“: nové (ne-dodatkové) smlouvy téhož města s týmž dodavatelem – kandidáti na
#     vícepráce zadané mimo dodatek. Jen ukazatel k prověření: může jít i o poctivou další etapu.
dalsi_smlouvy = defaultdict(list)
for s in smlouvy.values():
    if not s["je_dodatek"] and s["platny"] and s["dodavatel_ico"] and s["h_prvni"]:
        dalsi_smlouvy[(s["mesto_ico"], s["dodavatel_ico"])].append(s)


def navazujici(s, B, zt):
    """Smlouvy do 18 měsíců po podpisu, do poloviny původní ceny, s podobným předmětem."""
    out = []
    try:
        d0 = date.fromisoformat(s["datum"])
    except ValueError:
        return out
    for x in dalsi_smlouvy.get((s["mesto_ico"], s["dodavatel_ico"]), []):
        if x["ids"] == s["ids"] or x["h_prvni"] >= 0.5 * B:
            continue
        try:
            dni = (date.fromisoformat(x["datum"]) - d0).days
        except ValueError:
            continue
        xt = tokeny(x["pn"])
        if 0 < dni <= 540 and zt and xt and len(zt & xt) >= 3 and len(zt & xt) / len(zt | xt) >= 0.5:
            out.append(x)
    return out


def cislo_dodatku_z_priloh(prilohy):
    """Kolik různých dodatků je mezi přílohami (podle názvu souboru)."""
    cisla, bez_cisla = set(), 0
    for p in prilohy:
        pn = bezdia(p)
        if "dodat" not in pn:
            continue
        m = re.search(r"dodat[a-z]*[\W_]*(?:c|cislo)?[\W_]*(\d{1,2})(?!\d)", pn)
        if m:
            cisla.add(int(m.group(1)))
        else:
            bez_cisla += 1
    return len(cisla) + (1 if bez_cisla and not cisla else 0)


def typ_hodnoty(v, B):
    """Co asi znamená hodnota u záznamu dodatku vůči ceně původní smlouvy B."""
    if not v:
        return "bez_hodnoty"
    if abs(v - B) / B <= 0.002:
        return "kopie_zakladu"
    if v >= 0.6 * B:
        return "nova_celkova"
    return "rozdil"


radky, radky_dod = [], []
for ids, s in kohorta.items():
    B = s["h_prvni"]
    nav = sorted(dod_nav.get(ids, []), key=lambda d: (d["datum"], int(d["idv"])))
    # b) odhad: stejný dodavatel, pozdější datum, číslo smlouvy jako předpona NEBO podobný předmět
    odh = []
    zt = tokeny(s["pn"])
    for d in dod_volne.get((s["mesto_ico"], s["dodavatel_ico"]), []):
        if d["datum"] < s["datum"]:
            continue
        c0, c1 = re.sub(r"\s", "", s["cislo"]).lower(), re.sub(r"\s", "", d["cislo"]).lower()
        shoda_cisla = len(c0) >= 5 and c1.startswith(c0) or (len(c0) >= 5 and c0 in bezdia(d["predmet"]).replace(" ", ""))
        dt = tokeny(d["pn"])
        jacc = len(zt & dt) / len(zt | dt) if zt and dt else 0
        if shoda_cisla or (jacc >= 0.6 and len(zt & dt) >= 3):
            odh.append(d)
    odh.sort(key=lambda d: (d["datum"], int(d["idv"])))
    n_pril = cislo_dodatku_z_priloh(s["prilohy"])
    samostatne = nav + odh

    # 5) změna ceny z metadat
    zdroj_ceny, konecna = "", None
    typy = []
    if samostatne:
        celk, rozd = None, 0.0
        for d in samostatne:
            v = d["h_posl"]
            ty = typ_hodnoty(v, B)
            typy.append(ty)
            radky_dod.append([ids, d["ids"], d["idv"], "navazany" if d in nav else "odhadnuty", d["datum"], v or "", ty,
                              d["predmet"][:160]])
            if ty == "nova_celkova":
                celk, rozd = v, 0.0            # celková cena přebíjí předchozí rozdíly
            elif ty == "rozdil":
                rozd += v
        if celk is not None or rozd:
            konecna = (celk if celk is not None else B) + rozd
            zdroj_ceny = "samostatne_dodatky"
        elif any(t == "kopie_zakladu" for t in typy):
            zdroj_ceny = "nejasne_kopie"
    if konecna is None and s["h_posl"] and abs(s["h_posl"] - B) / B > 0.002 and s["n_verzi"] > 1:
        konecna, zdroj_ceny = s["h_posl"], "zmena_hodnoty_verze"
    if konecna is not None and konecna <= 0:
        # součet dodatků dává nulu nebo zápornou cenu (bývá to zrušení smlouvy nebo špatně vyplněná hodnota):
        # takovou „změnu ceny“ nejde ukazovat ani počítat -> neznámá
        konecna, zdroj_ceny = None, "nemozny_soucet"
    ma_dodatek = bool(samostatne) or n_pril > 0
    nz = navazujici(s, B, zt)
    o = OBCE[s["mesto_ico"]]
    radky.append({
        "ids": ids, "idv": s["idv"], "mesto": s["mesto"], "mesto_ico": s["mesto_ico"], "kategorie": o["kategorie"],
        "starsi": int(s["datum"][:4] < ROK_OD),
        "kraj": o["kraj"],
        "obyvatel": o["obyvatel"], "bvs_skupina": o["bvs_skupina"], "dodavatel": s["dodavatel"],
        "dodavatel_ico": s["dodavatel_ico"], "datum": s["datum"], "cislo": s["cislo"], "predmet": s["predmet"][:200],
        "cena_puvodni": B, "zaklad_ceny": s["zaklad"], "n_verzi": s["n_verzi"], "n_dod_navazanych": len(nav),
        "n_dod_odhadnutych": len(odh), "n_dod_prilohou": n_pril, "ma_dodatek": int(ma_dodatek),
        "vice_verzi_bez_dodatku": int(s["n_verzi"] > 1 and not ma_dodatek),
        # Dodatek chybně přiložený k původnímu záznamu (místo vlastního navázaného záznamu) v polích registru není.
        # Stopy: pozdější verze s novou přílohou (jen z exportů registru), nebo platná verze záznamu zveřejněná
        # víc než 60 dnů po podpisu – záznam byl po podpisu znovu vložen (zákonná lhůta pro uveřejnění je 30 dnů).
        "mozny_dodatek_prilohou": int(not ma_dodatek and (s["pozdni_prilohy"] > 0 or s["dni_do_zverejneni"] > 60)),
        "dni_do_zverejneni": s["dni_do_zverejneni"],
        "n_navazujicich_zakazek": len(nz), "navazujici_kc": round(sum(x["h_prvni"] for x in nz), 2),
        "cena_konecna": konecna if konecna is not None else "", "zdroj_ceny": zdroj_ceny,
        "zmena_pct": round((konecna - B) / B * 100, 2) if konecna is not None else "",
        "typy_hodnot": ",".join(typy), "odkaz": f"https://www.hlidacstatu.cz/Detail/{s['idv']}",
    })

with open(os.path.join(cil, f"kohorta_{ROK}.csv"), "w", newline="", encoding="utf-8-sig") as fh:
    w = csv.DictWriter(fh, fieldnames=list(radky[0].keys()), delimiter=";")
    w.writeheader()
    w.writerows(radky)
with open(os.path.join(cil, f"dodatky_{ROK}.csv"), "w", newline="", encoding="utf-8-sig") as fh:
    w = csv.writer(fh, delimiter=";")
    w.writerow(["ids_smlouvy", "ids_dodatku", "idv_dodatku", "vazba", "datum", "hodnota", "typ_hodnoty", "predmet"])
    w.writerows(radky_dod)

# ---------- souhrn na obrazovku ----------
n = len(radky)
sd = [r for r in radky if r["ma_dodatek"]]
sc = [r for r in radky if r["zmena_pct"] != ""]
print(f"\nSmluv v kohortě: {n}")
print(f"  s aspoň jedním dodatkem (jakákoli cesta): {len(sd)} = {len(sd)/n*100:.1f} %")
print(f"    navázaný záznam: {sum(1 for r in radky if r['n_dod_navazanych'])}"
      f" | odhadnutý: {sum(1 for r in radky if r['n_dod_odhadnutych'] and not r['n_dod_navazanych'])}"
      f" | jen přílohou: {sum(1 for r in radky if r['n_dod_prilohou'] and not r['n_dod_navazanych'] and not r['n_dod_odhadnutych'])}")
print(f"  více verzí záznamu, ale žádný rozpoznaný dodatek: {sum(r['vice_verzi_bez_dodatku'] for r in radky)}"
      f" | z toho pozdější verze s novou přílohou (možný nepojmenovaný dodatek): {sum(r['mozny_dodatek_prilohou'] for r in radky)}")
print(f"  změna ceny zjistitelná z metadat: {len(sc)} = {len(sc)/max(len(sd),1)*100:.1f} % smluv s dodatkem")
nzr = [r for r in radky if r["n_navazujicich_zakazek"]]
print(f"  smluv s možnou navazující zakázkou stejnému dodavateli (do 18 měsíců, podobný předmět): {len(nzr)}"
      f" = {len(nzr)/n*100:.1f} % | z toho bez jakéhokoli dodatku: {sum(1 for r in nzr if not r['ma_dodatek'])}")
print("  zdroj ceny:", Counter(r["zdroj_ceny"] for r in radky if r["ma_dodatek"]))
print("  typy hodnot u samostatných dodatků:", Counter(t for r in radky for t in r["typy_hodnot"].split(",") if t))
