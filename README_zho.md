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
  <b>简体中文</b> |
  <a href="README_por.md">Português</a>
</p>

**计算模块的 Linux 镜像，包含服务、更新和恢复功能。**

<p align="center">
  <img src="https://img.shields.io/badge/License-GPL%203.0--or--later-D90429.svg" alt="GPL-3.0-or-later">
  <img src="https://img.shields.io/badge/Language-Linux-5E656E.svg" alt="Language: Linux">
  <img src="https://img.shields.io/badge/Version-0.0.8-D90429.svg" alt="Version: 0.0.8">
  <img src="https://img.shields.io/badge/Maturity-scaffolding-0B0B0D.svg" alt="Maturity: scaffolding">
</p>

---

**真实状态:** 本仓库处于初期阶段。仅实现了下列内容，也未在任何 SYNWAVE 实体硬件上运行过。

---

## 📋 概览

| | |
|---|---|
| 版本 | `0.0.8` |
| 成熟度 | 初期阶段 |
| 技术栈 | Linux, systemd, Python |
| 目标环境 | 计算模块 |
| 许可证 | GPL-3.0-or-later |
| 测试 | 106 (`unittest`) |

## 📡 项目简介

计算模块的 Linux 镜像，包含服务、更新和恢复功能。

SYNWAVE 是一个数字 FM（87-108 MHz）与 DAB（174-230 MHz）发射机/激励器项目，提供用于外部功放的低电平射频输出。以上为设计目标，并非实测数据。

## 🧩 架构

<p align="center">
  <img src="images/architecture.svg" alt="架构" width="100%">
</p>

它安装其他仓库的服务。基础发行版为 Debian。

### 更新代理

安装程序（`tools/install_cm5.py`）会部署 SYNWAVE-SERVER 的更新代理 (`systemd/synwave-update.service`, `.path`, `config/update-agent.env`)，使其可安装带签名的发布版本。在管理员于 Studio 中开启更新（上传或 GitHub）之前，服务器不接受任何更新；`manage_cm5.py updates off` 可阻止代理安装（升级后仍然有效），`updates on` 可撤销。尚未在真实机器上试验。

### 在计算模块上安装

`tools/install_cm5.py` 在一台可同时运行其他软件的 Linux arm64 机器上安装 SYNWAVE-SERVER 和 SYNWAVE-STUDIO 的签名软件包。需要附带 npm 的 Node.js 22.13 或更高版本，以及 openssl、Python 3 和 systemd。默认使用 `/usr/bin/node`。如果系统的 Node.js 较旧且被其他软件使用，请将 arm64 版 Node.js 22 解压到单独的文件夹（例如 `/opt/node22`），并加上 `--node /opt/node22/bin/node`：安装的单元指向该程序，系统自带的版本不受改动，不带此选项的升级也会保留它。

```bash
python3 tools/install_cm5.py --packages <folder> --public-host <name> --public-key <64 hex digits>          # plan only
sudo python3 tools/install_cm5.py --packages <folder> --public-host <name> --public-key <64 hex digits> --apply
```

- 它只写入 `/opt/synwave`、`/etc/synwave`、`/var/lib/synwave-update` 和 `synwave-*` 单元。不创建任何用户（每个服务使用 `DynamicUser`），也不改动防火墙。
- 端口：服务器在 `127.0.0.1:8470`，HTTPS 上的 Studio 在 `8471`（`--https-port`）。已知属于同一机器上其他软件的端口会被拒绝。
- 不带 `--start`（服务器）或 `--https`（服务器和 HTTPS）就不启动任何内容。在用 `--https-bind` 指定本机地址之前，HTTPS 只在本机监听。
- 升级时保留现有设置和证书；若给出 `--https-bind` 和 `--https-port`，则替换 `web.env` 中的地址和端口。未提供 `--tls-cert` 和 `--tls-key` 时会生成自签名证书，浏览器会为此发出警告。
- 设置 `SYNWAVE_DATA_DIR=/var/lib/synwave/data`（状态、用户及其密钥）。首次安装时在机器上生成随机的管理员令牌：`/etc/synwave/security.json` 保存其 SHA-256，`/etc/synwave/first-admin-token`（仅 root）保存令牌本身，且从不打印。用它登录 Studio，创建用户后删除该文件。systemd 将安全文件的副本交给服务器（`systemd/synwave-server.service.d/security.conf`）。
- 仅在使用 `--https` 时设置 `SYNWAVE_TRUST_PROXY=1`。
- 读取任何数据都需要登录：没有令牌时，服务器只响应 `/api/health` 和 `/api/info`（名称、版本、服务状态）。
- 更新功能保持关闭。

