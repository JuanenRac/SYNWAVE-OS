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
  <a href="README_ita.md">Italiano</a> |
  <a href="README_jpn.md">日本語</a> |
  <a href="README_zho.md">简体中文</a> |
  <b>Português</b>
</p>

**A imagem Linux do módulo de computação, com serviços, atualização e recuperação.**

<p align="center">
  <img src="https://img.shields.io/badge/License-GPL%203.0--or--later-D90429.svg" alt="GPL-3.0-or-later">
  <img src="https://img.shields.io/badge/Language-Linux-5E656E.svg" alt="Language: Linux">
  <img src="https://img.shields.io/badge/Version-0.0.8-D90429.svg" alt="Version: 0.0.8">
  <img src="https://img.shields.io/badge/Maturity-scaffolding-0B0B0D.svg" alt="Maturity: scaffolding">
</p>

---

**Estado real:** Este repositório está numa fase inicial. Só está implementado o indicado abaixo e nada foi executado em hardware real SYNWAVE.

---

## 📋 Resumo

| | |
|---|---|
| Versão | `0.0.8` |
| Maturidade | Fase inicial |
| Tecnologia | Linux, systemd, Python |
| Destino | Módulo de computação |
| Licença | GPL-3.0-or-later |
| Testes | 106 (`unittest`) |

## 📡 O que é

A imagem Linux do módulo de computação, com serviços, atualização e recuperação.

O SYNWAVE é um projeto de emissor e excitador digital FM (87-108 MHz) e DAB (174-230 MHz) com saída RF de baixo nível para amplificadores externos. São objetivos de desenho, não valores medidos.

## 🧩 Arquitetura

<p align="center">
  <img src="images/architecture.svg" alt="Arquitetura" width="100%">
</p>

Instala os serviços dos outros repositórios. A distribuição de base é o Debian.

### Agente de atualização

O instalador (`tools/install_cm5.py`) coloca o agente de atualização do SYNWAVE-SERVER (`systemd/synwave-update.service`, `.path`, `config/update-agent.env`), pronto a instalar versões assinadas. O servidor não aceita nenhuma até um administrador ligar a atualização no Studio (carregamento ou GitHub); `manage_cm5.py updates off` impede o agente de instalar, mesmo após as atualizações, e `updates on` desfaz isso. Não experimentado numa máquina real.

### Instalação num módulo de computação

`tools/install_cm5.py` instala pacotes assinados do SYNWAVE-SERVER e do SYNWAVE-STUDIO numa máquina Linux arm64 que pode correr também outro software. Precisa do Node.js 22.13 ou posterior com o npm ao lado, openssl, Python 3 e systemd. Por omissão usa `/usr/bin/node`. Se o Node.js do sistema for mais antigo e outro software o usar, descompacte o Node.js 22 para arm64 numa pasta própria (por exemplo `/opt/node22`) e acrescente `--node /opt/node22/bin/node`: as unidades instaladas indicam esse programa, o do sistema não é alterado e uma atualização sem a opção mantém-no.

```bash
python3 tools/install_cm5.py --packages <folder> --public-host <name> --public-key <64 hex digits>          # plan only
sudo python3 tools/install_cm5.py --packages <folder> --public-host <name> --public-key <64 hex digits> --apply
```

- Só escreve em `/opt/synwave`, `/etc/synwave`, `/var/lib/synwave-update` e nas unidades `synwave-*`. Não cria utilizadores (cada serviço usa `DynamicUser`) e não toca na firewall.
- Portas: o servidor em `127.0.0.1:8470`, o Studio por HTTPS em `8471` (`--https-port`). São recusadas as portas que se sabe pertencerem a outro software da mesma máquina.
- Nada arranca sem `--start` (servidor) ou `--https` (servidor e HTTPS). O HTTPS só escuta no próprio computador até `--https-bind` indicar o endereço da máquina.
- Numa atualização mantêm-se as definições e o certificado existentes; `--https-bind` e `--https-port`, quando indicados, substituem o endereço e a porta em `web.env`. Sem `--tls-cert` e `--tls-key` é criado um certificado autoassinado, de que o navegador avisa.
- Define `SYNWAVE_DATA_DIR=/var/lib/synwave/data` (estado, utilizadores e a sua chave). Na primeira instalação cria na máquina um token de administrador aleatório: `/etc/synwave/security.json` guarda o seu SHA-256 e `/etc/synwave/first-admin-token` (só root) o token, que nunca é mostrado. Entre com ele no Studio, crie os utilizadores e apague depois esse ficheiro. O systemd entrega ao servidor uma cópia do ficheiro de segurança (`systemd/synwave-server.service.d/security.conf`).
- `SYNWAVE_TRUST_PROXY=1` só é definido com `--https`.
- É preciso iniciar sessão para ler quaisquer dados: sem token, o servidor só responde a `/api/health` e `/api/info` (nome, versão e estado do serviço).
- As atualizações ficam desligadas.

