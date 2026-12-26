<!-- =============================================================================
SYNWAVE-OS
Copyright (C) JuanenRac (Electro Hobby 3D) <electrohobby3d@gmail.com>
GPL-3.0-or-later - see LICENSE
============================================================================= -->

<p align="center">
  <img src="images/SYNWAVE_BANNER.svg" alt="SYNWAVE-OS banner" width="100%">
</p>

# SYNWAVE-OS

<p align="center">
  <a href="README.md">English</a> |
  <a href="README_spa.md">Español</a> |
  <a href="README_deu.md">Deutsch</a> |
  <a href="README_fra.md">Français</a> |
  <b>Italiano</b> |
  <a href="README_jpn.md">日本語</a> |
  <a href="README_zho.md">简体中文</a> |
  <a href="README_por.md">Português</a>
</p>

**L'immagine Linux del modulo di calcolo, con servizi, aggiornamenti e ripristino.**

<p align="center">
  <img src="https://img.shields.io/badge/License-GPL%203.0--or--later-D90429.svg" alt="GPL-3.0-or-later">
  <img src="https://img.shields.io/badge/Language-Linux-5E656E.svg" alt="Language: Linux">
  <img src="https://img.shields.io/badge/Version-0.0.8-D90429.svg" alt="Version: 0.0.8">
  <img src="https://img.shields.io/badge/Maturity-scaffolding-0B0B0D.svg" alt="Maturity: scaffolding">
</p>

---

**Stato reale:** Questo repository è in una fase iniziale. È implementato solo quanto elencato sotto e nulla è stato eseguito su hardware SYNWAVE reale.

---

## 📋 In breve

| | |
|---|---|
| Versione | `0.0.8` |
| Maturità | Fase iniziale |
| Tecnologie | Linux, systemd, Python |
| Destinazione | Modulo di calcolo |
| Licenza | GPL-3.0-or-later |
| Test | 106 (`unittest`) |

## 📡 Che cos'è

L'immagine Linux del modulo di calcolo, con servizi, aggiornamenti e ripristino.

SYNWAVE è un progetto di trasmettitore ed eccitatore digitale FM (87-108 MHz) e DAB (174-230 MHz) con uscita RF a basso livello per amplificatori esterni. Sono obiettivi di progetto, non valori misurati.

## 🧩 Architettura

<p align="center">
  <img src="images/architecture.svg" alt="Architettura" width="100%">
</p>

Installa i servizi degli altri repository. La distribuzione di base è Debian.

### Agente di aggiornamento

Il programma di installazione (`tools/install_cm5.py`) mette in posto l'agente di aggiornamento di SYNWAVE-SERVER (`systemd/synwave-update.service`, `.path`, `config/update-agent.env`), pronto a installare versioni firmate. Il server non ne accetta finché un amministratore non accende l'aggiornamento in Studio (caricamento o GitHub); `manage_cm5.py updates off` impedisce all'agente di installare, anche dopo gli aggiornamenti, e `updates on` lo annulla. Non provato su una macchina reale.

### Installazione su un modulo di calcolo

`tools/install_cm5.py` installa i pacchetti firmati di SYNWAVE-SERVER e SYNWAVE-STUDIO su una macchina Linux arm64 che può eseguire anche altro software. Servono Node.js 22.13 o successivo con npm accanto, openssl, Python 3 e systemd. Il predefinito è `/usr/bin/node`. Se il Node.js di sistema è più vecchio ed è usato da altro software, estrai Node.js 22 per arm64 in una cartella propria (per esempio `/opt/node22`) e aggiungi `--node /opt/node22/bin/node`: le unità installate indicano quel programma, quello di sistema non viene modificato e un aggiornamento senza l'opzione lo mantiene.

```bash
python3 tools/install_cm5.py --packages <folder> --public-host <name> --public-key <64 hex digits>          # plan only
sudo python3 tools/install_cm5.py --packages <folder> --public-host <name> --public-key <64 hex digits> --apply
```

