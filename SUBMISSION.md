# SUBMISSION — 科研通路图首轮完备重构与定向箭头校正套件

## 好任务

科研论文与基金申报中的机理示意图、界面反应图及系统流程图在多轮修改时常出现两类顽固痛点：一是箭头的方向性失真，包括多条上游支路汇入核心枢纽节点时被反向绘制、遗漏箭尖、单向流误绘双向双头以及连线端点偏离框边；二是横竖版构图切换（例如宽幅双栏横图改为单栏竖图）过程中节点卡片、复杂化学式上下标、长边注释与多条反馈环路发生穿框、重叠或贴边截断。

本套件针对“依据已知节点与有向关系修正科研图箭头并重构版面”的高频科研作图需求而设计：
- **核心受众与输入覆盖**：服务科研作者与自动化绘图智能体，自动适配四类运行布局——标准 `/input/case.json`、`/input/input.json`、分层案例目录 `environment/cases/C01/input.json`（含无 manifest 的裸 `/input/original.png` + `/input/task.md` 场景）以及命令行显式 `--case` / `--input`；同步兼容结构化关系 JSON、原生 SVG 矢量图、样式/字体规则文件与原位图输入。
- **核心交付物**：按案例 `output_contract` 一次性落盘 300 DPI 纯白底零透明通道 RGB 主图 `figure.png`、纯标准库可编辑 `<text>` 矢量图 `figure.svg`、`figure.pdf`、前后对比图 `before_after.png`、逐边差异审计 `topology_audit.json`、含磁盘实测 SHA-256 清单的中文 `changes.md`，以及严格受控于字节预算内的压缩版 `/app/output/result.json`。
- **能力边界**：套件不推测未在输入中提供的生物学或物理化学机制，亦绝不靠删减、合并或缩写节点标签来压缩版面；在输入缺失、为空或损坏时如实汇报 `insufficient_input` 并安全退出。

## 好作品

整套代码采用全新洁净命名空间（`scripts/forge_diagram.py` + `scripts/pathway_forge/`）与“首轮确定性完备 + 尾轮轻量无损覆盖”四步架构，全包由纯 UTF-8 文本构成，零字节码、零二进制内嵌图片、零硬编码宿主机路径，且所有可选第三方库（Pillow、numpy、matplotlib、cairosvg、PyMuPDF、pytesseract）均置于 `try/except ImportError` 保护之下并附带纯标准库回退通道：

1. **首轮即完备的编排设计（`SKILL.md` + `pipeline_runner.py`）**：
   - 第 1 轮执行单条 `forge_diagram.py run-all` 即自动完成输入发现、拓扑校验、Hanan A* 正交重排、多格式出图、SHA-256 落盘核验及压缩 `result.json` 写出，并生成不超过 `4,500 B` 的 `/app/work/brief.md` 供智能体在第 2 轮快速审阅。
   - 第 3 轮仅在需要润色标题、边注释或补充核对说明时写入 `<= 2,500 B` 的 `/app/work/agent_overlay.json`（或按需执行原生图像编辑双锚规范化 / 局部走廊像素锁修补），避免长文本生成引发推理截断风险。
   - 第 4 轮 `finalize --autofix` 执行无损合入与哈希重算；若覆盖文件缺失、为空或 JSON 截断损坏，则位级保留第 1 轮完备成品并以退出码 `0` 收尾。
