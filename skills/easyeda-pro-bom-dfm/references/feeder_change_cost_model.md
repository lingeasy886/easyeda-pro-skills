# 飞达换线成本模型（SMT feeder-change cost optimization）

## 1. 为什么不能只比单价

SMT 换料成本不只是器件单价 × 数量：

- 每个 **Extended 唯一料** 可能产生附加费；
- 每个未装载的 **飞达位** 需要上料/换料/首件确认工时；
- 已在线旧料被替换时可能产生卸料/换线成本；
- MOQ/整盘包装导致采购量大于实际用量，剩余料占用现金；
- 同一料号在多个 BOM 组合并后只占一个唯一料/一次附加费；
- 同一料号同时用在顶层和底层时通常需要两个飞达位（按 `(LCSC, side)` 计）。

因此本技能按 **总成本** 优化，而不是按“单价最低”或“Extended 数量最少”单独排序。费用是 `spec.costModel` 的输入参数，不是厂商报价；实际报价/产线状态由使用者确认。

## 2. 费用与数量定义

输入：`spec.costModel`

| 字段 | 含义 | 默认 |
| :--- | :--- | :--- |
| `feederLoadCost` | 每个未在当前产线装载的 `(LCSC, side)` 飞达位的上料/换料成本 | `0` |
| `feederUnloadCost` | 基线在用、已装载、但优化后被移除的飞达位的卸料/换线成本 | `0` |
| `extendedPartFee` | 每个被使用的 Extended **唯一 LCSC 料号** 的附加费 | `0` |
| `reelSetupCost` | 每个唯一 LCSC 料的卷料/备料/核对成本（可按内部工时估计） | `0` |
| `safetyStockPct` | 采购/库存检查的安全系数，百分比 | `0` |
| `minStockBuffer` | 额外最小库存缓冲，颗 | `0` |
| `purchaseMode` | `min_buy`：按需求向上取整后至少达到最小起订量；`full_pack`：再向上取整到整盘/包装倍数 | `min_buy` |
| `leftoverRecoveryPct` | 对采购剩余库存可回收价值的估计，百分比；默认不抵扣 | `0` |
| `stockRequired` | 候选资格是否必须有可用库存 | `true` |
| `lineState` | 当前已装载飞达位：`[{"lcsc":"<C_CODE>","side":"top"}, ...]`，`side` 可省略表示两面，或 `sides:["top","bottom"]` | `[]`（空线） |

全部费用默认 `0` 是刻意设计：脚本不内置任何供应商/项目假设。若费用全为 0，`plan` 会提示“仅采购成本与唯一料平局规则在起作用”。

### 2.1 采购数量

对每个被选中的唯一 LCSC 料：

```text
usage       = 该料在方案中的单板总用量 × buildQuantity
required    = ceil(usage × (1 + safetyStockPct/100) + minStockBuffer)
if purchaseMode == "full_pack":
    purchase = max(minBuyNumber, ceil(required / minPacketNumber) × minPacketNumber)
else:
    purchase = max(minBuyNumber, required)
unitPrice   = 满足 quantity <= purchase 的最高阶梯价（无阶梯命中时取最低档）
purchaseCost = purchase × unitPrice
leftover     = max(0, purchase - usage)
netCost      = purchaseCost - leftover × unitPrice × leftoverRecoveryPct/100
```

- `minBuyNumber` / `minPacketNumber` 取自 LCSC 详情；缺失时分别按 `1` 处理并应在数据层补齐。
- 库存资格检查用 `required`（不是 `purchase`）：`stockNumber >= required`；`stockNumber` 未知或无数据时不能当作有货。
- 不同币种不能直接相加；基线料币种必须一致，`costModel.currency`/`spec.currency` 指定目标币种，候选币种不一致会被拒绝。

### 2.2 固定费用

设优化后的飞达位集合 `Slots = union{(lcsc, side) | 该料在该面有贴装}`，基线飞达位集合 `BaseSlots`，已装载集合 `Loaded`：

```text
feederLoadCost   = |Slots \ Loaded| × feederLoadCost
feederUnloadCost = |(BaseSlots ∩ Loaded) \ Slots| × feederUnloadCost
extendedPartFee  = |{唯一 LCSC 且 basic == false}| × extendedPartFee
reelSetupCost    = |{唯一 LCSC}| × reelSetupCost
totalCost        = Σ netCost + feederLoadCost + feederUnloadCost + extendedPartFee + reelSetupCost
```

说明：

