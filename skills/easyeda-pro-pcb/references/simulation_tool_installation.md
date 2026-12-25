# 仿真工具选型、安装与搭建

本文件提供可在使用时按需搭建的开源/免费工具路线，不绑定具体项目。工具版本与安装方式核对日期：**2026-12-19**。执行安装前先运行 [环境检查脚本](../scripts/check_simulation_tools.sh)，按当前操作系统和已有软件选择最少安装方案；安装时记录版本、路径和实际执行的命令。

## 1. 先选择需要的层级

|目标|首选开源工具|定位|不能替代|
|---|---|---|---|
|电源、纹波、反馈、保护、线圈/续流、RC/LC 等电路行为 | 嘉立创 EDA 内置 NGSpice/Simulide；需要更多 GUI/外部模型时用 **Qucs-S + ngspice** | 原理图/集总或行为级 SPICE、瞬态/AC/DC 等 | 实际 PCB 铜、过孔、参考面和连接器的自动电磁提取 |
| 从真实 Gerber/叠层计算单端/差分线的阻抗、S 参数和局部耦合 | **gerber2ems + openEMS** | 基于 Gerber 的 FDTD 电磁仿真，可输出 S 参数和阻抗 CSV/曲线 | 全板系统级 IBIS/AMI、SerDes 合规、完整眼图/抖动签核；不自动提取芯片/封装模型 |
| 完整高速接口的 IBIS/AMI、串扰、眼图、抖动或签核 | 商业 SI 工具（HyperLynx、Sigrity、ADS、SIwave 等）或经确认的专业求解器 | 器件模型驱动的系统级 SI 验证 | 开源入门工具不能冒充已完成该类验证 |

安装任何工具之前，先确认内置仿真或现有工具已足够，“为了仿真而仿真”没有意义。

## 2. 开源组件与许可证

