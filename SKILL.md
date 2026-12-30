---
name: pathway-forge-relayout
description: 科研机理图、实验流程图与信号网络图的定向箭头纠偏、多端口分散汇聚及横竖版式重构方案。首轮单命令即自动识别四类输入布局并确定性产出全套成品（300 DPI 白底 RGB 主图、可编辑矢量 SVG、PDF、前后对照图、拓扑审计、核验 SHA-256 的中文变更报告与压缩版 result.json），支持后续紧凑覆盖微调与无损终审收尾。
---

# 科研通路图首轮完备重构与定向箭头校正手册

本工作流专用于科研机制图与关系网络的箭头反向修复、漏箭补全、多余双箭清理、端点对齐及横竖版重排。系统坚守“科学内容零删改、首轮即刻出全套、尾轮无损可微调”三项工程准则，全部文字说明采用准确中文，化学式（如 `Li₇La₃Zr₂O₁₂`、`Fe-N₄`、`NH₃`）、希腊字母（`ΔG`、`α`）与物理单位原样保留。

## 固定执行工具与精简节奏（最多 4 轮收官）

- **唯一命令行工具**：`/skills/weekly-skill/scripts/forge_diagram.py`，提供五个子命令：`run-all`、`finalize`、`normalize`、`patch-corridor`、`selftest`（不带子命令而传入 `--case`/`--input` 时亦自动进入首轮完备及三态容错模式，退出码恒为 `0`）。
- **单步直达禁令**：**第 1 轮首个工具调用必须直接运行下方 `run-all`**，切勿先列举或通读 `/input` 目录，切勿查阅或搜索 `scripts/*.py` 源码及 `SUBMISSION.md`，每次仅执行单条独立命令（勿用 `;`/`&&` 串联），亦勿另写临时像素校验脚本重复检查已通过几何审计的成品。
- **首轮即落盘原则**：`run-all` 在第 1 轮执行完毕时便已将符合契约的 `/app/output/result.json` 及全套图稿与审计文件完整写入磁盘；智能体**切勿**手工编写庞大的完整 `result.json` 或长篇布局清单，仅在确需语义微调时写入不超过 `2,500 B` 的轻量覆盖文件。

## 第 1 轮：首轮全量自动探测与完备交付（`run-all`）

直接执行下方单条命令，脚本自动按优先级探测四类常见输入拓扑——(1) `/input/case.json`，(2) `/input/input.json`，(3) `environment/cases/C01/input.json` 或无清单的裸 `/input/original.png` + `/input/task.md`，(4) 显式 `--case` / `--input` 参数：

```bash
python3 -B /skills/weekly-skill/scripts/forge_diagram.py run-all --input /input --work /app/work --out /app/output
```

该单步命令同步完成全部确定性计算并立即落盘完整交付物：
1. **多格式拓扑解析**：兼容 `relations.json`、`graph.json`、自定义关系 JSON（字典/列表节点、`from_node`/`to_node`/`src`/`dst`、简写 `A -> B` / `A -| B` / `A <-> B` / `A --> B` / `A ..> B`、`arrow_at`/`original_relation`/`corrections`）、原生 SVG DOM 与 `task.md` 描述，同时读取 `font_rules.json`、`style.json` 与 `capability_scope.json`。
2. **Hanan 网格 A* 正交引擎**：执行角色与反馈感知环路保序分层、交叉最小化、平行与汇聚多端口均匀分散、障碍膨胀 Hanan 网格 A* 避障寻路（`edge_box_collisions = 0`）、24 轮 2D AABB 标签排斥（`label_overlaps = 0`）、WCAG 2.1 `>= 4.5:1` 配色自动纠偏以及零豆腐块上下标排版。
3. **五端头三线型全覆盖**：精确绘制实心三角 `triangle`（激活/流向 `#1E293B`）、T 形平头 `bar`（抑制 `#B91C1C`，净距 `5.5 px`）、双端三角 `double`（可逆双向 `#0F766E`）、菱形 `diamond`（催化调制 `#6D28D9`）、无箭 `none`（对称结合 `#334155`）及实线 `solid` / 虚线 `dashed` / 点线 `dotted`。
4. **首轮即齐备全部落盘文件**：在 `/app/output/` 生成 `figure.png`（300 DPI 纯白底 RGB 零裁切）、`figure.svg`（纯标准库可编辑 `<text>` 零 `<image>`）、`figure.pdf`、`before_after.png`（存在原图时）、`topology_audit.json`、`changes.md`（含 `N/N` 节点全表、`M/M` 前后对照边表、WCAG/A* 实测口径及第六节磁盘核验 SHA-256 清单，绝无幽灵文件）以及压缩版 `/app/output/result.json`（含正向状态 `"success"` 或契约对齐的 `"answered"`，路径契约严格 `< 7,400 B`，结构化大图 `<= 18,500 B`）。
5. **精炼简报与控制蓝图**：在 `/app/work/` 输出 `<= 4,500 B` 的 `/app/work/brief.md` 与零碰撞控制蓝图 `/app/work/layout_blueprint.png`。

