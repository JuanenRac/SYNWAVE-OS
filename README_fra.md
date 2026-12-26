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
  <b>Français</b> |
  <a href="README_ita.md">Italiano</a> |
  <a href="README_jpn.md">日本語</a> |
  <a href="README_zho.md">简体中文</a> |
  <a href="README_por.md">Português</a>
</p>

**L'image Linux du module de calcul, avec ses services, ses mises à jour et sa récupération.**

<p align="center">
  <img src="https://img.shields.io/badge/License-GPL%203.0--or--later-D90429.svg" alt="GPL-3.0-or-later">
  <img src="https://img.shields.io/badge/Language-Linux-5E656E.svg" alt="Language: Linux">
  <img src="https://img.shields.io/badge/Version-0.0.8-D90429.svg" alt="Version: 0.0.8">
  <img src="https://img.shields.io/badge/Maturity-scaffolding-0B0B0D.svg" alt="Maturity: scaffolding">
</p>

---

**État réel:** Ce dépôt en est à ses débuts. Seul ce qui est indiqué ci-dessous est implémenté, et rien n'a fonctionné sur du matériel SYNWAVE réel.

---

## 📋 En un coup d'œil

| | |
|---|---|
| Version | `0.0.8` |
| Maturité | Phase initiale |
| Technologies | Linux, systemd, Python |
| Cible | Module de calcul |
| Licence | GPL-3.0-or-later |
| Tests | 106 (`unittest`) |

## 📡 De quoi il s'agit

L'image Linux du module de calcul, avec ses services, ses mises à jour et sa récupération.

SYNWAVE est un projet d'émetteur-excitateur numérique FM (87-108 MHz) et DAB (174-230 MHz) avec une sortie RF bas niveau pour amplificateurs externes. Ce sont des objectifs de conception, non des mesures.

## 🧩 Architecture

<p align="center">
  <img src="images/architecture.svg" alt="Architecture" width="100%">
</p>

Elle installe les services des autres dépôts. La distribution de base est Debian.

### Agent de mise à jour

L'installateur (`tools/install_cm5.py`) met en place l'agent de mise à jour de SYNWAVE-SERVER (`systemd/synwave-update.service`, `.path`, `config/update-agent.env`), prêt à installer des versions signées. Le serveur n'en accepte aucune tant qu'un administrateur n'a pas activé la mise à jour dans Studio (envoi ou GitHub) ; `manage_cm5.py updates off` empêche l'agent d'installer, y compris après les mises à niveau, et `updates on` l'annule. Non essayé sur une vraie machine.

### Installation sur un module de calcul

`tools/install_cm5.py` installe des paquets signés de SYNWAVE-SERVER et de SYNWAVE-STUDIO sur une machine Linux arm64 qui peut aussi faire tourner d'autres logiciels. Il lui faut Node.js 22.13 ou plus récent avec npm à côté, openssl, Python 3 et systemd. Par défaut, `/usr/bin/node`. Si le Node.js du système est plus ancien et sert à d'autres logiciels, décompressez Node.js 22 pour arm64 dans un dossier à part (par exemple `/opt/node22`) et ajoutez `--node /opt/node22/bin/node` : les unités installées désignent ce programme, celui du système n'est pas modifié et une mise à niveau sans l'option le conserve.

```bash
python3 tools/install_cm5.py --packages <folder> --public-host <name> --public-key <64 hex digits>          # plan only
sudo python3 tools/install_cm5.py --packages <folder> --public-host <name> --public-key <64 hex digits> --apply
```

- Il n'écrit que dans `/opt/synwave`, `/etc/synwave`, `/var/lib/synwave-update` et les unités `synwave-*`. Il ne crée aucun utilisateur (chaque service utilise `DynamicUser`) et ne touche pas au pare-feu.
- Ports : le serveur sur `127.0.0.1:8470`, Studio en HTTPS sur `8471` (`--https-port`). Les ports connus pour appartenir à un autre logiciel de la même machine sont refusés.
- Rien n'est démarré sans `--start` (serveur) ou `--https` (serveur et HTTPS). HTTPS n'écoute que sur la machine locale tant que `--https-bind` ne donne pas l'adresse de la machine.
- Les réglages et le certificat existants sont conservés lors d'une mise à niveau ; `--https-bind` et `--https-port`, s'ils sont indiqués, remplacent l'adresse et le port de `web.env`. Sans `--tls-cert` ni `--tls-key`, un certificat autosigné est créé, dont le navigateur avertit.
- Il définit `SYNWAVE_DATA_DIR=/var/lib/synwave/data` (état, utilisateurs et leur clé). À la première installation, il crée sur la machine un jeton d'administrateur aléatoire : `/etc/synwave/security.json` garde son SHA-256 et `/etc/synwave/first-admin-token` (root seulement) le jeton, qui n'est jamais affiché. Connectez-vous avec lui dans Studio, créez les utilisateurs, puis supprimez ce fichier. systemd remet au serveur une copie du fichier de sécurité (`systemd/synwave-server.service.d/security.conf`).
- `SYNWAVE_TRUST_PROXY=1` n'est posé qu'avec `--https`.
- Il faut se connecter pour lire la moindre donnée : sans jeton, le serveur ne répond qu'à `/api/health` et `/api/info` (nom, version, état du service).
- Les mises à jour restent désactivées.