2. **核心引擎分工**：
   - `schema_types.py`：定义五类箭头端头（`triangle`/`bar`/`double`/`diamond`/`none`）、三类线型（`solid`/`dashed`/`dotted`）、三类目标朝向及不可变几何元组（`Vec2`、`RectBox`），内置 WCAG 2.1 相对亮度计算与 `>= 4.5:1` 配色自动纠偏、零豆腐块化学式上下标分段器（`TypoCodec`）及宿主机路径脱敏工具。
   - `input_discovery.py`：实现四拓扑自动发现、多别名关系表与简写箭头解析、SVG 矢量悬空端点（`> 14 px`）与反向标记检出、原图主色板提取以及严格排除 `ANTIGRAVITY_*`/`*_DIR`/`*_PATH` 的运行环境能力与 YAML 脱敏探测。
   - `hanan_router.py`：实现角色与负反馈感知的环路安全分层、4 轮双向重心与相邻交换降交叉、并行与多入度枢纽端口均匀拆分、障碍膨胀 Hanan 网格 `heapq` A* 正交寻路以及 24 轮 2D AABB 标签成对排斥与空闲螺旋重定位求解器。
   - `canvas_engine.py`：双通道渲染 2 倍超采样 `BOX` 降采样的 300 DPI 纯白 RGB 位图（内置双语字体与上下标基线偏移绘制，杜绝化学式豆腐块）与零 `<image>` 可编辑 `<text>` SVG，并提供 `pdf.fonttype=42` PDF 导出、`before_after.png` 拼接、RGBA 自动去透明补白规范化、`cairosvg -> PyMuPDF -> rsvg-convert -> Pillow` 受保护光栅化链，以及掩码外零像素漂移（`MAE = 0.0 / SSIM = 1.0`）的局部走廊修补器。
   - `selftest_runner.py` 与 `examples/solid_state_sei_interphase_case/`：封装 23 项离线对抗验证用例，并随包附带一套全新合成的固态锂金属电池 `Li₇La₃Zr₂O₁₂` (LLZO) 界面 SEI 演化示例（纯文本与按需生图脚本）。
3. **跨案例复用**：将任意新案例置于 `/input`（或传入 `--case` / `--input`）后，直接按 `SKILL.md` 四轮精简流程运行 `forge_diagram.py run-all` 与 `finalize --autofix` 即可复用。

## 好效果

以下仅列出在本机隔离离线环境中真实运行并通过的校验记录，不含任何编造的在线得分：

1. **23 项内置离线对抗自测（`forge_diagram.py selftest`）23/23 全部通过**：
   - 首轮独立运行 `run-all`（不依赖任何后续覆盖文件）即完整产出 300 DPI 纯白 RGB `figure.png`、可编辑 `<text>` `figure.svg`、`figure.pdf`、`before_after.png`、`topology_audit.json`、`changes.md`（第六节实测字节与 SHA-256 逐一核对零幽灵文件）、`brief.md`（严格 `<= 4,500 B`）及压缩版 `result.json`（路径契约严格 `< 7,400 B`，顶层字段完备且状态为 `"success"`）；
   - 四类输入拓扑（`case.json`、`input.json`、`environment/cases/C01/input.json`、裸 `original.png + task.md` 与 CLI 传参）全部通过；
   - 覆盖五类箭头端头、三类线型、障碍墙 Hanan A* 零穿框绕行、密集枢纽 2D AABB 标签零重叠、低对比自定义配色自动修复至 `WCAG >= 4.5:1`、化学式与希腊符号（`Li₇La₃Zr₂O₁₂`、`Fe-N₄`、`N₂`、`NH₃`、`ΔG`、`Li⁺`）零豆腐块保留；
   - 完整验证第 4 轮 `finalize --autofix` 在有效覆盖合入、覆盖缺失、覆盖为空及覆盖 JSON 截断损坏四种状态下的正确行为（异常覆盖时位级保留首轮成果且退出码为 `0`）；
   - 覆盖 RGBA 贴边图自动白底压平与无损补白、朝向错配检测、局部走廊修补掩码外零像素变动（`outside_corridor_changed_pixels = 0`、`outside_mae = 0.0`、`outside_ssim = 1.0`）、原生 SVG 解析与受保护转 PNG 回退链、30 节点负反馈大图 `answered` 枚举对齐与 `<= 18,500 B` 控容、严格环境变量过滤与 YAML 脱敏，以及缺损/空对象/损坏 JSON 三态全退出码 `0` 且零宿主机路径泄露。
2. **静态与合规校验**：通过 `pyflakes` 零告警、单包严格模式校验零错误零警告（纯 UTF-8 文本、无字节码、无敏感凭据、所有可选依赖受保护）及跨版本查重与架构独立性检查。
3. **已知局限与诚实声明**：离线验证环境未接入在线原生图像生成 API，因此原生生图协同分支仅验证了运行环境过滤、双锚控制蓝图输出、RGBA 转 300 DPI 白底 RGB 规范化及局部像素锁修补；原图中精细手绘器官或材料艺术纹理的风格保持，需在实际挂载原生图像编辑模型的容器运行时由双锚分支协同完成。
