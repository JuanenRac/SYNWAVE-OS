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
  <img src="https://img.shields.io/badge/Version-0.0.1-D90429.svg" alt="Version: 0.0.1">
  <img src="https://img.shields.io/badge/Maturity-scaffolding-0B0B0D.svg" alt="Maturity: scaffolding">
</p>

---

**Estado real:** Este repositório é um esqueleto. Não há nada implementado além do indicado abaixo e nada foi executado em hardware real SYNWAVE.

---

## 📋 Resumo

| | |
|---|---|
| Versão | `0.0.1` |
| Maturidade | Esqueleto |
| Tecnologia | Linux, systemd, Python |
| Destino | Módulo de computação |
| Licença | GPL-3.0-or-later |

## 📡 O que é

A imagem Linux do módulo de computação, com serviços, atualização e recuperação.

O SYNWAVE é um projeto de emissor e excitador digital FM (87-108 MHz) e DAB (174-230 MHz) com saída RF de baixo nível para amplificadores externos. São objetivos de desenho, não valores medidos.

## 🧩 Arquitetura

<p align="center">
  <img src="images/architecture.svg" alt="Arquitetura" width="100%">
</p>

Instala os serviços dos outros repositórios. A distribuição de base não está escolhida.

## 🔧 O que existe hoje

Uma unidade de serviço para o servidor, um ficheiro de configuração com valores seguros e um teste de ambos.

## 📊 Estado do projeto

| Item | Estado |
|---|---|
| Esqueleto, testes e CI | 🟡 |
| Funcionalidades | 💡 |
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

[SYNWAVE-CORE](https://github.com/JuanenRac/SYNWAVE-CORE), [SYNWAVE-DOCS](https://github.com/JuanenRac/SYNWAVE-DOCS), [SYNWAVE-SERVER](https://github.com/JuanenRac/SYNWAVE-SERVER), [SYNWAVE-STUDIO](https://github.com/JuanenRac/SYNWAVE-STUDIO), [SYNWAVE-HMI](https://github.com/JuanenRac/SYNWAVE-HMI), [SYNWAVE-ANDROID](https://github.com/JuanenRac/SYNWAVE-ANDROID), [SYNWAVE-WATCH-ANDROID](https://github.com/JuanenRac/SYNWAVE-WATCH-ANDROID), [SYNWAVE-MEDIA](https://github.com/JuanenRac/SYNWAVE-MEDIA), [SYNWAVE-ENCODER](https://github.com/JuanenRac/SYNWAVE-ENCODER), [SYNWAVE-MUX](https://github.com/JuanenRac/SYNWAVE-MUX), [SYNWAVE-BROADCAST](https://github.com/JuanenRac/SYNWAVE-BROADCAST), [SYNWAVE-CONTROL](https://github.com/JuanenRac/SYNWAVE-CONTROL), [SYNWAVE-FPGA](https://github.com/JuanenRac/SYNWAVE-FPGA), [SYNWAVE-RF](https://github.com/JuanenRac/SYNWAVE-RF), [SYNWAVE-RF-ANALYZER](https://github.com/JuanenRac/SYNWAVE-RF-ANALYZER), [SYNWAVE-HARDWARE](https://github.com/JuanenRac/SYNWAVE-HARDWARE), [SYNWAVE-PA](https://github.com/JuanenRac/SYNWAVE-PA), [SYNWAVE-POWER](https://github.com/JuanenRac/SYNWAVE-POWER), [SYNWAVE-FIRMWARE](https://github.com/JuanenRac/SYNWAVE-FIRMWARE), [SYNWAVE-INFRA](https://github.com/JuanenRac/SYNWAVE-INFRA), [SYNWAVE-TOOLS](https://github.com/JuanenRac/SYNWAVE-TOOLS), [SYNWAVE-TEST](https://github.com/JuanenRac/SYNWAVE-TEST), [SYNWAVE-SDK](https://github.com/JuanenRac/SYNWAVE-SDK), [SYNWAVE-UPDATER](https://github.com/JuanenRac/SYNWAVE-UPDATER)

## 📄 Licença

Consulte [LICENSE](LICENSE) (GPL-3.0-or-later).
