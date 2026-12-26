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
  <b>Deutsch</b> |
  <a href="README_fra.md">Français</a> |
  <a href="README_ita.md">Italiano</a> |
  <a href="README_jpn.md">日本語</a> |
  <a href="README_zho.md">简体中文</a> |
  <a href="README_por.md">Português</a>
</p>

**Das Linux-Abbild des Rechenmoduls mit Diensten, Aktualisierung und Wiederherstellung.**

<p align="center">
  <img src="https://img.shields.io/badge/License-GPL%203.0--or--later-D90429.svg" alt="GPL-3.0-or-later">
  <img src="https://img.shields.io/badge/Language-Linux-5E656E.svg" alt="Language: Linux">
  <img src="https://img.shields.io/badge/Version-0.0.8-D90429.svg" alt="Version: 0.0.8">
  <img src="https://img.shields.io/badge/Maturity-scaffolding-0B0B0D.svg" alt="Maturity: scaffolding">
</p>

---

**Ehrlicher Stand:** Dieses Repository ist in einer frühen Phase. Umgesetzt ist nur, was unten aufgeführt ist, und nichts lief auf echter SYNWAVE-Hardware.

---

## 📋 Auf einen Blick

| | |
|---|---|
| Version | `0.0.8` |
| Reifegrad | Frühe Phase |
| Technik | Linux, systemd, Python |
| Ziel | Rechenmodul |
| Lizenz | GPL-3.0-or-later |
| Tests | 106 (`unittest`) |

## 📡 Worum es geht

Das Linux-Abbild des Rechenmoduls mit Diensten, Aktualisierung und Wiederherstellung.

SYNWAVE ist ein Projekt für einen digitalen FM- (87-108 MHz) und DAB-Sender und -Steuersender (174-230 MHz) mit HF-Kleinsignalausgang für externe Verstärker. Es sind Entwurfsziele, keine Messwerte.

## 🧩 Architektur

<p align="center">
  <img src="images/architecture.svg" alt="Architektur" width="100%">
</p>

Es installiert die Dienste der anderen Repositorys. Die Basisdistribution ist Debian.

### Update-Agent

Das Installationsprogramm (`tools/install_cm5.py`) richtet den Update-Agenten von SYNWAVE-SERVER (`systemd/synwave-update.service`, `.path`, `config/update-agent.env`) ein, bereit für signierte Versionen. Der Server nimmt keine an, bis ein Administrator das Aktualisieren in Studio einschaltet (Hochladen oder GitHub); `manage_cm5.py updates off` verhindert, dass der Agent installiert, auch über Upgrades hinweg, und `updates on` hebt das auf. Auf keiner echten Maschine erprobt.

### Installation auf einem Rechenmodul

`tools/install_cm5.py` installiert signierte Pakete von SYNWAVE-SERVER und SYNWAVE-STUDIO auf einem Linux-arm64-Rechner, auf dem auch andere Software laufen kann. Benötigt werden Node.js 22.13 oder neuer mit npm daneben, openssl, Python 3 und systemd. Standard ist `/usr/bin/node`. Ist das Node.js des Systems älter und wird von anderer Software genutzt, Node.js 22 für arm64 in einen eigenen Ordner entpacken (zum Beispiel `/opt/node22`) und `--node /opt/node22/bin/node` angeben: die installierten Units nennen dieses Programm, das des Systems bleibt unverändert, und ein Upgrade ohne die Option behält es bei.

```bash
python3 tools/install_cm5.py --packages <folder> --public-host <name> --public-key <64 hex digits>          # plan only
sudo python3 tools/install_cm5.py --packages <folder> --public-host <name> --public-key <64 hex digits> --apply
```

