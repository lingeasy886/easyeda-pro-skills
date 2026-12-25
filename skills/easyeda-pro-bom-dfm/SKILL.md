---
name: easyeda-pro-bom-dfm
description: >-
  LCSC Basic-part substitution, SMT feeder-change cost optimization, and one-click
  BOM / CPL / Gerber verification plus release packaging for JLCEDA Pro (嘉立创 EDA
  专业版 / EasyEDA Pro). Use when the user asks to find or approve Basic-part
  substitutes, reduce SMT feeder changes / Extended-part fees / unique part count,
  plan and cost a build, verify production BOM, pick-and-place (CPL) and Gerber
  files, audit an approved substitution, or package a manufacturing release.
metadata:
  version: "0.1.0"
---

# 嘉立创 EDA 专业版 BOM / DFM 与发布包技能

> **维护约定**：修改本技能前先读仓库根目录 `AGENTS.md`。技能必须保持项目无关；禁止写入具体项目的 UUID、板名、项目专用网络/规则/层名、坐标窗口或绑定项目的位号/料号示例。费用、锁定清单、兼容约束、CPL 排除项均通过 `--spec` 输入文件提供，脚本默认值保持通用。

本技能闭环：**基线快照 → LCSC 数据与候选 → 兼容/Basic 筛选 → 飞达换线成本优化 → 人工批准 → 最小范围落实 → 一键 BOM/CPL/Gerber 核验 → 不可变发布包**。默认读取真实工程数据；只有 Stage 4 的已批准替换会改动原理图/PCB，且必须按 `easyeda-pro-schematic` / `easyeda-pro-pcb` 的确认与质检流程执行。

按任务选择入口：只做成本评估时止于 Stage 3 预览；只做制造诊断时直接使用同版快照执行 Stage 5 `verify`；无换料的发布从 Stage 0 转 Stage 5–6。已批准换料先对照原理图与 PCB 基线，完成 Stage 4 回读与对应设计验收后再发布。任何 CLI 子命令都不会代替设计技能写入工程。

## 不可违反的规则

1. **先读后写、先批后改**：`collect`、`queries`、`search`、`plan`、`verify`、`release --raw` 只读；`plan` 不会改动实时工程。任何器件/BOM/封装变更都必须在 `plan.html` 预览后获得使用者**明确确认**，并用 `approve` 记录 `approvedBy`、`note`、`approvedAt` 与 `planId`。不得由代理自行批准，不得跳过确认。
2. **锁定与安全边界**：使用者指定/已确认的器件、`--spec` 中 `locks` 锁定的位号或 LCSC 编号一律不可替换。晶振/振荡器/RF/天线、保险丝、连接器、继电器、变压器、电源模块、电池、采样电阻/电流检测、基准源、隔离器件、光耦、LED/激光、传感器、开关等默认归为 `protectedCategories`，只有规则显式 `allowProtected`（或全局 `allowProtectedSubstitutes`）并完成工程复核后才可出现候选。用户锁定属性（型号、值、封装、供应商编号）不得被“自动合并”悄悄改掉。
3. **不降级、不猜参数**：替代料必须通过全部兼容约束且不降低额定电压/电流/功率/精度/温漂/介质/耐温/时序/可靠性或安全裕量。参数缺失、库料无 JLCEDA 器件/封装关联、库存未知都视为不合格，不能以“差不多”通过。`strict_inferred` 只对 LCSC 主参数做严格相等推断，风险高于显式 `requirements`，在方案中明确标记。
4. **Basic 优先但按总成本决策**：优先 Basic、库存充足、封装/引脚兼容的料；同时比较采购成本（含 MOQ、卷带取整、安全库存）、Extended 料附加费、飞达上料/换线/卸料、卷料准备与重复料号合并，而不是只比单价。费用来自 `spec.costModel`，是决策参数，不是供应商报价；结果必须标注币种与计算假设。
5. **数据必须可追溯**：BOM 以工程 `addIntoBom` 与 PCB 器件快照为准；CPL 以官方原生导出为坐标真值并回比 PCB 快照；Gerber 必须是官方导出的 ZIP。不得手改 Gerber/CPL，不得用缓存截图冒充官方导出；同一发布包必须来自同一次 PCB 快照、同一 `revision`、同一 `buildQuantity`。
6. **发布门禁不可绕过**：项目/Board/PCB 身份、`revision`、DRC、飞线、BOM 完整性、BOM↔CPL↔PCB 一致性、Gerber 层/钻孔/钢网/外框结构、选定时的库存门禁和已批准方案一致性，任何一项为 `FAIL` 都不得生成发布包。警告必须写入报告并由交付人复核；未执行的检查要写 `skipped`，不能写成通过。
7. **结构核验不等于工厂 DFM 签核**：本技能的 Gerber 检查覆盖包完整性、层覆盖、外框/坐标范围、钻孔/Excellon 结构等；最终制造能力、阻抗、拼板、工艺边、贴片方向与可贴装性仍以 JLCEDA Pro / 嘉立创下单前 DFM 与工程确认为准。
8. **不可变发布**：每次修复后使用新的输出目录与新 `revision`（或明确的版本标识）重新生成；不覆盖已有发布目录/ZIP，不手改已发布包内的 CSV/JSON。旧包保留用于追溯。
9. **最小改动、项目配置外置**：只替换已批准的位号/料号；不改无关器件、布局、规则。所有项目相关的费用、锁定、CPL 排除、约束和身份校验都放在 `--spec` / `--candidates`，不得写进脚本。

