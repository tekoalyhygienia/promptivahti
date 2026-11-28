#!/usr/bin/env python3
"""Promptivahti: Claude Coden UserPromptSubmit-hook.

Tarkistaa promptin paikallisilla säännöillä ennen lähetystä. Ei tee yhtään
tekoälykutsua eikä verkkoyhteyttä, joten vahti ei itse kuluta tokeneita.

Heikko prompti pysäytetään ystävällisellä vinkillä. Käyttäjä voi aina ohittaa
vahdin: lähettämällä saman promptin uudelleen tai aloittamalla sen merkeillä
OHITUS (oletus "--").

Syöte: hookin JSON stdinissä (prompt, session_id, transcript_path ...).
Tuloste: JSON stdoutiin ({"decision": "block", "reason": ...} tai
{"systemMessage": ...}) tai ei mitään, jos prompti on kunnossa.
Virhetilanteessa vahti päästää promptin aina läpi.
"""

import hashlib
import json
import os
import re
import sys
import tempfile
import time

# --- Asetukset (voi muuttaa ympäristömuuttujilla) ---------------------------

OHITUS = os.environ.get("PROMPTIVAHTI_OHITUS", "--")
# Montako omaa viestiä ketjussa, ennen kuin se lasketaan pitkäksi.
PITKA_KETJU = int(os.environ.get("PROMPTIVAHTI_PITKA_KETJU", "20"))
# Missä kohdissa näytetään (estämätön) muistutus ketjun pituudesta.
MUISTUTUKSET = (15, 30, 60, 100)
# Monennestako omasta viestistä alkaen vahti ehdottaa uutta keskustelua,
# kun aihe näyttää vaihtuvan.
AIHE_KETJU = int(os.environ.get("PROMPTIVAHTI_AIHE_KETJU", "5"))
# Montako viimeisintä omaa viestiä aihevertailuun otetaan.
AIHE_IKKUNA = 10
# Kuinka kauan (s) saman promptin uudelleenlähetys ohittaa vahdin.
UUSINTA_AIKA = 15 * 60
TILA_KANSIO = os.path.join(tempfile.gettempdir(), "promptivahti")

# --- Sanastot ---------------------------------------------------------------

# Lyhyet kuittaukset, jotka ovat järkeviä sellaisenaan.
KUITTAUKSET = {
    "jatka", "jatketaan", "jatka vaan", "jatka eteenpäin", "kyllä", "joo",
    "juu", "jep", "ok", "okei", "selvä", "kiitos", "kiitti", "hyvä", "käy",
    "sopii", "ei", "ei kiitos", "tee se", "tee niin", "toteuta", "aja",
    "aja testit", "hyväksyn", "näyttää hyvältä", "lopeta", "seis",
    "continue", "go on", "go ahead", "yes", "no", "thanks", "thank you",
    "proceed", "do it", "lgtm", "ok thanks", "sounds good", "stop",
}

# Verbit ja pronominit, joista syntyy pelkkä viittaus ("korjaa tuo").
VIITTAUS_VERBIT = {
    "korjaa", "muuta", "paranna", "tee", "katso", "tarkista", "selitä",
    "poista", "lisää", "vaihda", "päivitä", "kokeile", "yritä", "toista",
    "uudestaan", "uudelleen", "fix", "change", "improve", "check",
    "explain", "update", "remove", "redo", "retry", "again", "try",
}
VIITTAUS_PRONOMINIT = {
    "tuo", "tämä", "se", "sitä", "tätä", "tuota", "ne", "nuo", "noi",
    "näitä", "niitä", "noita", "siihen", "tähän", "tuohon", "sen", "tän",
    "ton", "this", "that", "it", "these", "those",
}
TAYTESANAT = {
    "vielä", "nyt", "vaan", "vain", "please", "pls", "kiitos", "pliis",
    "vähän", "hieman", "myös", "ja", "just", "heti", "nopeasti", "kanssa",
    "now", "quickly", "too", "also", "and", "the", "kunnolla", "paremmaksi",
    "uudestaan", "uudelleen", "again",
}

VIRHE = re.compile(
    r"\b(ei (vieläkään |enää |taaskaan )?toimi|toimii väärin|ei mene läpi|"
    r"kaatuu|bugaa|hajosi|rikki|doesn'?t work|not working|still broken|"
    r"broken|it fails)\b",
    re.I,
)

