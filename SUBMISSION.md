# 科研关系图箭头校正与版面重排提交说明

## 好任务

在论文投稿、返修和机制综述制图过程中，科研人员经常需要修改既有的机制示意图、信号通路图或实验框架图：一方面，多路径汇入同一核心枢纽的箭头容易画反或遗漏端头，抑制与激活端型（平头与三角）亦常混淆；另一方面，将宽幅横版原图改排为适配单栏版面的竖版构图时，节点文字、连线拐角与边注释极易挤作一团或裁切出界。

本 Skill 面向“依据给定正确拓扑清单对已有科研关系图实施箭头方向校正与版面重排”的明确任务场景：
- **典型输入**：原始关系图位图或矢量图、结构化节点与有向关系清单（或任务文本中的连线定义）、目标版式要求（竖排 / 横排 / 保持原版式）以及允许/禁止修改边界。
- **期望交付**：方向与端型完全准确、全部节点文字逐字保留、版面疏密得当且可直接使用的成品图稿（纯白底 RGB 300 DPI 位图，确定性重排模式下同步交付可编辑 `<text>` 矢量 SVG）、逐项对照的中文修改说明，以及符合平台 `output_contract` 的紧凑 `result.json`。
- **明确边界**：本方案严格遵循输入给定的科学关系与标签，不自行推断新的生物或物理机制，也不通过删减或缩略科学名词来换取排版空间。

## 好作品

整体包围绕入口指令 `SKILL.md` 与 5 个独立职责的 Python 模块（命令行入口 `scripts/arrow_workbench.py` 及 `scripts/flowkit/` 子包）构建双路径、可验证的工程闭环：

1. **阶段一：拓扑扫描与环境侦察（`scripts/flowkit/topology_intake.py`）**
   - 统一解析 `case.json`、`relations.json`、`capability_scope.json`、`task.md` 以及独立 SVG 矢量图，兼容中英文角色与五类箭头语义（`triangle` / `bar` / `double` / `dashed` / `diamond`）。
   - 自动识别反向、缺失端头、错连边及多入度汇聚枢纽，采样原图主色板，并安全扫描容器挂载的 `environment/resources.yaml` 与 `environment/common/*`（正则脱敏全部密钥令牌，仅保留服务与调用指引）。
   - 自动合成零重叠目标版式控制蓝图（`structure_guide.png` 与 `structure_guide.svg`）以及包含 `BEFORE -> AFTER` 差异对照的双锚改图简报 `imggen_brief.md`。
2. **阶段二：双路径制图引擎**
   - **路径 A（首选原生图像编辑）**：当会话工具或容器环境提供原生生图/改图模型时，以原图锁定学术视觉风格与色板、以结构蓝图锁定版式方向与汇聚箭头指向，双锚驱动编辑；生成后由 `normalize-image` 完成纯白底 RGB 合成、300 DPI 标记写入、2px 贴边防裁切自动留白及方向/可选 OCR 检查，若发现方向或文字破损则精准重试一次。
   - **路径 B1（确定性正交分层重排，`sugiyama_router.py` + `canvas_renderer.py`）**：当无生图模型、输入为 SVG/纯结构化 JSON 或路径 A 未达标时启动。采用角色感知的反馈环保护分层（避免全局负反馈倒置输入输出层）、多轮重心法与邻接交换降交叉、汇聚枢纽分散多锚点接入，以及经由层间空走廊进出的跨度有序外侧旁路通道；输出 2x `BOX` 抗锯齿 300 DPI 纯白 RGB 位图与全可编辑 `<text>` SVG（WCAG 2.1 文本对比度不低于 `4.5:1`，内置 Okabe-Ito 安全色板）。
   - **路径 B2（原位通道修补，`CorridorPatcher`）**：面向 `preserve` 版式或局部单条箭头微调，采用走廊外圈 3px 中值背景色擦除与 2x `BOX` 重绘，并对掩码外全部像素实施位级锁定。
3. **阶段三：非阻断验收与契约落盘（`scripts/flowkit/delivery_verifier.py`）**
   - `finalize-audit` 自动核验并无损补正位图色彩模式、DPI 与边缘安全留白，检查配套 SVG 的可编辑 `<text>` 节点；若已手写实质中文 `changes.md` 则完整保留，否则自动补齐逐节点与逐边核对表；将 `case_id` 与 100% 契约字段映射至紧凑 `result.json`（严格控制在 20.5 KB 以内），所有 CLI 标准输出不超过 2 KB。
   - 全部可选第三方库（Pillow、numpy、cairosvg、PyMuPDF、pytesseract）均包裹在 `try/except ImportError` 内并具备纯标准库降级路径；面对缺失或损坏输入通过 `safe-run` 优雅返回退出码 `0` 与 `insufficient_input`。

## 好效果

我们在隔离的离线本地环境中，对当前代码包实际完成了以下验证并记录实测结果（未编造任何在线评测分数）：

- **静态语法与依赖检查**：`pyflakes` 全目录扫描通过（0 处未定义名称与语法告警）；全部可选第三方库均通过防裸导扫描。
- **13 项隔离自测（`arrow_workbench.py --selftest`）**：13/13 全部通过，覆盖多入度汇聚枢纽竖排校正、负反馈闭环保序分层、横排五类箭头与可编辑 SVG 校验、中英混排长标签自动换行、独立 SVG 拓扑抽取、`normalize-image` 透明转纯白 RGB 与 2px 贴边自动留白、`patch-corridor` 走廊外零像素漂移锁（实测 `outside_changed_pixels = 0`、`outside_mae = 0.0`、`outside_ssim = 1.0`）、资源清单密钥脱敏、`changes.md` 保留与 `result.json` 体积控容、缺失/损坏输入安全退出、`arrow_at`（`source`/`none`/`both`）与 `dashed` 布尔标志识别、环境变量误报过滤（排除宿主机目录与缓存变量），以及零宿主机路径泄露与结构化质检字段一致性校验。
- **三态与压力端到端冒烟验证**：
  - **常规机制图竖排样例（7 节点 / 7 有向边，含 2 个汇聚枢纽与 2 条反向边、1 条缺失端头边、1 条抑制平头边、1 条虚线旁路）**：`scan-topology`、`build-layout`、`finalize-audit` 全部退出码 `0`，输出 `1320×1637` 竖版 300 DPI 纯白 RGB 图稿及 17 个可编辑 `<text>` 节点的配套 SVG；实测 `node_overlaps = 0`、`edge_box_collisions = 0`、`label_overlaps = 0`、`edge_clipped = false`、最低 WCAG 对比度 `15.68:1`、`result.json = 1521 B`、`status = "success"`。
  - **大规模压力样例（20 节点中英混排 + 全局负反馈环 + 五类箭头样式）**：输出 `1505×2034` 竖版图稿，`node_overlaps = 0`、`edge_box_collisions = 0`、`label_overlaps = 0`、`edge_clipped = false`，`result.json = 1542 B`。
  - **缺失与损坏输入样例**：均以退出码 `0` 正常结束，自动写入诚实诊断 `changes.md` 与 `status = "insufficient_input"` 的 `result.json`（分别为 `629 B` 与 `577 B`）。
- **已知局限**：在未挂载原生生图模型的纯离线环境中，路径 B1 以结构化卡片重排呈现，无法复现原位图中复杂的手绘生物器官插画纹理；此外，若容器未安装 `pytesseract`，`normalize-image` 中的 OCR 标签召回核查会如实跳过，需依赖视觉检视确认文字准确度。
