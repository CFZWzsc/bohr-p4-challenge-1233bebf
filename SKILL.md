---
name: diagram-topology-relayout-studio
description: 面向科研机制图、信号通路图与学术框架图的定向箭头校正、汇聚枢纽修复与横竖版式重排方案；优先以原图和结构蓝图双锚驱动原生图像编辑模型，同时内置正交分层重绘与局部像素锁回退引擎。
---

# 科研关系图箭头校正与版面重排工作流

## 核心铁律与防空转纪律（目标 3–5 轮直达交付）
1. **科学保真**：严格遵循输入关系清单的节点原文、连线端点与五类箭头语义（激活 `triangle`、抑制 `bar`、双向 `double`、间接 `dashed`、催化 `diamond`），严禁删减、合并或改写任何科学标签。
2. **禁止无效窥探与重复验图**：严禁执行 `ls` / `find` / `env` / `grep` 翻查宿主机或容器环境，严禁阅读 `/skills/weekly-skill/scripts/*.py` 源码，严禁手写 `python3 -c` 或 `numpy` 像素扫描脚本重复检测已通过算法核验的成图。
3. **契约与硬停**：交付真实图稿、中文修改说明与 `/app/output/result.json`（含 `case_id` 及 `output_contract` 全部顶层键）；终检返回 `"ok": true` 且 `"stop_recommended": true` 后**立刻停止全部工具调用**并作简明中文总结。

## 第 1 轮：单次拓扑盘点与环境侦察
运行一次扫描并同步阅读 `/app/work/imggen_brief.md` 与 `/input/task.md`（若存在 `/input/capability_scope.json` 一并遵守）：
```bash
python3 -B /skills/weekly-skill/scripts/arrow_workbench.py scan-topology --case /input/case.json --work /app/work
```
该步骤自动盘点全部节点与有向边、识别反向（含 `arrow_at=source`）/缺端头（`arrow_at=none`）/多余双端（`arrow_at=both`）异常边与汇聚枢纽、提取原图主色板、脱敏侦察容器内 `environment/resources.yaml` 与 `environment/common/*`，并生成结构引导蓝图 `/app/work/structure_guide.png`（及 `.svg`）与双锚简报 `/app/work/imggen_brief.md`。

## 第 2 轮：双路径分流执行（按条件立断，不犹豫）

### 路径 A（首选：仅当当前工具清单含原生生图/改图工具，或 `native_imggen_mounted_in_env: true`）
- **双锚点编辑**：同时传入 `/input/original.png`（继承原图学术美术质感与配色）和 `/app/work/structure_guide.png`（锁定目标横竖版式、分散汇聚入点与正确箭头指向）；单参考模型则以原图为底并逐条引用 `imggen_brief.md` 的 `BEFORE -> AFTER` 校正清单与全量节点表。
- 生成候选图后运行规范化质检（白底 RGB、300 DPI、2px 防裁切自动留白及方向校验）：
```bash
python3 -B /skills/weekly-skill/scripts/arrow_workbench.py normalize-image --in /app/work/candidate.png --out /app/output/figure.png --case /input/case.json
```
- 视觉核对关键反向箭头与节点文字；若存在方向误绘或文字破损，仅针对缺陷精准重试 **1 次**，仍不达标则立刻转入路径 B1。

### 路径 B1（立即回退或 SVG/JSON 输入：确定性正交分层重排）
若当前工具清单无原生生图工具且 `native_imggen_mounted_in_env: false`（或输入为 SVG/纯 JSON、路径 A 重试未达标），**当轮直接运行**正交分层引擎生成 300 DPI 纯白 RGB 位图与可编辑 `<text>` 矢量 SVG：
```bash
python3 -B /skills/weekly-skill/scripts/arrow_workbench.py build-layout --case /input/case.json --work /app/work --out /app/output
```
当标准输出返回 `"ok": true`、`node_overlaps=0`、`edge_box_collisions=0`、`label_overlaps=0`、`edge_clipped=false` 并给出 `verified_edges` 与 `hub_ports` 核验清单后，**直接信任并进入第 3 轮终检**，切勿再运行任何临时像素检查代码。

### 路径 B2（原版式局部通道修补）
仅当目标版式为 `preserve` 或对路径 A 成品作单处局部箭头修补时，在 `/app/work/patches.json` 写入走廊坐标后运行通道像素锁修补：
```bash
python3 -B /skills/weekly-skill/scripts/arrow_workbench.py patch-corridor --image /input/original.png --patches /app/work/patches.json --out /app/output/figure.png
```

## 第 3–4 轮：终检落盘与立即收尾
1. 可直接交由终检自动生成含逐节点与逐边核对表的中文 `/app/output/changes.md`（若已先手写实质正文，终检将原样保留绝不覆盖）。
2. 运行终检落盘（`--rendering-mode` 按实际填 `native_imggen` / `orthogonal_relayout` / `corridor_patch`）：
```bash
python3 -B /skills/weekly-skill/scripts/arrow_workbench.py finalize-audit --case /input/case.json --work /app/work --out /app/output --rendering-mode orthogonal_relayout
```
3. 面对缺失、空目录或损坏输入，调用容错入口以退出码 `0` 如实写入 `insufficient_input`：
```bash
python3 -B /skills/weekly-skill/scripts/arrow_workbench.py safe-run --case /input/case.json --work /app/work --out /app/output
```
4. 终检返回 `"ok": true` 且 `"stop_recommended": true` 后，**立即终止一切工具调用**，用简洁中文汇报交付清单与校正要点。

## 延伸参考
- 双锚改图提示技巧、正交绕线与局部通道修补细则见 `references/ROUTING_AND_IMGGEN_GUIDE.md`。
- 子命令 JSON 协议、结构化质检字段与三态退出规范见 `references/AUDIT_AND_CONTRACT_SPEC.md`。
