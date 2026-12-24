# 阻抗规范来源与适用版本

本表用于证明“为什么给这个网络设这个阻抗”。它是来源索引，不替代标准原文。许多标准需购买或会员权限；可公开访问的器件/PHY 设计指南只能证明其明确适用的器件、速率、接口形态和版本，不能自动推广到整个接口家族。

本次版本核对日期：**2026-12-18**。

## 使用规则

1. 先确定实际协议、物理层、速率/代际、板级角色和拓扑，再选择对应版本。不要把接口总名称当成完整规范。
2. 规范或器件指南没有给出统一的 PCB 特征阻抗时，写“由项目/具体 PHY 指南确认”。只有“常见值”而无适用来源的，不得写入 PCB。
3. 主要依据应优先取项目采用的接口标准版本及实际主控、PHY、连接器/线缆厂商的布线指南。参考板、估算和论坛不作为硬规则。
4. 每条规则记录：标准编号/版本或器件指南编号/修订日期、适用速率与拓扑、目标阻抗和容差、允许层/参考层。不同来源不一致时进入待确认，不能挑一个最方便的值。

## MIPI 各物理层

| 接口/物理层 | 规范及当前版本 | 可用的数值依据与适用范围 |
|---|---|---|
| MIPI D-PHY | [MIPI D-PHY v3.6，2025-09-25](https://www.mipi.org/specifications/d-phy) | [AMD UG863 Rev.1.12，2026-06-16](https://docs.amd.com/r/en-US/ug863-versal-pcb-design/MIPI-D-PHY)：Versal 指南的 D-PHY 表中给出带状线差分阻抗 100 Ω ±10%。这是该指南的技术要求，不能代替其他 SoC/PHY 的检查 |
| MIPI C-PHY | [MIPI C-PHY v3.1，2025-12-15](https://www.mipi.org/specifications/c-phy) | [AMD UG863 Rev.1.12，2026-06-16](https://docs.amd.com/r/en-US/ug863-versal-pcb-design/MIPI-C-PHY)：适用于文中指定的 Versal X5IO bank；表中单端为 50 Ω（页面显示 +10%），三线内任意两线差分 100 Ω ±10%。必须将其作为三线组处理，且不能假定其他芯片也采用同样目标 |
| MIPI M-PHY | [MIPI M-PHY v6.0，2025-12-15](https://www.mipi.org/specifications/m-phy) | [AMD UG863 Rev.1.12，2026-06-16](https://docs.amd.com/r/en-US/ug863-versal-pcb-design/MIPI-M-PHY/UFS)：只适用于文中指定的 Versal AI Edge/Prime Gen2 bank 507 UFS host，所有差分对要求 100 Ω ±10%。其他 M-PHY gear/SoC 需另查 |
| MIPI A-PHY | [MIPI A-PHY v2.1，2026-09-17](https://www.mipi.org/specifications/a-phy) | 面向长距离车载 SerDes；不得沿用 D/C/M-PHY 的板级目标。按具体 A-PHY 版本、profile、介质（同轴/差分线）和 PHY 指南确定 |

MIPI 官方规范多为会员版。实际项目应以器件支持的具体 PHY 版本和该芯片原厂布线指南为准；公开网页上的单一芯片示例不是所有 MIPI 设计的默认值。

## LVDS 与相似接口

- **LVDS 标准/平衡互连接口**：`ANSI/TIA/EIA-644-A-2001`。TI 官方说明见 [Introduction to M-LVDS（SLLA108A，2013-01，Rev.A）](https://www.ti.com/lit/an/slla108a/slla108a.pdf) 和 [LVDS Owner's Manual，第 4 版，SNLA187（2008）](https://www.ti.com/lit/ug/snla187/snla187.pdf)。  
  644-A 的驱动器测试负载为 100 Ω；其平衡介质要求标称特性阻抗 **100–120 Ω**，在规定频段内变化不超过 10%（即 90–132 Ω），并要求 PCB 走线作为介质满足这些要求。因此不能把“LVDS 一律 100 Ω”写成无条件规则；目标应结合实际驱动器、接收端端接、连接器与线缆，常见受控介质取约 100 Ω。
- **M-LVDS** 是 `TIA/EIA-899`，驱动/端接环境与普通 LVDS 不同；参考 TI SLLA108A 的 50 Ω 多点端接说明。识别到 M-LVDS/B-LVDS 时不得沿用 644-A 规则。

## PCI Express

- 官方版本入口：[PCI-SIG PCI Express Base](https://pcisig.com/specification-overview/pci-express-base) 当前批准 `Revision 7.1（2026-09-17）`，并列出 6.x/5.x/4.x 等历史版本；[PCI Express CEM](https://pcisig.com/specification-overview/pci-express-cem) 当前 `Revision 6.0.1（2025-03-13）`。实际设计必须匹配 IP、连接器形态和采用的标准版本。
- [TI SNLA426《High-Speed PCB Layout for PCIe Gen 5》（2023-06）](https://www.ti.com/lit/an/snla426/snla426.pdf)：其 PCIe Gen5 布线说明指出 PCIe 数据差分阻抗要求范围为 70–100 Ω，面向 CEM 插卡互操作时采用 85 Ω 目标，100 MHz 差分参考时钟目标为 100 Ω。85 Ω 不是所有 PCIe/captive link 的通用值；参考时钟、数据和不同 CEM/SoC 要求须分开设置。

## HDMI

- 官方版本：[HDMI 2.2 Specification](https://www.hdmi.org/spec/hdmi2) 当前为 2.2，取代 2.1b 并继续引用 1.4b；2.1b 为 2023-08 发布的上一版本。实际项目按所实现 HDMI 版本与 IP 指南确定。
- 旧 TMDS（HDMI 1.4/2.0 常见）：[TI SPRAAR7J《High-Speed Interface Layout Guidelines》Rev.J（2023-02）](https://www.ti.com/lit/an/spraar7j/spraar7j.pdf) 的表 A-2 对 AM57xx/DRA7xx 给出 HDMI TMDS 差分 90/100/110 Ω（典型 100 Ω）。这是所列器件的设计参数，不能自动套到 FRL。
- HDMI 2.1 FRL：[Intel AN 952 Version 22.2（2022-06-21；在线文档更新至 2025-12-16）](https://docs.altera.com/r/docs/709310/current) 对 Arria 10/Stratix 10 的 HDMI 2.1 面板设计给出走线 90–100 Ω、以约 90 Ω 为目标以减小反射。该指南绑定指定 FPGA/IP，不应直接作为 HDMI 2.2 或所有 PHY 的默认值。

## DisplayPort 与 eDP

- 官方版本：[DisplayPort FAQ](https://www.displayport.org/faq/) 列明 DisplayPort 2.1b（2025-01 公布）取代 2.1a；[VESA eDP 1.5（2021-10-27）](https://vesa.org/featured-articles/vesa-publishes-embedded-displayport-standard-version-1-5/) 是 eDP 1.5 公告；[VESA Authorized Test Tools](https://vesa.org/authorized-test-tools/) 同时列出 eDP 2.0 测试适配器。具体产品可能采用不同 eDP 代际，应查实际显示控制器/面板要求。
- [TI SDAA295（2026-03）](https://www.ti.com/lit/an/sdaa295/sdaa295.pdf) 的 DP/eDP 布局说明给出：DP/eDP 直连走线 100 Ω ±10%；使用 eDP 连接器时为 85 Ω ±15%。这是具体实现/拓扑要求，写入项目时必须连同接口形态和器件来源记录，不能只写“DP 100 Ω”。

## SATA 与 SAS

- **SATA**：[Serial ATA Revision 3.5 Gold（2020-07-01，SATA-IO）](https://sata-io.org/system/files/specifications/SerialATA_Revision_3_5_Gold.pdf) 以 100 Ω 差分、25 Ω 共模作为信号/测试阻抗基准；其内部线缆/连接器表给出连接器差分 100 Ω ±15 Ω、线缆差分 100 Ω ±10 Ω 等不同对象的要求，不能把线缆容差当作 PCB 走线容差。
- **SAS**：[T10 草案状态页](https://www.t10.org/drafts.htm) 列出 `SAS-4 / INCITS 534-2019`、`SAS-4.1 / INCITS 567-2023`，以及处于 INCITS Approval 的 `SAS-5 / INCITS 561`（草案日期 2026-05-11）。SAS-4 的实现/连接器资料以约 100 Ω 差分为基准；SAS-4.1/SAS-5 的具体板级目标、速率和连接器方案必须按对应版本及控制器/PHY 指南重新核实，不能只沿用 SATA 规则。

## USB

- **USB 2.0**：[USB-IF 文档库](https://www.usb.org/documents) 保存 `USB 2.0 Specification` 原始 2000-04-27 版及至 2008 年的勘误/ECN（归档包日期 2025-06-03）；[TI SPRAAR7J Rev.J（2023-02）](https://www.ti.com/lit/an/spraar7j/spraar7j.pdf) 对所列 AM335x/AM437x/AM57xx 器件给出 D+/D− 差分 81/90/99 Ω（典型 90 Ω，约 ±10%），并单列共模阻抗。应查实际 USB 控制器/PHY 的 ECN 与布局要求。
- **USB 3.2**：官方 [USB 3.2 Revision 1.1，2022-06](https://www.usb.org/document-library/usb-32-revision-11-june-2022)。TI SPRAAR7J Rev.J 对所列 AM57xx 给出 SuperSpeed 差分 83.7/90/96.3 Ω（典型 90 Ω）；TI 的 TUSB73x0/TUSB501-Q1 器件指南给出的容差又不同。因此 90 Ω 可作为这些器件的核对起点，具体容差由控制器件指南决定。
- **USB4**：USB-IF 文档库当前提供 `USB4 Specification v2.0（2025-11）`。不能把 USB 3.2 的 90 Ω 直接用于所有 USB4：例如 [PICMG COM-HPC Carrier Design Guide R2.2（2024-02-16）](https://www.picmg.org/wp-content/uploads/PICMG_COMHPC_CDG_R2_2.pdf) 表 29 对载板给出的规则是 USB 3.2 Gen1 历史值 90 Ω、后续 85 Ω 可接受，Gen2/USB4 Gen2/3 为 85 Ω ±10%。这是 COM-HPC 载板指南，其他 USB4/Thunderbolt 产品仍以对应 USB-IF/控制器/重定时器指南为准。

## 以太网

- 官方基线：`IEEE Std 802.3-2022`（2022-05-13 批准，2022-07-29 发布）及截至查询日期仍有效的修订；IEEE 802.3 工作组 2026-07 状态文档列有 802.3dd/cs/db/ck/de 等已批准修订。项目应按实际 PHY 对应的速率、介质（铜缆/背板/光纤）和条款查版本。
- 铜缆 MDI：IEEE 802.3 以约 100 Ω 平衡双绞线为参考定义回波/接口性能；[TI SNLA387《Ethernet PHY PCB Design Layout Checklist》（2021-06，当前 PDF）](https://www.ti.com/lit/an/snla387/snla387.pdf) 建议 MDI 差分 100 Ω ±10%，并按实际线缆阻抗调整。PHY、磁性元件和线缆规范优先；不能把双绞线 MDI 的 100 Ω 自动移用到所有背板或单对以太网。

## DDR 与 LPDDR

- JEDEC 规范版本基线：DDR4 `JESD79-4D（2021）`；DDR5 `JESD79-5D（2025-11）`；LPDDR4 `JESD209-4E（2024-06）`；LPDDR5/5X `JESD209-5C（2023-06）`；LPDDR6 `JESD209-6（2025-07）`。标准版本必须与所选用内存及控制器支持矩阵一致。
- [AMD UG863 Rev.1.12（2026-06-16）](https://docs.amd.com/r/en-US/ug863-versal-pcb-design/Physical-Design-Rules-for-DDR5-Signals) 对指定 Versal 器件的 DDR5、[LPDDR5/5X](https://docs.amd.com/r/en-US/ug863-versal-pcb-design/Physical-Design-Rules-for-LPDDR5/5x-Signals) 给出单端 CAC/数据 40 Ω ±10%、差分时钟/选通 75 Ω ±10%。这只是所列控制器/接口的要求；其他代际、速率和控制器可能采用不同单端/差分目标，不能把 40/75 Ω 当成所有 DDR 的通用值。

## 非特征阻抗接口与 RF

- **I²C**：NXP `UM10204 Rev.7.0（2021-10-01）`。规范重点是电平、边沿时间、总线电容和上拉，不给 PCB 走线指定特征阻抗；按上升时间/电容/长度评估。
- **SPI/UART**：没有由单一标准组织统一规定 PCB 特征阻抗的电气规范；由实际控制器/收发器的数据手册、信号速率和边沿质量决定。不能凭接口名自动指定 50/100 Ω。
- **CAN**：[ISO 11898-2:2026，Edition 4（2026-05）](https://www.iso.org/standard/90697.html) 取代2024版，规定高速 CAN PMA 等；120 Ω 是总线/终端量级，不是普通 PCB CAN_H/CAN_L 单根走线的特征阻抗目标。
- **RS-485**：`TIA/EIA-485-A（1998）`。[TI SLLA272D《RS-485 Design Guide》Rev.D（2021-05）](https://www.ti.com/lit/an/slla272d/slla272d.pdf) 说明标准推荐约 120 Ω 特性阻抗的电缆，总线两端端接约 120 Ω；这是电缆/终端规则，不等于给每段 PCB 走线强制设 120 Ω 特征阻抗。
- **RF/同轴**：具体目标由仪器/连接器/线缆系统确定。例如 [IEC 61169-15:2021](https://webstore.iec.ch/en/publication/62310) 对应 SMA 50 Ω；其他同轴系列或视频系统可能不是50 Ω，不能统一套用。
