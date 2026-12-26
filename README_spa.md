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
  <b>Español</b> |
  <a href="README_deu.md">Deutsch</a> |
  <a href="README_fra.md">Français</a> |
  <a href="README_ita.md">Italiano</a> |
  <a href="README_jpn.md">日本語</a> |
  <a href="README_zho.md">简体中文</a> |
  <a href="README_por.md">Português</a>
</p>

**La imagen Linux del módulo de cómputo, con sus servicios, actualización y recuperación.**

<p align="center">
  <img src="https://img.shields.io/badge/License-GPL%203.0--or--later-D90429.svg" alt="GPL-3.0-or-later">
  <img src="https://img.shields.io/badge/Language-Linux-5E656E.svg" alt="Language: Linux">
  <img src="https://img.shields.io/badge/Version-0.0.8-D90429.svg" alt="Version: 0.0.8">
  <img src="https://img.shields.io/badge/Maturity-scaffolding-0B0B0D.svg" alt="Maturity: scaffolding">
</p>

---

**Estado real:** Este repositorio está en una fase inicial. Solo está implementado lo que se indica abajo y nada se ha probado en hardware real de SYNWAVE.

---

## 📋 De un vistazo

| | |
|---|---|
| Versión | `0.0.8` |
| Madurez | Fase inicial |
| Tecnología | Linux, systemd, Python |
| Destino | Módulo de cómputo |
| Licencia | GPL-3.0-or-later |
| Pruebas | 106 (`unittest`) |

## 📡 Qué es

La imagen Linux del módulo de cómputo, con sus servicios, actualización y recuperación.

SYNWAVE es un proyecto de transmisor y excitador digital FM (87-108 MHz) y DAB (174-230 MHz) con salida RF de bajo nivel para amplificadores externos. Son objetivos de diseño, no cifras medidas.

## 🧩 Arquitectura

<p align="center">
  <img src="images/architecture.svg" alt="Arquitectura" width="100%">
</p>

Instala los servicios de los demás repositorios. La distribución base es Debian.

### Agente de actualización

El instalador (`tools/install_cm5.py`) deja puesto el agente de actualización de SYNWAVE-SERVER (`systemd/synwave-update.service`, `.path`, `config/update-agent.env`), preparado para instalar versiones firmadas. El servidor no acepta ninguna hasta que un administrador enciende la actualización en Studio (subida o GitHub); `manage_cm5.py updates off` impide que el agente instale, también tras las actualizaciones, y `updates on` lo deshace. No se ha probado en una máquina real.

### Instalación en un módulo de cómputo

`tools/install_cm5.py` instala paquetes firmados de SYNWAVE-SERVER y SYNWAVE-STUDIO en una máquina Linux arm64 que puede ejecutar además otro software. Necesita Node.js 22.13 o posterior con npm a su lado, openssl, Python 3 y systemd. Por defecto usa `/usr/bin/node`. Si el Node.js del sistema es más antiguo y lo usa otro software, descomprime Node.js 22 para arm64 en una carpeta propia (por ejemplo `/opt/node22`) y añade `--node /opt/node22/bin/node`: las unidades instaladas nombran ese programa, el del sistema no se toca y una actualización sin la opción lo conserva.

```bash
python3 tools/install_cm5.py --packages <folder> --public-host <name> --public-key <64 hex digits>          # plan only
sudo python3 tools/install_cm5.py --packages <folder> --public-host <name> --public-key <64 hex digits> --apply
```

- Solo escribe en `/opt/synwave`, `/etc/synwave`, `/var/lib/synwave-update` y las unidades `synwave-*`. No crea ningún usuario (cada servicio usa `DynamicUser`) y no toca el cortafuegos.
- Puertos: el servidor en `127.0.0.1:8470`, Studio por HTTPS en `8471` (`--https-port`). Se rechazan los puertos que se sabe que son de otro software de la misma máquina.
- No se arranca nada sin `--start` (servidor) o `--https` (servidor y HTTPS). HTTPS solo escucha en el propio equipo hasta que `--https-bind` indique la dirección de la máquina.
- Al actualizar se conservan los ajustes y el certificado; `--https-bind` y `--https-port`, si se indican, sustituyen la dirección y el puerto de `web.env`. Sin `--tls-cert` ni `--tls-key` se crea un certificado autofirmado, del que el navegador avisa.
- Configura `SYNWAVE_DATA_DIR=/var/lib/synwave/data` (estado, usuarios y su clave). En la primera instalación crea en la máquina un token de administrador aleatorio: `/etc/synwave/security.json` guarda su SHA-256 y `/etc/synwave/first-admin-token` (solo root) el token, que nunca se muestra. Entra con él en Studio, crea los usuarios y borra ese fichero. systemd entrega al servidor una copia del fichero de seguridad (`systemd/synwave-server.service.d/security.conf`).
- `SYNWAVE_TRUST_PROXY=1` solo se pone con `--https`.
- Hay que identificarse para leer cualquier dato: sin token el servidor solo responde a `/api/health` y `/api/info` (nombre, versión y estado del servicio).
- Las actualizaciones siguen apagadas.

