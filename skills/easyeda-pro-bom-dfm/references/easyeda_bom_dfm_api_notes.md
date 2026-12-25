# JLCEDA Pro BOM/DFM API 实测与文档记录

以下以 macOS 嘉立创 EDA 专业版 4.1.105 的 CLI/`doc api` 查询与本技能脚本所依赖的接口为准；不同版本的字段、枚举、返回结构可能变化。执行前可先用本机：

```bash
env -u ELECTRON_RUN_AS_NODE "/Applications/嘉立创EDA(专业版).app/Contents/MacOS/LCEDA-Pro" \
  doc api PCB_ManufactureData getBomFile
```

## 1. CLI 调用约定

```bash
env -u ELECTRON_RUN_AS_NODE "/Applications/嘉立创EDA(专业版).app/Contents/MacOS/LCEDA-Pro" \
  invoke --session <SESSION_ID> --code-file /abs/path/to/script.js
```

- 必须 `env -u ELECTRON_RUN_AS_NODE`，否则 macOS 应用会退化为 Node 帮助输出。
- 用 `--code-file` 传脚本；参数可放 `--args '{"...":...}'`（脚本内通过 `__CLI__.args` 读取）。参数过长会被命令行长度限制拒绝；本技能的 `search` 子命令把查询按 40 条分块。
- `invoke` 返回 JSON 信封 `{ok, value}`；`ok:true` 只表示脚本运行完成，业务成功仍需检查 `value`（本技能脚本会检查字段/抛错，Python 再校验）。
- 一个会话串行调用；不要在脚本中切到别的工程或关闭使用者窗口。超时不一定代表未执行，重试前先读回现状。

## 2. 读取活动 PCB 与器件

- `eda.dmt_SelectControl.getCurrentDocumentInfo()`：`documentType === 3` 为 PCB；`uuid` 为 PCB UUID，`parentProjectUuid` 为工程 UUID。导出前要求目标 PCB 已激活并保存。
- `eda.dmt_Project.getCurrentProjectInfo()`：`uuid`、`friendlyName`、`name`。
- `eda.dmt_Board.getCurrentBoardInfo()`：`uuid`、`name`、`schematic.uuid`、`pcb.uuid`。多板工程不要凭窗口标题猜。
- `eda.pcb_PrimitiveComponent.getAll()`：返回 PCB 器件图元。常用 `getState_*`：
  - `Designator`、`Name`、`Footprint()?.name`、`Layer`（1=顶层，2=底层）、`X`/`Y`（PCB 内部坐标，`mm = 值 × 0.0254`，Y 向上）、`Rotation`、`Supplier`、`SupplierId`、`Manufacturer`、`ManufacturerId`、`AddIntoBom`、`UniqueId`、`PrimitiveId`、`OtherProperty`。
  - `eda.pcb_PrimitiveComponent.getAllPinsByPrimitiveId(id)` + `pad.getState_Hole()`：数组取第二项，保留原始量值，仅用正值判定有孔。全无孔判 `SMT`，全有孔判 `THT`，混合判 `MIXED`，无焊盘记 `UNKNOWN`。器件焊盘读取失败或孔径格式未知时停止。
- `pcb_PrimitiveVia.getAll()` 与 `pcb_PrimitivePad.getAll()` 用于 `drillEvidence`；无法核实时为 `null`，正式发布不得豁免缺失钻孔文件。机械开槽与其他制孔需求另查结构图。
- `eda.pcb_Layer.getStackup()`：返回 `{layers, totalThickness, unit}`。按 `kind=copper` 核对层 ID 和 Gerber 内层文件数；接口缺失或叠层无效时 `STACKUP_UNAVAILABLE`，诊断告警、正式发布阻断。
- `eda.pcb_Drc.getCurrentRuleConfigurationName()`、`eda.pcb_Drc.checkDetailed({ includeGroups: true })`、`eda.pcb_Document.getCalculatingRatlineStatus()`、`eda.pcb_Document.getRatlines({ limit: 20 })`：
  - DRC 通过须同时检查 `state === "passed"`、`failedItems === 0`、`totalCount === 0`、`violations` 为空数组；`checkDetailed` 可能因检查规则不完整而抛错，不能视为通过。
  - 飞线必须 `calculation === "active"`、`count === 0`、`hasMore === false` 且 `items` 为空数组，才能导出 `zero=true` 与 `sample=[]`。仅在无后续页且有数组时，可用数组长度补缺失的 `total`。

