# 输入格式：spec 与 candidates

以下为通用模板。运行前替换尖括号占位符（料号须为 `C` 加数字），删除不适用的锁定项和 CPL 项。开关用 JSON 布尔值，容差用有限非负数，零容差有效；未知 `checks` 或 `match` 字段会报错。

## 1. `spec.json` 完整示例

```json
{
  "schemaVersion": 1,
  "revision": "A",
  "buildQuantity": 100,
  "currency": "USD",
  "identity": {
    "projectUuid": "<project UUID>",
    "boardUuid": "<board UUID>",
    "pcbUuid": "<pcb UUID>"
  },
  "costModel": {
    "feederLoadCost": 0.0,
    "feederUnloadCost": 0.0,
    "extendedPartFee": 0.0,
    "reelSetupCost": 0.0,
    "safetyStockPct": 0.0,
    "minStockBuffer": 0,
    "purchaseMode": "min_buy",
    "leftoverRecoveryPct": 0.0,
    "stockRequired": true,
    "lineState": [
      { "lcsc": "<C_CODE_ON_LINE>", "side": "top" },
      { "lcsc": "<C_CODE_ON_LINE_2>", "sides": ["top", "bottom"] }
    ]
  },
  "locks": [
    { "refs": ["U1", "Y1"], "reason": "User-approved parts must not be changed." },
    { "lcsc": "<C_CODE>", "reason": "Locked supplier part." }
  ],
  "protectedCategories": [
    "crystal", "oscillator", "antenna", "rf", "fuse", "connector", "relay",
    "transformer", "power module", "battery", "shunt", "current sensor",
    "voltage reference", "isolation", "optocoupler", "led", "laser",
    "sensor", "switch"
  ],
  "allowExtendedSubstitutes": false,
  "allowProtectedSubstitutes": false,
  "requireJlcDevice": true,
  "requireTargetFootprint": true,
  "requirements": [
    {
      "id": "R-10K-0402",
      "match": { "refs": ["R1", "R2"] },
      "constraints": {
        "category": { "eq": "Chip Resistor - Surface Mount" },
        "resistance": { "eq": "10kΩ" },
        "tolerance": { "lte": "1%" },
        "power": { "gte": "0.1W" },
        "package": { "eq": "0402" }
      },
      "searchQuery": "10k 0402 1% basic",
      "searchLimit": 10
    },
    {
      "id": "CAP-100N",
      "match": { "lcscs": ["<C_CAP_A>", "<C_CAP_B>"] },
      "constraints": {
        "category": { "eq": "Ceramic Capacitors" },
        "capacitance": { "eq": "100nF" },
        "voltage rating": { "gte": "16V" },
        "tolerance": { "lte": "10%" },
        "temperature coefficient": { "in": ["X7R", "X7S"] },
        "package": { "eq": "0402" }
      },
      "searchQuery": "100nF 0402 16V X7R basic"
    }
  ],
  "cpl": {
    "excludeRefs": [
      { "ref": "J1", "reason": "Hand-soldered connector, not on the SMT line." },
      { "ref": "TP1", "reason": "Test point not placed by SMT." }
    ],
    "includeRefs": []
  },
  "stock": { "required": false },
  "limits": { "maxUniqueParts": null, "maxUniquePerSide": null },
  "solver": { "exactEnumerationLimit": 20000, "beamWidth": 300 },
  "search": { "defaultSuffix": "basic", "limit": 10 },
  "checks": {
    "requireDrcPass": true,
    "requireZeroRatlines": true,
    "coordinateToleranceMm": 0.02,
    "rotationToleranceDeg": 0.5,
    "rotationStrict": false,
    "placementMarginMm": 2.0,
    "duplicateCenterToleranceMm": 0.05,
    "requireTopBottomCopper": true,
    "requireSolderMask": true,
    "requireSilkscreen": true,
    "requirePasteForSmt": true,
    "requireDrill": true,
    "requireOutline": true,
    "allowThtInCpl": true,
    "gerberMaxCoordinateMarginMm": 2.0
  }
}
```

### 1.1 字段说明

