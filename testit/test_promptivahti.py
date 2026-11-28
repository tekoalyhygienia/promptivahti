#!/usr/bin/env python3
"""Promptivahdin testit. Aja: python3 testit/test_promptivahti.py"""

import json
import os
import subprocess
import sys
import tempfile
import unittest

HOOK = os.path.join(os.path.dirname(__file__), "..", "claude-code", "promptivahti.py")
TAPAUKSET = os.path.join(os.path.dirname(__file__), "tapaukset.json")


def ketju(viesteja, tekstit=None):
    """Tekee väliaikaisen transkriptin, jossa on annettu määrä käyttäjän viestejä.

    Jos tekstit on annettu, viestit kiertävät niitä. Muuten viestit ovat "viesti N".
    """
    f = tempfile.NamedTemporaryFile("w", suffix=".jsonl", delete=False)
    for i in range(viesteja):
        sisalto = tekstit[i % len(tekstit)] if tekstit else f"viesti {i}"
        f.write(json.dumps({"type": "user", "message": {"role": "user", "content": sisalto}}) + "\n")
        f.write(json.dumps({"type": "assistant", "message": {"role": "assistant", "content": [{"type": "text", "text": "vastaus"}]}}) + "\n")
    f.close()
    return f.name


class Promptivahti(unittest.TestCase):
    def setUp(self):
        self.tila = tempfile.mkdtemp()
        self.n = 0

    def aja(self, prompti, viesteja=2, session=None, tekstit=None):
        self.n += 1
        syote = {
            "hook_event_name": "UserPromptSubmit",
            "session_id": session or f"testi-{self.id()}-{self.n}",
            "transcript_path": ketju(viesteja, tekstit),
            "cwd": "/tmp",
            "prompt": prompti,
        }
        env = dict(os.environ, TMPDIR=self.tila)
        p = subprocess.run([sys.executable, HOOK], input=json.dumps(syote),
                           capture_output=True, text=True, env=env, timeout=10)
        self.assertEqual(p.returncode, 0, p.stderr)
        return json.loads(p.stdout) if p.stdout.strip() else {}

    def estetty(self, prompti, **kw):
        tulos = self.aja(prompti, **kw)
        self.assertEqual(tulos.get("decision"), "block", f"Piti estää: {prompti!r}")
        return tulos["reason"]

    def lapi(self, prompti, **kw):
        tulos = self.aja(prompti, **kw)
        self.assertNotEqual(tulos.get("decision"), "block",
                            f"Piti päästää läpi: {prompti!r} -> {tulos.get('reason')}")
        return tulos

    # --- Huonot promptit ---
    def test_liian_lyhyt(self):
        self.assertIn("lyhyt", self.estetty("auta"))
        self.estetty("selitä koodi")

    def test_ei_toimi(self):
        self.assertIn("virheilmoitus", self.estetty("ei toimi"))
        self.estetty("se ei vieläkään toimi")

    def test_viittaus_pitkassa_ketjussa(self):
        syy = self.estetty("korjaa tuo", viesteja=25)
        self.assertIn("25", syy)
        self.estetty("fix it", viesteja=25)

    def test_kirjoitus_ilman_tietoja(self):
        syy = self.estetty("kirjoita teksti tekoälyn energiankulutuksesta")
        self.assertIn("kenelle", syy)
        self.estetty("tee blogiteksti ilmastosta")

    # --- Hyvät promptit ---
    def test_hyvat(self):
        for p in [
            "Lisää funktioon laske_co2() tiedostossa laskuri.py tarkistus, ettei Wh ole negatiivinen.",
            "Kirjoita LinkedIn-postaus ympäristötietoisille asiantuntijoille, noin 120 sanaa, "
            "aiheena miksi 20. viesti maksaa enemmän kuin ensimmäinen.",
            "mikä on CSRD?",
            "Selitä lyhyesti, miten kontekstin kasvu lisää energiankulutusta.",
            "aja testit ja korjaa epäonnistuvat",
        ]:
            self.lapi(p)

    def test_kuittaukset_lyhyessa_ketjussa(self):
        for p in ["jatka", "kyllä", "ok", "korjaa tuo"]:
            self.lapi(p, viesteja=3)

    def test_jatka_pitkassa_ketjussa_menee_lapi(self):
        self.lapi("jatka", viesteja=25)

    def test_virhe_jossa_kohde_menee_lapi(self):
        self.lapi("ei toimi: `TypeError: undefined is not a function` rivillä 42")

    # --- Ohitukset ---
    def test_ohitusmerkki(self):
        self.lapi("-- auta")

    def test_komennot(self):
        self.lapi("/compact")
        self.lapi("/help")

    def test_uudelleenlahetys_ohittaa(self):
        self.estetty("auta", session="sama")
        self.lapi("auta", session="sama")
        self.estetty("auta", session="sama")  # ohitus kuluu yhteen käyttöön

    def test_pois_paalta(self):
        os.environ["PROMPTIVAHTI"] = "off"
        try:
            self.lapi("auta")
        finally:
            del os.environ["PROMPTIVAHTI"]

    # --- Muistutus ketjun pituudesta ---
    def test_pitkan_ketjun_muistutus_kerran(self):
        t = self.lapi("Lisää README.md:hen asennusohje.", viesteja=31, session="pitka")
        self.assertIn("/compact", t.get("systemMessage", ""))
        t = self.lapi("Lisää README.md:hen asennusohje.", viesteja=32, session="pitka")
        self.assertNotIn("systemMessage", t)

    def test_muistutus_15_viestin_kohdalla(self):
        t = self.lapi("Lisää README.md:hen asennusohje.", viesteja=15)
        self.assertIn("/compact", t.get("systemMessage", ""))
        self.assertNotIn("systemMessage", self.lapi("Lisää README.md:hen asennusohje.", viesteja=14))

    # --- Aiheen vaihtuminen ---
    LASKURI = [
        "Lisää laskuriin kenttä sähköverkon päästökertoimelle.",
        "Päästökertoimen oletusarvo pitää olla Yhdysvaltain sähköverkko.",
        "Laskurin tulos näyttää väärää päästömäärää, tarkista kaava.",
        "Sähköverkon valinnan pitää näkyä myös laskurin tuloksissa.",
    ]

    def test_aihe_vaihtuu_suora_maininta(self):
        t = self.lapi("Toinen asia: miten Cloudflare Pagesin domain liitetään?",
                      viesteja=8, tekstit=self.LASKURI)
        self.assertIn("aihe näyttää vaihtuvan", t.get("systemMessage", ""))

    def test_aihe_vaihtuu_ei_yhteisia_sanoja(self):
        t = self.lapi("Kirjoita LinkedIn-postaus pienyrittäjille työpajan markkinoinnista, noin 120 sanaa.",
                      viesteja=8, tekstit=self.LASKURI)
        self.assertIn("aihe näyttää vaihtuvan", t.get("systemMessage", ""))

    def test_sama_aihe_ei_vinkkia(self):
        t = self.lapi("Laskurin päästökertoimen pyöristys näyttää oudolta, korjaa se kahteen desimaaliin.",
                      viesteja=8, tekstit=self.LASKURI)
        self.assertNotIn("systemMessage", t)

    def test_lyhyt_ketju_ei_vinkkia(self):
        t = self.lapi("Toinen asia: miten Cloudflare Pagesin domain liitetään?",
                      viesteja=3, tekstit=self.LASKURI)
        self.assertNotIn("systemMessage", t)

    def test_aihevinkki_ei_toistu_heti(self):
        p = "Toinen asia: miten Cloudflare Pagesin domain liitetään?"
        self.assertIn("systemMessage", self.lapi(p, viesteja=8, session="aihe", tekstit=self.LASKURI))
        self.assertNotIn("systemMessage", self.lapi(p, viesteja=9, session="aihe", tekstit=self.LASKURI))

    def test_yhteiset_tapaukset(self):
        """Samat esimerkit, jotka selainlaajennuksen testit ajavat (testit/tapaukset.json)."""
        import importlib.util
        spec = importlib.util.spec_from_file_location("promptivahti", HOOK)
        pv = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(pv)
        with open(TAPAUKSET, encoding="utf-8") as f:
            t = json.load(f)
        for tapaus in t["tarkistus"]:
            with self.subTest(prompti=tapaus["prompti"], viesteja=tapaus["viesteja"]):
                tulos = pv.tarkista(tapaus["prompti"], tapaus["viesteja"])
                self.assertEqual(tulos[0] if tulos else None, tapaus["odotus"])
                if tapaus.get("sisaltaa"):
                    self.assertIn(tapaus["sisaltaa"], tulos[1])
        for tapaus in t["aihe"]:
            with self.subTest(aihe=tapaus["prompti"], viesteja=tapaus["viesteja"]):
                self.assertEqual(pv.aihe_vaihtuu(tapaus["prompti"], tapaus["viesteja"],
                                                 t["aiemmat_laskuri"]), tapaus["odotus"])

    def test_rikkinainen_syote_ei_esta(self):
        p = subprocess.run([sys.executable, HOOK], input="ei jsonia",
                           capture_output=True, text=True)
        self.assertEqual(p.returncode, 0)
        self.assertEqual(p.stdout, "")


if __name__ == "__main__":
    unittest.main(verbosity=2)
