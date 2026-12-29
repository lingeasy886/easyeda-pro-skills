# JLCEDA Pro PCB CLI 实测记录

以下以 macOS 嘉立创 EDA 专业版 4.1.105 为例。先查本机 `LCEDA-Pro doc api <类名> <方法>`；不同版本的枚举、单位和返回结构可能不同。

## 会话与写入

```bash
env -u ELECTRON_RUN_AS_NODE '/Applications/嘉立创EDA(专业版).app/Contents/MacOS/LCEDA-Pro' session list
env -u ELECTRON_RUN_AS_NODE '/Applications/嘉立创EDA(专业版).app/Contents/MacOS/LCEDA-Pro' invoke --session <SESSION_ID> --code-file <SCRIPT.js>
```

- 使用 CLI 返回的会话 ID。`dmt_Project.getCurrentProjectInfo()`、`dmt_Board.getAllBoardsInfo()` 确认工程和 Board 配对。`dmt_SelectControl.getCurrentDocumentInfo()` 复核 `parentProjectUuid`、`uuid`、`documentType`（PCB 为 3）。不要凭窗口标题、序号或上次会话 ID 写板。
- `openDocument()` 返回 tabId 不保证已激活。检查 `dmt_EditorControl.getSplitScreenTree()`，必要时 `activateDocument(tabId)`、`waitForDocumentReady(tabId)` 再读当前文档。其他窗口已占用时定位持有该文档的会话。串行调用，保留用户窗口，临时检查后恢复先前标签。
- `importChanges()` 交互模式可能在确认前就返回 true。已确认需要全量同步时，`await eda.pcb_Document.importChanges(schUuid, true)` 会跳过确认并等待；再核对位号、封装、焊盘和网络。不要将强制导入用作重试或审查的默认步骤。
- `ok:true` 仅说明脚本运行成功。检查写入返回值、重新 get 对象，并确认 `save()` 成功。CLI 超时不代表中止；先读回状态再决定是否补写。`beginCommandGroup` / `commitCommandGroup` / `rollbackCommandGroup` 在此版本可用。提交前抛错可回滚，组内不要等待人工操作。
- **切勿通过枚举全部图元实现重跑。** `pcb_PrimitivePad.getAllPrimitiveId()` 会包括器件焊盘。删除仅限记录过、已再次核实来源的 ID。`getAll()` 的首参数因类而异；`Polyline.getAll(11)` 不等于按板框层筛选。可无参获取后按 `getState_Layer()` 过滤。
- **规则先确认再写入。** `pcb_Drc.getCurrentRuleConfiguration()` 已用于读取当前规则；具体网络类、间距、线与过孔等写入接口尚未在本记录中验证。先查当前版本的 `LCEDA-Pro doc api` 并小范围读回，不凭类名猜接口，不用默认配置覆盖现有规则。使用者确认的是具体规则方案和版本；板材、铜厚或受控信号改变后先重算与复核。

## 几何、单位、图层