`tools/synwave_web.mjs`（单元 `synwave-web.service`，设置 `config/web.env`）通过 HTTPS 提供构建好的 Studio，并将 `/api` 和 `/ws` 转给服务器。代理会丢弃客户端自带的地址信息，并自行设置 `X-Forwarded-For`。服务器仅在 `SYNWAVE_TRUST_PROXY=1` 时才相信它，从而按客户端统计登录失败次数。安装程序尚未在真实机器上运行过。

## 🔧 当前内容

包含服务器的服务单元及其配置、更新代理的单元（默认关闭）、计算模块安装程序以及用于 Studio 的小型 HTTPS 服务器，并附测试。以上均未在真实机器上试过。安装程序可以校验软件包、回退到上一版本、卸载并使用自带的 Node.js；其步骤在 GitHub Actions 中演练，但那并非真实机器。

另外还包含一个通过 PCIe 访问信号 FPGA 的 Linux 驱动（`tools/kernel/`，没有任何用于预备发射或解除静音的调用），以及一个加载已签名 FPGA 映像的工具（`tools/fpga_load.py`，未给出 `--apply` 时只打印计划）。驱动仅在虚拟机中针对模拟（仿真）的 FPGA 试过，并为 arm64 编译；仓库中的寄存器值是虚构的示例。未在计算模块或 FPGA 上试过任何内容。

可在机器上生成只读诊断报告，其中不含密码或密钥（`tools/diagnose_cm5.py`）。

更新代理安装后即处于就绪状态，更新本身保持关闭，直到管理员在 Studio 中开启；`manage_cm5.py updates off|on` 可在机器上禁止或允许更新。管理员还可以从 Studio 重启服务器（在已安装的机器上默认开启，可关闭），并开启或关闭射频分析仪服务（新安装时保持关闭）。

更新计算模块的命令从最新发布版本的签名软件包中取得安装程序，并在运行前进行校验。

## 📊 项目状态

| 项目 | 状态 |
|---|---|
| 结构、测试与 CI | 🟡 |
| 功能 | 🟡 |
| 实体硬件验证 | 🔴 |

🟡 已开始，💡 计划中，🔴 未进行。

## 📂 仓库结构

```text
SYNWAVE-OS/
├── .github/
│       # 工作流与模板
├── config/
│       # 配置
├── docs/
│       # 文档与插图来源
├── images/
│       # 横幅、图标和插图
├── systemd/
│       # 服务单元
├── tests/
│       # 测试
├── tools/
│       # 仓库工具与校验器
├── README.md, README_deu.md, README_fra.md, README_ita.md
│   README_jpn.md, README_por.md, README_spa.md, README_zho.md
│       # 本文档的八种语言版本
├── CODE_OF_CONDUCT.md, CONTRIBUTING.md, SECURITY.md
│   SUPPORT.md
│       # 贡献、行为准则、安全与支持
├── .gitattributes, .gitignore
│       # Git 设置
├── build-test.bat, build-test.sh, build.bat, build.sh
│   test.bat, test.sh
│       # 构建、测试和运行脚本
├── CHANGELOG.md
│       # 变更记录
├── LICENSE
│       # 许可证全文
└── synwave.project.json
        # 项目清单
```

<p align="center">
  <img src="images/repository-structure.svg" alt="仓库结构" width="100%">
</p>

## 🚀 快速开始

先校验仓库，再构建和测试。构建也会在 GitHub Actions 中运行。

```bash
python tools/synwave_ci_validate.py
python -m compileall -q tools tests
python -m unittest discover -s tests -v
```

## 🛡️ 安全

默认不发射任何信号。解除保险与配置相互独立，独立的硬件射频禁止具有最终决定权；过期或缺失的数据视为未知，绝不视为正常。在大多数国家，发射需要许可证。

## 🔗 相关仓库

**SYNWAVE** 由相互独立的仓库组成。每个仓库有自己的版本、测试和 README，完整列表如下：