- Scrive solo in `/opt/synwave`, `/etc/synwave`, `/var/lib/synwave-update` e nelle unità `synwave-*`. Non crea utenti (ogni servizio usa `DynamicUser`) e non tocca il firewall.
- Porte: il server su `127.0.0.1:8470`, Studio in HTTPS su `8471` (`--https-port`). Le porte note per appartenere ad altro software della stessa macchina vengono rifiutate.
- Nulla viene avviato senza `--start` (server) o `--https` (server e HTTPS). HTTPS ascolta solo sul computer locale finché `--https-bind` non indica l'indirizzo della macchina.
- In un aggiornamento le impostazioni e il certificato esistenti restano; `--https-bind` e `--https-port`, se indicati, sostituiscono indirizzo e porta in `web.env`. Senza `--tls-cert` e `--tls-key` viene creato un certificato autofirmato, di cui il browser avvisa.
- Imposta `SYNWAVE_DATA_DIR=/var/lib/synwave/data` (stato, utenti e la loro chiave). Alla prima installazione crea sulla macchina un token di amministratore casuale: `/etc/synwave/security.json` ne conserva lo SHA-256 e `/etc/synwave/first-admin-token` (solo root) il token, che non viene mai mostrato. Accedi con esso in Studio, crea gli utenti e poi elimina il file. systemd consegna al server una copia del file di sicurezza (`systemd/synwave-server.service.d/security.conf`).
- `SYNWAVE_TRUST_PROXY=1` è impostato solo con `--https`.
- Per leggere qualsiasi dato bisogna accedere: senza token il server risponde solo a `/api/health` e `/api/info` (nome, versione, stato del servizio).
- Gli aggiornamenti restano disattivati.

`tools/synwave_web.mjs` (unità `synwave-web.service`, impostazioni `config/web.env`) serve lo Studio costruito in HTTPS e inoltra `/api` e `/ws` al server. Il proxy scarta ciò che un client invia sul proprio indirizzo e imposta lui `X-Forwarded-For`. Il server gli crede solo con `SYNWAVE_TRUST_PROXY=1`, così gli accessi falliti si contano per ogni client. Il programma di installazione non è stato eseguito su una macchina reale.

## 🔧 Cosa c'è oggi

Un'unità di servizio per il server con la sua configurazione, le unità dell'agente di aggiornamento (disattivato per impostazione predefinita), un programma di installazione per un modulo di calcolo e un piccolo server HTTPS per Studio, con test. Nulla è stato provato su una macchina reale. L'installatore può verificare i pacchetti, tornare alla versione precedente, disinstallare e usare un proprio Node.js, e i suoi passaggi sono provati in GitHub Actions, che non è una macchina reale.

Contiene anche un driver Linux per l'FPGA di segnale via PCIe (`tools/kernel/`, senza alcuna chiamata che armi o tolga il silenziamento) e uno strumento che carica un'immagine FPGA firmata e senza `--apply` stampa soltanto un piano (`tools/fpga_load.py`). Il driver è provato solo contro un'FPGA simulata (emulata) in una macchina virtuale e compilato per arm64; i valori dei registri nel repository sono esempi inventati. Nulla è stato provato su un modulo di calcolo o su un'FPGA.

Sulla macchina si può produrre un rapporto di diagnosi in sola lettura, senza password né chiavi (`tools/diagnose_cm5.py`).

L'agente di aggiornamento viene installato pronto, e l'aggiornamento resta spento finché un amministratore non lo accende in Studio; `manage_cm5.py updates off|on` lo blocca o lo consente sulla macchina. Un amministratore può inoltre riavviare il server da Studio (attivo su una macchina installata, disattivabile) e accendere o spegnere il servizio dell'analizzatore RF (una nuova installazione lo lascia spento).