| 字段 | 必填 | 说明 |
| :--- | :---: | :--- |
| `revision` | 是 | 发布/版本标识；`verify` 为空会报 `MISSING_REVISION`；与 `approved_plan.revision` 不一致报错 |
| `buildQuantity` | 否（默认 1） | 正整数；用于库存、采购 MOQ/阶梯价、安全库存；与已批准方案不一致报错 |
| `currency` | 建议 | 目标币种；基线 LCSC 详情如有币种必须一致；否则取基线首个非空币种 |
| `identity` | 建议 | 提供的 `projectUuid` / `boardUuid` / `pcbUuid` 必须与导出快照一致，用于防止导错板/旧文件 |
| `approvedPlanId` | 换料后填写 | 绑定已批准的 `planId`。指定时 `verify`、`package`、`release` 均须提供匹配的 `--approved-plan`；无换料时可省略 |
| `costModel` | 规划时强烈建议 | 见 [飞达换线成本模型](feeder_change_cost_model.md)；费用默认 0 |
| `locks` | 否 | `refs` / `lcsc` / `lcscs` + `reason`；位号或料号命中即整组锁定 |
| `protectedCategories` | 否 | 默认见示例；按类别文本匹配（英文按词首边界，避免把 `surface` 误当 `rf`） |
| `allowExtendedSubstitutes` | 否（默认 `false`） | 允许 Extended 候选进入方案；通常只做成本对照，不用于“Basic 替代”目标 |
| `allowProtectedSubstitutes` | 否（默认 `false`） | 全局允许受保护类别候选；也可在单条规则写 `allowProtected: true` |
| `requireJlcDevice` / `requireTargetFootprint` | 否（默认 `true`） | 候选替换默认必须有 JLCEDA 器件 UUID 和目标封装名，避免只存在于 LCSC 数据里的不可贴装候选 |
| `requirements[]` | 否 | `id`、`match`、`constraints`、`locked`、`allowValueChange`、`allowFootprintChange`、`allowProtected`、`searchQuery`、`searchLimit`；`match` 字段：`refs`/`lcsc`/`lcscs`/`refPrefix`/`value`/`footprint` |
| `cpl.excludeRefs` | 否 | 数组，正式发布每项须含 `ref` 与非空 `reason`，且位号不得出现在原生 CPL；纯字符串只适合诊断 |
| `cpl.includeRefs` | 否 | 额外要求出现在 CPL 的位号数组。两份清单的位号均须来自 BOM，不可重复或互相冲突 |
| `stock.required` | 否（默认 `false`） | `true` 时即使不传 `--check-stock` 也强制库存门禁 |
| `limits.maxUniqueParts` | 否 | 唯一 LCSC 料数上限；超限时回退/告警 |
| `limits.maxUniquePerSide` | 否 | 整数（两面同限）或 `{"top": N, "bottom": M}` |
| `solver.*` | 否 | `exactEnumerationLimit` 默认 20000；`beamWidth` 默认 300 |
| `search.*` | 否 | `defaultSuffix` 默认 `"basic"`；`limit` 1–10 默认 10 |
| `checks.*` | 否 | 见 [核验细则](manufacturing_checks.md)；未给出的键取默认值 |

## 2. 候选池 `--candidates`

`plan --candidates` 接受 JSON 或 CSV，按 LCSC C 编号去重合并。

### 2.1 人工/整理后的 JSON

```json
{
  "candidates": [
    {
      "lcsc": "<C_CODE_1>",
      "value": "10kΩ",
      "package": "0402",
      "category": "Chip Resistor - Surface Mount",
      "attributes": {
        "Tolerance": "±1%",
        "Power(Watts)": "100mW",
        "Voltage Rating": "75V"
      },
      "jlcDeviceUuid": "<device UUID or placeholder from library search>",
      "footprintUuid": "<footprint UUID>",
      "symbolUuid": "<symbol UUID>",
      "jlcFootprint": "<expected JLCEDA footprint display name>",
      "title": "<library title>",
      "description": "<library description>",
      "datasheet": "<URL>",
      "jlcDeviceVerified": true
    }
  ]
}
```

- `lcsc` 也可来自 `supplierId`/`supplierPart`/`code`；`value` 也可来自 `attributes.Value`；`package` 也可来自 `attributes.Package` / `encapStandard`。
- 候选必须提供 `jlcDeviceUuid` 与 `jlcFootprint`（默认 `requireJlcDevice`/`requireTargetFootprint=true`），除非它只是 BOM 中已有的料（已有料自动成为合并候选，无需写入候选池）。
- 兼容性数据优先用 `--lcsc-cache` 或联网查询到的 LCSC 详情（参数、库存、Basic/Extended、阶梯价）。离线且无 LCSC 数据时，可在候选中自带 `stockNumber`、`basic`（或 `smtLabel`）、`priceBreaks`、`params` 作为候选快照，`metaSource` 会标为 `candidate_supplied`；库存/价格仍是时点数据。
- 候选快照的 `priceBreaks` 格式：`[{"quantity":<阶梯数量>,"price":<数值>,"currency":"<币种>"}]`。

