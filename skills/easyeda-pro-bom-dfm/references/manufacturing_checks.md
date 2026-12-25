# BOM / CPL / Gerber 核验细则

本文定义 `bom_dfm.py verify|package|release` 的输入、输出格式、检查项、严重级别与边界。实现位置：`scripts/bomdfm_lib/verification.py`。

## 1. 输入与规范

`verify` 用于诊断；`package` 和 `release` 都从原始快照重新核验。正式发布要求工程、Board、PCB 身份完整，符合 `spec.identity` 提供的期望值，`exportedAt` 带时区。`board.pcbUuid` 必须指向 PCB，`pcb.parentProjectUuid` 必须指向工程。缺少关联字段时诊断告警 `MISSING_IDENTITY_LINK`，正式发布阻断；字段矛盾时均阻断。顶层兼容字段 `pcbUuid` 不能替代上述关联。一次核验只接受**同一次 PCB 快照**的数据，以下为字段示意：

```json
{
  "schemaVersion": 1,
  "exportedAt": "<ISO time>",
  "project": { "uuid": "<project UUID>", "title": "<name>" },
  "board": { "uuid": "<board UUID>", "name": "<name>", "schematicUuid": "<uuid>", "pcbUuid": "<uuid>" },
  "pcb": { "uuid": "<pcb UUID>", "parentProjectUuid": "<uuid>", "name": "<name>" },
  "ruleConfiguration": "<rule name>",
  "electricalChecks": {
    "drcPassed": true,
    "drc": { "state": "passed", "failedItems": 0, "totalCount": 0, "violations": [] },
    "ratlines": { "calculation": "active", "count": 0, "hasMore": false, "sample": [], "zero": true }
  },
  "stackup": { "unit": "mm", "layers": [{ "layerId": 1, "kind": "copper" }, { "layerId": 2, "kind": "copper" }] },
  "drillEvidence": { "viaCount": 0, "standaloneHolePadCount": 0 },
  "components": [
    {
      "ref": "R1", "name": "10kΩ", "footprint": "R0402",
      "layerId": 1, "layer": "top", "xMm": 2.0, "yMm": 2.0, "rotation": 0,
      "supplier": "LCSC", "supplierId": "<LCSC C-code>", "manufacturer": "<mfr>", "manufacturerId": "<mpn>",
      "addIntoBom": true, "mountType": "SMT", "padCount": 2, "holePadCount": 0, "smdPadCount": 2,
      "pads": [{ "hole": 0 }, { "hole": 0 }]
    }
  ],
  "nativeBom": { "ok": true, "name": "BOM.csv", "base64": "<official native BOM export>" },
  "nativeCpl": { "ok": true, "name": "CPL.csv", "base64": "<official native CPL export>" },
  "gerber": { "ok": true, "name": "Gerber.zip", "base64": "<official Gerber ZIP>" },
  "exportErrors": []
}
```

- 可由 `export_manufacturing.js` 直接生成（可以是 `{ok:true,value:{...}}` 信封或展开后的 value）。`bom_dfm.py` 两种都接受。
- `components` 中 `addIntoBom=true` 的才是 BOM 范围；未加入 BOM 的器件不参与 BOM/CPL/库存门禁，但仍参与重复位号/快照一致性检查。
- `mountType`：`SMT`（全部焊盘无孔）、`THT`（含孔）、`MIXED`（既有贴片又有孔）、`UNKNOWN`（无法判定）。导出脚本按实际 pad hole 判定。
- `nativeBom` / `nativeCpl` / `gerber` 任一缺失/空文件/解码失败都阻断。原生文件原样写入发布包（官方 CSV 常见为 UTF-16，不要误当乱码覆盖）。

## 2. 规格开关（`spec.checks`）

| 字段 | 默认 | 作用 |
| :--- | :--- | :--- |
| `requireDrcPass` | `true` | 仅诊断可独立跳过 DRC，记录警告，摘要为 `null` |
| `requireZeroRatlines` | `true` | 仅诊断可独立跳过零飞线门禁，记录警告，摘要为 `null` |
| `coordinateToleranceMm` | `0.02` | CPL 的 X/Y 与 PCB 快照允许误差（mm） |
| `rotationToleranceDeg` | `0.5` | CPL 旋转与快照旋转的允许差（角度，循环取差） |
| `rotationStrict` | `false` | `false` 时旋转差只告警；`true` 时阻断（封装 0° 约定可能造成差异，确认后再开） |
| `placementMarginMm` | `2.0` | CPL 位号中心相对 Gerber 外框 bbox 允许的外扩余量（mm） |
| `duplicateCenterToleranceMm` | `0.05` | 同面不同位号中心最小间距，低于等于此值阻断（mm） |
| `requireTopBottomCopper` | `true` | 要求顶/底铜层都存在 |
| `requireSolderMask` | `true` | 要求顶/底阻焊层；`false` 可豁免缺失 |
| `requireSilkscreen` | `true` | 要求顶/底丝印层文件存在 |
| `requirePasteForSmt` | `true` | 有顶层/底层 SMT 位号时必须有对应顶/底钢网层 |
| `requireDrill` | `true` | 要求至少一个钻孔文件且命中数 > 0 |
| `requireOutline` | `true` | 要求板框层可解析且非退化 |
| `allowThtInCpl` | `true` | CPL 含 THT/MIXED 时只告警；`false` 时阻断 |
| `gerberMaxCoordinateMarginMm` | `2.0` | 铜/阻焊/钢网/内层图形超出外框 bbox 的允许余量；超过时铜/阻焊/钢网/内层阻断、丝印告警 |

