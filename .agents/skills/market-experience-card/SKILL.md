---
name: market-experience-card
description: >
  创建、量化、复盘和迭代个人 A 股经验卡。适用于“记录这条盘面经验”“把经验做成可测规则”
  “复盘经验卡”“评估经验是否晋升”等请求；不生成当日预测，不负责策略回测或投资建议。
---

# 个人市场经验卡

把模糊经验整理成可复查、可结算、可版本化的指数级研究资产。所有事实和计算结果必须来自
项目 CLI；不要调用 `quant-postgres` MCP，也不要直接写数据库。

先读仓库根目录 `AGENTS.md`、本文件和
[规则与晋升契约](references/rule-and-promotion.md)。

## 硬约束

1. 经验卡只能以 `observing` 创建；`candidate` 与 `validated` 必须由用户明确确认后晋升。
2. 经验卡不论成熟度都不参与个人预测的概率调整，只写入预测快照积累前瞻样本；成熟度只表示证据强度。
   无结构规则的经验也可记录，在预测快照中显示为 `unexpressed`。
3. 规则只允许项目 DSL：市场/指数特征、正式因子、比较条件、窗口、结果指标和冷却期。
   不编写任意 Python，不绕过 `experience-card analyze`。
4. 历史发现期、2024–2025 内部留出和 2026 起前瞻样本必须分开报告；不得用前瞻失败悄悄
   修改触发条件后仍沿用原版本样本。
5. 语义变化必须生成新版本。新版本前瞻样本从零开始，旧版本、案例和晋升事件不可修改。
6. 完全无法给出逻辑机制、触发或结果口径的经验不创建。逻辑成立但证据不足时创建观察卡。
7. 不输出个股筛选、买卖动作、仓位建议或收益承诺。

## 工作流

1. 将用户描述整理为草稿 JSON，字段遵循
   [规则与晋升契约](references/rule-and-promotion.md)。
2. 明确 `index_code`、适用周期、触发窗口、结果指标、阈值、冷却期和反例。
3. 运行只读分析：

   ```bash
   python -m quant_etf_api.cli experience-card analyze --file <草稿> --output <结果>
   ```

4. 检查发现期、留出期、前瞻期、基准率和不可结算样本。不要只引用总命中率。
5. 若逻辑不成立或规则无法识别，向用户说明并停止。若成立但样本不足，保持观察状态。
6. 校验并发布经验卡：

   ```bash
   python -m quant_etf_api.cli experience-card validate --file <草稿>
   python -m quant_etf_api.cli experience-card publish --file <草稿>
   ```

7. 需要成熟度评估时先运行：

   ```bash
   python -m quant_etf_api.cli experience-card assess --id <经验卡ID>
   ```

8. 只有达到门槛且用户明确同意后，才运行 `experience-card promote`。降级和退休同样必须
   携带用户确认的原因。

## 表达边界

- 用“条件成立时更可能”“该情景的失效条件是”表述，不使用必然、抄底、稳赚或低风险。
- 历史逻辑必须说明为什么可能有效，以及最可能失败的市场环境。
- 对未来因子的建议只写模板/表达式方向，不在经验卡阶段修改正式因子中心。
