# 发布包规范（Release packaging）

## 1. 原则

- **同源**：同一发布目录只包含同一次 `export_manufacturing.js` 快照派生的 BOM、CPL、Gerber、批准方案与核验证据。
- **门禁后打包**：`package` 和 `release` 重新执行[正式核验](manufacturing_checks.md)，仅当 `forRelease=true` 且 `verdict` 为 `PASS` 或 `PASS_WITH_WARNINGS` 才打包；`FAIL` 时只写核验证据。`verify` 结果仅供诊断。
- 打包前复算完整快照 `exportSha256`、批准方案 `approvedPlanSha256`（无方案为 `null`）和待写构件集合 `artifactsSha256`，比对核验记录。发布包内的精简快照已去除原生载荷；复跑请保留原始采集数据。摘要仅用于检查一致性，另存人的批准记录。
- **不可变**：输出目录必须不存在或为空；目标 `<name>_<revision>_release.zip` 已存在时拒绝覆盖。修改后换新目录/版本重新生成，旧包不手改。
- **可校验**：每个文件都有 SHA-256；`MANIFEST.json` 给出汇总、门禁、批准信息与构件哈希；`SHA256SUMS` 覆盖除自身外全部文件（含 `MANIFEST.json`）。
- **可复现 ZIP**：ZIP 成员按路径排序、使用固定时间戳（2020-01-01 00:00:00）与 DEFLATE 压缩，同一目录内容重复打包得到相同成员内容；不包含目录自身或上一级 ZIP。

## 2. 目录树

```text
<out-dir>/
├── README_RELEASE.md
├── MANIFEST.json
├── SHA256SUMS
├── bom/
│   ├── BOM.csv                  # UTF-8，JLCEDA/JLCPCB 风格装配 BOM（单板数量）
│   ├── BOM_full.csv             # 每个装配位号的值/封装/LCSC/制造商/安装类型/层
│   └── BOM_native.csv           # 官方原生 BOM 原始字节（可能 UTF-16）
├── placement/
│   ├── CPL.csv                  # UTF-8，Designator,Mid X,Mid Y,Layer,Rotation；mm
│   ├── CPL_extended.csv         # 追加 Comment,Footprint,LCSC
│   └── CPL_native.csv           # 官方原生 CPL 原始字节（常见 UTF-16LE + TAB）
├── gerber/
│   └── <safe-board>_<revision>_gerber.zip   # 官方原生 Gerber/钻孔/飞针 ZIP，原样字节
├── approval/
│   └── approved_plan.json       # 仅当传入 --approved-plan
├── verification/
│   ├── verification.json        # 机器可读核验结果（不含 base64 构件）
│   └── verification_report.html # 自包含离线报告
└── raw/
    └── export_snapshot.json     # PCB 器件/DRC/叠层/导出来源快照，已移除 base64 传输载荷
```

同级 ZIP：`<out-dir 的父目录>/<safe-board>_<revision>_release.zip`，包含上述目录全部文件（包括 `MANIFEST.json`、`SHA256SUMS`）。

命名规则：`<safe-board>` 取 `board.name`（缺省用 `pcb.name` 或 `board`）经 `[A-Za-z0-9._-]` 清洗后的值；`<revision>` 取 `spec.revision` 清洗值。清洗后为空时回退到 `board` / `unversioned`。路径不会包含原始工程名中的特殊字符/路径分隔符。

## 3. BOM / CPL 规范

- `BOM.csv` 固定表头：
  `Comment,Designator,Footprint,Quantity,LCSC Part #,Manufacturer Part #`
  - `Quantity` 为**单板**同组位号数（Designator 列表长度）；
  - Designator 按自然序排序后用逗号分隔；CSV 按 RFC 4180 转义；
  - 同一 LCSC 出现不同值/封装属于阻断错误，不会生成“二选一”的隐式合并；
  - 需要下单总数量时：`单板数量 × buildQuantity`，再按采购安全库存/MOQ 计算（见成本模型）。
- `CPL.csv` 固定表头：
  `Designator,Mid X,Mid Y,Layer,Rotation`
  - 坐标单位 mm，Layer 为 `Top`/`Bottom`，Rotation 归一化到 `[0,360)`；
  - 来自官方原生 CPL 解析结果，再与 PCB 快照比对；不会用快照坐标重新生成一个“看似一致”的 CPL；
  - 原生 CPL 的额外列（Val/Package 等）在 `CPL_extended.csv` 中提供。
- 原生文件 `BOM_native.csv` / `CPL_native.csv` 保留官方字节（常见 UTF-16），不强制转码；主要给审计/回溯用。需要人工阅读/二次编辑时用规范化 `BOM.csv` / `CPL.csv`。不要在已发布包内覆盖原生文件。
- 正式发布要求原生 BOM 位号、数量和料号一致，原生毫米 CPL 可完整解析。原生 BOM 无法解析、CPL 跳行、叠层缺失或内层铜数量不符均需修复后重新核验。

## 4. MANIFEST.json 字段

