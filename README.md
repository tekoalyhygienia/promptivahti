# Promptivahti

Promptivahti tarkistaa promptin ennen kuin se lähtee Claudelle. Jos pyyntö on niin epämääräinen, että vastaus todennäköisesti menee ohi, vahti pysäyttää sen ja kertoo yhdellä tai kahdella lauseella, mitä kannattaa lisätä.

- **Ei kuluta tokeneita.** Tarkistus tehdään omalla koneella yksinkertaisilla säännöillä. Vahti ei kutsu tekoälyä eikä ota verkkoyhteyttä. Pysäytetty prompti ei maksa mitään.
- **Ei estä työtä.** Se on varoitus, ei kielto. Voit aina lähettää viestin sellaisenaan.
- **Ei syyllistä.** Vinkki kertoo vain, mitä lisäämällä vastaus osuu kerralla.

Miksi tällä on väliä: jokainen korjauskierros lähettää koko keskustelun uudelleen. Selkeä ensimmäinen pyyntö on helpoin tapa säästää.

## Mitä vahti tarkistaa

| Tilanne | Esimerkki | Vinkki |
|---|---|---|
| Hyvin lyhyt pyyntö ilman kohdetta | `auta`, `selitä koodi` | Kerro, mitä tarkalleen haluat ja mihin se kohdistuu. |
| "Ei toimi" ilman virheilmoitusta | `se ei vieläkään toimi` | Liitä virheilmoitus tai kerro, mitä odotit ja mitä tapahtui. |
| Pelkkä viittaus pitkässä ketjussa (yli 20 viestiä) | `korjaa tuo`, `fix it` | Nimeä kohta: tiedosto, funktio tai lainaus. |
| Kirjoitustehtävästä puuttuu kaksi kolmesta: yleisö, pituus, muoto | `kirjoita teksti ilmastosta` | Kerro, kenelle teksti on ja kuinka pitkä siitä tulee. |

Lyhyet kuittaukset, kuten `jatka`, `kyllä` ja `ok`, menevät aina läpi. Samoin lyhyessä ketjussa `korjaa tuo`, koska silloin on selvää, mihin se viittaa. Vinoviivalla alkavat komennot (`/compact`, `/help`) ohitetaan.

Lisäksi vahti antaa kaksi vinkkiä, jotka eivät estä viestiä:

- **Aihe vaihtuu.** Kun ketjussa on vähintään 5 omaa viestiä ja uusi viesti alkaa esimerkiksi sanoilla "toinen asia" tai "jotain ihan muuta", tai siinä ei ole yhtään yhteistä sisältösanaa viimeisimpien viestien kanssa, vahti ehdottaa uutta istuntoa tai `/clear`-komentoa. Vinkki näytetään enintään kerran 10 viestin välein.
- **Ketju on pitkä.** Vahti muistuttaa kerran, kun ketjussa on 15, 30, 60 ja 100 viestiä, että `/compact` tai uusi istunto säästää.

Aiheen tunnistus on karkea, ja siksi se on pelkkä vinkki eikä pysäytys.

## Ohitus

Kun vahti pysäyttää viestin, sen alla näkyy alkuperäinen prompti. Lähetä viesti silti jommallakummalla tavalla:

1. **Lähetä sama viesti uudelleen.** Hae se nuolinäppäimellä ↑ ja paina Enter. Sama viesti menee läpi 15 minuutin sisällä.
2. **Aloita viesti merkeillä `--`**, esimerkiksi `-- auta`.

Huutomerkki `!` ei käy ohitusmerkiksi, koska Claude Codessa se avaa komentotilan.

## Asennus Claude Codeen

Tarvitset Python 3:n (`python3 --version`). Muita riippuvuuksia ei ole.

### Vaihtoehto 1: plugin (suositus)

Lisää tämä repositorio plugin-markkinapaikaksi ja asenna vahti:

```bash
claude plugin marketplace add tekoalyhygienia/promptivahti
```

```bash
claude plugin install promptivahti@tekoalyhygienia
```

Saman voi tehdä Claude Coden sisällä komennoilla `/plugin marketplace add tekoalyhygienia/promptivahti` ja `/plugin install promptivahti@tekoalyhygienia`. Vahti on käytössä seuraavasta istunnosta alkaen. Päivitykset: `claude plugin marketplace update tekoalyhygienia`.