KIRJOITUS_VERBIT = re.compile(
    r"^\s*(kirjoita|laadi|luonnostele|muotoile|kirjoittaisitko|"
    r"write|draft|compose)\b",
    re.I,
)
KIRJOITUS_KOHTEET = re.compile(
    r"\b(teksti\w*|postau\w*|julkaisu\w*|sähköpost\w*|artikkel\w*|"
    r"blogi\w*|esittely\w*|kuvau\w*|mainos\w*|tiedote\w*|kirje\w*|"
    r"puhe\w*|uutiskirje\w*|saate\w*)\b",
    re.I,
)
KIRJOITUS_ALOITUS = re.compile(r"^\s*(tee|luo|tuota|create|make)\b", re.I)

YLEISO = re.compile(
    r"(kohdeyleisö|yleisö|lukija|kohderyhm|asiakk|sidosryhm|"
    r"\b\w{3,}(ll|ill)e\b|\bfor\b|\baudience\b|\breaders?\b|"
    r"aloittelij|asiantuntij|päättäj|johdolle|lapsille|nuorille)",
    re.I,
)
PITUUS = re.compile(
    r"(\d+|sanaa|sanan|merkkiä|merkin|lause|kappale|sivu|rivi|"
    r"lyhy|pitkä|pituu|tiivi|ytimek|laaja|words?\b|characters|"
    r"paragraphs?|short|long|brief|concise)",
    re.I,
)
MUOTO = re.compile(
    r"(lista|luettelo|taulukko|ranskalai|otsiko|väliotsik|sähköpost|"
    r"postau|linkedin|instagram|facebook|twiit|tweet|markdown|kirje|"
    r"muistio|essee|artikkel|tiedote|uutiskirje|dia|esitys|"
    r"\bformat|bullet|table|email|e-mail|\bpost\b|memo|essay)",
    re.I,
)

# Merkit siitä, että pyynnöllä on konkreettinen kohde.
KOHDE = re.compile(
    r"(`|```|https?://|\b[\w.-]+\.(py|js|ts|tsx|jsx|md|html|css|json|ya?ml|"
    r"toml|sh|go|rs|java|kt|swift|rb|php|c|h|cpp|sql|txt|csv)\b|"
    r"[\w.-]*/[\w./-]+|\brivi(llä|ltä)? \d+|\bline \d+|\"[^\"]+\"|"
    r"'[^']+'|«[^»]+»|”[^”]+”)",
    re.I,
)

# Suorat merkit aiheen vaihdosta viestin alussa.
AIHE_VAIHTUU = re.compile(
    r"^\s*(toinen asia|toisena asiana|toinen juttu|eri asia|ihan eri|aivan eri|"
    r"sitten jotain (ihan |aivan )?muuta|jotain (ihan |aivan )?muuta|uusi aihe|"
    r"vaihdetaan aihetta|aiheesta toiseen|another (thing|question|topic)|"
    r"different (topic|question)|new topic|unrelated|on another note|"
    r"switching topics?|change of topic)\b",
    re.I,
)

# Yleiset sanat, joita ei lasketa aiheen tunnisteiksi.
YLEISSANAT = {
    "että", "joka", "jotka", "mikä", "mitä", "miten", "miksi", "missä",
    "kanssa", "myös", "vielä", "sitten", "kuin", "koska", "mutta", "tämä",
    "tämän", "tässä", "tuon", "sitä", "niin", "kaikki", "voisitko", "voitko",
    "haluan", "haluaisin", "pitää", "pitäisi", "tarvitsen", "olisi", "ovat",
    "olla", "ollut", "tehdä", "tehdään", "jotain", "jonkin", "lisää",
    "kerro", "katso", "tarkista", "korjaa", "kirjoita", "kiitos", "please",
    "that", "this", "with", "from", "have", "would", "could", "should",
    "what", "which", "about", "there", "their", "these", "those", "make",
    "need", "want", "into", "also", "just", "some", "then", "than", "when",
}

TIIVISTYS = re.compile(r'"isCompactSummary":\s*true|"compact_boundary"')

# --- Apufunktiot ------------------------------------------------------------


def sanat(teksti):
    return re.findall(r"[\wäöåÄÖÅ'-]+", teksti.lower())


def normalisoi(teksti):
    return " ".join(sanat(teksti))


def omat_viestit(transcript_path):
    """Laskee käyttäjän omat viestit ketjussa viimeisimmän tiivistyksen jälkeen.

    Palauttaa (määrä, viimeisimmät viestit). Viestit luetaan vain aihevertailua
    varten tämän ajon muistissa, eikä niitä tallenneta minnekään.
    """
    if not transcript_path or not os.path.isfile(transcript_path):
        return 0, []
    maara = 0
    viimeiset = []
    try:
        with open(transcript_path, encoding="utf-8") as f:
            for rivi in f:
                if TIIVISTYS.search(rivi):
                    maara = 0
                    viimeiset = []
                    continue
                if '"user"' not in rivi:
                    continue
                try:
                    o = json.loads(rivi)
                except ValueError:
                    continue
                if o.get("type") != "user" or o.get("isMeta") or o.get("isSidechain"):
                    continue
                sisalto = (o.get("message") or {}).get("content")
                if isinstance(sisalto, str) and not sisalto.startswith("<"):
                    maara += 1
                    viimeiset = (viimeiset + [sisalto])[-AIHE_IKKUNA:]
    except OSError:
        return 0, []
    return maara, viimeiset


