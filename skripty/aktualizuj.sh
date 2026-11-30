#!/usr/bin/env bash
# Po dalším kusu sběru: přepočítat kohortu, přestavět stránku i lokální aplikaci a uložit commit.
# Odeslání na GitHub (git push) je záměrně zvlášť – až po kontrole toho, co odchází.
# Použití (z kořene repa):  bash skripty/aktualizuj.sh
KOREN="$(cd "$(dirname "$0")/.." && pwd)"
cd "$KOREN" || exit 1
# data/rs_api2 = plný sběr (první, neúplný v data/rs_api nepoužívat) · data/rs_api3 = doplňkový sběr
# data/rs_verze = starší verze záznamů z registru (registr_verze.py): původní cena tam, kde ji město po dodatku přepsalo
MEST=$(ls data/rs_api2 | grep -c 'jsonl.gz$')
DOPLNENO=$(ls data/rs_api3 2>/dev/null | grep -c 'jsonl.gz$')
python -I skripty/rs_kohorta.py data/rs_api2,data/rs_api3,data/rs_verze data/obce.csv data/cr_api 2022-2026 1000000 --obor-od-hlidace | sed -n '3,6p'
# kontrola úplnosti proti exportům registru; výsledek jde i na stránku (data/cr_api/uplnost.json)
python -I skripty/uplnost_api.py | sed -n '1,5p'
# Monitor MF (stavby a opravy na obyvatele) pro nápovědu na stránce; potřebuje místní BI-CHECK, bez něj se přeskočí
python -I skripty/monitor_stavby.py > /dev/null 2>&1 && echo "Monitor: data/monitor/stavby_2022-2025.json" || echo "Monitor: přeskočeno (BI-CHECK není k dispozici)"
python -I skripty/web_build.py --kohorta=data/cr_api/kohorta_2022-2026.csv | head -1
git add docs/index.html docs/data.js skripty README.md
if git diff --cached --quiet; then
  echo "beze změny – není co ukládat"
else
  git commit -q -m "Data: sběr přes API Hlídače státu, hotových měst $MEST z 388, doplněných $DOPLNENO ($(date '+%-d. %-m. %Y'))

Co-Authored-By: Claude Sonnet 5.5 <noreply@anthropic.com>"
  git log --oneline | head -1
fi