## 3. 制造文件接口（`pcb_ManufactureData`）

完整方法（4.1.105）：`getGerberFile`、`getPickAndPlaceFile`、`getBomFile`、`get3DFile`、`getFlyingProbeTestFile`、`getNetlistFile`、`getInteractiveBomFile`、`getIpcD356AFile`、`getIpc2581CFile`、`getOpenDatabaseDoublePlusFile`、`getDxfFile`、`getPdfFile` 等。

### 3.1 BOM：`getBomFile`

```js
await eda.pcb_ManufactureData.getBomFile('BOM', 'csv');
```

- 返回 `File`/`Blob`（或 `undefined`）。参数：`fileName`、`fileType: 'xlsx' | 'csv'`、`template`、`filterOptions`、`statistics`、`property`、`columns`、`assemblyVariantsConfig`。
- 4.1.128 实测 `Add into BOM` 过滤项传 `includeValue: 'yes'` 会排除勾选项。省略过滤参数，逐项比对默认导出的位号与 `getState_AddIntoBom()` 勾选集合。
- 官方 CSV 可为 UTF-16LE 制表符文本（`FF FE`）。采集阶段保留 `native_bom.bin`、`native_cpl.bin` 原始字节。正式发布必须能核对原生位号、数量与 LCSC，表头无法识别时仅诊断可降为警告。
- 只有私有化部署的“一键导出制造文件” `getManufactureData()` 可以在非私有化版本调用时始终抛错；不要依赖它，按需分别调用 BOM/CPL/Gerber 接口。
- `fileType: 'xlsx'` 可用于需要保留原生模板/列样式的场景；本技能选 CSV 是因为可仅靠 Python 标准库解析与留档，避免引入第三方 xlsx 依赖。

### 3.2 CPL：`getPickAndPlaceFile`

```js
await eda.pcb_ManufactureData.getPickAndPlaceFile('CPL', 'csv', 'mm');
```

- 参数：`fileName?`、`fileType: 'xlsx' | 'csv'`（默认 `xlsx`）、`unit: 'mm' | 'mil'`（示例也接受 `ESYS_Unit.MILLIMETER`，即字符串 `"mm"`）。
- **`csv` 实际为 UTF-16LE + TAB 分隔且可能无扩展名**（官方文档明确按 `b"\\xff\\xfe"` 魔数判断）；本技能按 UTF-16/UTF-8/GB18030 解码并自动识别 Tab/逗号/分号。列名可能是 `Designator/Mid X/Mid Y/Layer/Rotation` 或本地化别名；解析器会做表头归一化。
- 仅按 `mm` 导出并解析坐标。交叉核对原生 CPL 和 PCB 的坐标、面别、旋转以及提供的料号。旋转超差默认告警，启用 `rotationStrict` 后阻断；交付前复核封装零度约定。
- `Mid X/Y` 为贴装中心，`Ref X/Y` 为参考点。非对称封装二者可能不同；保留原生中心和超差记录，结合吸取位置、封装原点及装配方约定复核。名称模板 `={Value}`、`={Manufacturer Part}` 分别从器件属性和厂商型号解析，保留原始快照。

### 3.3 Gerber：`getGerberFile`

```js
await eda.pcb_ManufactureData.getGerberFile(
  'Gerber', false, 'mm', { integerNumber: 4, decimalNumber: 5 },
  { metallicDrillingInformation: true, nonMetallicDrillingInformation: true, drillTable: true, flyingProbeTestingFile: true }
);
```

- 文档说明：不传可选参数时与编辑器“导出 PCB 制版文件”弹窗的“一键导出”一致（单位 `MM`、格式 `4:5`、导出板内真实使用的层与钻孔图层）；示例明确 `unit` 可为 `"mm"`/`"inch"`，`digitalFormat` 为 `{integerNumber, decimalNumber}`，`other` 控制金属/非金属钻孔、钻孔表、飞针测试文件，`layers` / `objects` 可进一步筛选层和对象。
- 本技能显式请求与一键导出对齐的 mm/4:5 + 钻孔信息 + 飞针文件，减少版本默认值差异；返回 ZIP 可能包含 `.GTL/.GBL/.GTS/.GBS/.GTO/.GBO/.GTP/.GBP/.GKO/.G1.../.DRL/FlyingProbeTesting.json` 等。文件名/层后缀可能随版本变化，核验器用扩展名优先、文件名关键字兜底分类。
- Gerber/CPL/BOM 的 `File`/`Blob` 在 `invoke` 中不能直接落盘，需要转 base64 返回（与仓库现有 PNG ZIP 导出相同的分块 `btoa` 方法）；大载荷由 Python 在本地解码，不打印到终端。