- Geschrieben wird nur nach `/opt/synwave`, `/etc/synwave`, `/var/lib/synwave-update` und in die Units `synwave-*`. Es wird kein Benutzer angelegt (jeder Dienst nutzt `DynamicUser`) und die Firewall bleibt unangetastet.
- Ports: der Server auf `127.0.0.1:8470`, Studio über HTTPS auf `8471` (`--https-port`). Ports, die bekanntermaßen anderer Software derselben Maschine gehören, werden abgelehnt.
- Ohne `--start` (Server) oder `--https` (Server und HTTPS) wird nichts gestartet. HTTPS lauscht nur auf dem eigenen Rechner, bis `--https-bind` die Adresse der Maschine nennt.
- Bei einem Upgrade bleiben Einstellungen und Zertifikat erhalten; `--https-bind` und `--https-port` ersetzen, falls angegeben, Adresse und Port in `web.env`. Ohne `--tls-cert` und `--tls-key` wird ein selbstsigniertes Zertifikat erzeugt, vor dem der Browser warnt.
- Er setzt `SYNWAVE_DATA_DIR=/var/lib/synwave/data` (Zustand, Benutzer und ihr Schlüssel). Bei der ersten Installation erzeugt er auf der Maschine ein zufälliges Administrator-Token: `/etc/synwave/security.json` speichert dessen SHA-256 und `/etc/synwave/first-admin-token` (nur root) das Token, das nie ausgegeben wird. Damit im Studio anmelden, die Benutzer anlegen und die Datei dann löschen. systemd übergibt dem Server eine Kopie der Sicherheitsdatei (`systemd/synwave-server.service.d/security.conf`).
- `SYNWAVE_TRUST_PROXY=1` wird nur mit `--https` gesetzt.
- Um Daten zu lesen, ist eine Anmeldung nötig: Ohne Token beantwortet der Server nur `/api/health` und `/api/info` (Name, Version, Zustand des Dienstes).
- Updates bleiben abgeschaltet.

`tools/synwave_web.mjs` (Unit `synwave-web.service`, Einstellungen `config/web.env`) liefert das gebaute Studio über HTTPS aus und reicht `/api` und `/ws` an den Server weiter. Der Proxy verwirft, was ein Client über seine Adresse sendet, und setzt `X-Forwarded-For` selbst. Der Server glaubt ihm nur mit `SYNWAVE_TRUST_PROXY=1`, damit fehlgeschlagene Anmeldungen je Client gezählt werden. Der Installer wurde nicht auf einer echten Maschine ausgeführt.

## 🔧 Was heute vorhanden ist

Eine Service-Unit für den Server samt Konfiguration, die Units des Update-Agenten (standardmäßig aus), ein Installer für ein Rechenmodul und ein kleiner HTTPS-Server für Studio, mit Tests. Nichts davon wurde auf einer echten Maschine erprobt. Das Installationsprogramm kann Pakete prüfen, zur vorherigen Version zurückkehren, deinstallieren und ein eigenes Node.js verwenden; seine Schritte werden in GitHub Actions geprobt, was keine echte Maschine ist.

Hinzu kommen ein Linux-Treiber für das Signal-FPGA über PCIe (`tools/kernel/`, ohne einen Aufruf, der scharfschaltet oder die Stummschaltung aufhebt) und ein Werkzeug, das ein signiertes FPGA-Image lädt und ohne `--apply` nur einen Plan ausgibt (`tools/fpga_load.py`). Der Treiber wird nur gegen ein simuliertes (emuliertes) FPGA in einer virtuellen Maschine erprobt und für arm64 übersetzt; die Registerwerte im Repository sind erfundene Beispiele. Auf einem Rechenmodul oder einem FPGA wurde nichts erprobt.

Auf der Maschine lässt sich ein Diagnosebericht ohne Passwörter und Schlüssel erstellen, der nur liest (`tools/diagnose_cm5.py`).

Der Update-Agent wird betriebsbereit installiert, das Aktualisieren selbst bleibt aus, bis ein Administrator es in Studio einschaltet; `manage_cm5.py updates off|on` sperrt oder erlaubt es auf der Maschine. Ein Administrator kann außerdem den Server aus Studio neu starten (auf einer installierten Maschine an, abschaltbar) und den Dienst des HF-Analysators ein- oder ausschalten (eine neue Installation lässt ihn aus).

Der Befehl, der ein Rechenmodul aktualisiert, nimmt das Installationsprogramm aus dem signierten Paket der neuesten Version und prüft es, bevor er es ausführt.

## 📊 Projektstatus