O `tools/synwave_web.mjs` (unidade `synwave-web.service`, definições `config/web.env`) serve o Studio construído por HTTPS e passa `/api` e `/ws` ao servidor. O proxy descarta o que um cliente envia sobre o seu endereço e define ele próprio `X-Forwarded-For`. O servidor só acredita nele com `SYNWAVE_TRUST_PROXY=1`, para contar os acessos falhados por cliente. O instalador não foi executado numa máquina real.

## 🔧 O que existe hoje

Uma unidade de serviço para o servidor com a sua configuração, as unidades do agente de atualização (desligado por omissão), um instalador para um módulo de computação e um pequeno servidor HTTPS para o Studio, com testes. Nada foi experimentado numa máquina real. O instalador pode verificar pacotes, voltar à versão anterior, desinstalar e usar um Node.js próprio, e os seus passos são ensaiados no GitHub Actions, que não é uma máquina real.

Inclui ainda um controlador Linux para a FPGA de sinal por PCIe (`tools/kernel/`, sem nenhuma chamada que arme ou retire o silêncio) e uma ferramenta que carrega uma imagem assinada da FPGA e que, sem `--apply`, apenas mostra um plano (`tools/fpga_load.py`). O controlador é experimentado apenas contra uma FPGA simulada (emulada) numa máquina virtual e compilado para arm64; os valores dos registos no repositório são exemplos inventados. Nada foi experimentado num módulo de computação nem numa FPGA.

Na máquina pode gerar-se um relatório de diagnóstico só de leitura, sem palavras-passe nem chaves (`tools/diagnose_cm5.py`).

O agente de atualização fica instalado e pronto, e a atualização em si continua desligada até um administrador a ligar no Studio; `manage_cm5.py updates off|on` impede-a ou permite-a na máquina. Um administrador pode ainda reiniciar o servidor a partir do Studio (ligado numa máquina instalada, pode ser desligado) e ligar ou desligar o serviço do analisador de RF (uma instalação nova deixa-o desligado).

O comando que atualiza um módulo de computação obtém o instalador do pacote assinado da última versão publicada e verifica-o antes de o executar.

## 📊 Estado do projeto

| Item | Estado |
|---|---|
| Estrutura, testes e CI | 🟡 |
| Funcionalidades | 🟡 |
| Validação em hardware real | 🔴 |

🟡 iniciado, 💡 previsto, 🔴 por fazer.

## 📂 Estrutura do repositório

```text
SYNWAVE-OS/
├── .github/
│       # Fluxos de trabalho e modelos
├── config/
│       # Configuração
├── docs/
│       # Documentação e fontes das figuras
├── images/
│       # Banner, ícone e figuras
├── systemd/
│       # Unidades de serviço
├── tests/
│       # Testes
├── tools/
│       # Ferramentas e validador
├── README.md, README_deu.md, README_fra.md, README_ita.md
│   README_jpn.md, README_por.md, README_spa.md, README_zho.md
│       # Este documento em oito idiomas
├── CODE_OF_CONDUCT.md, CONTRIBUTING.md, SECURITY.md
│   SUPPORT.md
│       # Contribuição, conduta, segurança e apoio
├── .gitattributes, .gitignore
│       # Definições do Git
├── build-test.bat, build-test.sh, build.bat, build.sh
│   test.bat, test.sh
│       # Lançadores para compilar, testar e executar
├── CHANGELOG.md
│       # Histórico de alterações
├── LICENSE
│       # Texto da licença
└── synwave.project.json
        # Manifesto do projeto
```

<p align="center">
  <img src="images/repository-structure.svg" alt="Estrutura do repositório" width="100%">
</p>

## 🚀 Primeiros passos

Verifique o repositório e depois compile e teste. As compilações também correm no GitHub Actions.

```bash
python tools/synwave_ci_validate.py
python -m compileall -q tools tests
python -m unittest discover -s tests -v
```

## 🛡️ Segurança

Nada emite por omissão. Armar é distinto de configurar, a inibição de RF por hardware, independente, tem a última palavra, e um valor desatualizado ou em falta é desconhecido, nunca bom. Emitir exige licença na maioria dos países.

## 🔗 Repositórios relacionados

**SYNWAVE** é composto por repositórios independentes. Cada um tem a sua versão, os seus testes e o seu README; esta é a família completa:

* **[SYNWAVE-CORE](https://github.com/JuanenRac/SYNWAVE-CORE)** - O modelo comum do SYNWAVE: os contratos e definições em que os outros repositórios assentam.
* **[SYNWAVE-DOCS](https://github.com/JuanenRac/SYNWAVE-DOCS)** - A documentação pública do SYNWAVE e as ferramentas que desenham a marca e escrevem os README de todos os repositórios.
* **[SYNWAVE-SERVER](https://github.com/JuanenRac/SYNWAVE-SERVER)** - O servidor do SYNWAVE: o ponto único com que os clientes falam para a API, o estado e a orquestração.
* **[SYNWAVE-STUDIO](https://github.com/JuanenRac/SYNWAVE-STUDIO)** - A aplicação web para configurar e operar o SYNWAVE a partir de um computador.
* **[SYNWAVE-HMI](https://github.com/JuanenRac/SYNWAVE-HMI)** - A consola local do equipamento, num ecrã tátil ESP32-P4.
* **[SYNWAVE-ANDROID](https://github.com/JuanenRac/SYNWAVE-ANDROID)** - A aplicação Android para supervisionar e controlar o SYNWAVE a partir de um telemóvel ou tablet.
* **[SYNWAVE-IOS](https://github.com/JuanenRac/SYNWAVE-IOS)** - A aplicação para iPhone para supervisionar e controlar o SYNWAVE, uma adaptação da versão Android.
* **[SYNWAVE-WATCH-ANDROID](https://github.com/JuanenRac/SYNWAVE-WATCH-ANDROID)** - A aplicação Wear OS para alertas e um resumo breve do estado no pulso.
* **[SYNWAVE-MEDIA](https://github.com/JuanenRac/SYNWAVE-MEDIA)** - Ingestão de média: fontes, buffers, reamostragem e metadados antes da codificação.
* **[SYNWAVE-ENCODER](https://github.com/JuanenRac/SYNWAVE-ENCODER)** - Os motores de codificação do SYNWAVE, desenvolvidos pelo projeto.
* **[SYNWAVE-MUX](https://github.com/JuanenRac/SYNWAVE-MUX)** - Multiplexagem conforme a norma de difusão, para FM e DAB.
* **[SYNWAVE-BROADCAST](https://github.com/JuanenRac/SYNWAVE-BROADCAST)** - Planeamento e coordenação dos serviços no ar: perfis, continuidade e comutação em falha.
* **[SYNWAVE-CONTROL](https://github.com/JuanenRac/SYNWAVE-CONTROL)** - A fronteira entre os serviços e o hardware: abstração, controladores e supervisão.
* **[SYNWAVE-FPGA](https://github.com/JuanenRac/SYNWAVE-FPGA)** - O desenho da FPGA: a parte de tempo real do caminho do sinal e as suas proteções em hardware.
* **[SYNWAVE-RF](https://github.com/JuanenRac/SYNWAVE-RF)** - Controlo de RF: perfis, permissão para emitir, dados de calibração e telemetria.
* **[SYNWAVE-RF-ANALYZER](https://github.com/JuanenRac/SYNWAVE-RF-ANALYZER)** - Aquisição e medição sobre uma amostra acoplada do sinal de saída.
* **[SYNWAVE-HARDWARE](https://github.com/JuanenRac/SYNWAVE-HARDWARE)** - Os ficheiros de desenho da placa de suporte: conversores, relógios, RF de baixo nível e encravamento.
* **[SYNWAVE-PA](https://github.com/JuanenRac/SYNWAVE-PA)** - O desenho de andares de potência FM e DAB separados, com filtros e arrefecimento.
* **[SYNWAVE-POWER](https://github.com/JuanenRac/SYNWAVE-POWER)** - O desenho das fontes, da distribuição em corrente contínua, das proteções e da ordem de arranque.
* **[SYNWAVE-FIRMWARE](https://github.com/JuanenRac/SYNWAVE-FIRMWARE)** - O firmware dos controladores dos módulos: andares de potência, fontes e supervisor auxiliar.
* **SYNWAVE-OS** (este repositório) - A imagem Linux do módulo de computação, com serviços, atualização e recuperação.
* **[SYNWAVE-INFRA](https://github.com/JuanenRac/SYNWAVE-INFRA)** - Entrega: empacotamento, assinatura, listas de componentes, instalação e reversão.
* **[SYNWAVE-TOOLS](https://github.com/JuanenRac/SYNWAVE-TOOLS)** - Ferramentas de desenvolvimento: validadores, diagnóstico, análise de registos e apoios de laboratório.
* **[SYNWAVE-TEST](https://github.com/JuanenRac/SYNWAVE-TEST)** - Simuladores, vetores de conformidade e bancadas de ensaio para todo o ecossistema.
* **[SYNWAVE-SDK](https://github.com/JuanenRac/SYNWAVE-SDK)** - Bibliotecas cliente para programas que usam a API pública do SYNWAVE.
* **[SYNWAVE-UPDATER](https://github.com/JuanenRac/SYNWAVE-UPDATER)** - Encontra, instala e atualiza os repositórios SYNWAVE num computador, um projeto de cada vez, na linha de comandos ou numa janela em oito idiomas.

## 👤 Autor

**JuanenRac (Electro Hobby 3D)** · electrohobby3d@gmail.com

## 📄 Licença

Consulte [LICENSE](LICENSE) (GPL-3.0-or-later).
