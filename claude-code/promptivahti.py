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

# --- Säännöt tiedostosta ----------------------------------------------------
# Sanastot, lausekkeet, rajat ja vinkit ovat tiedostossa saannot.json, jota
# myös selainlaajennus lukee. Näin versiot eivät ajaudu erilleen.

SAANNOT_POLKU = os.path.join(os.path.dirname(os.path.abspath(__file__)), "saannot.json")
try:
    with open(SAANNOT_POLKU, encoding="utf-8") as _f:
        S = json.load(_f)
except (OSError, ValueError):  # Ilman sääntöjä vahti päästää kaiken läpi.
    sys.exit(0)

RAJAT = S["rajat"]
VINKIT = S["vinkit"]


def _lauseke(nimi):
    return re.compile(S["lausekkeet"][nimi], re.I)


def _sanasto(nimi):
    return set(S["sanastot"][nimi])


# --- Asetukset (voi muuttaa ympäristömuuttujilla) ---------------------------

OHITUS = os.environ.get("PROMPTIVAHTI_OHITUS", "--")
# Montako omaa viestiä ketjussa, ennen kuin se lasketaan pitkäksi.
PITKA_KETJU = int(os.environ.get("PROMPTIVAHTI_PITKA_KETJU", RAJAT["pitka_ketju"]))
# Missä kohdissa näytetään (estämätön) muistutus ketjun pituudesta.
MUISTUTUKSET = tuple(RAJAT["muistutukset"])
# Monennestako omasta viestistä alkaen vahti ehdottaa uutta keskustelua,
# kun aihe näyttää vaihtuvan.
AIHE_KETJU = int(os.environ.get("PROMPTIVAHTI_AIHE_KETJU", RAJAT["aihe_ketju"]))
# Montako viimeisintä omaa viestiä aihevertailuun otetaan.
AIHE_IKKUNA = RAJAT["aihe_ikkuna"]
# Kuinka kauan (s) saman promptin uudelleenlähetys ohittaa vahdin.
UUSINTA_AIKA = 15 * 60
TILA_KANSIO = os.path.join(tempfile.gettempdir(), "promptivahti")

# --- Sanastot ja lausekkeet -------------------------------------------------

KUITTAUKSET = _sanasto("kuittaukset")
VIITTAUS_VERBIT = _sanasto("viittaus_verbit")
VIITTAUS_PRONOMINIT = _sanasto("viittaus_pronominit")
TAYTESANAT = _sanasto("taytesanat")
YLEISSANAT = _sanasto("yleissanat")