```json
{
  "schemaVersion": 1,
  "kind": "bom-dfm-release-manifest",
  "generatedAt": "<ISO UTC time>",
  "release": {
    "revision": "<revision>",
    "buildQuantity": 100,
    "currency": "USD",
    "packageName": "<board>_<revision>"
  },
  "identity": {
    "projectUuid": "<uuid>",
    "boardUuid": "<uuid>",
    "pcbUuid": "<uuid>",
    "projectTitle": "<title>",
    "boardName": "<name>",
    "pcbName": "<name>",
    "exportedAt": "<snapshot ISO time>"
  },
  "verdict": "PASS | PASS_WITH_WARNINGS",
  "summary": {
    "errors": 0, "warnings": 0,
    "revision": "<revision>", "buildQuantity": 100, "currency": "USD",
    "bomRows": 0, "bomRefs": 0, "bomUniqueLcsc": 0,
    "smtRefs": 0, "thtRefs": 0, "cplRows": 0, "cplExpected": 0,
    "gerberFiles": 0, "drcPassed": true, "ratlinesZero": true,
    "stockStatus": "passed | failed | skipped",
    "approvedPlanChecked": true, "approvedPlanPassed": true
  },
  "gates": {
    "drcPassed": true, "ratlinesZero": true,
    "stockStatus": "skipped",
    "approvedPlanChecked": true, "approvedPlanPassed": true,
    "approvedPlanId": "<planId>",
    "approvedPlanApproval": { "approvedBy": "<name>", "approvedAt": "<time>", "note": "<text>" }
  },
  "warnings": [],
  "errors": [],
  "specSha256": "<hash of canonical normalized spec>",
  "exportSha256": "<hash of complete normalized export JSON>",
  "approvedPlanSha256": "<hash or null>",
  "artifactCount": 15,
  "artifacts": [
    { "path": "bom/BOM.csv", "role": "canonical-bom", "size": 123, "sha256": "<hash>" }
  ],
  "toolchain": { "generator": "easyeda-pro-bom-dfm", "python": "3.10.x", "manifestSchemaVersion": 1 },
  "notes": ["..."]
}
```

- `artifacts[]` 包含 `README_RELEASE.md` 与目录内所有非清单文件（不含 `MANIFEST.json` 自身与 `SHA256SUMS`）；每个条目的 `size`/`sha256` 必须与磁盘一致。
- `SHA256SUMS` 行格式：`<hex sha256><两个空格><相对路径>`，按相对路径排序；包含 `MANIFEST.json`，不包含自身。
- `warnings` 原样保留 `verification.json` 的告警对象（含 `code` 与 `message`），交付时不得删改。
- `specSha256` 对规范化 spec 计算，便于核对发布的规则/费用假设；`approvedPlanSha256` 绑定批准方案文件内容。

## 5. README_RELEASE.md 内容

自动生成，至少包含：revision、buildQuantity、verdict、包名、门禁摘要表（DRC/飞线/BOM/CPL/Gerber/库存/已批准方案/错误与警告数）、文件说明、哈希校验命令、警告列表、下单注意事项（BOM 单板数量、库存时点/是否已检查、下单前复核实时 DFM、约定不可改包）。语言可用英文（脚本稳定输出），交付沟通用使用者语言说明重点。

## 6. 打包与校验流程

```bash
# 核验 + 打包（从已有快照 JSON）
python3 <SKILL_DIR>/scripts/bom_dfm.py package \
  capture/manufacturing.json --spec spec.json \
  --approved-plan ./approval/approved_plan.json \
  --lcsc-cache ./eda/lcsc-cache --check-stock \
  --out-dir ./eda/releases/<revision>

# 一键：调用实时会话采集 + 核验 + 打包
python3 <SKILL_DIR>/scripts/bom_dfm.py release \
  --session <LIVE_SESSION_ID> \
  --spec spec.json --approved-plan ./approval/approved_plan.json \
  --lcsc-cache ./eda/lcsc-cache --check-stock \
  --out-dir ./eda/releases/<revision>

# 只核验，不打包
python3 <SKILL_DIR>/scripts/bom_dfm.py verify \
  capture/manufacturing.json --spec spec.json \
  [--approved-plan approved_plan.json] [--lcsc-cache DIR] [--offline] [--check-stock] \
  --out-dir ./eda/verify/<revision>
```

校验：

```bash
cd <out-dir>
shasum -a 256 -c SHA256SUMS      # macOS
sha256sum -c SHA256SUMS          # Linux
```

退出码：`0` 成功（PASS 或 PASS_WITH_WARNINGS）；`1` 核验 FAIL（仅写/保留核验证据，无发布包）；`2` 参数/环境/IO 错误（如目录非空、LCEDA 不可用、缺文件、路径/ZIP 已存在）。`release --raw` 与 `package` 行为一致；`release --session` 等同于临时采集后执行同样流程，不在磁盘留下额外未打包的临时快照。

## 7. 交付检查单

- [ ] 有换料或 `spec.approvedPlanId` 时，核对经使用者确认的 `planId`、`targetSignature`、批准人和时间，正式核验的批准一致性通过。旧方案重新规划并批准。
- [ ] `MANIFEST.json` 的 `verdict` 为 `PASS` 或 `PASS_WITH_WARNINGS`；`errors` 为空；`warnings` 已阅读并向使用者说明（尤其 `CPL_ROTATION_MISMATCH`、`CPL_THT_PRESENT`、`GERBER_REQUIREMENT_WAIVED`）。
- [ ] 库存门禁状态明确：`stockStatus` 为 `passed`（并说明缓存/网络/时间）或 `skipped`（明确告知下单前需复核）；不能把 `skipped` 说成已确认有货。
- [ ] `MANIFEST.json` 中 identity 的 project/board/pcb 与目标工程一致；`buildQuantity`/`revision` 正确；ZIP 路径与 SHA-256 已记录。
- [ ] `BOM.csv` / `CPL.csv` 为 UTF-8 且表头固定；`gerber/*_gerber.zip` 与官方导出一致；批准方案在 `approval/` 中；旧发布包未被覆盖。
- [ ] 已声明核验边界：最终 JLCEDA Pro / 嘉立创下单 DFM、库存与报价仍需在下单时复核。