Jos haluat vain kokeilla yhden istunnon ajan, kloonaa repositorio ja käynnistä Claude Code näin:

```bash
claude --plugin-dir polku/promptivahti/claude-code
```

### Vaihtoehto 2: settings.json

Kloonaa repositorio ja lisää tiedostoon `~/.claude/settings.json` (kaikki projektit) tai projektin `.claude/settings.json`:

```json
{
  "hooks": {
    "UserPromptSubmit": [
      {
        "hooks": [
          {
            "type": "command",
            "command": "python3 /polku/promptivahti/claude-code/promptivahti.py",
            "timeout": 5
          }
        ]
      }
    ]
  }
}
```

### Poisto ja tauko

- Pois käytöstä hetkeksi: käynnistä Claude Code ympäristömuuttujalla `PROMPTIVAHTI=off`.
- Poisto: `claude plugin uninstall promptivahti`, tai poista hook-rivi `settings.json`-tiedostosta.

## Säädöt

Ympäristömuuttujat:

| Muuttuja | Oletus | Merkitys |
|---|---|---|
| `PROMPTIVAHTI` | päällä | `off` kytkee vahdin pois. |
| `PROMPTIVAHTI_OHITUS` | `--` | Ohitusmerkki viestin alussa. |
| `PROMPTIVAHTI_PITKA_KETJU` | `20` | Monestako omasta viestistä alkaen "korjaa tuo" pysäytetään. |
| `PROMPTIVAHTI_AIHE_KETJU` | `5` | Monestako omasta viestistä alkaen aiheen vaihtumista seurataan. |

Sanastot, säännöt, rajat ja vinkkien tekstit ovat tiedostossa `claude-code/saannot.json`. Niitä voi täydentää suoraan. Aja testit muutoksen jälkeen.

## Testit

```bash
python3 testit/test_promptivahti.py
```

Testit ajavat hookin oikeana prosessina hyvillä ja huonoilla esimerkkiprompteilla. Lisäksi ne ajavat esimerkkitapaukset tiedostosta `testit/tapaukset.json`. Lisäksi se on testattu Claude Coden versiolla 2.1.330 `--plugin-dir`-valitsimella: heikko prompti pysähtyi 83 millisekunnissa ilman yhtään mallikutsua.

## Miten se toimii

Vahti on Claude Coden `UserPromptSubmit`-hook. Claude Code ajaa sen jokaisen lähetetyn promptin kohdalla ennen kuin mitään lähtee mallille. Hook saa promptin ja keskusteluhistorian polun. Historiasta se laskee omien viestien määrän ja vertaa uuden viestin sanoja kymmenen viimeisimmän oman viestin sanoihin. Vertailu tehdään muistissa, eikä viestejä tallenneta minnekään. Pysäytys palautetaan muodossa `{"decision": "block", "reason": "…"}`, jolloin Claude Code näyttää syyn käyttäjälle eikä lähetä promptia mallille. Jos vahdissa tapahtuu virhe, se päästää promptin läpi.

Vahti tallentaa väliaikaiskansioon (`$TMPDIR/promptivahti/`) vain viimeksi pysäytetyn promptin tiivisteen ja näytetyt muistutukset. Itse promptia se ei tallenna.

## Rajoitukset

- Säännöt ovat karkeita, ja ne on tehty ensisijaisesti suomelle. Osa englanninkielisistä ilmauksista tunnistetaan. Vahti voi pysäyttää hyvän promptin tai päästää huonon läpi. Siksi ohitus on aina yhden painalluksen päässä.
- Kirjoitustehtävän yleisön tunnistus nojaa osin sanan päätteeseen (-lle, -ille), joten se on suuntaa antava.
- Toimii vain Claude Codessa. claude.ai:n selain- ja sovellusversiota vahti ei tue.

## Tiedostot

```
promptivahti/
├── .claude-plugin/marketplace.json   markkinapaikan kuvaus
├── claude-code/                      itse plugin
│   ├── .claude-plugin/plugin.json
│   ├── hooks/hooks.json
│   ├── promptivahti.py               hook
│   └── saannot.json                  sanastot, säännöt ja vinkit
├── testit/
│   ├── test_promptivahti.py
│   └── tapaukset.json                yhteiset esimerkkitapaukset
├── README.md
└── LICENSE                           MIT
```
