# 替代与批准策略（LCSC Basic-part substitution）

## 1. 目标与边界

本流程寻找**可制造、可贴装、参数不降级、总成本更优**的 LCSC Basic 替代料，并尽量减少 SMT 飞达/换线成本。任何替代都先作为“待批准方案”，不直接改写原理图、PCB 或 BOM。

- 不替代：使用者锁定/已确认的器件、`spec.locks` 锁定的位号/LCSC、仅有一个合规候选且会改变机械配合的器件。
- 默认受保护（需要规则显式 `allowProtected` + 工程复核）：晶振/振荡器、RF/天线及匹配网络、保险丝、连接器、继电器、变压器、电源模块、电池、采样电阻/电流检测、电压基准、隔离器件、光耦、LED/激光、传感器、开关。可以用 `protectedCategories` 增补/替换默认列表，但不要为了让方案通过而清空保护列表。
- “程序通过”只表示约束表达式满足、数据完整；仍需工程师确认数据手册、生命周期、认证、旧料库存/替代记录与装配影响。

## 2. 规格输入

### 2.1 规则匹配

`spec.requirements[]` 的 `match` 字段按 AND 匹配。命中的锁定规则优先，其余按配置顺序取首条；`spec.locks` 不受顺序影响。示例：

```json
{
  "id": "CAP-100N-0402",
  "match": { "refs": ["C1", "C2"] },
  "constraints": {
    "category": { "eq": "Ceramic Capacitors" },
    "capacitance": { "eq": "100nF" },
    "voltage rating": { "gte": "16V" },
    "tolerance": { "lte": "10%" },
    "temperature coefficient": { "in": ["X7R", "X7S"] },
    "package": { "eq": "0402" }
  },
  "searchQuery": "100nF 0402 16V X7R basic",
  "searchLimit": 10
}
```

- `match` 字段：`refs`、`lcsc`、`lcscs`、`refPrefix`、`value`、`footprint`。
- `locked: true` 可在规则上锁定整组；`allowValueChange` / `allowFootprintChange` 只应在明确需要改值/改封装且会重新布局/验证时使用；`allowProtected: true` 只对确实完成工程复核的组使用。
- `constraints` 键使用 LCSC 参数名或别名（不区分大小写/空格/下划线）。`value`、`package`、`category`、`lcsc` 为通用键；`resistance`、`capacitance`、`voltage rating`、`tolerance`、`power`、`temperature coefficient` 等由 LCSC 参数自动归一化，也接受候选数据里的自定义属性。

### 2.2 约束运算符

```json
{ "eq": "10kΩ" }
{ "gte": "16V" }
{ "lte": "1%" }
{ "gt": "0.05W" }
{ "lt": "100mA" }
{ "in": ["X7R", "X7S"] }
{ "contains": "NP0" }
{ "regex": "^X[57][RS]$" }
{ "truthy": true }
```

带单位比较会先做 SI 归一化：`10kΩ == 10000Ω`、`100nF == 0.1uF`、`±1% == 1%`、`100mW == 0.1W`、`±100ppm/℃` 这类范围/复合单位按文本处理。无法在同维度比较时该候选被拒（`incomparable`），不会“默认通过”。

### 2.3 隐式护栏

- 规则未包含 `value` 且未 `allowValueChange` 时自动补 `value == 基线值`。
- 规则未包含 `package`/`footprint` 且未 `allowFootprintChange` 时自动补 `package == 基线封装`。
- 没有规则的组采用 `strict_inferred`：以基线 LCSC 的 `category`、`value`、`package` 与所有 `isMain` 主参数严格相等作为约束。它不代替数据手册复核，`plan` 会给候选标记 `constraints_inferred_from_lcsc_main_params`。
- 候选必须先通过全部约束，再检查 Basic、库存、价格、JLCEDA 器件/封装链接和保护类别；被拒候选在 `plan.html`/`plan.json` 中保留原因（如 `constraint_failed[voltage rating:mismatch]`、`not_basic_part`、`insufficient_stock(500<1100)`、`missing_stock`、`protected_category(...)`、`constraint_failed[voltage rating:missing_attribute]`）。
- BOM 中已有的 LCSC 料自动作为其它组的合并候选（`existing_bom_part_consolidation`）：它已在本 BOM 使用，默认允许作为合并目标而无需外部搜索命中；但若合并会让某位号换到不同值/封装，仍受该组约束与值/封装护栏约束，并需要人工确认。

## 3. 器件族工程复核清单

程序约束是下限，不是完整替代评审。按族补充规则与人工核对：