## 输入、输出与角色

| 角色 | 文件 | 说明 |
| :--- | :--- | :--- |
| 身份与门禁配置 | `--spec <spec.json>` | `revision`、`buildQuantity`、`identity`、`costModel`、`locks`、`requirements`、`protectedCategories`、`cpl`、`checks`、`stock`、`limits`、`search` |
| 候选池 | `--candidates <candidates.json\|csv>` | JLCEDA 库搜索结果或人工/AI 整理的候选；含 LCSC、参数、`jlcDeviceUuid`、`jlcFootprint` 等 |
| LCSC 缓存 | `--lcsc-cache <dir>` | 每个 LCSC 编号的详情 JSON；离线/可复现运行必需 |
| 制造快照 | `export_manufacturing.js` 输出 | PCB 器件、坐标/层/焊盘类型、DRC/飞线、叠层、原生 BOM/CPL/Gerber |
| 批准档案 | `approved_plan.json` | 有换料时将 `planId` 写入发布配置 `approvedPlanId`，核验和打包均传 `--approved-plan`；未设 ID 且未传文件时不检查换料 |
| 发布目录 | `--out-dir <fresh-dir>` | BOM、CPL、Gerber、核验证据、清单、校验和、README 与 ZIP |

完整字段与示例见 [spec 与候选格式](references/spec_and_candidates.md)、[发布包规范](references/release_package_spec.md) 与 [BOM/CPL/Gerber 核验细则](references/manufacturing_checks.md)。

## Stage 0 — 确认对象并采集只读基线

1. `env -u ELECTRON_RUN_AS_NODE "<LCEDA-Pro>" session list` 找到使用者当前工程会话。让使用者在 JLCEDA Pro 中激活目标 PCB 并**保存**；不要在未保存或活动文档不是目标 PCB 时导出。确认一个工程里若有多块 Board/PCB，不凭窗口标题猜对象。
2. 采集基线（只读，不切页、不导入、不保存）：
   ```bash
   python3 <SKILL_DIR>/scripts/bom_dfm.py collect \
     --session <LIVE_SESSION_ID> \
     --out-dir ./eda/bom-dfm/<revision>/capture
   ```
   也可由 `LCEDA-Pro invoke --code-file <SKILL_DIR>/scripts/export_manufacturing.js` 得到 JSON 后传给 `plan` / `verify` / `release --raw`。脚本返回 `exportErrors` 必须逐条处理；`nativeBom`/`nativeCpl`/`gerber` 任一缺失都不能进入发布。