| Punkt | Stand |
|---|---|
| Struktur, Tests und CI | 🟡 |
| Funktionen | 🟡 |
| Prüfung auf echter Hardware | 🔴 |

🟡 begonnen, 💡 geplant, 🔴 nicht erfolgt.

## 📂 Aufbau des Repositorys

```text
SYNWAVE-OS/
├── .github/
│       # Workflows und Vorlagen
├── config/
│       # Konfiguration
├── docs/
│       # Dokumentation und Grafikquellen
├── images/
│       # Banner, Symbol und Grafiken
├── systemd/
│       # Service-Units
├── tests/
│       # Tests
├── tools/
│       # Werkzeuge und Prüfskript
├── README.md, README_deu.md, README_fra.md, README_ita.md
│   README_jpn.md, README_por.md, README_spa.md, README_zho.md
│       # Dieses Dokument in acht Sprachen
├── CODE_OF_CONDUCT.md, CONTRIBUTING.md, SECURITY.md
│   SUPPORT.md
│       # Mitarbeit, Verhalten, Sicherheit und Support
├── .gitattributes, .gitignore
│       # Git-Einstellungen
├── build-test.bat, build-test.sh, build.bat, build.sh
│   test.bat, test.sh
│       # Startskripte für Bauen, Testen und Ausführen
├── CHANGELOG.md
│       # Änderungsverlauf
├── LICENSE
│       # Lizenztext
└── synwave.project.json
        # Projektmanifest
```

<p align="center">
  <img src="images/repository-structure.svg" alt="Aufbau des Repositorys" width="100%">
</p>

## 🚀 Erste Schritte

Prüfen Sie das Repository, dann bauen und testen Sie es. Builds laufen auch in GitHub Actions.

```bash
python tools/synwave_ci_validate.py
python -m compileall -q tools tests
python -m unittest discover -s tests -v
```

## 🛡️ Sicherheit

Standardmäßig wird nichts gesendet. Scharfschalten ist vom Konfigurieren getrennt, die unabhängige Hardware-HF-Sperre hat das letzte Wort, und ein veralteter oder fehlender Wert ist unbekannt, nie gültig. Senden erfordert in den meisten Ländern eine Lizenz.

## 🔗 Verwandte Repositorys

**SYNWAVE** besteht aus unabhängigen Repositorys. Jedes hat seine eigene Version, eigene Tests und ein eigenes README; das ist die ganze Familie:

* **[SYNWAVE-CORE](https://github.com/JuanenRac/SYNWAVE-CORE)** - Das gemeinsame Modell von SYNWAVE: die Verträge und Definitionen, auf denen die anderen Repositorys aufbauen.
* **[SYNWAVE-DOCS](https://github.com/JuanenRac/SYNWAVE-DOCS)** - Die öffentliche Dokumentation von SYNWAVE und die Werkzeuge, die die Marke zeichnen und die README-Dateien aller Repositorys schreiben.
* **[SYNWAVE-SERVER](https://github.com/JuanenRac/SYNWAVE-SERVER)** - Der Server von SYNWAVE: der einzige Ansprechpunkt der Clients für API, Zustand und Orchestrierung.
* **[SYNWAVE-STUDIO](https://github.com/JuanenRac/SYNWAVE-STUDIO)** - Die Webanwendung, um SYNWAVE von einem Computer aus zu konfigurieren und zu bedienen.
* **[SYNWAVE-HMI](https://github.com/JuanenRac/SYNWAVE-HMI)** - Die lokale Bedienkonsole des Geräts auf einem ESP32-P4-Touchdisplay.
* **[SYNWAVE-ANDROID](https://github.com/JuanenRac/SYNWAVE-ANDROID)** - Die Android-App, um SYNWAVE vom Telefon oder Tablet aus zu überwachen und zu steuern.
* **[SYNWAVE-IOS](https://github.com/JuanenRac/SYNWAVE-IOS)** - Die iPhone-App, um SYNWAVE zu überwachen und zu steuern, eine Portierung der Android-App.
* **[SYNWAVE-WATCH-ANDROID](https://github.com/JuanenRac/SYNWAVE-WATCH-ANDROID)** - Die Wear-OS-App für Warnungen und eine kurze Statusübersicht am Handgelenk.
* **[SYNWAVE-MEDIA](https://github.com/JuanenRac/SYNWAVE-MEDIA)** - Medieneingang: Quellen, Puffer, Resampling und Metadaten vor der Codierung.
* **[SYNWAVE-ENCODER](https://github.com/JuanenRac/SYNWAVE-ENCODER)** - Die projekteigenen Codierungs-Engines von SYNWAVE.
* **[SYNWAVE-MUX](https://github.com/JuanenRac/SYNWAVE-MUX)** - Multiplexing je nach Rundfunkstandard, für FM und DAB.
* **[SYNWAVE-BROADCAST](https://github.com/JuanenRac/SYNWAVE-BROADCAST)** - Planung und Koordination der ausgestrahlten Dienste: Profile, Kontinuität und Ausfallumschaltung.
* **[SYNWAVE-CONTROL](https://github.com/JuanenRac/SYNWAVE-CONTROL)** - Die Grenze zwischen Diensten und Hardware: Abstraktion, Treiber und Überwachung.
* **[SYNWAVE-FPGA](https://github.com/JuanenRac/SYNWAVE-FPGA)** - Das FPGA-Design: der Echtzeitteil des Signalwegs und seine Schutzlogik.
* **[SYNWAVE-RF](https://github.com/JuanenRac/SYNWAVE-RF)** - HF-Steuerung: Profile, Sendefreigabe, Kalibrierdaten und Telemetrie.
* **[SYNWAVE-RF-ANALYZER](https://github.com/JuanenRac/SYNWAVE-RF-ANALYZER)** - Erfassung und Messung an einer ausgekoppelten Probe des Ausgangssignals.
* **[SYNWAVE-HARDWARE](https://github.com/JuanenRac/SYNWAVE-HARDWARE)** - Die Entwurfsdateien der Trägerplatine: Wandler, Takte, HF-Kleinsignal und Verriegelung.
* **[SYNWAVE-PA](https://github.com/JuanenRac/SYNWAVE-PA)** - Der Entwurf getrennter FM- und DAB-Endstufen mit Filtern und Kühlung.
* **[SYNWAVE-POWER](https://github.com/JuanenRac/SYNWAVE-POWER)** - Der Entwurf von Stromversorgung, Gleichstromverteilung, Schutz und Einschaltreihenfolge.
* **[SYNWAVE-FIRMWARE](https://github.com/JuanenRac/SYNWAVE-FIRMWARE)** - Die Firmware der Controller in den Modulen: Endstufenpaletten, Netzteile und Hilfsüberwachung.
* **SYNWAVE-OS** (dieses Repository) - Das Linux-Abbild des Rechenmoduls mit Diensten, Aktualisierung und Wiederherstellung.
* **[SYNWAVE-INFRA](https://github.com/JuanenRac/SYNWAVE-INFRA)** - Auslieferung: Paketierung, Signierung, Komponentenlisten, Bereitstellung und Rücknahme.
* **[SYNWAVE-TOOLS](https://github.com/JuanenRac/SYNWAVE-TOOLS)** - Entwicklerwerkzeuge: Prüfer, Diagnose, Protokollanalyse und Laborhilfen.
* **[SYNWAVE-TEST](https://github.com/JuanenRac/SYNWAVE-TEST)** - Simulatoren, Konformitätsvektoren und Prüfstände für das gesamte Ökosystem.
* **[SYNWAVE-SDK](https://github.com/JuanenRac/SYNWAVE-SDK)** - Client-Bibliotheken für Programme, die die öffentliche API von SYNWAVE nutzen.
* **[SYNWAVE-UPDATER](https://github.com/JuanenRac/SYNWAVE-UPDATER)** - Findet, installiert und aktualisiert die SYNWAVE-Repositorys auf einem Rechner, Projekt für Projekt, per Kommandozeile oder in einem Fenster in acht Sprachen.

## 👤 Autor

**JuanenRac (Electro Hobby 3D)** · electrohobby3d@gmail.com

## 📄 Lizenz

Siehe [LICENSE](LICENSE) (GPL-3.0-or-later).