|工具|许可证|用途|当前可验证版本/安装入口|
|---|---|---|---|
| **ngspice** | 开源；主要为 Modified BSD，含少量其他兼容许可证文件 | SPICE 内核，可批处理或供 Qucs-S/其他 GUI 调用 | [官方下载](https://ngspice.sourceforge.io/download.html)；Homebrew 当前 `ngspice 47`：[formula](https://formulae.brew.sh/formula/ngspice) |
| **Qucs-S** | GPL-2.0（以仓库许可证为准） | 开源电路仿真 GUI，调用 ngspice 等后端；适合传输线、端接、RLC 和电路扫描 | [官网当前稳定版 26.2.0](https://ra3xdh.github.io/)；[安装说明](https://qucs-s-help.readthedocs.io/en/latest/installation/installing-qucs-s.html) |
| **openEMS** | GPL-3.0 | 自由开源 FDTD 全波电磁求解器 | [官方文档](https://docs.openems.de/)；[v0.37.0 发布](https://github.com/thliebig/openEMS-Project/releases) |
| **gerber2ems** | Apache-2.0 | 把 Gerber/钻孔/叠层转为 openEMS 几何并自动化 S 参数/阻抗仿真 | [Antmicro 仓库](https://github.com/antmicro/gerber2ems)；截至核对日有 tag `v0.99.0`，`main` 活跃并含 openEMS v0.37.0 Dockerfile |
| **ParaView**（可选） | BSD 风格开源许可 | 查看场分布/导出动画 | 仅需场可视化时安装；场数据导出可能占数百 GB，不代表日常 SI 必需 |

`gerber2ems` 自动安装 `scikit-rf` 等 Python 包用于后处理。所有安装优先放进虚拟环境、Conda 环境或容器；不要覆盖系统 Python，也不要未经核对使用 `sudo pip install`。

## 3. 电路级：ngspice 与 Qucs-S

### 3.1 macOS

安装 ngspice（Homebrew）：

```bash
brew install ngspice
ngspice --version
```

需要图形绘图窗口时，再按 Homebrew 提示安装 XQuartz：

```bash
brew install --cask xquartz
```

需要 GUI 时安装 Qucs-S（官方独立 Homebrew tap）：

```bash
brew install --cask ra3xdh/qucs-s/qucs-s
```

说明：

- Qucs-S 官方文档说明其 macOS 包默认只带 QucsatorRF 后端；使用 ngspice 后端时仍需单独安装上述 ngspice，并在 Qucs-S 的仿真后端设置中指定 `ngspice` 可执行文件路径/名称。
- 如使用官方仓库提供的 `--no-quarantine` 选项，它涉及绕过 macOS 隔离检查，只在信任该官方 tap 的组织策略允许时使用；不要把它作为默认自动操作。
- 代码编译、下载二进制或安装系统级组件前，确认来源、checksum/签名或包管理器信誉；不把任意第三方脚本直接作为安装源。

### 3.2 Linux

按发行版安装：

```bash
sudo apt update
sudo apt install ngspice
```

如果发行版仓库没有 Qucs-S，使用 Qucs-S 官网提供的 Debian/Ubuntu、Fedora、OpenSUSE、AppImage 或 Flatpak 包，核对依赖后端。不要从未知仓库直接安装。

### 3.3 Windows

- ngspice 从官方下载页获取适合 Windows x64 的包或按官方说明解压，确认可执行路径。
- Qucs-S 官方 Windows 安装包/便携版已包含 ngspice；从 Qucs-S 官网发布页下载。
- 安装后确认 Qucs-S 后端指向 ngspice，并用一个简单 RC/RL 电路验证波形。

### 3.4 使用前冒烟检查

1. `ngspice --version` 返回当前版本。
2. 用一个简单 RC 充放电或脉冲源电路运行瞬态仿真，核对预期时间常数/波形。
3. 在 Qucs-S 中放置传输线、R/L/C 和端接，先做理想传输线响应；再决定是否需要加入从 PCB 几何算出的集总寄生效。

这说明外部 SPICE 链路可用，不代表已完成 PCB 电磁提取。

## 4. Gerber 级：gerber2ems + openEMS

### 4.1 推荐环境

|系统|建议方式|
|---|---|
| Linux（Debian/Ubuntu 优先） | 原生编译 openEMS 并安装 gerber2ems，最贴近上游文档的已验证路线 |
| macOS | openEMS 官方文档提示 Homebrew formula 已损坏/无人维护，需要手编译或改用 Linux/容器；不要把旧 brew formula 当可复现安装方法。可在 Linux 虚拟机/容器中运行 gerber2ems，宿主机保留嘉立创 EDA |
| Windows | openEMS v0.37.0 有官方 Windows 二进制；gerber2ems 最省事的方式是 Docker/WSL2/Linux VM。若容器方案不可用，按上游源码说明逐项验证 Python/Gerbv/openEMS 绑定，不能假定直接 `pip install` 足够 |

Docker Desktop/其他商业容器运行时的许可、安装权限与本机资源需单独确认；不要为了搭建 skill 自动接受许可。没有 Docker 时优先 Linux 环境或手动原生搭建；本机没有相应能力时如实报告缺少环境。

### 4.2 Docker 搭建（适合已有 Docker 的环境）

在 `gerber2ems` 仓库根目录：

```bash
git clone https://github.com/antmicro/gerber2ems.git
cd gerber2ems
# 需要可复现时记录 commit；仓库另有 v0.99.0 tag，按目标功能选择并验证
docker build -t gerber2ems:local .
docker run --rm gerber2ems:local --help
```

对实际仿真工作目录运行（将 `/abs/path/to/work` 替换为真实绝对路径）：

```bash
docker run --rm \
  --mount type=bind,source=/abs/path/to/work,target=/work \
  -w /work gerber2ems:local -a
```

镜像构建会安装 openEMS v0.37.0、Gerbv 和 Python 依赖；首次构建较耗时，且需要网络。镜像与提交版本要记录。

### 4.3 Ubuntu/Debian 原生搭建（按上游当前说明）

以下依赖来自 gerber2ems 当前 README；不同发行版/版本先运行其自带依赖检查，不要机械照抄到其他系统：

```bash
sudo apt update
sudo apt install \
  build-essential cmake git libhdf5-dev libvtk9-dev libboost-all-dev \
  libcgal-dev libtinyxml-dev qtbase5-dev libvtk9-qt-dev cython3 pip gerbv

git clone https://github.com/thliebig/openEMS-Project.git
cd openEMS-Project
git checkout v0.37.0
git submodule update --init --recursive
./update_openEMS.sh ~/opt/openEMS --python
cd ..

git clone https://github.com/antmicro/gerber2ems.git
cd gerber2ems
source ~/opt/openEMS/venv/bin/activate
python -m pip install .
gerber2ems --help
```

说明：

- 这些命令需要系统包/编译工具及网络；仅在任务确实要求搭建外部 SI 环境时执行，并记录安装路径、版本与失败日志。
- 当前 `gerber2ems` main 要求 Python ≥3.11；若系统 Python 较旧，不要在系统环境上强装依赖，使用已有 openEMS venv 或安装合适 Python 到隔离环境。v0.99.0 tag 对 Python 的要求不同，选版本时同步核对其 `pyproject.toml`。
- 原生编译 openEMS 可能依赖 Qt/VTK/CGAL/TinyXML 等大型库；若发行版包名或库版本不匹配，优先使用已验证的 Linux 容器或上游指定版本，再排查编译，不随意拼凑旧库。

### 4.4 冒烟测试与运行确认

Windows 便携环境中，将 `OPENEMS_INSTALL_PATH` 指向含求解器 DLL 的目录，并在本次进程的 `PATH` 中加入该目录、虚拟环境命令目录和 Gerbv 目录。先用该解释器导入 `CSXCAD`、`openEMS`，再确认子进程能调用 `gerbv` 转图。检查 `gerber2ems` 的工作目录含 `fab/`，无界面运行时可在进程内设 `MPLBACKEND=Agg`。无需改系统环境变量。

在仓库自带示例（如 `examples/stub_short`）中：

```bash
gerber2ems -a
```

或使用 Docker 将示例目录作为 `/work`。确认：

- Gerber/钻孔/叠层和端口几何成功建立，无缺失文件/单位错误；
- 运行日志中的最大时间步至少覆盖激励长度（上游提示建议 ≥3 倍脉冲长度，按实际收敛检查）；
- `ems/results` 中生成 S 参数/阻抗 CSV 和图，结果与示例/已知参考有合理对应；
- 若先达到时间步上限，保留日志，在副本延长仿真并复核终止条件。即使退出码为零且已生成 Touchstone，也要检查频率、有限值、端口激励、参考阻抗和无源性；区分独立激励得到的数据与按互易等假设补齐的矩阵项；
- 需要场查看时再使用 AppCSXCAD/ParaView；普通 S 参数/阻抗检查不必默认导出数百 GB 场数据。

## 5. gerber2ems 输入搭建步骤

1. **缩小仿真区域**：不要一开始仿真整板。从实际 Gerber/钻孔中截取要研究的单端线、差分对和必要参考平面区域，去除无关铜/器件；抑制无关耦合和网格规模。
2. **准备输入目录**：通常需要 `fab/` 内的各铜层 Gerber、PTH Excellon 钻孔、`stackup.json`、端口位置 `*-pos.csv` 和 `simulation.json`；按所用版本的 README/示例检查确切命名和单位。
3. **叠层参数必须真实**：在 `stackup.json` 填入各铜/介质层厚度、介电常数和损耗角等；使用实际板厂板材/叠层，不把通用 FR-4 数值当精确材料模型。单位、顺序与层名严格遵循版本格式。
4. **标记端口**：用位号（Designator）以 `SP` 开头的虚拟器件/位置记录端口；按仿真工具的端口方向、激励、终端阻抗和参考平面要求放置。端接的走线/铜区必须有端口或正确接地，不能留悬空网络。
5. **配置频段、端口、网格**：`simulation.json` 中确认频率范围、网格尺寸、时间步/总步数、端口和待仿真网络；网格应足以分辨线宽/间隙和关注频率的波长，且按示例/README 的准则设定。
6. **先生成几何再求解**：运行 `-g` 生成几何并用 AppCSXCAD 检查叠层、铜皮、过孔、端口和边界；验证后再 `-s` 求解、`-p` 后处理，或 `-a` 全流程。
7. **解释结果前检查有效性**：核对端口参考、网格收敛、能量衰减/时间步、材料损耗和 S 参数无源/因果等基本合理性；用一个已知阻抗/简单传输线或示例做校准。工具输出不是自动“合格”。

### 当前这些工具的明确边界

- `gerber2ems` 当前 README 说明：电容元件**不自动仿真**（高频下常用短接近似）；需要把相关元件按实际端接/等效模型处理，并核对这种近似是否适用于目标频率。
- 导出/生成的是无源互连的 S 参数/阻抗，不自动包含芯片 IBIS/AMI 驱动接收器；完整眼图/抖动/协议签核仍需带器件模型的 SI 工具。
- 仿真准确度依赖实际叠层、铜蚀刻形状、材料参数、过孔/连接器模型和端口设置；不要把未经校准的单一曲线当设计保证。

## 6. 搭建完成后的使用原则

- 先用内置仿真排除电路拓扑/模型问题，再用外部工具研究 PCB 几何；项目没有需要后布局 SI 的高速/敏感互连时，不强制搭建重型工具。
- 记录：工具版本/许可证、安装方式/路径、输入设计版本、Gerber/叠层来源、材料参数、端口/网格/频率设置、结果文件、模型限制和未验证项。
- 需要完整 IBIS/AMI、SerDes 或合规签核而开源栈无法覆盖时，如实说明能力缺口，转入经授权的商业 SI 工具/外部工程师流程，不用开源近似结果掩盖限制。