- 基线评估也按同一模型计算（`BaseSlots` 中不在 `Loaded` 的飞达位同样计上料费），因此基线与优化方案可比。线下未装载旧料不额外收“卸料费”；`feederUnloadCost` 只反应“基线在用且已装载、被替换移除”的换线动作。
- 同一料号跨多组/多位号合并时只收一次采购阶梯、一次 Extended 费、一次卷料费；跨顶/底层使用会占两个飞达位。
- `basic` 未知（`null`）的基线料会在 `unknownBasicParts` 中计数；Extended 费只对明确 `basic == false` 计费；候选基本层级未知直接拒绝。
- `spec.limits.maxUniqueParts` / `maxUniquePerSide` 是可选硬约束：超限时会优先回退收益最小的已改分量；若基线已超限则记录警告，不把超限方案包装成合规。

## 3. 优化问题与求解

每个 BOM 组（相同 LCSC/值/封装/需求规则/锁定状态）有若干选项：原基线料 + 合格替代料 + **BOM 中已有且满足该组约束的其它 LCSC 料**（用于合并料号/飞达，带 `existing_bom_part_consolidation` 风险标记）。优化变量是每组选项；采购成本取决于同一 LCSC 的需求汇总，固定费用取决于被选的唯一料和飞达位。

- 把共享任一候选 LCSC 的 BOM 组连成连通分量；不同分量没有共享固定费用，可独立求解。
- 分量选项乘积 `<= solver.exactEnumerationLimit`（默认 `20000`）：穷举，结果标 `exact`。
- 超过时：按选项数从少到多做 beam search，保留 `solver.beamWidth`（默认 `300`）个最优部分状态，最后用完整分量重评估；结果标 `heuristic_beam`，是“找到的最好解”而非全局最优证明。
- 评分字典序：`(总成本四舍五入到 1e-9, 唯一料数, 飞达位数, 风险标记计数)`；成本相同则优先更少唯一料、更少飞达、更低风险。只有严格优于基线才替换，否则保持原 BOM。
- 锁定组只有一个选项；受保护/不兼容候选不会进入选项。

## 4. 数值示例（全为虚构占位数值）

单板 1 颗 10kΩ 0402（Extended，阶梯价 0.02，原价）与 1 颗 100nF 0402（Extended，阶梯价 0.03）；另有一颗已锁定电阻和一颗无候选 MCU。`buildQuantity=100`，安全系数 10%，`min_buy=100`，`purchaseMode=min_buy`，`feederLoadCost=3`，`feederUnloadCost=1`，`extendedPartFee=3`，`reelSetupCost=0`，空线。

| 项 | 基线 | 优化（两颗都换 Basic，单价 0.01 / 0.015） |
| :--- | ---: | ---: |
| 采购成本 | 110 × (0.02+0.03+0.50+0.02)=62.70 | 110 × (0.01+0.015+0.50+0.02)=59.95 |
| 飞达上料（4 位） | 4×3=12.00 | 4×3=12.00 |
| 卸料 | 0 | 0 |
| Extended 附加费 | 4×3=12.00 | 2×3=6.00 |
| 总计 | 86.70 | 77.95 |

节省 8.75，其中采购节省 2.75、Extended 附加费节省 6.00。若旧的两颗料**已经在线**（`lineState` 含旧 R1/C1）：基线只需为未在线的两颗付上料费 6.00，优化需要为新 R1/C1 上料 12.00 并卸下旧位 2×1.00，节省会变为 `2.75 + 6.00 - 6.00 - 2.00 = 0.75`。这说明小批量换料可能被换线成本吃掉大部分收益，必须带入真实 `lineState` 与费用。

## 5. 局限与复核

- 不模拟贴片机吸嘴/供料器宽度、飞达车物理布局、料站上限、多机平衡、换线顺序与并行贴装时间；这些需要产线排程系统或工程师判断。`limits` 仅是唯一料/单面飞达数的保守近似。
- 不把“库存多”当作质量/生命周期/合规证据；也不模拟价格有效期、汇率、关税、运费、损耗与呆滞风险（除 `leftoverRecoveryPct`）。
- 候选资格中的库存是规划时点；最终发布若启用库存门禁会用当时缓存/网络数据重新检查，并在 `verification.json` 记录来源与时间。
- 若以上简化会改变结论（例如产线飞达位不足、换线按整线批次计费、MOQ/整盘规则特殊），把这些写入 `spec` 的费用参数/限制并在交付说明中明确，不要把默认模型结果称为供应商报价。