## 第 2 轮：速读紧凑简报与决策核对

调用 `read_file` 阅读 `/app/work/brief.md`（必要时同轮并行查阅 `/input/task.md`），核查四项要点：
- 首轮生成的画布尺寸、横竖朝向、重叠/穿框/交叉零冲突指标与 `result.json` 体积是否均已达标；
- 全部 `N/N` 节点标签及已修正的反向、漏箭、多余双箭或脱节边是否与 `task.md` 逐字吻合；
- 脱敏探测到的 `native_imggen_mounted` 字段（已严格过滤 `ANTIGRAVITY_*`、`*_DIR`、`*_PATH` 等非生图变量）与当前会话工具是否真实提供原生图像编辑模型；
- 是否需要第 3 轮可选微调，或直接进入第 4 轮终审收官。

## 第 3 轮：可选微调或双锚/走廊精修（无需求可跳过）

按需仅择其一，绝不冗长输出：

### 分支 3A：轻量语义覆盖（`/app/work/agent_overlay.json`，上限 `<= 2,500 B`）

仅当需要微调图题、个别边标签、朝向或补充中文复核备注时，用 `write_file` 写入极简 JSON 覆盖文件（切勿覆写 `/app/output/result.json`）：

```json
{
  "title": "按需润色后的图稿主标题",
  "target_orientation": "portrait",
  "summary_zh": "可选精炼中文交付摘要",
  "notes": ["可选补充核对意见"],
  "node_updates": [],
  "edge_updates": []
}
```

### 分支 3B：原生生图双锚编辑（仅当容器确实挂载图像编辑模型时）

以 `/input/original.png` 锚定学术插画风格，以 `/app/work/layout_blueprint.png` 锚定版式方向、分散端口与正确箭头指向，生成候选图保存至 `/app/work/candidate.png` 后运行规范化质检（压平透明通道为纯白 RGB、写 `300 DPI`、贴边自动补白）：

```bash
python3 -B /skills/weekly-skill/scripts/forge_diagram.py normalize --raw /app/work/candidate.png --out /app/output/figure.png --expected-orientation portrait
```

### 分支 3C：原版面局部走廊锁像素修箭（`preserve` 场景）

按 `assets/corridor_mask_contract.json` 在 `/app/work/corridor_plan.json` 指定擦除矩形与重绘矢量，调用走廊修补命令锁死掩码外全部像素（`MAE = 0.0 / SSIM = 1.0`）：

```bash
python3 -B /skills/weekly-skill/scripts/forge_diagram.py patch-corridor --base /input/original.png --plan /app/work/corridor_plan.json --out /app/output/figure.png
```

## 第 4 轮：无损合入终审与硬停机（`finalize --autofix`）

执行终审命令（若经过分支 3B 或 3C，附加 `--rendering-mode native_imggen` 或 `--rendering-mode corridor_patch`）：

```bash
python3 -B /skills/weekly-skill/scripts/forge_diagram.py finalize --input /input --work /app/work --out /app/output --autofix
```

该步骤执行严格的**非破坏性保障**：
- 当 `/app/work/agent_overlay.json` 合法存在时，自动合入修订、按需重绘、重算所有产物 SHA-256 并同步更新 `topology_audit.json`、`changes.md` 与压缩版 `result.json`；
- 当 `/app/work/agent_overlay.json` 缺失、空白或意外截断损坏时，完整保留第 1 轮已核验的全部成品与 `result.json`，恒以退出码 `0` 正常收尾。

**硬停机**：终端输出 `"ok": true` 且 `"stop_recommended": true` 后，**立即终止一切工具调用**，用简洁中文汇报交付文件与核心校正结果。

## 诚实边界、三态容错与配套索引

- **绝不篡改或杜撰机理**：所有节点与有向边严格以输入为准；遇到缺目录、空对象 `{}` 或损坏 JSON 时，`run-all` 与默认入口均以退出码 `0` 诚实落盘 `insufficient_input`，绝不伪造图稿，且全流程零宿主机路径泄露。
- **技术参考与自备样例**：详见 `assets/connector_palette_spec.json`、`assets/corridor_mask_contract.json`、`references/TURN1_PIPELINE_AND_OVERLAY.md`、`references/ORTHOGONAL_ASTAR_AND_VISUAL_QA.md` 及固态电池界面样例 `examples/solid_state_sei_interphase_case/`。
