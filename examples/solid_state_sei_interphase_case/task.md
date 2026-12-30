# 固态锂金属电池 LLZO 界面 SEI 机制图箭头校正与竖排重构示例

请依据 `/input/relations.json`、`/input/source_diagram.svg`、`/input/font_rules.json` 及 `/input/style.json` 完成以下修改，交付 `/app/output/figure.png`、`/app/output/changes.md` 与 `/app/output/result.json`：

1. **纠偏核心汇聚枢纽反向边**：原草图 `R3 (B2 -> B4)` 与 `R4 (B3 -> B4)` 反向指离枢纽 `B4`，须改为两条分散端口的实心三角箭头汇入 `界面电荷与应力汇聚枢纽 (ΔG)`。
2. **补齐漏箭并清理冗余双箭**：为 `R7 (B4 -> B6)` 补全单向实心三角箭头；将 `R8 (B6 -> B7)` 误绘的双端箭头清理为指向 `B7` 的单向流箭头。
3. **保持多端头与多线型语义**：完整保留 `R1` 菱形催化端、`R2` 双向可逆双箭、`R5` 红色 T 形平头抑制端、`R6` 虚线旁路与 `R9` 点线弱耦合。
4. **单栏竖排出版规格**：重构为 `H > W` 竖排四阶段版面，零节点重叠、零边穿框、零标签遮挡，完整保留 `Li₇La₃Zr₂O₁₂`、`Li⁺`、`LiF/Li₃N`、`ΔG` 与 `CE ≥ 99.2%`，输出 300 DPI 纯白底 RGB 图稿及可编辑 SVG。
