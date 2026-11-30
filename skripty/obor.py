# -*- coding: utf-8 -*-
"""Rozpoznání smlouvy o stavebních pracích podle předmětu (registr smluv obor sám neeviduje).

Dvě cesty: data z exportů registru -> kladný slovník RE_STAVBA bez RE_NESTAVBA;
data z API Hlídače státu (obor stavebnictví už určil) -> jen vyloučení toho, co zjevně není dílo (stavba_podle_hlidace).
Záznam, který Hlídač do stavebnictví neřadí (obor=jine), musí projít slovníkem i vyloučením.
"""
import html
import re
import unicodedata


def bezdia(s):
    """Malá písmena bez diakritiky – pro hledání klíčových slov."""
    s = unicodedata.normalize("NFD", html.unescape(s or ""))
    return "".join(c for c in s if unicodedata.category(c) != "Mn").lower()


# ---------- klasifikace předmětu smlouvy (klíčová slova; registr sám obor neeviduje) ----------
RE_STAVBA = re.compile(
    r"rekonstrukc|oprav[ayue]\b|opravy |vystavb|stavebni uprav|stavebni prac|revitalizac|modernizac|zateplen"
    r"|pristavb|nastavb|novostavb|demolic|sanac[ei]|regenerac|vestavb|vybudovan|realizac[ei] stavby|zhotoveni stavby"
    r"|\bstavb[ayu]\b|snizeni energeticke narocnosti|vymen[ay] (oken|stresni|kotl|vytah)|odkanalizovan|chodnik"
    r"|cyklostezk|parkovist|parkovaci|hrist|kanalizac|vodovod|verejne(ho)? osvetleni|komunikac|\bmost[ue]?\b|lavk[ay]\b"
    r"|strech|fasad|sportovni areal|socialni(ch)? zarizeni")
RE_NESTAVBA = re.compile(
    r"projektov|dokumentac|\bpd\b|dozor|\bbozp\b|\bnajem|\bnajmu|pacht|kupni|koupe|darovac|dotac|prispev|bremen"
    r"|sluzebnost|pojist|uver|servis|licenc|software|studi[ei]\b|posud|zameren|geodet|administrac|inzenyrsk"
    r"|uklid|svoz|odpad|zimni udrzb|udrzb[ayu] zelen|bezna udrzb|provozovan|pronaj|vypujc|budouci|prelozk|pripojen"
    r"|dodavk[ayu] (elektr|plyn|tepl|vod)|sdruzen|spoluprac|komunalni(ch)? sluz|prevod|vyporadan|zajisteni financovani"
    r"|dopravni obsluznost|architektonick|soutez o navrh|navrh stavby|sosb|\bvb\b|spolecne(m)? zadavani|prefakturac|projekcni")
# ---------- data z API: obor už určil Hlídač státu, vyřazuje se jen to, co smlouva o stavebních pracích zjevně není ----------
# Do 30. 11. 2026 musel i záznam z API projít kladným slovníkem RE_STAVBA. Vypadlo tím přes pět tisíc smluv, které
# Hlídač do stavebnictví řadí (např. „Předprostor Technického muzea“, holé „Smlouva o dílo“), a kontrola úplnosti
# to neviděla, protože srovnávací seznam z exportů prošel stejným slovníkem. Teď se jen vylučuje.
RE_NENI_STAVBA = re.compile(
    # jiný typ smlouvy než dílo: koupě, dar, nájem, peníze, práva k nemovitosti
    r"\bkupni|\bkoupe\b|\bkoupi\b|\bodkoup|\bprodej[ei]?\b|vykup|darovac|\bdarovan|najemni smlouv|smlouv\w* o (po)?najmu|\bpachtovn|vypujc|zapujc"
    r"|\bpronaj[em]|\buver|pojist|\bvklad|dotacni smlouv|smlouv\w* o (poskytnuti )?(ucelove |individualni )?dotac|poskytnuti (ucelove |individualni )?dotac"
    r"|financni\w* (prispev|dar)|o poskytnuti (prispevku|daru)|\bprispevek\b|\bprispevku\b|bremen|sluzebnost|budouc\w* (kupni|darovac|smlouv)|o budouc|predkupn|smenn[aeou]\w* smlouv|\bsmena\b"
    r"|prevod\w* (vlastnick|vlastnictv|pozemk|bytov|jednot|nemovit|dati|dopravni|infrastruktur)|bezuplatn\w* prevod"
    # spolupráce, služby, provoz
    r"|spoluprac|sdruzeni\b|sdruzen\w* (financnich )?prostredk|(spolecn|centralizovan)\w* zadavani|smlouv\w* o (poskytovani|poskytnuti) sluzeb"
    r"|komunalni(ch)? sluz|dopravni obsluznost|(svoz|sber)\w* odpad|zimni udrzb|udrzb\w* (verejne )?zelen|\buklid|smlouv\w* o pripojeni|licenc|software|provozovan|zajisteni [a-z ]{0,30}provozu"
    r"|sprav\w* a (bezn\w* )?udrzb"          # dlouhodobá služba správce (Ostrava: „Správa a údržba MK, VO, kolektorů“, 385 mil.)
    # přeložky sítí jen jako dohoda s vlastníkem sítě; přeložka stavěná městem je stavba
    r"|o (zajisteni |realizaci |provedeni )?prelozk|zajisteni prelozk|prelozk\w* (cez|distribucni|plynarensk|site elektronickych|zarizeni)|uhrade [a-z ]{0,20}nakladu|pravidelne udrzby|provadeni [a-z ]{0,15}udrzby|casosber|\bprav[ao] stavby"
    r"|ramcov|vyporadan|narovnan|prikazni|mandatni"
    # dotace poskytnutá městem a vklady do firem nejsou dílo, i když v názvu stojí „rekonstrukce“
    r"|dotac\w* z [a-z ]{0,30}rozpoctu|(investicni|neinvesticni)\w* dotac|poskytnuti [a-z ,]{0,70}dotac|priplatk\w* mimo|pravni(ch)? sluz")