3. `queries`、`plan` 和正式发布要求工程、Board、PCB 身份完整，`board.pcbUuid`、`pcb.parentProjectUuid` 必须分别指向目标 PCB 和工程。建议在 `spec.identity` 中另填 `projectUuid`、`boardUuid`、`pcbUuid` 作为独立期望值。在 `spec.revision` 中填写版本，另存名称、叠层、采集时间及基线哈希。多板或多版本时明确本次发布的唯一对象。
4. 若没有现成 `spec.json`，按项目实际准备：`buildQuantity`、币种、费用参数与当前产线已装载料（`costModel.lineState`）、锁定清单、受保护类别、兼容规则、CPL 排除/纳入位号、检查阈值。可参考 [替代与批准策略](references/substitution_policy.md) 与 [飞达换线成本模型](references/feeder_change_cost_model.md)。

## Stage 1 — BOM 归一化、LCSC 数据与候选发现

1. BOM 范围为 PCB 中 `addIntoBom=true` 的器件，按位号自然排序。缺少有效 LCSC C 编号、缺封装、同一 LCSC 对应冲突的值/封装，均不得继续做替代优化；先修数据。
2. 用 `plan` 的在线/缓存路径取得每个基线料与候选料的 LCSC 详情：`stockNumber`、`smtLabel`（`BASE`=Basic / `EXPAND`=Extended）、MOQ/卷带包装、阶梯价、币种、参数（含 `isMain` 标记）与数据时间。缺基线元数据时 `plan` 会明确报错；先联网填充 `--lcsc-cache`，不要靠猜。
3. 生成搜索词并用当前 JLCEDA 综合库（系统库，非工程库）搜索候选：
   ```bash
   python3 <SKILL_DIR>/scripts/bom_dfm.py queries \
     capture/manufacturing.json --spec spec.json --out queries.json

   python3 <SKILL_DIR>/scripts/bom_dfm.py search \
     --session <LIVE_SESSION_ID> --queries queries.json --out candidates.json
   ```
   `queries` 会跳过锁定组；默认搜索词为 `<值> <封装> basic`，可在规则中用 `searchQuery`/`searchLimit` 覆盖，或改用 `defaultSuffix`。`search` 返回 JLCEDA 器件记录（含 `Supplier Part`、属性、符号/封装 UUID）；检索是只读的。也可以在候选文件中加入人工整理并核对过的候选（JSON/CSV，字段见格式参考）。
4. 候选池随工程/版本存档；记录抓取时间。LCSC 库存与价格是时点快照，下单时必须复核，不能把规划快照当作实时保证。

## Stage 2 — 兼容性与 Basic 替代评估

`plan` 对每个 BOM 组依次执行：

- **归属规则**：`locks` 始终生效。`requirements[].match` 的各字段同时满足才算命中，优先取首条命中的 `locked:true` 规则，否则取首条命中规则。未命中时使用 `strict_inferred`：按基线类别、值、封装及 `isMain` 主参数严格相等筛选，仍需工程复核和人工批准。
- **隐式护栏**：除非规则显式 `allowValueChange` / `allowFootprintChange`，自动加入“值相等”和“封装/焊盘类别相等”约束。`value`/`package` 必须大小写无关且带单位归一化比较（`100nF == 0.1uF`、`50V >= 16V`）；不能解析的约束（如范围/复合温漂单位）按文本比较，比较失败即拒绝。
- **候选硬门槛**：必须满足全部约束；默认必须是 Basic（`allowExtendedSubstitutes` 才能放宽）；库存必须覆盖 `需求 = 单板用量 × buildQuantity × (1 + safetyStockPct/100) + minStockBuffer`；必须有可解析阶梯价和相同币种；默认必须有 JLCEDA 器件 UUID 与目标封装名（`requireJlcDevice` / `requireTargetFootprint`）；保护类别默认拒绝。
- **记录证据**：每个合格候选保留逐项约束（要求值、实际值、通过/失败）、数据来源（网络/缓存/候选快照）、库存/阶梯价假设与风险标记；每个被拒候选保留原因，方便复核和调整规则。
- **已有料合并**：BOM 中已经使用的 LCSC 料自动作为其它组的合并候选（无需搜索结果命中）。若它满足另一组的全部约束，优化器可以把两组统一到同一料号，省掉一个飞达位以及可能的 Extended 附加费；计划会带 `existing_bom_part_consolidation` 风险标记，仍需人工确认。