Il comando che aggiorna un modulo di calcolo prende l'installatore dal pacchetto firmato dell'ultima versione pubblicata e lo verifica prima di eseguirlo.

## 📊 Stato del progetto

| Voce | Stato |
|---|---|
| Struttura, test e CI | 🟡 |
| Funzioni | 🟡 |
| Validazione su hardware reale | 🔴 |

🟡 avviato, 💡 previsto, 🔴 non fatto.

## 📂 Struttura del repository

```text
SYNWAVE-OS/
├── .github/
│       # Flussi di lavoro e modelli
├── config/
│       # Configurazione
├── docs/
│       # Documentazione e sorgenti delle figure
├── images/
│       # Banner, icona e figure
├── systemd/
│       # Unità di servizio
├── tests/
│       # Test
├── tools/
│       # Strumenti e validatore
├── README.md, README_deu.md, README_fra.md, README_ita.md
│   README_jpn.md, README_por.md, README_spa.md, README_zho.md
│       # Questo documento in otto lingue
├── CODE_OF_CONDUCT.md, CONTRIBUTING.md, SECURITY.md
│   SUPPORT.md
│       # Contributi, condotta, sicurezza e supporto
├── .gitattributes, .gitignore
│       # Impostazioni Git
├── build-test.bat, build-test.sh, build.bat, build.sh
│   test.bat, test.sh
│       # Avviatori per compilare, provare ed eseguire
├── CHANGELOG.md
│       # Cronologia delle modifiche
├── LICENSE
│       # Testo della licenza
└── synwave.project.json
        # Manifesto del progetto
```

<p align="center">
  <img src="images/repository-structure.svg" alt="Struttura del repository" width="100%">
</p>

## 🚀 Primi passi

Controllate il repository, poi compilate e provate. Le compilazioni vengono eseguite anche su GitHub Actions.

```bash
python tools/synwave_ci_validate.py
python -m compileall -q tools tests
python -m unittest discover -s tests -v
```

## 🛡️ Sicurezza

Nulla trasmette per impostazione predefinita. Armare è distinto dal configurare, l'inibizione RF hardware indipendente ha l'ultima parola e un dato scaduto o mancante è sconosciuto, mai valido. Trasmettere richiede una licenza nella maggior parte dei paesi.

## 🔗 Repository collegati

**SYNWAVE** è formato da repository indipendenti. Ognuno ha la sua versione, i suoi test e il suo README; questa è l'intera famiglia:

* **[SYNWAVE-CORE](https://github.com/JuanenRac/SYNWAVE-CORE)** - Il modello comune di SYNWAVE: i contratti e le definizioni su cui si basano gli altri repository.
* **[SYNWAVE-DOCS](https://github.com/JuanenRac/SYNWAVE-DOCS)** - La documentazione pubblica di SYNWAVE e gli strumenti che disegnano il marchio e scrivono i README di tutti i repository.
* **[SYNWAVE-SERVER](https://github.com/JuanenRac/SYNWAVE-SERVER)** - Il server di SYNWAVE: il punto unico con cui parlano i client per API, stato e orchestrazione.
* **[SYNWAVE-STUDIO](https://github.com/JuanenRac/SYNWAVE-STUDIO)** - L'applicazione web per configurare e usare SYNWAVE da un computer.
* **[SYNWAVE-HMI](https://github.com/JuanenRac/SYNWAVE-HMI)** - La console locale dell'apparato, su un display touch ESP32-P4.
* **[SYNWAVE-ANDROID](https://github.com/JuanenRac/SYNWAVE-ANDROID)** - L'app Android per supervisionare e controllare SYNWAVE da telefono o tablet.
* **[SYNWAVE-IOS](https://github.com/JuanenRac/SYNWAVE-IOS)** - L'app per iPhone per supervisionare e controllare SYNWAVE, adattamento di quella Android.
* **[SYNWAVE-WATCH-ANDROID](https://github.com/JuanenRac/SYNWAVE-WATCH-ANDROID)** - L'app Wear OS per avvisi e un breve riepilogo dello stato al polso.
* **[SYNWAVE-MEDIA](https://github.com/JuanenRac/SYNWAVE-MEDIA)** - Acquisizione dei contenuti: sorgenti, buffer, ricampionamento e metadati prima della codifica.
* **[SYNWAVE-ENCODER](https://github.com/JuanenRac/SYNWAVE-ENCODER)** - I motori di codifica di SYNWAVE, sviluppati dal progetto.
* **[SYNWAVE-MUX](https://github.com/JuanenRac/SYNWAVE-MUX)** - Multiplazione secondo lo standard di diffusione, per FM e DAB.
* **[SYNWAVE-BROADCAST](https://github.com/JuanenRac/SYNWAVE-BROADCAST)** - Pianificazione e coordinamento dei servizi in onda: profili, continuità e failover.
* **[SYNWAVE-CONTROL](https://github.com/JuanenRac/SYNWAVE-CONTROL)** - Il confine tra i servizi e l'hardware: astrazione, driver e supervisione.
* **[SYNWAVE-FPGA](https://github.com/JuanenRac/SYNWAVE-FPGA)** - Il progetto FPGA: la parte in tempo reale del percorso del segnale e le sue protezioni hardware.
* **[SYNWAVE-RF](https://github.com/JuanenRac/SYNWAVE-RF)** - Controllo RF: profili, permesso di trasmissione, dati di calibrazione e telemetria.
* **[SYNWAVE-RF-ANALYZER](https://github.com/JuanenRac/SYNWAVE-RF-ANALYZER)** - Acquisizione e misura su un campione accoppiato del segnale in uscita.
* **[SYNWAVE-HARDWARE](https://github.com/JuanenRac/SYNWAVE-HARDWARE)** - I file di progetto della scheda carrier: convertitori, clock, RF a basso livello e interblocco.
* **[SYNWAVE-PA](https://github.com/JuanenRac/SYNWAVE-PA)** - Il progetto di stadi di potenza FM e DAB separati, con filtri e raffreddamento.
* **[SYNWAVE-POWER](https://github.com/JuanenRac/SYNWAVE-POWER)** - Il progetto di alimentatori, distribuzione in continua, protezioni e sequenza di accensione.
* **[SYNWAVE-FIRMWARE](https://github.com/JuanenRac/SYNWAVE-FIRMWARE)** - Il firmware dei controllori nei moduli: stadi di potenza, alimentatori e supervisore ausiliario.
* **SYNWAVE-OS** (questo repository) - L'immagine Linux del modulo di calcolo, con servizi, aggiornamenti e ripristino.
* **[SYNWAVE-INFRA](https://github.com/JuanenRac/SYNWAVE-INFRA)** - Distribuzione: pacchetti, firma, elenchi dei componenti, installazione e ripristino.
* **[SYNWAVE-TOOLS](https://github.com/JuanenRac/SYNWAVE-TOOLS)** - Strumenti di sviluppo: validatori, diagnostica, analisi dei log e ausili da laboratorio.
* **[SYNWAVE-TEST](https://github.com/JuanenRac/SYNWAVE-TEST)** - Simulatori, vettori di conformità e banchi di prova per tutto l'ecosistema.
* **[SYNWAVE-SDK](https://github.com/JuanenRac/SYNWAVE-SDK)** - Librerie client per i programmi che usano l'API pubblica di SYNWAVE.
* **[SYNWAVE-UPDATER](https://github.com/JuanenRac/SYNWAVE-UPDATER)** - Trova, installa e aggiorna i repository SYNWAVE su un computer, un progetto alla volta, da riga di comando o da una finestra in otto lingue.

## 👤 Autore

**JuanenRac (Electro Hobby 3D)** · electrohobby3d@gmail.com

## 📄 Licenza

Vedi [LICENSE](LICENSE) (GPL-3.0-or-later).
