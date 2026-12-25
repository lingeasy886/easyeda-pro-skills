# easyeda-pro-skills

[English](./README.md) · **简体中文**

面向 **嘉立创 EDA 专业版（EasyEDA Pro / JLCEDA Pro V4.x）** 的 AI 智能体技能集。支持原理图设计、PCB 布局布线、立创商城选型、贴片成本优化和生产文件核验。

[![License: MIT](https://img.shields.io/badge/License-MIT-blue.svg)](./LICENSE)
[![EasyEDA Pro](https://img.shields.io/badge/EasyEDA_Pro-V4.x-0ea5e9.svg)](https://pro.lceda.cn/)
[![Agent Skills](https://img.shields.io/badge/Agent_Skills-Compatible-22c55e.svg)](#installation)

---

## ✨ 项目简介

这套开源技能适用于 **Antigravity、Codex、Claude Code、Cursor**，以及其他支持 `.agents/skills/` 的智能体。

可按任务单独使用一项技能，也可以串联三项技能。交接时请保留工程、板卡、版本和对应的检查记录。只读审查完成后输出报告，修改工程前须确认授权范围。

1. **原理图 → PCB**：交接同版 Protel2 网表、BOM、引脚与 NC 意图、器件手册和关键约束。纯排版保留修改前快照；电气或物料变化须明确确认。
2. **PCB → 制造**：核对结构、叠层、整网规则、布局、实际铜区、DRC、飞线及网表，记录版本与未验证项。确认保存状态后再采集同一版本的原生 BOM、CPL 和 Gerber。
3. **换料 → 设计回归**：先出方案并取得明确批准，再回原理图落实，核对 PCB 封装、焊盘和装配方向，重新采集与核验。仅询价、诊断或只读审查不写工程。

自动化检查覆盖导出数据中可验证的项目。视觉检查、工艺适用性、必要的独立审查和下单前实时 DFM 需要另行完成。仿真需单独明确确认，默认跳过。

---

## 🧭 技能维护原则

示例使用 `U1`、`R1`、`VIN`、`SIG_A` 等通用名称。可以引用平台内置常量和公开的制造工艺标准。

技能与脚本必须保持**项目无关、可复用**，禁止把当前或历史测试项目的 UUID、板名/项目名、专属网络名/规则类名/层名、精确坐标窗口、绑定项目的位号/器件示例或临时路径/结果写入 `skills/**`。项目专属内容应留在项目工程或通过 `--spec`/参数/输入文件注入；脚本默认值必须通用。完整维护要求与修改前检查流程见 [AGENTS.md](./AGENTS.md)。

---

## 📸 实例展示：四页 UVLED 驱动电路

以下四页原理图由 `easyeda-pro-schematic` 在嘉立创 EDA 专业版 V4.x 中完成绘制、连线、检查和导出。设计时共有 **167 个有库存的立创官方贴片器件，涉及 67 个料号**。无源器件中 98.5% 采用 0402 封装，15 个模块框均与网格对齐。DRC 为 **0 错误、0 警告**，未发现单引脚网络、导线穿越器件本体或模块框重叠。

| 第 1 页：目录与系统框图（非电气页） | 第 2 页：升压、调整管与恒流恒压环路 |
| :---: | :---: |
| [![00_Index_BlockDiagram](./assets/examples/uvled-driver/00_Index_BlockDiagram.png)](./assets/examples/uvled-driver/00_Index_BlockDiagram.png) | [![01_Power_CC_CV](./assets/examples/uvled-driver/01_Power_CC_CV.png)](./assets/examples/uvled-driver/01_Power_CC_CV.png) |
| **第 3 页：双基准、双通道 16 位 DAC 和 24 位 ADC** | **第 4 页：ESP32-S3、USB-C 和 RS485** |
| [![02_Ref_DAC_ADC](./assets/examples/uvled-driver/02_Ref_DAC_ADC.png)](./assets/examples/uvled-driver/02_Ref_DAC_ADC.png) | [![03_MCU_USB_RS485](./assets/examples/uvled-driver/03_MCU_USB_RS485.png)](./assets/examples/uvled-driver/03_MCU_USB_RS485.png) |

> 点击任意预览图即可查看编辑器导出的 PNG 原图（1676 × 1191）。

### 原生替换标题栏标志

`replaceTitleBlockLogo()` 直接替换图框符号（`Sheet-Symbol`）内的标志，保留 PNG 透明背景，按原始宽高比居中并留出内边距。图框上没有浮动遮盖对象，作者栏自动填入当前账户名称。

![标题栏标志替换效果](./assets/examples/uvled-driver/titleblock_logo_zoom.png)

---

## 📦 技能清单

| 技能 | 状态 | 主要功能 |
| :--- | :---: | :--- |
| [`easyeda-pro-schematic`](./skills/easyeda-pro-schematic/SKILL.md) | ✅ 可用 | 只读导出、视觉预览、基线对比、电路设计、可选库存查询与仿真、DRC、几何及 PNG 检查 |
| [`easyeda-pro-pcb`](./skills/easyeda-pro-pcb/SKILL.md) | 🧪 预览版 | 只读审查、局部修改、整板设计、叠层与布线规则、DRC、飞线、网络拓扑及布线几何检查 |
| [`easyeda-pro-bom-dfm`](./skills/easyeda-pro-bom-dfm/SKILL.md) | ✅ 可用 | 基础库替代料、飞达成本、批准记录、制造诊断、发布核验、文件清单与校验和 |

---

## 🗂️ 目录结构

```text
easyeda-pro-skills/
├── README.md                                    # 英文说明
├── README.zh-CN.md                               # 简体中文说明
├── AGENTS.md                                    # 仓库维护规则
├── tests/                                       # 离线设计检查和模拟 EDA 导出测试
├── LICENSE
├── .gitignore
├── install.sh                                   # 全局安装脚本
├── assets/
│   └── examples/
│       └── uvled-driver/                        # 四页 UVLED 驱动原理图示例
│           ├── 00_Index_BlockDiagram.png
│           ├── 01_Power_CC_CV.png
│           ├── 02_Ref_DAC_ADC.png
│           ├── 03_MCU_USB_RS485.png
│           └── titleblock_logo_zoom.png
└── skills/
    ├── easyeda-pro-schematic/
    │   ├── SKILL.md                             # 连接编辑器及原理图设计的八个阶段
    │   ├── references/
    │   │   ├── change_preview_and_confirmation.md # 视觉预览与执行确认
    │   │   ├── simulation_verification.md        # 可选仿真与验证记录
    │   │   ├── rules_and_aesthetics.md          # 工程规范、视觉要求与交付清单
    │   │   ├── independent_review.md            # 独立只读审查任务和判定标准
    │   │   └── easyeda_pro_api_pitfalls.md      # 命令行与接口实测注意事项
    │   └── scripts/
    │       ├── easyeda_common_helpers.js        # 原理图绘制、标注、图框标志替换等辅助函数
    │       ├── verify_and_export.js             # DRC、网表、BOM、几何检查及官方 PNG 导出
    │       ├── run_spice_baseline.py            # 经确认后运行 ngspice 分压基准和独立容差角点
    │       └── audit_schematic.py               # 原理图质量检查与可选库存查询
    ├── easyeda-pro-pcb/
    │   ├── SKILL.md                             # PCB 布局与审查流程
    │   ├── references/
    │   │   ├── pcb_standards_and_rules.md       # 结构、制造和电气约束及标准来源
    │   │   ├── design_rules_workflow.md         # 整网规则、制造基线、阻抗计算与增量修改
    │   │   ├── impedance_calculation.md         # 信号分类、阻抗目标、候选方案及布线后检查
    │   │   ├── impedance_sources.md             # 接口阻抗标准、版本与适用范围
    │   │   ├── differential_and_length_matching.md # 差分布线、并行等长、对内与对间长度及延迟匹配
    │   │   ├── high_speed_layout_practices.md   # 保护线、回流孔、C-PHY、支线与射频布局
    │   │   ├── functional_layout.md             # 功能分组、布线通道、关键路径与分层走向
    │   │   ├── component_underbody_keepout.md   # 器件本体下方的禁布与净距要求
    │   │   ├── routing_rules_and_craftsmanship.md # 布线检查与可选配置
    │   │   ├── stitching_vias_and_thermal.md    # 接地、回流与散热过孔
    │   │   ├── silkscreen_rules.md              # 装配标识和极性标注
    │   │   ├── independent_pcb_review.md        # 独立审查标准
    │   │   ├── layout_preview_and_confirmation.md # 布局与布线前的方案预览和确认
    │   │   ├── simulation_and_si_workflow.md    # 内置仿真、PCB 约束与外部信号完整性分析
    │   │   ├── simulation_tool_installation.md  # 仿真工具选型、安装与基于 Gerber 的分析环境
    │   │   ├── easyeda_fabrication_reference.md  # 立创叠层、工艺资料、计算器参数及官方链接
    │   │   ├── low_leakage.md                   # 高阻和低漏电设计注意事项
    │   │   ├── pcb_aesthetics_and_layout.md     # 布局对齐与装配标识
    │   │   └── easyeda_pro_pcb_api_pitfalls.md  # 实测命令行约定与常见异常
    │   └── scripts/
    │       ├── easyeda_pcb_helpers.js           # 毫米制布局辅助函数和命令组
    │       ├── verify_pcb.js                    # 当前 PCB 的 DRC、飞线、器件焊盘及 DFM 可用性
    │       ├── export_pcb_routing_snapshot.js    # 只读采集层、规则与几何数据
    │       ├── audit_routing_quality.py          # 布线检查与缺失证据报告
    │       ├── compare_pcb_nets.py              # 比对 Protel2、PCB 与可选飞针数据
    │       ├── compare_drills.py                # 快照与通孔钻孔文件核对
    │       ├── run_tem_baseline.py              # 经确认后运行 openEMS 双网格 TEM 基准
    │       └── check_simulation_tools.sh        # 只读检查本地 SPICE 和 openEMS 运行条件
    └── easyeda-pro-bom-dfm/
        ├── SKILL.md                             # 替代料、换线成本、核验与发布流程
        ├── references/
        │   ├── spec_and_candidates.md           # 配置文件和候选料格式
        │   ├── substitution_policy.md           # 兼容规则、受保护类别、锁定与批准流程
        │   ├── feeder_change_cost_model.md      # 飞达、扩展库、最小起订量及求解方法
        │   ├── manufacturing_checks.md          # BOM、CPL、Gerber、DRC、库存与批准检查
        │   ├── release_package_spec.md          # 发布目录、清单、校验和及交接要求
        │   └── easyeda_bom_dfm_api_notes.md     # 制造导出及立创商城接口说明
        └── scripts/
            ├── bom_dfm.py                       # 查询、搜索、规划、批准、采集、核验、打包与发布
            ├── export_manufacturing.js          # 只读采集 PCB 快照和原生制造文件
            ├── search_candidates.js             # 只读检索器件库候选料
            ├── bomdfm_lib/                      # 规划、计价、立创商城查询、核验与打包
            └── tests/test_bom_dfm.py            # 合成数据单元测试及集成测试
```

---

<a id="installation"></a>
## 🚀 安装

### 方式一：全局安装（推荐）

**请先备份本地修改。** `install.sh` 会替换已有的同名技能目录。

```bash
git clone https://github.com/lingeasy886/easyeda-pro-skills.git
cd easyeda-pro-skills
chmod +x install.sh
./install.sh
```

安装脚本还会更新已有的 T3 Antigravity 技能目录。默认安装位置：
- `~/.gemini/config/skills/` (Antigravity)
- `~/.agents/skills/`（标准智能体技能目录）
- `~/.codex/skills/` (Codex)
- `~/.claude/skills/` (Claude Code)

### 方式二：安装到团队项目仓库

在克隆的技能仓库根目录执行以下命令，将 `/path/to/your-hardware-project` 换成实际硬件项目路径：

```bash
mkdir -p /path/to/your-hardware-project/.agents/skills
cp -R skills/easyeda-pro-schematic skills/easyeda-pro-pcb skills/easyeda-pro-bom-dfm /path/to/your-hardware-project/.agents/skills/
```

---

## 🛠️ 使用示例

### 1. 直接向智能体描述任务

安装后，打开嘉立创 EDA 专业版中的目标工程，即可向智能体提出以下要求：

- “设计一级降压电源和后级 LDO。优先选择基础库器件，选型前检查额定参数、功耗和库存，最后报告 DRC 结果。”
- “只精修原理图排版：消除导线穿器件本体、对齐分区框与标签。保留器件属性和 NC，比较修改前后网表、BOM 并逐页检查导出图。”
- “将我们团队的透明 LOGO（`eda/assets/logo.png`）原生替换进当前工程的标题栏图框，不要遮盖叠加也不要拉伸变形。”
- “在嘉立创 EDA 专业版中布局当前 PCB。先查工程内的结构图，保留立创官方封装，按信号和回流路径安排接口，并核对制造层。”
- “对当前工程做一次 SMT 降本评审：在保持参数不降级、锁定料不变的前提下优先 LCSC Basic 替代料，结合现有产线飞达状态和 MOQ 优化换线成本；先出可审阅方案，经我确认后再改，最后做 BOM / CPL / Gerber 一键核验和发布打包。”

### 2. 核对当前 PCB

以下 Bash 示例中，将 `LCEDA_PRO_CLI` 设为编辑器可执行文件路径，将 `SESSION` 设为当前会话 ID。每次采集使用新的输出路径。激活目标 PCB，采集期间保持设计不变。只读审查时记录需要重铺的铜区；获得修改授权后才能重铺并重新采集。

```bash
pcb=skills/easyeda-pro-pcb/scripts
env -u ELECTRON_RUN_AS_NODE "$LCEDA_PRO_CLI" invoke --session "$SESSION" --code-file "$pcb/verify_pcb.js" > pcb-audit.json
python3 "$pcb/compare_pcb_nets.py" board.net pcb-audit.json
env -u ELECTRON_RUN_AS_NODE "$LCEDA_PRO_CLI" invoke --session "$SESSION" --code-file "$pcb/export_pcb_routing_snapshot.js" > routing.json
python3 "$pcb/audit_routing_quality.py" routing.json --out routing-report.json
```

使用同一版本的嘉立创 Protel2 网表 `board.net`。分别核对 `value.electricalChecksPassed`、网络拓扑和布线审计结果。需要检查[项目约束](./skills/easyeda-pro-pcb/references/routing_rules_and_craftsmanship.md#审计范围与配置)时，在最后一条命令中追加 `--spec routing-spec.json`。缺少规则或飞线证据不完整时，对应检查无法通过。另行检查实际铜区、隔离距离和装配情况。关键变更和整板交付请参阅[独立审查规范](./skills/easyeda-pro-pcb/references/independent_pcb_review.md)。

### 3. 检查原理图并比较修改前后的版本

先打开目标原理图中的任意一页。涉及多份原理图时，逐份执行，每次使用新的输出目录。

```bash
sch=skills/easyeda-pro-schematic/scripts
env -u ELECTRON_RUN_AS_NODE "$LCEDA_PRO_CLI" invoke --session "$SESSION" --code-file "$sch/verify_and_export.js" > before.json
python3 "$sch/audit_schematic.py" before.json --out-dir before-review

# 仅在获准完成排版修改后，使用同一导出脚本再次采集：
env -u ELECTRON_RUN_AS_NODE "$LCEDA_PRO_CLI" invoke --session "$SESSION" --code-file "$sch/verify_and_export.js" > after.json
python3 "$sch/audit_schematic.py" after.json --baseline before.json --out-dir after-review
```

导出脚本会逐页读取当前原理图，不保存页面。未传入 `--baseline` 时，`parity` 为 `null`。纯排版修改需比较工程身份、页序、器件属性、BOM、引脚及 NC 状态、端子分组和网络名称。逐页查看官方导出图，包括未修改的页面。只有通过一致性验证的纯排版修改才适用[第 8 阶段的豁免条件](./skills/easyeda-pro-schematic/SKILL.md)。新设计、电气或 BOM 变更以及用户明确要求审查的任务，均需进行[独立审查](./skills/easyeda-pro-schematic/references/independent_review.md)。

### 4. 制造诊断与发布

确认 PCB 已保存且版本正确，准备好[制造配置](./skills/easyeda-pro-bom-dfm/references/spec_and_candidates.md)。以下示例适用于未换料的工程：

```bash
dfm=skills/easyeda-pro-bom-dfm/scripts/bom_dfm.py
python3 "$dfm" collect --session "$SESSION" --out-dir capture
python3 "$dfm" verify capture/manufacturing.json --spec spec.json --out-dir diagnostic
# 仅在准备正式发布时执行：
python3 "$dfm" package capture/manufacturing.json --spec spec.json --out-dir release
```

`verify` 用于诊断。`package` 和 `release` 会基于原始快照重新执行[正式核验](./skills/easyeda-pro-bom-dfm/references/manufacturing_checks.md)。如有已批准的换料方案，核验和打包命令都要追加 `--approved-plan approved_plan.json`。下单前复核警告、生产图纸和实时库存。每次发布使用新的目录及压缩包名称。

---

## ✅ 原理图自动化检查

任一检查失败时，`audit_schematic.py` 会返回非零退出码。

| 检查项 | 通过条件 |
| :--- | :--- |
| 官方 DRC（`eda.sch_Drc.check`） | 0 错误、0 警告 |
| 检查资料 | 页面统计、BOM 数量和导出图片数量与各自记录一致，具备 DRC 结果和电路页网表 |
| Protel2 网表 | 无单引脚网络 |
| 模块框 | 模块框之间无重叠 |
| 器件与网络标志间距 | 器件及网络标志本体无重叠，包括多引脚芯片内部区域 |
| 网络标签与芯片间距 | 按水平标签估算的范围与多引脚器件本体无重叠 |
| 导线净距 | 未检测到正交导线穿越器件本体或干扰网络标志 |
| 短折线 | 非网络标志导线上，无两段长度均 `<= 6.5u` 的直角折线 |
| 网络标签锚点 | 无中心锚定标签（`alignMode` 为 `4`、`5` 或 `6`） |
| 平行总线间距 | 未检测到间距 `0.5u < spacing <= 5.5u` 且重叠长度 `overlap >= 25u` 的线对 |
| 立创商城库存（`--check-lcsc`） | 纳入 BOM 的器件均有料号且查询库存大于零；生产批量所需库存另行核对 |

PNG 检查覆盖文件结构和 CRC 校验。图像内容、对齐效果和可读性仍需人工查看。

### 离线回归测试

```bash
python3 -m unittest discover -s tests -q
python3 -m unittest discover -s skills/easyeda-pro-bom-dfm/scripts/tests -q
node --test tests/exporters.test.js
```

JavaScript 测试使用模拟的 EDA 接口。用于正式生产导出前，请在实际安装的编辑器版本中验证兼容性。

PCB 只读回归时，保持板卡不变，连续采集两次，审计第二份快照时追加 `--repeat-of first.json`。检查参考层前先确认实际铺铜路径的比例和 Y 轴方向。执行 `bash skills/easyeda-pro-pcb/scripts/check_simulation_tools.sh spice` 或将 `spice` 换成 `si`，可检查外部命令是否可用，过程中不会启动求解器。

---

## 🤝 参与贡献

欢迎提交问题和合并请求，尤其是以下方向：
- 补充 Windows、Linux 命令行工具路径和嘉立创 EDA 专业版 V4/V5 接口兼容性说明；
- 扩展 `easyeda-pro-pcb` 支持的板型、制造工艺和导出格式；
- 提供可复用的电路模块模板，例如 USB-C PD、RS485、CAN、精密模拟前端和单片机最小系统。

---

## 📄 许可证

本项目采用 [MIT 许可证](./LICENSE)。
