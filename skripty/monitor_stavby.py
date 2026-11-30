# -*- coding: utf-8 -*-
"""Kolik peněz město protočí ve stavbách a opravách (Monitor MF) – a jak k tomu sedí dodatky stavebních smluv.

Proč (30. 11. 2026): Kopřivnice má v analýze dodatků víc smluv s dodatkem a víc velkých procentních nárůstů než
        průměr měst. Otázka zní, jestli jen víc staví a opravuje (víc zakázek = víc dodatků), a kolik peněz dodatky
        znamenají vůči tomu, co město do staveb dává.
Zdroje: BI-CHECK (`../../bi-check`): Monitor státní pokladny – položka 6121 Budovy, haly a stavby (`monitor:investice_6121`),
        položka 5171 Opravy a udržování (`monitor:opravy_5171`), výdaje celkem; ČSÚ – obyvatelé k 1. 1.
        Dodatky: `data/cr_api/kohorta_2022-2026.csv` (smlouvy podepsané 2022–2025, změna ceny z polí registru).
Srovnání: sídla obcí s rozšířenou působností (205, bez Prahy), průměr let 2022–2025 (jeden rok s velkou stavbou
        by srovnání rozhodil). Částky z Monitoru jsou skutečnost rozpočtu obce, u investic většinou s DPH;
        ceny smluv jsou bez DPH. Poměr „dodatky / stavební výdaje“ je proto orientační, ale stejně zkreslený u všech měst.
Vstup:  python -I skripty/monitor_stavby.py [IČO města = 00298077]
Výstup: tabulka na obrazovku a data/monitor/stavby_2022-2025.json po IČO (čte ho web_build.py pro nápovědu na stránce)
"""
import csv
import json
import statistics as st
import sys
from collections import defaultdict
from pathlib import Path

sys.stdout.reconfigure(encoding="utf-8")
KOREN = Path(__file__).resolve().parent.parent
BICHECK = KOREN.parent.parent / "bi-check"
sys.path.insert(0, str(BICHECK))
from bicheck import db  # noqa: E402

ICO = sys.argv[1] if len(sys.argv) > 1 else "00298077"
ROKY = ["2022", "2023", "2024", "2025"]
UKAZ = {"inv": "monitor:investice_6121", "opr": "monitor:opravy_5171", "vyd": "monitor:vydaje_celkem", "obyv": "csu:obyvatel_1_1"}

con = db.connect(jen_cteni=True)
mesta = {r["id"]: dict(r) for r in con.execute(
    "SELECT id, nazev, ico, kraj_id FROM uzemi WHERE typ = 'obec' AND sidlo_orp = 1 AND kod <> '554782'")}
hod = defaultdict(dict)                      # (uzemi, ukazatel) -> {rok: hodnota}
for r in con.execute(f"SELECT ukazatel_id, uzemi_id, obdobi, hodnota FROM v_hodnota WHERE ukazatel_id IN ({','.join('?' * len(UKAZ))}) "
                     f"AND obdobi IN ({','.join('?' * len(ROKY))})", [*UKAZ.values(), *ROKY]):
    if r["uzemi_id"] in mesta:
        hod[(r["uzemi_id"], r["ukazatel_id"])][r["obdobi"]] = r["hodnota"]

# dodatky: součet původních cen a korunová změna smluv podepsaných 2022–2025, po IČO města
with open(KOREN / "data/cr_api/kohorta_2022-2026.csv", encoding="utf-8-sig", newline="") as f:
    K = [r for r in csv.DictReader(f, delimiter=";") if "2022" <= r["datum"][:4] <= "2025"]
smlouvy = defaultdict(lambda: {"n": 0, "b": 0.0, "kc": 0.0, "b_znamo": 0.0})
for r in K:
    s = smlouvy[r["mesto_ico"].zfill(8)]
    s["n"] += 1
    s["b"] += float(r["cena_puvodni"])
    if r["zmena_pct"] != "":                  # jen smlouvy se známou konečnou cenou
        s["b_znamo"] += float(r["cena_puvodni"])
        s["kc"] += float(r["cena_puvodni"]) * float(r["zmena_pct"]) / 100