def tila_polku(session_id):
    turvallinen = re.sub(r"[^\w-]", "_", session_id or "tuntematon")
    return os.path.join(TILA_KANSIO, turvallinen + ".json")


def lue_tila(session_id):
    try:
        with open(tila_polku(session_id), encoding="utf-8") as f:
            return json.load(f)
    except (OSError, ValueError):
        return {}


def kirjoita_tila(session_id, tila):
    try:
        os.makedirs(TILA_KANSIO, exist_ok=True)
        with open(tila_polku(session_id), "w", encoding="utf-8") as f:
            json.dump(tila, f)
    except OSError:
        pass


def tiiviste(teksti):
    return hashlib.sha256(normalisoi(teksti).encode("utf-8")).hexdigest()[:16]


# --- Säännöt ----------------------------------------------------------------


def tarkista(prompti, viesteja):
    """Palauttaa (sääntö, vinkki) tai None, jos prompti on kunnossa."""
    teksti = prompti.strip()
    norm = normalisoi(teksti)
    ws = norm.split()
    pitka = viesteja >= PITKA_KETJU
    kohde = bool(KOHDE.search(teksti)) or "\n" in teksti or len(teksti) > 160

    if not ws or norm in KUITTAUKSET and not pitka:
        return None

    jaljelle = [w for w in ws if w not in VIITTAUS_VERBIT
                and w not in VIITTAUS_PRONOMINIT and w not in TAYTESANAT]
    viittaus = not jaljelle and any(w in VIITTAUS_PRONOMINIT for w in ws)

    # 1. Virheilmoitus ilman virhettä: "ei toimi"
    if len(ws) <= 8 and VIRHE.search(teksti) and not kohde:
        return (
            "virhe",
            "Liitä mukaan virheilmoitus tai kerro, mitä odotit ja mitä "
            "tapahtui. Silloin korjaus osuu kerralla oikeaan.",
        )

    # 2. Pelkkä viittaus ("korjaa tuo"), kun ketju on pitkä
    if pitka and len(ws) <= 6 and not kohde:
        if viittaus or (not jaljelle and len(ws) <= 2):
            return (
                "viittaus",
                f"Ketjussa on jo noin {viesteja} viestiä, joten \"{teksti}\" voi "
                "tarkoittaa montaa asiaa. Nimeä kohta, esimerkiksi tiedosto, "
                "funktio tai lainaus, niin malli ei arvaa.",
            )
        if norm in KUITTAUKSET:
            return None

    # 3. Kirjoitustehtävä ilman yleisöä, pituutta tai muotoa
    kirjoitus = KIRJOITUS_VERBIT.search(teksti) or (
        KIRJOITUS_ALOITUS.search(teksti) and KIRJOITUS_KOHTEET.search(teksti))
    if kirjoitus and len(ws) <= 40:
        puuttuu = []
        if not YLEISO.search(teksti):
            puuttuu.append("kenelle teksti on")
        if not PITUUS.search(teksti):
            puuttuu.append("kuinka pitkä")
        if not MUOTO.search(teksti):
            puuttuu.append("missä muodossa")
        if len(puuttuu) >= 2:
            if len(puuttuu) == 3:
                lista = f"{puuttuu[0]}, {puuttuu[1]} ja {puuttuu[2]}"
            else:
                lista = f"{puuttuu[0]} ja {puuttuu[1]}"
            return (
                "kirjoitus",
                f"Kerro vielä, {lista}. Esimerkiksi \"LinkedIn-postaus "
                "kuluttajille, noin 120 sanaa\" säästää korjauskierroksen.",
            )

    # 4. Hyvin lyhyt pyyntö ilman kohdetta. Lyhyessä ketjussa "korjaa tuo"
    # viittaa edelliseen vastaukseen ja on siksi selvä.
    if len(ws) <= 2 and not kohde and norm not in KUITTAUKSET and not viittaus:
        return (
            "lyhyt",
            "Pyyntö on hyvin lyhyt. Lisää, mitä tarkalleen haluat ja mihin "
            "se kohdistuu, niin vastaus osuu kerralla.",
        )

    return None