## 4. 候选搜索（`lib_Device`）

- `eda.lib_Device.batchSearchDevices({ queries: [{ wd, limit, offset? }] })`：
  - 单次最多 100 个查询，`limit` 1–10（默认 3），`offset` 最多 1000；返回按查询分组的 `{wd,total,devices}`；`devices[]` 含 `uuid`、`title`、`displayTitle`、`description`、`attributes`（键名如 `Value`、`Package`、`Supplier Part`）、`symbol`/`footprint`（可能为 null，含 `uuid` 与 `displayTitle`）。
  - 搜索范围是非工程库器件；匿名/CLI 只用系统库。`basic`/`基础` 等词会转成库类别过滤，但**结果仍要用 LCSC 详情核验 `smtLabel`/库存**。
  - 只读，不需要活动文档，但必须有 live session。离线客户端恒返回空数组。
- `eda.lib_Device.getByLcscIds(lcscIds, libraryUuid?, allowMultiMatch?)`：已知 LCSC 编号时精确取库器件摘要；`searchByProperties({ supplierId }, ...)` 也可精确查，但会退化/分页；批量候选优先 `batchSearchDevices`。
- `lib_Device.search` 是模糊搜索，文档警告可能返回社区伪编号（如 `C99xxxxxxx`）或近似结果；本技能不把它作为候选确定的唯一依据。

## 5. LCSC 详情接口

```text
https://wmsc.lcsc.com/ftps/wm/product/detail?productCode=<C_CODE>
```

- 使用普通 `User-Agent` 的 GET（无需 WAF）。正常 JSON 有 `result`；无效/下架编码可能返回空 `result` 或缺字段，必须按 `missing` 处理而不是判为“无库存但存在”。
- 本技能使用的字段（可能随接口变化）：
  - `productCode`、`productModel`、`productNameEn`/`title`、`brandNameEn`、`catalogName`、`encapStandard`、`productUnit`、`pdfUrl`/`pdfLinkUrl`；
  - `stockNumber`、`minBuyNumber`、`minPacketNumber`；
  - `smtLabel`：实测 `BASE` = Basic，`EXPAND` = Extended（未知/缺失 → `basic: null`，不能当作 Basic）；
  - `productPriceList[]`：`ladder`（数量阶梯）、`currencyPrice`（与 `currencySymbol` 一致的数值）或 `productPrice`、`currencySymbol`；本技能按 `currencyPrice` 优先解析并保留币种，不跨币种相加；
  - `paramVOList[]`：`paramNameEn`/`paramName`、`paramValueEn`/`paramValue`、`isMain`；用于约束匹配与 `strict_inferred` 主参数提取。
- 公开搜索接口并非稳定契约（实测部分路径 403/404）；候选发现走 JLCEDA 库搜索，再由本接口补充库存/价格/Basic/详细参数，避免依赖未公开搜索端点。
- 网络不可用/无缓存时 `plan` 报明确错误；`verify --check-stock` 在 `--offline` 下只接受缓存，在线抓取错误也算门禁失败。不要把规划时的库存快照当作下单时实时库存。

## 6. 已知边界与版本差异

- `getState_Footprint()?.name` 的“封装名”是 JLCEDA 库显示名，不保证等于 LCSC 的 `encapStandard`；兼容性约束的 `package` 优先用 LCSC 归一化封装，`jlcFootprint` 用于记录应用后应出现的 JLCEDA 封装名并在批准一致性中比对。
- 脚本只读，在采集期间复核活动 PCB 身份，无法证明编辑器已保存或其间无人编辑。导出前人工确认目标和保存状态，期间保持工程静止；检测到切换、修改或来源不明时丢弃结果并重新采集。
- 不同版本/模板下原生 BOM、CPL 的表头、编码、列顺序可能变化；核验器对常见变体做兼容，但发布前仍应在 `verification.json` 中查看 `checks.bom.native.parity` 与 `checks.cpl.encoding`/`rows`。解析不了应回到导出设置确认，而不是改解析结果。
- 本技能不调用任何会改动工程的方法（不 import、不 save、不 rebuild pour、不打开/关闭标签页）；唯一写操作是规划输出目录/发布目录中的文件。