`tools/synwave_web.mjs` (unité `synwave-web.service`, réglages `config/web.env`) sert le Studio construit en HTTPS et transmet `/api` et `/ws` au serveur. Le proxy écarte ce qu'un client envoie au sujet de son adresse et pose lui-même `X-Forwarded-For`. Le serveur ne le croit qu'avec `SYNWAVE_TRUST_PROXY=1`, pour compter les échecs de connexion par client. L'installateur n'a pas été exécuté sur une machine réelle.

## 🔧 Ce qui existe aujourd'hui

Une unité de service pour le serveur avec sa configuration, les unités de l'agent de mise à jour (désactivé par défaut), un installateur pour un module de calcul et un petit serveur HTTPS pour Studio, avec des tests. Rien n'a été essayé sur une machine réelle. L'installateur peut vérifier les paquets, revenir à la version précédente, désinstaller et utiliser son propre Node.js, et ses étapes sont répétées dans GitHub Actions, qui n'est pas une machine réelle.

Il contient aussi un pilote Linux pour le FPGA de signal par PCIe (`tools/kernel/`, sans aucun appel qui arme ou rétablit le son) et un outil qui charge une image FPGA signée et se contente d'afficher un plan sans `--apply` (`tools/fpga_load.py`). Le pilote n'est essayé que contre un FPGA simulé (émulé) dans une machine virtuelle et compilé pour arm64 ; les valeurs de registres du dépôt sont des exemples inventés. Rien n'a été essayé sur un module de calcul ni sur un FPGA.

Un rapport de diagnostic en lecture seule, sans mot de passe ni clé, peut être produit sur la machine (`tools/diagnose_cm5.py`).

L'agent de mise à jour est installé prêt, et la mise à jour elle-même reste désactivée jusqu'à ce qu'un administrateur l'active dans Studio ; `manage_cm5.py updates off|on` la bloque ou l'autorise sur la machine. Un administrateur peut aussi redémarrer le serveur depuis Studio (activé sur une machine installée, désactivable) et activer ou désactiver le service de l'analyseur RF (une nouvelle installation le laisse désactivé).

La commande qui met à jour un module de calcul prend l'installateur dans le paquet signé de la dernière version publiée et le vérifie avant de l'exécuter.

## 📊 État du projet

| Élément | État |
|---|---|
| Structure, tests et CI | 🟡 |
| Fonctions | 🟡 |
| Validation sur matériel réel | 🔴 |

🟡 commencé, 💡 prévu, 🔴 non fait.

## 📂 Structure du dépôt

```text
SYNWAVE-OS/
├── .github/
│       # Flux de travail et modèles
├── config/
│       # Configuration
├── docs/
│       # Documentation et sources des figures
├── images/
│       # Bannière, icône et figures
├── systemd/
│       # Unités de service
├── tests/
│       # Tests
├── tools/
│       # Outils et validateur du dépôt
├── README.md, README_deu.md, README_fra.md, README_ita.md
│   README_jpn.md, README_por.md, README_spa.md, README_zho.md
│       # Ce document en huit langues
├── CODE_OF_CONDUCT.md, CONTRIBUTING.md, SECURITY.md
│   SUPPORT.md
│       # Contribution, conduite, sécurité et assistance
├── .gitattributes, .gitignore
│       # Réglages Git
├── build-test.bat, build-test.sh, build.bat, build.sh
│   test.bat, test.sh
│       # Lanceurs de compilation, test et exécution
├── CHANGELOG.md
│       # Historique des changements
├── LICENSE
│       # Texte de la licence
└── synwave.project.json
        # Manifeste du projet
```

<p align="center">
  <img src="images/repository-structure.svg" alt="Structure du dépôt" width="100%">
</p>

## 🚀 Prise en main

Vérifiez le dépôt, puis compilez et testez. Les compilations s'exécutent aussi sur GitHub Actions.

```bash
python tools/synwave_ci_validate.py
python -m compileall -q tools tests
python -m unittest discover -s tests -v
```

## 🛡️ Sécurité

Rien n'émet par défaut. L'armement est distinct de la configuration, l'inhibition RF matérielle indépendante a le dernier mot, et une valeur périmée ou absente est inconnue, jamais valide. Émettre exige une autorisation dans la plupart des pays.

## 🔗 Dépôts liés

**SYNWAVE** est composé de dépôts indépendants. Chacun a sa version, ses tests et son README ; voici toute la famille :