### 2.2 CSV

表头建议：

```csv
lcsc,value,package,category,jlcDeviceUuid,footprintUuid,symbolUuid,jlcFootprint,title,description,Resistance,Tolerance,Voltage Rating,Power(Watts)
<C_CODE_2>,100nF,0402,Ceramic Capacitors,<device_uuid>,<fp_uuid>,<sym_uuid>,C0402,<title>,<description>,10kΩ,±1%,50V,100mW
```

除保留列（`lcsc`、`value`、`package`、`category`、`jlcFootprint`、`jlcDeviceUuid`、`footprintUuid`、`symbolUuid`、`title`、`description`）外的列会作为候选属性（如 `Resistance`、`Tolerance`）。

### 2.3 JLCEDA 库搜索结果

`bom_dfm.py search` 输出的 `{groups:[{wd,total,devices:[...]}]}` 可直接作为 `--candidates`：

```json
{
  "groups": [
    {
      "wd": "10k 0402 basic",
      "total": 12,
      "devices": [
        {
          "uuid": "<JLCEDA device UUID>",
          "title": "<device title>",
          "displayTitle": "<device display title>",
          "description": "<description>",
          "attributes": { "Supplier Part": "<C_CODE>", "Value": "10kΩ", "Package": "0402" },
          "symbol": { "uuid": "<symbol UUID>", "title": "R", "displayTitle": "R" },
          "footprint": { "uuid": "<footprint UUID>", "title": "R0402", "displayTitle": "R0402" }
        }
      ]
    }
  ]
}
```

`Supplier Part`（或属性中合法的 `C<digits>`）被识别为 LCSC 编号；`attributes.Value`/`Package` 进入兼容性数据；`footprint.displayTitle` 作为候选的 `jlcFootprint`；`uuid` 作为 `jlcDeviceUuid`。社区伪编号/详情查不到的编号会因缺少有效 LCSC 数据而被拒，不会作为 Basic 候选推荐。搜索结果只读，需保存为候选池文件以便后续离线重放/追溯。

## 3. 规则优先级与未覆盖组

1. `locks` 独立生效。`requirements[]` 优先采用首个命中的 `locked:true` 规则，否则用首个命中规则。不同规则或锁定状态会拆分同一 LCSC 的位号。`refs`、`lcscs`、`refPrefix` 可用非空字符串或非空字符串数组；`lcsc` 为单个 C 码。
2. 未命中规则的组走 `strict_inferred`：`category`、`value`、`package` 与基线 LCSC 的 `paramList` 中所有 `isMain` 参数严格相等。若基线 LCSC 主参数不足，候选可能因 `missing_attribute` 被拒；此时应补一条显式规则。
3. BOM 中已有的 LCSC 料会自动加入合并候选池（源码标记 `existingInBom`）：若它满足另一组的全部约束，可作为把两组统一为同一料号的候选，从而去掉一个飞达位/Extended 费。它不依赖关键词搜索命中，也不要求外部候选文件重复列出；计划中会带 `existing_bom_part_consolidation` 风险标记，仍需人工批准。
4. 无变更时 `status=NO_CHANGE_RECOMMENDED`，仍可生成核验/发布包（不需要批准方案，除非你要求对比）。

## 4. 常见调整

- 想只评审某几组：用 `requirements` 的 `match.refs` 消歧，或加 `locks` 锁住其它组后重出方案。
- 想改变费用假设：修改 `costModel`，不要把费用写进脚本；换线费用随产线、批量、料站策略变化。
- 想离线复现：保持 `spec`、候选池、`--lcsc-cache` 与快照不变；`--offline` 下缺数据直接报错，不会退回网络猜测。
- 想启用库存/批准门禁：`stock.required=true` 或 `--check-stock`；换料后必须把 `approve` 生成的 `approved_plan.json` 传给 `verify/package/release --approved-plan`。