- [辅助函数](../scripts/easyeda_pcb_helpers.js) 用 mm；所测图元位置和尺寸用 mil，`mm = mil × 0.0254`，Y 向上。`pcb_Layer.getStackup()` 与 `pcb_Drc.getCurrentRuleConfiguration()` 分别看各自的 `unit`。不要套用到文档源码或 `Poured` 内部路径。
- `pcb_Primitive.getPrimitivesBBox([id])` 返回含线宽的包络，板外连接器会包含外伸部分。旋转后用 `pcb_PrimitiveComponent.getAllPinsByPrimitiveId(id)` 读回实际 pad、网络和位置；多焊盘同号时保留数组。
- 4.1.128 的 `getState_Hole()` 孔径与槽总长均为 mil，统一乘 0.0254 转 mm。槽中心线长度为总长减刀径，方向为焊盘角加孔相对角。用 Excellon 刀表、G85 端点和独立孔交叉确认；旧快照缺孔型时重采，偏心或未知孔型单独复核。
- `pcb_MathPolygon.createPolygon(['R', xLeft, yTop, width, height, 0, radius])` 在实测路径下正 Y 位于上方，矩形从左上向下延伸；`[x,y,'L',x2,y2,...]` 实测同坐标系。不要看到底层 SVG 注释就统一取反。大批量前用已知尺寸试画、量包络、回滚；成品核对 GKO。圆头槽半径取半槽宽，输入端点为外端，不是圆心。
- 顶/底铜 1/2，丝印 3/4，阻焊 5/6，锡膏 7/8，装配 9/10，板框 11，多层焊盘 12，文档 13，机械 14。其他层查 `EPCB_LayerId`。外板框用 11 层闭合 `Polyline`，确定后立即锁定（`primitiveLock: true`）。**板内非金属化铣槽/开槽必须用多层（`EPCB_LayerId.MULTI = 12`）的 `pcb_PrimitiveFill` 创建为“挖槽区域”（Board Cutout）**并锁定，不可仅用 11 层 `Polyline` 闭环代替（否则 3D 视图不会真正镂空打穿）。图纸中的功能分区、高阻区、接插件预期定位等辅助参考信息画在文档层（13），方便布局布线时直接校对。
- `pcb_PrimitivePour.create(net,layer,polygon,'solid',false,...)` 禁止保留孤岛（`getState_PreserveSilos() === false` 时引擎自动移除无连接死铜）；`pcb_PrimitiveRegion` 的规则 `[7]` 仅禁止铺铜，不拦走线。孔边丝印圆不构成禁布。必要时查 `EPCB_PrimitiveRegionRuleType` 和层别。重建后检查真实铜区，孤立的护线和过孔仍可能没有接回目标网络。**铺铜结果实查**：`pcb_PrimitivePoured.getAll()` 的条目 `getState_PourFills()` 返回每个铺铜的实际填充碎片（`fill: true` 为有效铜岛、`false` 为其内部避让孔洞）；`pouredRaw.length` 仅是“已铺铜的铺铜数”，不等于实际铜区；多层板正反面铺铜完成后应同步确认 `gndStitchingViasCount` 仍统计到贯穿正反面+内层的纯地平面缝合孔，不能仅凭旧版 `L2<->L3` 限制误判为 0。也可用 `dmt_EditorControl.getCurrentRenderedAreaImage()` 取当前画布 PNG 做目视复核。
- **`pcb_PrimitiveFill` 与 `pcb_PrimitivePour` 的四个高危细节**：（1）`pcb_PrimitiveFill.getAll()` 会同时返回所有层上的填充图元，包括**多层（Layer 12）板内挖槽区域**与**阻焊层（Layer 5/6）阻焊开窗**！批量清理铜层电源填充块时，必须先按 `getState_Layer()` 严格过滤铜箔层（如 `1 / 2 / 15 / 16`），严禁无过滤全删；（2）使用多边形折线数组 `[x0, y0, 'L', x1, y1, ...]` 调用 `pcb_PrimitiveFill.create(layer, polygon, net, 0, lineWidth, false)` 时，**第 4 参数 `fillMode` 必须传整数 `0`（而非字符串 `'solid'`），且必须在末尾显式重复起点 `(x0, y0)` 闭合轮廓**（或使用 `['R', xLeft, yTop, w, h, 0, 0]`），否则会报 `Cannot read properties of undefined (reading 'primitiveId')`；而 `pcb_PrimitivePour.create(net, layer, polygon, 'solid', false, name, priority, lineWidth, false)` 的第 4 参数为字符串 `'solid'`、第 5 参数为 `preserveIslands`（默认传 `false` 以自动移除悬空死铜，传 `true` 易触发 `free copper region` DRC）；（3）**实心填充多边形自交与 `0°` 折返尖刺不被原生 DRC 拦截**：`pcb_PrimitiveFill` 挂载 `net` 后具备电气连通性，但既不会自动避让异网图元，也不会对自交边或 `0°` 零宽折返尖刺报原生 DRC；程序化生成或自动倒角后必须在写板前与快照审计中执行严格非自交与内角检验（可用 `scripts/scan_routing_defects.py` 自动扫描）；（4）**Shell `--code` 中含 `$` 的自动网络名陷阱**：EDA 自动生成的网络名常含 `$` 符号（如 `$1N...`），在 bash/zsh 双引号命令行中会被展开为空环境变量导致静默匹配失败，所有涉及网络名的脚本一律通过 `--code-file` 或单引号 heredoc（`<< 'EOF'`）传递。
- **差分导线跨中间过孔/T 节点必须显式预分段（防假性 `DifferentPairLengthError`）**：在 V4.1.x 的 `beginCommandGroup` 中，若将一条差分导线一次性画成跨越中间同网过孔或 T 节点的单段长线，编辑器提交时虽会自动将其打断为两段，但实时内存 DRC 长度统计可能漏计刚被自动打断的子段长度，从而报出假性 `DifferentPairLengthError`。脚本写入差分对走线时，应在所有中间过孔、焊盘和 T 节点坐标处**预先显式分段创建**，确保实时 DRC 与重开后长度统计完全一致。
- **批量布线必须先建过孔、再建导线（Vias Before Tracks）；删旧线须先于改过孔**：在 V4.1.x 中，若先调用 `pcb_PrimitiveLine.create` 再在同一端点调用 `pcb_PrimitiveVia.create`，编辑器实时连接图不会自动把已有导线端点绑定到新过孔，导致即使坐标完全重合也会出现大量 `length: 0` 飞线与 `No Connection` DRC 报错；反之先创建全部过孔（推荐 5 参数 `pcb_PrimitiveVia.create(net, x, y, drill, dia)`，省略盲埋孔 `null`），再创建导线，连通性会立即注册并清零飞线。另注意调用 `pcb_PrimitiveVia.modify` 移位过孔时，若目标位置碰触已有导线，编辑器会自动把旧导线打断并替换为新 `primitiveId`，导致后续用旧 ID 数组调用 `pcb_PrimitiveLine.delete(ids)` 整批失效；因此应**先删除旧导线、再移位过孔**，或在删除前按实时 `getAll()` 过滤有效 ID。
- **重开文档防导线裁剪与姿态归一化（Save–Close–Reopen Verification）**：在 V4.1.x 中通过 API 批量增删导线后，即使保存前实时 DRC 与飞线均为 0，关闭并重新打开 PCB 时，编辑器重载管线仍可能合并或裁剪共线重叠微段、极短修补段或未精确落在焊盘中心的 T 型分叉段，导致个别网络在重开后断线并新增飞线。脚本建线应使用精确起止于焊盘中心的简洁端对端或菊花链折线，避免共线微段与冗余 T 型支路；关键改线在重铺铜与 `save()` 后，应执行一次保存—关闭—重开循环并在重开后的同版画布上重新核对 DRC、飞线与快照。另注意旋转角（如 `270°`）在保存重开后可能被归一化为等效负角近似浮点值（如 `-90°`），回归比对组件姿态时应对角度做 `mod 360` 归一化比较。
- `pcb_PrimitiveLine.create('',3,...)` 在本版抛出 `primitiveId` 错误；用两点 `pcb_PrimitivePolyline.create` 画丝印线。`pcb_PrimitiveAttribute` 按父器件查 `Designator`，用 `modify` 移位，不叠加静态位号。默认字体的成字高与字号不同。底层 `String` 在本版已随层自动镜像，传 `mirror:false` 时 GBO 从元件面看反字、翻板后正读。先导出验证。**`pcb_PrimitiveComponent.modify` 移动器件后，位号/名称等 `pcb_PrimitiveAttribute` 仍停留在旧的绝对坐标，不会自动跟随重排**；布局布线阶段隐藏位号后，收尾恢复时必须以最新器件位置、焊盘、过孔与开窗重新全量生成丝印方案，不能只挑移动过的器件局部挪字。
- **测量封装外框时注意 `getPrimitivesBBox` 的返回单位**：本版返回的是内部坐标（需乘 `0.0254` 转 mm，即除以 `39.3700787`）；隐藏全部位号属性后再测得的 bbox 才能代表不含文字外扩的纯封装+本体丝印包络，不可直接把返回值当毫米使用。