* **[SYNWAVE-CORE](https://github.com/JuanenRac/SYNWAVE-CORE)** - SYNWAVE 的共享模型：其他仓库所依赖的契约和定义。
* **[SYNWAVE-DOCS](https://github.com/JuanenRac/SYNWAVE-DOCS)** - SYNWAVE 的公开文档，以及绘制品牌图形并生成所有仓库 README 的工具。
* **[SYNWAVE-SERVER](https://github.com/JuanenRac/SYNWAVE-SERVER)** - SYNWAVE 的服务器：客户端获取 API、状态和编排功能的唯一入口。
* **[SYNWAVE-STUDIO](https://github.com/JuanenRac/SYNWAVE-STUDIO)** - 用于在电脑上配置和操作 SYNWAVE 的 Web 应用。
* **[SYNWAVE-HMI](https://github.com/JuanenRac/SYNWAVE-HMI)** - 设备的本地控制台，运行在 ESP32-P4 触摸屏上。
* **[SYNWAVE-ANDROID](https://github.com/JuanenRac/SYNWAVE-ANDROID)** - 用手机或平板监控和控制 SYNWAVE 的 Android 应用。
* **[SYNWAVE-IOS](https://github.com/JuanenRac/SYNWAVE-IOS)** - 用于监控和控制 SYNWAVE 的 iPhone 应用，移植自 Android 版。
* **[SYNWAVE-WATCH-ANDROID](https://github.com/JuanenRac/SYNWAVE-WATCH-ANDROID)** - 在手腕上查看警报和简要状态的 Wear OS 应用。
* **[SYNWAVE-MEDIA](https://github.com/JuanenRac/SYNWAVE-MEDIA)** - 媒体接入：编码之前的信号源、缓冲、重采样和元数据。
* **[SYNWAVE-ENCODER](https://github.com/JuanenRac/SYNWAVE-ENCODER)** - SYNWAVE 项目自主开发的编码引擎。
* **[SYNWAVE-MUX](https://github.com/JuanenRac/SYNWAVE-MUX)** - 按广播标准进行复用，面向 FM 和 DAB。
* **[SYNWAVE-BROADCAST](https://github.com/JuanenRac/SYNWAVE-BROADCAST)** - 播出业务的排期与协调：配置档、连续性和故障切换。
* **[SYNWAVE-CONTROL](https://github.com/JuanenRac/SYNWAVE-CONTROL)** - 服务与硬件之间的边界：抽象层、驱动和监督。
* **[SYNWAVE-FPGA](https://github.com/JuanenRac/SYNWAVE-FPGA)** - FPGA 设计：信号通路的实时部分及其硬件保护。
* **[SYNWAVE-RF](https://github.com/JuanenRac/SYNWAVE-RF)** - 射频控制：配置档、发射许可、校准数据和遥测。
* **[SYNWAVE-RF-ANALYZER](https://github.com/JuanenRac/SYNWAVE-RF-ANALYZER)** - 对从输出信号耦合出的采样进行采集和测量。
* **[SYNWAVE-HARDWARE](https://github.com/JuanenRac/SYNWAVE-HARDWARE)** - 载板设计文件：转换器、时钟、低电平射频和联锁。
* **[SYNWAVE-PA](https://github.com/JuanenRac/SYNWAVE-PA)** - FM 与 DAB 独立功放级及其滤波和散热的设计。
* **[SYNWAVE-POWER](https://github.com/JuanenRac/SYNWAVE-POWER)** - 电源、直流配电、保护和上电时序的设计。
* **[SYNWAVE-FIRMWARE](https://github.com/JuanenRac/SYNWAVE-FIRMWARE)** - 模块内控制器的固件：功放模块、电源和辅助监督器。
* **SYNWAVE-OS** (本仓库) - 计算模块的 Linux 镜像，包含服务、更新和恢复功能。
* **[SYNWAVE-INFRA](https://github.com/JuanenRac/SYNWAVE-INFRA)** - 交付：打包、签名、组件清单、部署和回滚。
* **[SYNWAVE-TOOLS](https://github.com/JuanenRac/SYNWAVE-TOOLS)** - 开发工具：校验器、诊断、日志分析和实验室辅助工具。
* **[SYNWAVE-TEST](https://github.com/JuanenRac/SYNWAVE-TEST)** - 面向整个生态系统的模拟器、一致性向量和测试台。
* **[SYNWAVE-SDK](https://github.com/JuanenRac/SYNWAVE-SDK)** - 供调用 SYNWAVE 公共 API 的程序使用的客户端库。
* **[SYNWAVE-UPDATER](https://github.com/JuanenRac/SYNWAVE-UPDATER)** - 在计算机上逐个查找、安装和更新 SYNWAVE 仓库，可使用命令行或支持八种语言的窗口。

## 👤 作者

**JuanenRac (Electro Hobby 3D)** · electrohobby3d@gmail.com

## 📄 许可证

参见 [LICENSE](LICENSE) (GPL-3.0-or-later).