radky = []
for uid, m in mesta.items():
    v = {k: hod.get((uid, u), {}) for k, u in UKAZ.items()}
    if not all(len(v[k]) == len(ROKY) for k in UKAZ):
        continue                             # jen města s úplnou řadou
    obyv = st.mean(v["obyv"].values())
    inv, opr, vyd = (sum(v[k].values()) / len(ROKY) for k in ("inv", "opr", "vyd"))
    s = smlouvy.get((m["ico"] or "").zfill(8), {"n": 0, "b": 0.0, "kc": 0.0, "b_znamo": 0.0})
    radky.append({"id": uid, "mesto": m["nazev"], "kraj": m["kraj_id"], "obyv": obyv,
                  "inv": inv / obyv, "opr": opr / obyv, "spolu": (inv + opr) / obyv, "podil": 100 * (inv + opr) / vyd,
                  "smluv_rocne": s["n"] / len(ROKY), "smlouvy_k_vydajum": 100 * s["b"] / len(ROKY) / (inv + opr),
                  "dodatky_k_vydajum": 100 * s["kc"] / len(ROKY) / (inv + opr)})
ja = next(r for r in radky if (mesta[r["id"]]["ico"] or "").zfill(8) == ICO)
SKUPINY = [("sídla ORP (bez Prahy)", lambda r: True),
           (f"města {round(ja['obyv'] * 0.7 / 1000)}–{round(ja['obyv'] * 1.4 / 1000)} tis. obyvatel", lambda r: 0.7 * ja["obyv"] <= r["obyv"] <= 1.4 * ja["obyv"]),
           ("stejný kraj", lambda r: r["kraj"] == ja["kraj"])]
METRIKY = [("inv", "Stavby – pol. 6121, Kč na obyvatele a rok", 0), ("opr", "Opravy – pol. 5171, Kč na obyvatele a rok", 0),
           ("spolu", "Stavby + opravy, Kč na obyvatele a rok", 0), ("podil", "Stavby + opravy, % výdajů celkem", 1),
           ("smlouvy_k_vydajum", "Stavební smlouvy od 1 mil. (původní cena) k výdajům 6121+5171, %", 0),
           ("dodatky_k_vydajum", "Změna ceny dodatky k výdajům 6121+5171, %", 1)]


def cz(x, d):
    return f"{x:,.{d}f}".replace(",", " ").replace(".", ",")


print(f"{ja['mesto']}: průměr let {ROKY[0]}–{ROKY[-1]}, {cz(ja['obyv'], 0)} obyvatel; stavebních smluv od 1 mil. Kč ročně {cz(ja['smluv_rocne'], 1)}\n")
print("| Ukazatel | " + ja["mesto"] + " | " + " | ".join(f"medián: {n}" for n, _ in SKUPINY) + " | pořadí mezi sídly ORP (1 = nejvíc) |")
print("|---|---:|" + "---:|" * len(SKUPINY) + "---:|")
for k, nazev, d in METRIKY:
    vse = sorted((r[k] for r in radky), reverse=True)
    med = [cz(st.median([r[k] for r in radky if f(r)]), d) for _, f in SKUPINY]
    print(f"| {nazev} | **{cz(ja[k], d)}** | " + " | ".join(med) + f" | {vse.index(ja[k]) + 1}. z {len(vse)} |")
print("\npočty měst ve skupinách:", ", ".join(f"{n}: {sum(1 for r in radky if f(r))}" for n, f in SKUPINY))
print("\nKopřivnice po letech (mil. Kč):")
for rok in ROKY:
    print(f"  {rok}: stavby 6121 {cz(hod[(ja['id'], UKAZ['inv'])][rok] / 1e6, 1)} | opravy 5171 {cz(hod[(ja['id'], UKAZ['opr'])][rok] / 1e6, 1)} | výdaje celkem {cz(hod[(ja['id'], UKAZ['vyd'])][rok] / 1e6, 1)}")
print("\nZdroj: Monitor státní pokladny (MF ČR), FIN 2-12M, skutečnost k 31. 12.; ČSÚ, obyvatelé k 1. 1.; Hlídač státu (CC BY 4.0) – smlouvy; výpočet BI-CHECK a skript skripty/monitor_stavby.py")

# pro stránku: hodnoty po IČO (Monitor i ČSÚ jsou otevřená data, jmenovité srovnání smí ven)
vystup = KOREN / "data" / "monitor" / f"stavby_{ROKY[0]}-{ROKY[-1]}.json"
vystup.parent.mkdir(parents=True, exist_ok=True)
vystup.write_text(json.dumps({(mesta[r["id"]]["ico"] or "").zfill(8): {
    "mesto": r["mesto"], "obyv": round(r["obyv"]), "inv": round(r["inv"]), "opr": round(r["opr"]), "spolu": round(r["spolu"]),
    "podil": round(r["podil"], 1), "dod": round(r["dodatky_k_vydajum"], 2)} for r in radky if mesta[r["id"]]["ico"]},
    ensure_ascii=False), encoding="utf-8")
print(f"zapsáno {vystup.relative_to(KOREN)}: {len(radky)} měst")
