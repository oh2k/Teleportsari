# Radiokerho-porttivartijabot

Telegram-botti, joka tarkistaa uudet ryhmäjäsenet radioaiheisilla monivalintakysymyksillä. Kehitetty Kauniaisten radiokerhon Telegram-yhteisöä varten.

## Toimintaperiaate

```
Uusi käyttäjä liittyy
        │
        ▼
Oikeudet rajoitetaan välittömästi
        │
        ▼
Botti lähettää kysymykset yksi kerrallaan (monivalinta)
        │
   ┌────┴────┐
Oikein    Väärin / aikarajaylitys
   │              │
   ▼              ▼
Täydet        Potku +
oikeudet    porttikielto
```

**Oikein vastattu** → jäsenelle palautetaan täydet kirjoitusoikeudet ja ryhmässä näytetään tervetulotoivotus.

**Väärä vastaus tai aikaraja ylittyy** → käyttäjä poistetaan ryhmästä ja saa porttikiellon. Admini voi poistaa kiellon `/unban`-komennolla.

## Rakenne

```
radiokerho-porttibot/
├── bot.py           # Kaikki logiikka
├── requirements.txt
├── .env.example     # Ympäristömuuttujamalli
└── README.md
```

## Vaatimukset

- Python 3.10+
- `python-telegram-bot` 21.x

## Asennus

### 1. Kloonaa repositorio

```bash
git clone https://github.com/sinun-käyttäjä/radiokerho-porttibot.git
cd radiokerho-porttibot
```

### 2. Luo virtuaaliympäristö ja asenna riippuvuudet

```bash
python3 -m venv venv
source venv/bin/activate       # Linux / macOS
# venv\Scripts\activate        # Windows

pip install -r requirements.txt
```

### 3. Luo Telegram-botti

1. Avaa [@BotFather](https://t.me/BotFather) Telegramissa
2. Lähetä `/newbot` ja seuraa ohjeita
3. Kopioi saatu **API-token**

### 4. Aseta ympäristömuuttuja

```bash
export BOT_TOKEN="123456:ABC-DEFsinun-token-tähän"
```

Tai käytä `.env`-tiedostoa (muistathan lisätä sen `.gitignore`-tiedostoon!):

```bash
cp .env.example .env
# muokkaa .env ja lisää token
```

### 5. Lisää botti ryhmään adminiksi

Botti tarvitsee seuraavat admin-oikeudet:

| Oikeus | Miksi tarvitaan |
|---|---|
| **Restrict members** | Rajoittaa uuden jäsenen oikeudet ja palauttaa ne |
| **Ban users** | Porttikielto epäonnistuneille |
| **Delete messages** | Siistii kysymysviestit ryhmästä |

### 6. Käynnistä botti

```bash
BOT_TOKEN="sinun-token" python bot.py
```

## Konfigurointi

Kaikki asetukset ovat `bot.py`:n alussa:

```python
TIMEOUT_MINUTES = 10     # Vastausaika minuutteina
MAX_WRONG_ANSWERS = 0    # 0 = yksikin väärä → ulos, 1 = yksi virhe sallitaan
WELCOME_SIGN = "73 de OH2XYZ"  # Kerhosi kutsumerkki loppuviestiin
```

### Kysymysten muokkaaminen

Kysymykset määritellään `QUESTIONS`-listassa. Jokainen kysymys on Python-sanakirja:

```python
{
    "q": "Kysymysteksti tähän?",
    "options": [
        "Oikea vastaus",     # indeksi 0
        "Väärä vaihtoehto",  # indeksi 1
        "Väärä vaihtoehto",  # indeksi 2
        "Väärä vaihtoehto",  # indeksi 3
    ],
    "correct": 0,  # oikean vastauksen indeksi (0–3)
},
```

> **Huom:** Vastausjärjestys näytetään käyttäjälle aina samassa järjestyksessä kuin se on listassa. Voit sekoittaa järjestyksen käsin eri kysymyksissä niin, että oikea vastaus ei ole aina ensimmäinen vaihtoehto.

## Adminkomennot

Komennot toimivat vain ryhmän omistajille ja admineille:

| Komento | Kuvaus |
|---|---|
| `/unban <user_id>` | Poistaa porttikiellon tietyltä käyttäjältä |
| `/sessions` | Listaa käyttäjät, joiden tarkistus on kesken |

### Mistä löydän käyttäjän user_id:n?

Käyttäjän numeerinen ID näkyy botin lokissa (`bot.py` tulostaa sen porttikieltoa laittaessa). Voit myös käyttää botteja kuten [@userinfobot](https://t.me/userinfobot).

## Pyöritys palvelimella (systemd)

Palvelimella pitkäkestoiseen ajoon voi luoda systemd-yksikön:

```ini
# /etc/systemd/system/radiokerho-bot.service
[Unit]
Description=Radiokerho Telegram Porttivartijabot
After=network.target

[Service]
User=radiobot
WorkingDirectory=/opt/radiokerho-porttibot
Environment=BOT_TOKEN=sinun-token-tähän
ExecStart=/opt/radiokerho-porttibot/venv/bin/python bot.py
Restart=on-failure
RestartSec=10

[Install]
WantedBy=multi-user.target
```

```bash
sudo systemctl daemon-reload
sudo systemctl enable --now radiokerho-bot
sudo journalctl -u radiokerho-bot -f   # seuraa lokia
```

## Tietoturvahuomiot

- Älä koskaan tallenna `BOT_TOKEN`-arvoa suoraan koodiin tai versionhallintaan
- Lisää `.env` tiedostoon `.gitignore`
- Botti tallentaa verifiointisessiot muistiin – uudelleenkäynnistys tyhjentää kesken olevat sessiot (odottavat käyttäjät jäävät rajoitetuiksi, admini voi käydä vapauttamassa heidät manuaalisesti)

## Lisenssi

MIT