- 正式发布强制检查 DRC、零飞线、顶底铜和板框。按确认工艺可关闭缺失阻焊、丝印或钢网的要求。`requireDrill=false` 仅在全部器件（含 BOM 外）为 SMT、焊盘明细与计数一致且均无孔、`drillEvidence` 两个计数均为整数零时才允许正式豁免缺失钻孔文件。另查机械孔、槽与工艺图纸。已有钻孔文件无命中或损坏仍阻断。每项实际豁免记录 `GERBER_REQUIREMENT_WAIVED`，保留原始发现。
- `spec.cpl.includeRefs` 和 `excludeRefs` 均为数组；禁止重复或交叉。排除用 `{"ref":"<ref>","reason":"..."}`。未知位号、无理由排除、已排除位号仍在原生 CPL 或解析跳行，诊断告警、正式发布阻断。
- `spec.stock.required=true` 与命令行 `--check-stock` 等价；`--offline` 下库存检查必须命中缓存；`--refresh-stock` 忽略缓存重新请求。`spec.revision` 必须非空。

## 3. BOM 规则

1. 每个 BOM 位号：非空、非重复；有效 LCSC C 编号（`^C\d+$`）；封装非空；值为空/无制造商料号只警告；安装类型未知告警。`supplier` 非空时按原样保留，但编号必须是 LCSC C 码。
2. 同一 LCSC 编号在 BOM 内若对应多个不同的（归一化）值/封装 → `BOM_PART_DATA_CONFLICT` 阻断。
3. 原生 BOM 与快照一致性：解析原生 CSV/TSV（UTF-16/UTF-8，Tab/逗号，常见中英文表头）并按 Designator 展开：
   - 原生位号集合必须等于 `addIntoBom` 位号集合；
   - 每行 `Quantity` 必须等于该行位号数；
   - 每个位号的 LCSC 必须匹配；
   - 解析成功但不一致 → `NATIVE_BOM_MISMATCH` 阻断。关键列缺失、歧义或数量无法解析为整数 → `NATIVE_BOM_UNPARSED`，诊断告警、正式发布阻断。
4. 规范化 `BOM.csv`（UTF-8）列固定为：
   `Comment,Designator,Footprint,Quantity,LCSC Part #,Manufacturer Part #`
   按 `(Comment, Footprint, LCSC, Manufacturer Part)` 分组，Designator 逗号分隔并按自然序排序（`R1,R2,R10`），Quantity 为位号数（单板）。`BOM_full.csv` 提供每个位号的值、封装、LCSC、制造商、安装类型、层与 AddIntoBom。

## 4. CPL 规则

### 4.1 解析

- 解码顺序：BOM `UTF-16LE/BE` → UTF-8 → GB18030 → Latin-1；分隔符根据首行 Tab/分号/逗号选择。
- 识别表头别名（归一化后不区分大小写/空格/连字符/括号/井号）：

| 规范字段 | 常见别名（示例） |
| :--- | :--- |
| Designator | Designator, Ref, Reference, Part, 位号, 器件位号 |
| Mid X | Mid X, PosX, X, Center X, 中心X, X坐标 |
| Mid Y | Mid Y, PosY, Y, Center Y, 中心Y, Y坐标 |
| Layer | Layer, Side, 面, 层, 贴片面 |
| Rotation | Rotation, Rot, Angle, 旋转, 角度 |
| Comment | Val, Value, Comment, 参数, 值, 名称 |
| Footprint | Package, Footprint, 封装 |
| LCSC | LCSC Part #, Supplier Part, 商品编号 |