# projekt, dozor, studie a podobná příprava – ledaže jde o dodávku projektu i stavby v jedné smlouvě
RE_PRIPRAVA = re.compile(
    r"projektov\w* (dokumentac|prac|priprav|cinnost)|dokumentac\w* (pro|k|stavby)|zpracovani (pd|dokumentace|studie)|\bpd\b|\bdur\b|\bdsp\b|\bdusp\b|\bdpz\b|\bdzs\b|\bpdps\b|projekcni"
    r"|projektova dokumentace|autorsk\w* dozor|technick\w* dozor|\btd[si]\b|\bbozp\b|koordinator|inzenyrsk\w* cinnost|architektonick\w* (studi|soutez|navrh|sluz)"
    r"|\bstudi[ei]\b|\bposud|pruzkum|\bzamereni\b|geodet|administrac\w* (zakaz|projekt|dotac|verejn)|poradenstvi|poradensk\w* (sluz|cinnost)|konzultac|urbanistick|uzemni\w* plan")
# pozor: „DPS“ samo o sobě se nevylučuje – znamená i „dům s pečovatelskou službou“
RE_PROJEKT_I_STAVBA = re.compile(
    r"(dokumentac\w*|\bpd\b|projekt\w*)[^.;]{0,40}?(\ba\b|\+|vcetne|\bvc\.?)[^.;]{0,25}?(realizac|provedeni (stavby|stavebnich)|zhotoveni stavby|stavebni(ch)? prac|vystavb)"
    r"|(realizac\w*|stavebni prac\w*|zhotoveni stavby|vystavb\w*|rekonstrukc\w*)[^.;]{0,60}?(\ba\b|\+|vcetne|\bvc\.?)[^.;]{0,25}?(dokumentac|\bpd\b|projekt)")


# Smlouvy, které Hlídač do stavebnictví neřadí, musí mít stavební slovo – a „komunikace“ nebo „modernizace“ tam
# chytá i služby, IT a vozidla. Platí jen pro ně.
RE_NENI_STAVBA_JINE = re.compile(
    r"softwar|simulacni|model\w* dopravy|vozidl|nabyt[ke]|komunikacni (system|kampan|strategi)|komunikace s verejnost|propagac"
    r"|pristupov\w* bod|cisteni|schudnost|udrzb|\bsluzeb\b|poskytovani")


def stavba_mimo_obor(pn):
    """Záznam, který Hlídač do stavebnictví neřadí: stavební slovo, a žádný z obou důvodů k vyřazení."""
    return bool(RE_STAVBA.search(pn)) and stavba_podle_hlidace(pn) and not RE_NENI_STAVBA_JINE.search(pn.replace("_", " "))


def stavba_podle_hlidace(pn):
    """Záznam z oboru stavebnictví zůstává, dokud z předmětu neplyne, že to není smlouva o stavebních pracích."""
    p = pn.replace("_", " ")                       # podtržítko je pro \b písmeno: „_Kupní smlouva“ by prošla
    return not RE_NENI_STAVBA.search(p) and (not RE_PRIPRAVA.search(p) or bool(RE_PROJEKT_I_STAVBA.search(p)))