## 检查和输出

- [verify_pcb.js](../scripts/verify_pcb.js) 在活动 PCB 上直接运行。它不导入、不保存、不重铺。修改后先单独执行 `await eda.pcb_PrimitivePour.rebuildAllCopperRegions()`。检查 `drc.state === 'passed'`、`failedItems === 0`、`totalCount === 0` 与空 `violations`。分组数可能与明细数不同；`incomplete`、异常或缺少结果不能算通过。
- `getRatlines()` 是分页对象 `{items,hasMore,nextCursor,total?}`。先确认计算状态为 `active`。非零只需第一页即可发现；需要完整清单时按 `cursor: nextCursor` 继续至 `hasMore === false`。不要把缺失 `total`、空第一页但仍有下一页或未启用计算当作零。
- `pcb_Dfm.getDfmAvailability()` 为 `NOT_PRIVATE` 时，不能宣称工厂 DFM 已通过。`getGerberFile()` 默认包可包含 GKO、DRL 和 FlyingProbeTesting.json。通孔在飞针表中可重复，网络名可变成 `NET_n`；先检查重复记录是否一致，再按每个网络包含的 `(位号, 引脚号)` 集合与源网表比较。显式核对额外机械焊盘。
- `pcb_ManufactureData.get3DFile(name,'obj',['Component Model','Silkscreen','Wire In Signal Layer','Via'],'Parts',false)` 可取装配几何。检查是否缺模型；不能把占位体当实物。`sys_FileManager.getDocumentFile(name,undefined,'epro2')` 可导出当前文档；解包校验内含目标 PCB。CLI 取文件时可对 `await file.arrayBuffer()` 分块转为 Base64，在本地解码，避免打印整个载荷。