- 必需字段：Designator、X、Y、Layer、Rotation；缺失即 `CPL_PARSE_FAILED`。
- 坐标按毫米读取，可带 `mm`；禁止 mil、英寸与千分位分隔符。旋转为有限数值，归一化到 `[0,360)`。Layer 按完整别名识别，如 `Top/Bottom`、`TopLayer/BottomLayer`、`T/B`、`顶层/底层`。必需列与 LCSC 列不得有歧义。每个位号单独一行且唯一。
- 首行可能是官方导出常见的 **UTF-16LE + TAB**，不是普通 UTF-8 CSV；解析失败时先检查编码与表头，不要手工转成错误编码。

### 4.2 范围与一致性

- 预期 CPL 位号 = `所有 SMT 位号 ∪ 未知安装类型位号 ∪ cpl.includeRefs`，再减去 `cpl.excludeRefs`。
- 缺失任何预期位号 → `CPL_MISSING_REFS`；CPL 出现 BOM 外位号 → `CPL_REF_NOT_IN_BOM`；THT/MIXED 出现按 `allowThtInCpl` 告警或阻断；已排除位号残留 → `CPL_EXCLUDED_PRESENT`。
- 对每个 BOM 内 CPL 位号：
  - 若提供 LCSC 编号，必须与 BOM 一致，否则 `CPL_LCSC_MISMATCH`；
  - 层必须与 PCB 快照一致，否则 `CPL_LAYER_MISMATCH`；
  - X/Y 与快照误差超过 `coordinateToleranceMm` → `CPL_COORD_MISMATCH`（典型原因：CPL 过期、导错版本/板子、单位或 Y 轴处理错误）；
  - 旋转差循环取最小角，超过 `rotationToleranceDeg` → `rotationStrict=false` 时 `CPL_ROTATION_MISMATCH` 警告，`true` 时阻断；
  - CPL 的 Val/Package 与 BOM 不同只告警（可能只是命名/模板差异，坐标一致性才是主证据）。
- 同面两个不同位号中心距离 ≤ `duplicateCenterToleranceMm` → `CPL_CENTER_COLLISION`。
- 若 Gerber 外框 bbox 可用：位号中心超出外框 bbox 外扩 `placementMarginMm` → `CPL_OUTSIDE_BOARD`（允许连接器有限外伸，默认 2 mm；按项目实际调整并在 spec 记录）。
- 规范化 `CPL.csv`（UTF-8）固定列：`Designator,Mid X,Mid Y,Layer,Rotation`，Layer 为 `Top`/`Bottom`，坐标单位 mm，旋转 `[0,360)`，来自原生 CPL 解析结果（不是从快照重新编造）。`CPL_extended.csv` 追加 `Comment,Footprint,LCSC` 便于核对。`CPL_native.csv` 是官方原始字节。

## 5. Gerber 规则

### 5.1 ZIP 安全与分类

- 拒绝：非 ZIP、空 ZIP、绝对路径/盘符、含 `..` 路径段、重复条目（大小写不敏感）、空文件、读失败、单文件 > 256 MB。ZIP 内文件必须直接可读。
- 按扩展名优先、文件名关键字兜底分类（不区分大小写）：

| 类别 | 扩展名/示例 | 要求 |
| :--- | :--- | :--- |
| 顶/底铜 | `.gtl` / `.gbl`；`TopLayer`/`BottomLayer` | 默认必须存在且 Gerber 结构有效；按叠层铜层数估算内层 |
| 内层铜 | `.g1`, `.g2`, `.gl1`, `.gp1`…；`InnerLayer*` | 正式发布要求叠层铜层 ID 为互异整数且含顶底层，内层文件数等于铜层数减二；少层阻断，额外内层或叠层无效在诊断时告警、正式发布时阻断 |
| 顶/底阻焊 | `.gts` / `.gbs` | `requireSolderMask=true` 时必需 |
| 顶/底丝印 | `.gto` / `.gbo` | `requireSilkscreen=true` 时必需（文件存在且非空） |
| 顶/底钢网 | `.gtp` / `.gbp` | 对应面有非纯 THT 的 CPL 位号且 `requirePasteForSmt=true` 时必需 |
| 板框 | `.gko`, `.gm1`, `.gml`；`BoardOutline*` | `requireOutline=true` 时必需，且可解析出非退化外框 bbox（宽高 > 0.5 mm） |
| 钻孔 | `.drl`, `.xln`, `.exc`；名称含 `Drill/PTH/NPTH/Slot` 的 `.txt` | 至少一个且至少一个文件命中数 > 0（`requireDrill=true`） |
| JSON | `FlyingProbeTesting.json` 等 | 可选；若存在必须是有效 JSON（`.json` 其它文件同样做 JSON 解析） |

未知/装配/元件层等只记录，不参与必需层判断。

### 5.2 Gerber/Excellon 结构检查