VIRHE = _lauseke("virhe")
KIRJOITUS_VERBIT = _lauseke("kirjoitus_verbit")
KIRJOITUS_KOHTEET = _lauseke("kirjoitus_kohteet")
KIRJOITUS_ALOITUS = _lauseke("kirjoitus_aloitus")
YLEISO = _lauseke("yleiso")
PITUUS = _lauseke("pituus")
MUOTO = _lauseke("muoto")
# Merkit siitä, että pyynnöllä on konkreettinen kohde.
KOHDE = _lauseke("kohde")
# Suorat merkit aiheen vaihdosta viestin alussa.
AIHE_VAIHTUU = _lauseke("aihe_vaihtuu")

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
    kohde = (bool(KOHDE.search(teksti)) or "\n" in teksti
             or len(teksti) > RAJAT["kohde_merkkeja"])

    if not ws or norm in KUITTAUKSET and not pitka:
        return None

    jaljelle = [w for w in ws if w not in VIITTAUS_VERBIT
                and w not in VIITTAUS_PRONOMINIT and w not in TAYTESANAT]
    viittaus = not jaljelle and any(w in VIITTAUS_PRONOMINIT for w in ws)

    # 1. Virheilmoitus ilman virhettä: "ei toimi"
    if len(ws) <= RAJAT["virhe_sanoja"] and VIRHE.search(teksti) and not kohde:
        return ("virhe", VINKIT["virhe"])

    # 2. Pelkkä viittaus ("korjaa tuo"), kun ketju on pitkä
    if pitka and len(ws) <= RAJAT["viittaus_sanoja"] and not kohde:
        if viittaus or (not jaljelle and len(ws) <= RAJAT["lyhyt_sanoja"]):
            return ("viittaus", VINKIT["viittaus"]
                    .replace("{viesteja}", str(viesteja)).replace("{teksti}", teksti))
        if norm in KUITTAUKSET:
            return None

    # 3. Kirjoitustehtävä ilman yleisöä, pituutta tai muotoa
    kirjoitus = KIRJOITUS_VERBIT.search(teksti) or (
        KIRJOITUS_ALOITUS.search(teksti) and KIRJOITUS_KOHTEET.search(teksti))
    if kirjoitus and len(ws) <= RAJAT["kirjoitus_sanoja"]:
        puuttuu = []
        if not YLEISO.search(teksti):
            puuttuu.append(VINKIT["kirjoitus_puuttuu"]["yleiso"])
        if not PITUUS.search(teksti):
            puuttuu.append(VINKIT["kirjoitus_puuttuu"]["pituus"])
        if not MUOTO.search(teksti):
            puuttuu.append(VINKIT["kirjoitus_puuttuu"]["muoto"])
        if len(puuttuu) >= 2:
            if len(puuttuu) == 3:
                lista = f"{puuttuu[0]}, {puuttuu[1]} ja {puuttuu[2]}"
            else:
                lista = f"{puuttuu[0]} ja {puuttuu[1]}"
            return ("kirjoitus", VINKIT["kirjoitus"].replace("{lista}", lista))

    # 4. Hyvin lyhyt pyyntö ilman kohdetta. Lyhyessä ketjussa "korjaa tuo"
    # viittaa edelliseen vastaukseen ja on siksi selvä.
    if (len(ws) <= RAJAT["lyhyt_sanoja"] and not kohde and norm not in KUITTAUKSET
            and not viittaus):
        return ("lyhyt", VINKIT["lyhyt"])

    return None


def aihesanat(teksti):
    """Sisältösanojen alut (5 merkkiä), jotta taivutusmuodot osuvat yhteen."""
    alku = RAJAT["aihe_sanan_alku"]
    return {w[:alku] for w in sanat(teksti)
            if len(w) >= RAJAT["aihe_sanan_pituus"] and w not in YLEISSANAT
            and not w.isdigit()}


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
    if len(uudet) < RAJAT["aihe_uusia_sanoja"] or len(aiemmat) < RAJAT["aihe_aiempia_viesteja"]:
        return False
    vanhat = set()
    for v in aiemmat:
        vanhat |= aihesanat(v)
    return not (uudet & vanhat)


def aihevinkki(prompti, viesteja, aiemmat, tila):
    """Estämätön ehdotus uudesta keskustelusta, enintään kerran aihe_vali viestin välein."""
    if not aihe_vaihtuu(prompti, viesteja, aiemmat):
        return None
    edellinen = tila.get("aihevinkki")
    if edellinen is not None and viesteja - edellinen < RAJAT["aihe_vali"]:
        return None
    tila["aihevinkki"] = viesteja
    return VINKIT["claude_code"]["aihe"]


def muistutus(viesteja, tila):
    """Estämätön muistutus ketjun pituudesta, kerran kutakin rajaa kohden."""
    naytetyt = set(tila.get("muistutukset", []))
    ylitetyt = {raja for raja in MUISTUTUKSET if viesteja >= raja}
    if ylitetyt - naytetyt:
        # Kaikki ohitetut rajat merkitään näytetyiksi, jotta muistutus tulee kerran.
        tila["muistutukset"] = sorted(naytetyt | ylitetyt)
        return VINKIT["claude_code"]["muistutus"].replace("{viesteja}", str(viesteja))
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
        syy = (f"Promptivahti: {vinkki}\n"
               + VINKIT["claude_code"]["ohitus"].replace("{ohitus}", OHITUS))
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