按器件族复核额定值/裕量、极性/引脚、封装/焊盘、温度/精度/介质、生命周期与替代认证；详细检查表见 [替代与批准策略](references/substitution_policy.md)。若候选通过程序筛选但参数表仍有疑点，不得把它写成“已验证兼容”；要么补证据，要么留在待确认状态。

## Stage 3 — 飞达换线成本优化与方案预览

1. **模型**：飞达位按 `(LCSC, side)` 计数，唯一料按 LCSC 计数。总成本 =
   `采购成本（按需求/安全库存/MOQ/包装取整后命中阶梯价）`
   `+ 未装载飞达位的上料成本`
   `+ 被替换的已装载飞达位的卸料/换线成本`
   `+ 每个 Extended 唯一料的附加费`
   `+ 每个唯一料的卷料/准备成本`
   `+ 可选的剩余库存残值抵扣`。
   `costModel.lineState` 记录当前已装载的 `(LCSC, side)`；未提供时视作空线，所有飞达位都计上料费。`feederUnloadCost` 只对“基线在用且被本次替换移除、同时已在线上”的飞达位计费。合并同一 LCSC 的多组位号可共享上料/扩展费；换封装、换值或跨面使用要按实际飞达位重新计算。公式与示例见 [飞达换线成本模型](references/feeder_change_cost_model.md)。
2. **求解**：按共享候选 LCSC 把 BOM 组划分为连通分量；选项乘积小于 `solver.exactEnumerationLimit` 时精确枚举，否则用 `solver.beamWidth` 的有界 beam search，并明确标注 `exact` / `heuristic_beam`。启发式结果不是全局最优证明。总成本相同则优先更少唯一料/飞达位/风险标记；不优于基线就保持原 BOM。可选 `limits.maxUniqueParts` / `maxUniquePerSide` 超限时会回退或提示，不能偷偷放宽。
3. **出方案**：
   ```bash
   python3 <SKILL_DIR>/scripts/bom_dfm.py plan \
     capture/manufacturing.json --spec spec.json \
     --candidates candidates.json --lcsc-cache ./eda/lcsc-cache \
     --out-dir ./eda/bom-dfm/<revision>/plan
   ```
   产物：`plan.json`（机器可读+证据）、`plan.html`（给使用者看的对照预览）、`changes.csv`（变更清单）。离线可复现时加 `--offline`；缺缓存会报错而不是静默降级。
4. **必须预览并等待确认**：向使用者展示 `plan.html`，说明基线 vs 优化后的总成本、采购/飞达/扩展费分项、唯一料/飞达位/Extended 数变化、每条替换的位号/原料/新料、兼容证据、库存、封装变化风险、锁定项与所有警告。不得只报“省了多少钱”而省略风险或假设。
5. 使用者提出修改时，更新 `--spec` / 候选 / 费用模型后重新 `plan`（新目录）。没有变更时 `plan` 返回 `NO_CHANGE_RECOMMENDED`；不要为了制造变更而放宽约束。
6. **记录批准**（仅使用者明确确认后）：
   ```bash
   python3 <SKILL_DIR>/scripts/bom_dfm.py approve \
     ./eda/bom-dfm/<revision>/plan/plan.json \
     --out ./eda/bom-dfm/<revision>/plan/approved_plan.json \
     --approved-by "<explicit approver>" --note "<scope / conditions>"
   ```
   `planId` 绑定格式版本、工程/Board/PCB 身份、修订版、装配数量、基线与目标签名及完整 `changes`。`approve` 校验这些字段，记录批准人、时间与 `planDigest`。旧算法生成的方案或部分批准必须重出方案并重新确认。摘要只能核对文件内容，另存使用者的明确批准记录。

## Stage 4 — 落实已批准替换（唯一允许写工程的地方）