- Gerber 绘图类文件：必须包含 `%FS` 格式、`%MO` 单位、`%ADD` 光圈定义、`M02*` 结束；解析 extents 要求坐标模态正确（支持 `%FSLAX46Y46*%`、`%MOMM`/`%MOIN`）。顶/底/内层铜、钢网、板框缺失/无效为阻断错误；阻焊/丝印结构问题按警告/错误分级（缺失按上表）。
- extents 解析按直线/模态坐标近似（圆弧取端点，不展开弧极值），所以外框 bbox 是近似包络；铜/内层/阻焊/钢网图形超出 bbox + `gerberMaxCoordinateMarginMm` 阻断，丝印越界只警告。若板框层由多段圆弧构成，留出足够余量或先核对导出的 GKO。
- 钻孔文件（Excellon）：需 `M48` 或 `%` 头、看到 `%`/`M95` 结束头、有 `METRIC`/`INCH`（缺失只不报单位，不阻断）、刀表 `T<n>C<diameter>` 非空且直径 > 0、命中坐标数 > 0、引用的 T 刀号必须已定义；无 `M30` 只警告。
- 非 Gerber 的 JSON 飞行探针文件只做语法/类型记录，不核对探针网络完整性；需要时用 `easyeda-pro-pcb` 的飞针比对流程。
- 结构核验不覆盖逐孔几何。需要时用 PCB 技能的 `compare_drills.py` 对照同版快照；分开记录孔位匹配容差和制造孔距下限。额外 NPTH 应核对钻孔图、文档层、封装机械图和独立孔对象。对称或同心仅能定位候选来源；缺少归属和用途证据时保留差异。孔距合格不能消除缺孔、多孔或重复匹配。
- 如项目另有电路或 SI 验收要求，交付前人工核对同版模型、端口、收敛和未验证项，单独记录结论。脚本的制造 `verdict` 不自动验证这些证据，仿真结果也不能豁免 DRC、飞线或装配阻断项。

## 6. 电气、库存与批准门禁

- **DRC**：要求 `drcPassed==true`、`drc.state=="passed"`、`failedItems==0`、`totalCount==0`；`violations` 应为空数组。DRC 不完整/异常/缺字段都不算通过。
- **飞线**：`ratlines.calculation=="active"`、整数 `count==0`、`hasMore==false`、`sample==[]`、`zero==true` 必须同时成立。
- **库存**：`spec.stock.required` 或 `--check-stock` 时，逐唯一 LCSC 取得 LCSC 详情，`required = ceil(单板数量 × buildQuantity × (1+safetyStockPct/100) + minStockBuffer)`；无数据、未知、低于需求均阻断。记录来源（network/cache/candidate_supplied）、`fetchedAt`、Basic/Extended 与库存数。
- **已批准方案**：`approved_plan.json` 必须通过 `kind`、`planId`、`approval`、`planDigest` 完整性校验；身份/buildQuantity/revision 一致；当前 BOM 全部位号集合等于 `targetSignature` 位号集合；逐位号 LCSC、comment、footprint 匹配。任何未批准变更阻断；无批准记录的方案不能用于发布核验。
- `spec.approvedPlanId` 存在时必须提供同 ID 的 `--approved-plan`。无换料且未绑定方案可省略，`approvedPlanChecked=false`。旧版摘要算法生成的方案须重新规划、确认并记录批准。

## 7. 报告与退出状态

- `verification.json`（已去除构件载荷）：含 `forRelease`、`exportSha256`、`approvedPlanSha256`、`artifactsSha256`、`verdict`、`summary`、`errors[]`、`warnings[]`、`checks.{electrical,bom,cpl,gerber,gerberFiles,stock,approvedPlan}`、`identity`、`spec`。
- `verification_report.html`：自包含离线报告，含摘要卡、阻断错误、警告、BOM、库存、Gerber 文件表。
- `verdict`：`FAIL`（有错误）/ `PASS_WITH_WARNINGS`（无错误有警告）/ `PASS`。命令行退出码：0=通过，1=核验失败，2=参数/运行/环境错误。
- `FAIL` 时 `release|package` 只写核验证据，不生成 `MANIFEST.json` 与发布 ZIP；修复后换新目录/新版本重跑。

## 8. 不做的事

- 不替代 JLCEDA Pro / 嘉立创的工厂 DFM、拼板、可制造性、阻抗、钢网开口、装配干涉、丝印可读性或下单预览；
- 不从 Gerber 反推完整网络表或重构 BOM；
- 不比较不同修订版 Gerber 的铜皮差异（需要时使用 `easyeda-pro-pcb` 快照/网络表比对工具）；
- 不把官方原生 CPL 解析失败“修好”成通过；解析问题必须回到导出/格式确认。