def aihesanat(teksti):
    """Sisältösanojen alut (5 merkkiä), jotta taivutusmuodot osuvat yhteen."""
    return {w[:5] for w in sanat(teksti)
            if len(w) >= 4 and w not in YLEISSANAT and not w.isdigit()}


def aihe_vaihtuu(prompti, viesteja, aiemmat):
    """Karkea arvio: vaihtuuko aihe pitkässä ketjussa?

    Suora maininta ("toinen asia") riittää. Muuten vaaditaan, ettei uudessa
    viestissä ole yhtään yhteistä sisältösanaa viimeisimpien viestien kanssa.
    """
    if viesteja < AIHE_KETJU:
        return False
    if AIHE_VAIHTUU.search(prompti):
        return True
    uudet = aihesanat(prompti)
    if len(uudet) < 4 or len(aiemmat) < 3:
        return False
    vanhat = set()
    for v in aiemmat:
        vanhat |= aihesanat(v)
    return not (uudet & vanhat)


def aihevinkki(prompti, viesteja, aiemmat, tila):
    """Estämätön ehdotus uudesta keskustelusta, enintään kerran 10 viestin välein."""
    if not aihe_vaihtuu(prompti, viesteja, aiemmat):
        return None
    edellinen = tila.get("aihevinkki")
    if edellinen is not None and viesteja - edellinen < 10:
        return None
    tila["aihevinkki"] = viesteja
    return (
        "Promptivahti: aihe näyttää vaihtuvan. Uusi istunto tai /clear on "
        "kevyempi, koska malli ei lue vanhaa ketjua jokaisella viestillä. "
        "Jos tarvitset aiempaa, pyydä ensin lyhyt yhteenveto ja liitä se mukaan."
    )


def muistutus(viesteja, tila):
    """Estämätön muistutus ketjun pituudesta, kerran kutakin rajaa kohden."""
    naytetyt = set(tila.get("muistutukset", []))
    ylitetyt = {raja for raja in MUISTUTUKSET if viesteja >= raja}
    if ylitetyt - naytetyt:
        # Kaikki ohitetut rajat merkitään näytetyiksi, jotta muistutus tulee kerran.
        tila["muistutukset"] = sorted(naytetyt | ylitetyt)
        return (
            f"Promptivahti: ketjussa on noin {viesteja} viestiä. Jokainen "
            "viesti lähettää koko ketjun uudelleen, joten /compact tai uusi "
            "istunto aiheen vaihtuessa säästää selvästi."
        )
    return None


# --- Pääohjelma -------------------------------------------------------------


def main():
    if os.environ.get("PROMPTIVAHTI", "").lower() in ("off", "pois", "0"):
        return 0
    try:
        syote = json.load(sys.stdin)
    except ValueError:
        return 0

    prompti = syote.get("prompt") or ""
    session_id = syote.get("session_id") or ""
    teksti = prompti.strip()

    # Komennot ja tahallinen ohitus menevät aina läpi.
    if not teksti or teksti.startswith("/"):
        return 0
    if OHITUS and teksti.startswith(OHITUS):
        return 0

    tila = lue_tila(session_id)
    viesteja, aiemmat = omat_viestit(syote.get("transcript_path"))

    # Sama prompti uudelleen pian eston jälkeen: käyttäjä haluaa sen sellaisenaan.
    edellinen = tila.get("estetty") or {}
    if (edellinen.get("tiiviste") == tiiviste(teksti)
            and time.time() - edellinen.get("aika", 0) < UUSINTA_AIKA):
        tila.pop("estetty", None)
        kirjoita_tila(session_id, tila)
        return 0

    tulos = tarkista(teksti, viesteja)
    if tulos:
        _, vinkki = tulos
        tila["estetty"] = {"tiiviste": tiiviste(teksti), "aika": time.time()}
        kirjoita_tila(session_id, tila)
        syy = (
            f"Promptivahti: {vinkki}\n"
            f"(Haluatko lähettää sen silti? Hae viesti nuolella ↑ ja lähetä "
            f"uudelleen, tai aloita se merkeillä {OHITUS}.)"
        )
        print(json.dumps({"decision": "block", "reason": syy}, ensure_ascii=False))
        return 0

    viesti = aihevinkki(teksti, viesteja, aiemmat, tila) or muistutus(viesteja, tila)
    if viesti:
        kirjoita_tila(session_id, tila)
        print(json.dumps({"systemMessage": viesti}, ensure_ascii=False))
    return 0


if __name__ == "__main__":
    try:
        sys.exit(main())
    except Exception:  # Vahti ei koskaan saa estää työtä omalla virheellään.
        sys.exit(0)