1. 校验 `approved_plan.json` 完整性，并逐位号核对执行前快照与 `baselineSignature`。不符时暂停，核实是否已部分执行或基线发生变化。只处理 `changes[]` 列出的 `refs`、`from.lcsc → to.lcsc`、目标值/封装。
2. 通过 `easyeda-pro-schematic` 的确认/替换流程在 JLCEDA Pro 中把目标位号换为已批准的新器件（系统库，核对 `jlcDeviceUuid`、`jlcFootprintUuid`、LCSC 编号、制造商料号、值/Basic 级别）。同步/核对 PCB 时按 `easyeda-pro-pcb` 规则读回实际封装、焊盘、极性/1 脚、方向与坐标；封装名或焊盘变化必须在批准前已提示，必要时重新布局并重跑 DRC。禁止仅改 `supplierId` 字段冒充换料；禁止重建全页/全板来“省事”。
3. 保存后重新采集新的制造快照（新目录），运行 `verify`/`release` 并附 `--approved-plan`，确认：
   - 当前 `addIntoBom` 的 `targetSignature` 与批准目标逐位号一致（LCSC、值、封装）；
   - 没有未批准的新增/删除位号或器件变更；
   - DRC、飞线、BOM/CPL/Gerber 全部重新通过。
4. 任何实际落实结果与批准目标不一致（例如库封装名/值不同、焊盘不兼容、DRC 不能清零）时，停止并重出方案+重新批准；不得修改 `approved_plan.json` 或放宽门禁。

## Stage 5 — 一键 BOM / CPL / Gerber 核验与发布打包

一键命令（推荐最终发布）：

```bash
python3 <SKILL_DIR>/scripts/bom_dfm.py release \
  --session <LIVE_SESSION_ID> \
  --spec spec.json --approved-plan ./eda/bom-dfm/<revision>/plan/approved_plan.json \
  --lcsc-cache ./eda/lcsc-cache --check-stock \
  --out-dir ./eda/releases/<revision>
```

- 已有采集 JSON 时用 `--raw capture/manufacturing.json` 代替 `--session`，也可用 `package capture/manufacturing.json`。无换料且未绑定方案时省略 `--approved-plan`。`verify` 只作诊断，不能把诊断报告直接打包。`package` 与 `release` 均重新按正式标准核验，打包前核对快照、批准方案和构件摘要。
- `release`/`package` 先运行核验；`FAIL` 时只写 `verification/` 证据并以退出码 1 结束，不生成 `MANIFEST.json`/ZIP。成功时生成发布目录与同级 `<name>_<revision>_release.zip`（若同名 ZIP 已存在会拒绝覆盖，换新的目录/版本）。
- 需要离线可复现时加 `--offline`（库存核验必须命中缓存）；`--refresh-stock` 会绕过缓存重新请求 LCSC，网络失败即库存门禁失败，不会当作有货。

核验门禁（完整定义、列别名、层分类与边界见 [核验细则](references/manufacturing_checks.md)）：

| 域 | 必须证明 / 失败条件 |
| :--- | :--- |
| 身份与来源 | 正式发布要求完整 project/board/pcb 身份及带时区采集时间；核对关联与 `spec.identity` 提供的期望值；`revision` 非空，无导出错误或重复位号，三份原生文件可解码 |
| 电气 | 诊断可独立设置 `requireDrcPass` 和 `requireZeroRatlines`。正式发布强制 DRC 通过且错误数、总数、违规列表均为空或零；飞线计算 `active`、`count=0`、`hasMore=false`、`sample=[]`、`zero=true` |
| BOM | 覆盖 `addIntoBom=true` 位号；料号和封装有效，同 LCSC 的值/封装一致；正式发布须解析原生 BOM，核对位号、数量、LCSC |
| CPL | 按毫米核对预期位号、层、坐标、同面中心距和外框包络；提供的料号须一致。正式发布禁止跳行、未知配置位号、无理由排除和已排除位号残留；旋转超差默认告警，`rotationStrict=true` 时阻断 |
| Gerber | 正式发布要求有效叠层、顶底铜、板框与准确的内层铜数量。默认检查阻焊、丝印、贴装面钢网、钻孔和图形范围。仅按已确认工艺使用核验细则允许的豁免，并逐项复核警告 |
| 库存（选定） | `spec.stock.required` 或 `--check-stock` 时：每个唯一 LCSC 的需求 = 单板数量×`buildQuantity`×安全系数+最小缓冲；必须拿到有效 `stockNumber` 且 `>=` 需求；网络/缓存失败、库存未知都阻断 |
| 批准一致性 | 提供 `--approved-plan` 时必须完整性校验通过、身份/数量/版本一致；当前 BOM 的全部位号与 `targetSignature` 的 LCSC/值/封装一致；未批准位号新增/缺失/改料均阻断 |