* **[SYNWAVE-CORE](https://github.com/JuanenRac/SYNWAVE-CORE)** - Le modèle commun de SYNWAVE : les contrats et définitions sur lesquels reposent les autres dépôts.
* **[SYNWAVE-DOCS](https://github.com/JuanenRac/SYNWAVE-DOCS)** - La documentation publique de SYNWAVE et les outils qui dessinent la marque et écrivent les README de tous les dépôts.
* **[SYNWAVE-SERVER](https://github.com/JuanenRac/SYNWAVE-SERVER)** - Le serveur de SYNWAVE : le point unique auquel les clients s'adressent pour l'API, l'état et l'orchestration.
* **[SYNWAVE-STUDIO](https://github.com/JuanenRac/SYNWAVE-STUDIO)** - L'application web pour configurer et exploiter SYNWAVE depuis un ordinateur.
* **[SYNWAVE-HMI](https://github.com/JuanenRac/SYNWAVE-HMI)** - La console locale de l'équipement, sur un écran tactile ESP32-P4.
* **[SYNWAVE-ANDROID](https://github.com/JuanenRac/SYNWAVE-ANDROID)** - L'application Android pour superviser et piloter SYNWAVE depuis un téléphone ou une tablette.
* **[SYNWAVE-IOS](https://github.com/JuanenRac/SYNWAVE-IOS)** - L'application iPhone pour superviser et piloter SYNWAVE, portage de l'application Android.
* **[SYNWAVE-WATCH-ANDROID](https://github.com/JuanenRac/SYNWAVE-WATCH-ANDROID)** - L'application Wear OS pour les alertes et un bref résumé de l'état au poignet.
* **[SYNWAVE-MEDIA](https://github.com/JuanenRac/SYNWAVE-MEDIA)** - Acquisition des médias : sources, tampons, rééchantillonnage et métadonnées avant l'encodage.
* **[SYNWAVE-ENCODER](https://github.com/JuanenRac/SYNWAVE-ENCODER)** - Les moteurs d'encodage de SYNWAVE, développés par le projet.
* **[SYNWAVE-MUX](https://github.com/JuanenRac/SYNWAVE-MUX)** - Multiplexage selon la norme de diffusion, pour la FM et le DAB.
* **[SYNWAVE-BROADCAST](https://github.com/JuanenRac/SYNWAVE-BROADCAST)** - Planification et coordination des services diffusés : profils, continuité et bascule.
* **[SYNWAVE-CONTROL](https://github.com/JuanenRac/SYNWAVE-CONTROL)** - La frontière entre les services et le matériel : abstraction, pilotes et supervision.
* **[SYNWAVE-FPGA](https://github.com/JuanenRac/SYNWAVE-FPGA)** - La conception FPGA : la partie temps réel du trajet du signal et ses protections matérielles.
* **[SYNWAVE-RF](https://github.com/JuanenRac/SYNWAVE-RF)** - Contrôle RF : profils, autorisation d'émettre, données d'étalonnage et télémétrie.
* **[SYNWAVE-RF-ANALYZER](https://github.com/JuanenRac/SYNWAVE-RF-ANALYZER)** - Acquisition et mesure sur un échantillon couplé du signal de sortie.
* **[SYNWAVE-HARDWARE](https://github.com/JuanenRac/SYNWAVE-HARDWARE)** - Les fichiers de conception de la carte porteuse : convertisseurs, horloges, RF bas niveau et verrouillage.
* **[SYNWAVE-PA](https://github.com/JuanenRac/SYNWAVE-PA)** - La conception d'étages de puissance FM et DAB séparés, avec filtres et refroidissement.
* **[SYNWAVE-POWER](https://github.com/JuanenRac/SYNWAVE-POWER)** - La conception des alimentations, de la distribution continue, des protections et de l'ordre de mise sous tension.
* **[SYNWAVE-FIRMWARE](https://github.com/JuanenRac/SYNWAVE-FIRMWARE)** - Le micrologiciel des contrôleurs des modules : étages de puissance, alimentations et superviseur auxiliaire.
* **SYNWAVE-OS** (ce dépôt) - L'image Linux du module de calcul, avec ses services, ses mises à jour et sa récupération.
* **[SYNWAVE-INFRA](https://github.com/JuanenRac/SYNWAVE-INFRA)** - Livraison : empaquetage, signature, listes de composants, déploiement et retour arrière.
* **[SYNWAVE-TOOLS](https://github.com/JuanenRac/SYNWAVE-TOOLS)** - Outils de développement : validateurs, diagnostic, analyse de journaux et aides de laboratoire.
* **[SYNWAVE-TEST](https://github.com/JuanenRac/SYNWAVE-TEST)** - Simulateurs, vecteurs de conformité et bancs d'essai pour tout l'écosystème.
* **[SYNWAVE-SDK](https://github.com/JuanenRac/SYNWAVE-SDK)** - Bibliothèques clientes pour les programmes qui utilisent l'API publique de SYNWAVE.
* **[SYNWAVE-UPDATER](https://github.com/JuanenRac/SYNWAVE-UPDATER)** - Trouve, installe et met à jour les dépôts SYNWAVE sur un ordinateur, un projet à la fois, en ligne de commande ou dans une fenêtre en huit langues.

## 👤 Auteur

**JuanenRac (Electro Hobby 3D)** · electrohobby3d@gmail.com

## 📄 Licence

Voir [LICENSE](LICENSE) (GPL-3.0-or-later).