| 族 | 必查参数/属性 | 常见陷阱 |
| :--- | :--- | :--- |
| 电阻 | 阻值、精度、功率/额定电压、温漂、封装、耐压/脉冲、硫化/车规要求 | 把 1% 换 5%；功率/耐压下降；精密网络温漂改变；小封装功率不足 |
| MLCC | 容值、额定电压、容差、介质（X7R/X5R/C0G…）、温漂、直流偏压/老化、封装、厚度 | 只看容值/电压；DC bias 下有效容值下降；X5R 替换 X7R；更高封装装不下 |
| 电解/钽/聚合物电容 | 容值、耐压、ESR/纹波、寿命、极性、封装/高度、温度 | 极性/脚位不同；ESR 或纹波电流不足；高度干涉；钽电容失效风险 |
| 功率电感 | 电感量、饱和/温升电流、DCR、±%、屏蔽、频率、高度/脚位 | 只看电感量；饱和电流不足导致掉感/过流；DCR 增大发热 |
| 信号电感/磁珠 | 感值/阻抗@频率、额定电流、DCR、频率点、封装 | 磁珠阻抗曲线不同；频率点不匹配 |
| 二极管/LED/TVS/齐纳 | 类型、极性与引脚、Vf/Vr/Vz/钳位电压、If/浪涌、电容、发光颜色/亮度/波长、封装 | 引脚映射/极性反；TVS 钳位升高；LED 颜色或视角改变 |
| BJT/MOSFET | N/P 沟道、Vds/Vgs、Id、Rds(on)/Vce(sat)、阈值、Qg/Ciss、热阻、引脚映射、封装 | 阈值/Rds(on) 裕量不足；引脚排列不同；栅电荷变大 |
| 模拟 IC/运放/基准/稳压 | 功能、供电范围、精度/漂移、带宽/噪声/压摆率、静态电流、通道/引脚、封装、温度等级、保护 | 只看型号相似；稳定性/噪声变差；引脚兼容误判；基准精度不足 |
| 逻辑/接口/隔离 | 逻辑电平/阈值、速度/延迟、通道数、隔离等级/认证、ESD、引脚/封装、默认电平 | 电平/时序边界；隔离认证不覆盖；驱动能力不足 |
| 晶振/振荡器 | 频率、负载电容、精度/温漂、驱动电平、ESR、封装/引脚、起振裕量 | 需要重算匹配电容/负阻；精度或温漂降级 |
| 连接器/开关/继电器 | 型号/系列、针数/间距、针位、极性/防呆、额定电流/电压、配合高度、锁扣/材质、装配方式 | 机械配合/针位不兼容；焊盘相同但极性相反；THT/SMT 变化 |
| 保险丝/保护 | 额定电流/电压、分断能力、熔断特性、认证、封装 | 安全认证缺失；分断能力下降；动作曲线不同 |

所有替代都检查：极性/1 脚标识、数据手册版本与来源、生命周期/EOL/PCN、湿度敏感等级/回流温度、RoHS/认证要求、封装体高度与装配净距、同面/底面可用性、测试点/烧录/维修可达性。

## 4. 批准流程与状态

1. 有替换时 `plan` 输出 `status=PROPOSED_AWAITING_APPROVAL`，`planId` 绑定 `schemaVersion`、`identity`、`revision`、`buildQuantity`、`baselineSignature`、`targetSignature` 和完整 `changes`。旧版摘要不兼容，须重新规划、预览和批准。
2. 代理把 `plan.html`（可加 `changes.csv`）展示给使用者，说明：每项替换、总成本/采购/飞达/Extended 费用变化、假设、库存快照时间、封装变化需复核点、受保护/锁定项、求解器是 exact 还是 heuristic。
3. 使用者明确确认全部变更后，执行 `bom_dfm.py approve ... --approved-by <approver> --note <note>`。核对 `approval.planId`、`approvedBy`、带时区的 `approvedAt` 和 `planDigest`。保留原始批准记录，将 ID 写入发布配置 `approvedPlanId`。若只同意部分项，调整规则/候选/锁定范围后重出方案并重新确认。
4. 落实替换后，核验时附 `--approved-plan`。`verify` 会比较当前所有 BOM 位号与 `targetSignature`：
   - 缺位号：`APPROVED_PLAN_REF_MISSING`；
   - 多出未批准位号：`UNAPPROVED_REF_ADDED`；
   - 任一位号的 LCSC、comment/value、footprint 与批准目标不同：`UNAPPROVED_PART_CHANGE`；
   - 计划被改过/无批准记录：`APPROVED_PLAN_INVALID`。

## 5. 落实、异常与回滚

- 只通过 `easyeda-pro-schematic` 的受控替换流程更换已批准位号，保留其余图纸/位号/坐标；随后核对 PCB 实际封装、焊盘、极性、方向与网络，必要时按 `easyeda-pro-pcb` 调整并重跑 DRC/飞线。
- 若应用后的库器件封装名、值、焊盘与 `targetSignature` 不一致，不能修改 `approved_plan.json` 强行通过；把它作为新方案输入重新规划并再次取得批准。
- 若实际 DRC 不能清零、找不到同规格 Basic 库存、或发现参数裕量/机械配合问题：停止发布，保留原 BOM 或回滚未提交改动，记录原因并重新规划。
- 每次落实/回滚后重新采集制造快照；旧快照/旧发布包只用于追溯，不修改。