`verdict` 只有 `PASS`（无错误无警告）、`PASS_WITH_WARNINGS`（无阻断错误，警告随包交付）、`FAIL`。退出码：`0` 通过，`1` 核验失败，`2` 参数/运行/环境错误。

## Stage 6 — 交付与留档

1. 交付前打开 `verification/verification_report.html` 与 `plan.html`（如有替换）复核：错误、警告、CPL 中 THT/排除项、旋转差异、叠层/层数、库存状态与批准范围。警告不能隐藏不报。
2. 发布目录结构（不可变）：
   ```text
   <out-dir>/
   ├── README_RELEASE.md
   ├── MANIFEST.json
   ├── SHA256SUMS
   ├── bom/{BOM.csv, BOM_full.csv, BOM_native.csv}
   ├── placement/{CPL.csv, CPL_extended.csv, CPL_native.csv}
   ├── gerber/<board>_<revision>_gerber.zip
   ├── approval/approved_plan.json            # 有替换时
   ├── verification/{verification.json, verification_report.html}
   └── raw/export_snapshot.json
   ```
   `MANIFEST.json` 记录 revision、buildQuantity、身份、verdict、门禁摘要、告警、spec/批准计划哈希与全部构件 SHA-256；`SHA256SUMS` 覆盖除自身外的全部文件（包括 `MANIFEST.json`）。ZIP 同目录生成且包含完整目录内容。
3. 交付给使用者时说明：发布包路径、ZIP 的 SHA-256、`verdict`、错误/警告数、库存门禁是否执行、是否核验了已批准方案、BOM 是单板数量而库存按 `buildQuantity` 放大、以及“须在下单前复核 JLCEDA Pro/嘉立创实时 DFM 与库存”的边界。
4. 后续任何改动（改料、改值、换封装、补丝印、重布、重新导出）都要回到相应阶段并生成新版本/新目录；不得改写旧包。

## 脚本与参考索引

- `scripts/export_manufacturing.js` — 只读导出活动 PCB 的结构化快照 + 原生 BOM/CPL/Gerber（base64）。
- `scripts/search_candidates.js` — 只读调用 `eda.lib_Device.batchSearchDevices` 搜索候选。
- `scripts/bom_dfm.py` — `queries / search / plan / approve / collect / verify / package / release` CLI。
- `scripts/bomdfm_lib/planning.py` — 约束匹配、Basic/库存/保护类别筛选、成本与连通分量求解、方案 HTML/CSV。
- `scripts/bomdfm_lib/costing.py` — 采购数量/MOQ/阶梯价与飞达/换线费用原语。
- `scripts/bomdfm_lib/verification.py` — BOM/CPL/Gerber/DRC/库存/批准一致性门禁与报告。
- `scripts/bomdfm_lib/packaging.py` — 门禁通过后的不可变发布目录、清单、校验和与 ZIP。
- `scripts/tests/test_bom_dfm.py` — 全合成夹具测试：`python3 -m unittest discover -s scripts/tests -v`（仅用中性占位符与虚构编号）。

参考文档：

- [spec 与候选格式](references/spec_and_candidates.md)
- [替代与批准策略](references/substitution_policy.md)
- [飞达换线成本模型](references/feeder_change_cost_model.md)
- [BOM / CPL / Gerber 核验细则](references/manufacturing_checks.md)
- [发布包规范](references/release_package_spec.md)
- [JLCEDA Pro BOM/DFM API 实测记录](references/easyeda_bom_dfm_api_notes.md)