`tools/synwave_web.mjs` (unidad `synwave-web.service`, ajustes en `config/web.env`) sirve el Studio construido por HTTPS y pasa `/api` y `/ws` al servidor. El proxy descarta lo que el cliente diga sobre su dirección y pone él mismo `X-Forwarded-For`. El servidor solo se la cree con `SYNWAVE_TRUST_PROXY=1`, para contar los accesos fallidos por cada cliente. El instalador no se ha ejecutado en una máquina real.

## 🔧 Qué hay hoy

Una unidad de servicio para el servidor con su configuración, las unidades del agente de actualización (apagado por defecto), un instalador para un módulo de cómputo y un pequeño servidor HTTPS para Studio, con pruebas. Nada de ello se ha probado en una máquina real. El instalador puede verificar paquetes, volver a la versión anterior, desinstalar y usar un Node.js propio, y sus pasos se ensayan en GitHub Actions, que no es una máquina real.

Incluye además un controlador de Linux para la FPGA de señal por PCIe (`tools/kernel/`, sin ninguna llamada que arme o quite el silencio) y una herramienta que carga una imagen firmada de la FPGA y solo imprime un plan si no se da `--apply` (`tools/fpga_load.py`). El controlador se prueba solo contra una FPGA simulada (emulada) en una máquina virtual y se compila para arm64; los valores de registros del repositorio son ejemplos inventados. Nada se ha probado en un módulo de cómputo ni en una FPGA.

En la máquina se puede sacar un informe de diagnóstico de solo lectura, sin contraseñas ni claves (`tools/diagnose_cm5.py`).

El agente de actualización queda instalado y preparado, y la actualización sigue apagada hasta que un administrador la enciende en Studio; `manage_cm5.py updates off|on` la impide o la permite en la máquina. Un administrador puede además reiniciar el servidor desde Studio (encendido en una máquina instalada, se puede apagar) y encender o apagar el servicio del analizador de RF (una instalación nueva lo deja apagado).

El comando que actualiza un módulo de cómputo toma el instalador del paquete firmado de la última versión publicada y lo verifica antes de ejecutarlo.

## 📊 Estado del proyecto

| Elemento | Estado |
|---|---|
| Estructura, pruebas y CI | 🟡 |
| Funciones | 🟡 |
| Validación en hardware real | 🔴 |

🟡 empezado, 💡 previsto, 🔴 sin hacer.

## 📂 Estructura del repositorio

```text
SYNWAVE-OS/
├── .github/
│       # Flujos de trabajo y plantillas
├── config/
│       # Configuración
├── docs/
│       # Documentación y fuentes de las figuras
├── images/
│       # Banner, icono y figuras
├── systemd/
│       # Unidades de servicio
├── tests/
│       # Pruebas
├── tools/
│       # Herramientas y validador del repositorio
├── README.md, README_deu.md, README_fra.md, README_ita.md
│   README_jpn.md, README_por.md, README_spa.md, README_zho.md
│       # Este documento en ocho idiomas
├── CODE_OF_CONDUCT.md, CONTRIBUTING.md, SECURITY.md
│   SUPPORT.md
│       # Contribución, conducta, seguridad y soporte
├── .gitattributes, .gitignore
│       # Ajustes de Git
├── build-test.bat, build-test.sh, build.bat, build.sh
│   test.bat, test.sh
│       # Lanzadores para compilar, probar y ejecutar
├── CHANGELOG.md
│       # Historial de cambios
├── LICENSE
│       # Texto de la licencia
└── synwave.project.json
        # Manifiesto del proyecto
```

<p align="center">
  <img src="images/repository-structure.svg" alt="Estructura del repositorio" width="100%">
</p>

## 🚀 Primeros pasos

Comprueba el repositorio y después compílalo y pruébalo. Las compilaciones se ejecutan además en GitHub Actions.

```bash
python tools/synwave_ci_validate.py
python -m compileall -q tools tests
python -m unittest discover -s tests -v
```

## 🛡️ Seguridad

Nada transmite por defecto. Armar es distinto de configurar, la inhibición de RF por hardware, independiente, tiene la última palabra y un dato caducado o ausente es desconocido, nunca correcto. Transmitir requiere licencia en la mayoría de países.

## 🔗 Repositorios relacionados

**SYNWAVE** está formado por repositorios independientes. Cada uno tiene su versión, sus pruebas y su README; esta es la familia completa:

* **[SYNWAVE-CORE](https://github.com/JuanenRac/SYNWAVE-CORE)** - El modelo común de SYNWAVE: los contratos y definiciones sobre los que se construyen los demás repositorios.
* **[SYNWAVE-DOCS](https://github.com/JuanenRac/SYNWAVE-DOCS)** - La documentación pública de SYNWAVE y las herramientas que dibujan la marca y escriben los README de todos los repositorios.
* **[SYNWAVE-SERVER](https://github.com/JuanenRac/SYNWAVE-SERVER)** - El servidor de SYNWAVE: el punto único con el que hablan los clientes para la API, el estado y la orquestación.
* **[SYNWAVE-STUDIO](https://github.com/JuanenRac/SYNWAVE-STUDIO)** - La aplicación web para configurar y operar SYNWAVE desde un ordenador.
* **[SYNWAVE-HMI](https://github.com/JuanenRac/SYNWAVE-HMI)** - La consola local del equipo, en una pantalla táctil ESP32-P4.
* **[SYNWAVE-ANDROID](https://github.com/JuanenRac/SYNWAVE-ANDROID)** - La aplicación Android para supervisar y controlar SYNWAVE desde un móvil o una tableta.
* **[SYNWAVE-IOS](https://github.com/JuanenRac/SYNWAVE-IOS)** - La aplicación para iPhone para supervisar y controlar SYNWAVE, adaptación de la de Android.
* **[SYNWAVE-WATCH-ANDROID](https://github.com/JuanenRac/SYNWAVE-WATCH-ANDROID)** - La aplicación Wear OS para alertas y un resumen breve del estado en la muñeca.
* **[SYNWAVE-MEDIA](https://github.com/JuanenRac/SYNWAVE-MEDIA)** - Ingesta de medios: fuentes, búferes, remuestreo y metadatos antes de codificar.
* **[SYNWAVE-ENCODER](https://github.com/JuanenRac/SYNWAVE-ENCODER)** - Los motores de codificación de SYNWAVE, desarrollados por el proyecto.
* **[SYNWAVE-MUX](https://github.com/JuanenRac/SYNWAVE-MUX)** - Multiplexación según cada estándar de difusión, para FM y DAB.
* **[SYNWAVE-BROADCAST](https://github.com/JuanenRac/SYNWAVE-BROADCAST)** - Planificación y coordinación de los servicios en emisión: perfiles, continuidad y conmutación por fallo.
* **[SYNWAVE-CONTROL](https://github.com/JuanenRac/SYNWAVE-CONTROL)** - La frontera entre los servicios y el hardware: abstracción, controladores y supervisión.
* **[SYNWAVE-FPGA](https://github.com/JuanenRac/SYNWAVE-FPGA)** - El diseño de la FPGA: la parte de tiempo real del camino de la señal y sus protecciones en hardware.
* **[SYNWAVE-RF](https://github.com/JuanenRac/SYNWAVE-RF)** - Control de RF: perfiles, permiso para transmitir, datos de calibración y telemetría.
* **[SYNWAVE-RF-ANALYZER](https://github.com/JuanenRac/SYNWAVE-RF-ANALYZER)** - Adquisición y medida sobre una muestra acoplada de la señal de salida.
* **[SYNWAVE-HARDWARE](https://github.com/JuanenRac/SYNWAVE-HARDWARE)** - Los ficheros de diseño de la placa portadora: conversores, relojes, RF de bajo nivel y enclavamiento.
* **[SYNWAVE-PA](https://github.com/JuanenRac/SYNWAVE-PA)** - El diseño de las etapas de potencia FM y DAB por separado, con sus filtros y refrigeración.
* **[SYNWAVE-POWER](https://github.com/JuanenRac/SYNWAVE-POWER)** - El diseño de las fuentes, la distribución en continua, las protecciones y el orden de encendido.
* **[SYNWAVE-FIRMWARE](https://github.com/JuanenRac/SYNWAVE-FIRMWARE)** - El firmware de los controladores de los módulos: etapas de potencia, fuentes y supervisor auxiliar.
* **SYNWAVE-OS** (este repositorio) - La imagen Linux del módulo de cómputo, con sus servicios, actualización y recuperación.
* **[SYNWAVE-INFRA](https://github.com/JuanenRac/SYNWAVE-INFRA)** - Entrega: empaquetado, firma, listas de componentes, despliegue y vuelta atrás.
* **[SYNWAVE-TOOLS](https://github.com/JuanenRac/SYNWAVE-TOOLS)** - Herramientas de desarrollo: validadores, diagnóstico, análisis de registros y ayudas de laboratorio.
* **[SYNWAVE-TEST](https://github.com/JuanenRac/SYNWAVE-TEST)** - Simuladores, vectores de conformidad y bancos de prueba para todo el ecosistema.
* **[SYNWAVE-SDK](https://github.com/JuanenRac/SYNWAVE-SDK)** - Librerías cliente para programas que usan la API pública de SYNWAVE.
* **[SYNWAVE-UPDATER](https://github.com/JuanenRac/SYNWAVE-UPDATER)** - Busca, instala y actualiza los repositorios de SYNWAVE en un ordenador, un proyecto cada vez, desde la línea de comandos o una ventana en ocho idiomas.

## 👤 Autor

**JuanenRac (Electro Hobby 3D)** · electrohobby3d@gmail.com

## 📄 Licencia

Consulte [LICENSE](LICENSE) (GPL-3.0-or-later).
