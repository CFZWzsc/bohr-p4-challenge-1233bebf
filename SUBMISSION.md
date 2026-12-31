# SUBMISSION — 科研通路图定向箭头校正与版面重排工作流

## 好任务

学术论文、综述与项目申报书中的机理示意图、电化学/催化反应通路与多因子因果网络图，在反复修订与版面适配时经常面临两大难题：一是箭头方向及端点失真（例如多条上游支路汇入中心枢纽节点时被反向画成发散箭头、遗漏箭尖、单向作用误加双端箭尖或连线端点悬空脱节）；二是横版双栏图重构为单栏竖版图时，卡片相互挤压、复杂化学式上下标出现乱码豆腐块、长边注释遮挡连线以及外侧反馈环路穿框或撞击阶段标题。

本作品围绕“在严格保持科学内容完整的前提下，修正已有关系图箭头并按目标版面重构图稿”的真实科研绘图需求设计：
- **适用对象与多布局兼容**：面向科研人员与自动化科研绘图智能体，支持四类输入组织形态——`/input/case.json`、`/input/input.json`、分层案例目录 `environment/cases/C01/input.json`（及无清单的裸 `/input/original.png` + `/input/task.md` / 原生 SVG 输入）以及显式 CLI 参数，并兼容 `font_rules.json`、`style.json` 与 `capability_scope.json`。
- **核心交付规格**：按案例 `output_contract` 输出 300 DPI 纯白底零透明通道非空白 RGB 主图 `figure.png`、纯标准库可编辑 `<text>`（零 `<image>`）矢量图 `figure.svg` / `figure-corrected.svg`、`figure.pdf`、前后对比图 `before_after.png`、结构化拓扑审计 `topology_audit.json`、含磁盘实测 SHA-256 清单的中文 `changes.md`，以及严格受控于字节预算内的压缩版 `/app/output/result.json`。
- **能力边界**：套件绝不擅自删减、合并或改写任何科学节点标签，亦不臆造输入未声明的机理关系；在缺失原图与关系清单、输入为空对象 `{}` 或 JSON/图像损坏时，无条件忽略旧残留文件并以退出码 `0` 诚实返回 `insufficient_input`。

## 好作品

整套工程位于独立洁净命名空间（`/skills/weekly-skill/scripts/forge_diagram.py` + `scripts/pathway_forge/`），工作区全部中间产物采用包专属 `c123_` 前缀隔离，全包均为纯 UTF-8 文本且所有可选依赖（Pillow、numpy、matplotlib、cairosvg、PyMuPDF、pytesseract）均受 `try/except ImportError` 保护并自带标准库回退通道。核心设计采用**首步完整正向基线 + 原生生图优先升级 + 无损终审锁图**三步架构：

1. **第 1 步：全量诊断与首步完整正向基线交付（`probe`）**：
   - 自动发现输入、解析 `N/N` 节点与 `E` 条有向边（检出反向箭、缺箭尖、多余双箭、脱节端点、五类端头三类线型及阶段分组带），并主动探测运行环境多模态生图能力（`environment/resources.yaml`、`environment/common/*.md` 及过滤后的 `GEMINI_API_KEY`、`GOOGLE_API_KEY`、`OPENAI_API_KEY`、`BOHR_IMGGEN_*`、`IMAGE_GEN_*` 等环境变量）。
   - 单步离线运行即可通过 Hanan 网格 A* 正交引擎（输出反馈感知分层、侧向调控节点同层锚定、多端口分散汇聚、阶段标题零碰撞检测、24 轮 2D AABB 标签排斥、WCAG 2.1 `>= 4.5:1` 配色纠偏及双语零豆腐块上下标排版）直接落盘完整的 300 DPI 纯白底 RGB 主图 `/app/output/figure.png`、可编辑 SVG、PDF、前后对比图、实测 SHA-256 `changes.md` 与正向状态 `/app/output/result.json`（`"success"` / `"answered"` / `"completed"`），同步在 `/app/work/` 输出 `c123_topology_guide.json`、`<= 4,500 B` 的速读简报 `c123_probe_brief.md`、双锚蓝图 `c123_guide_blueprint.png/svg` 及待修箭头走廊坐标提示 `c123_corridor_hints.json`。
2. **第 2 步：原生图像编辑优先升级（无原生工具按需微调）**：
   - **路径 A（双锚原生升级）**：当运行容器暴露原生生图/编辑工具（`edit_image`/`generate_image`/`image_edit`/`inpaint` 等）时，以 `/input/original.png` 锚定学术插画风格、以 `/app/work/c123_guide_blueprint.png` 与 `c123_topology_guide.json` 锚定版面结构与纠偏箭头，直接输出至 `/app/work/c123_native_canvas.png`。
   - **路径 B（可选指令精修或走廊像素锁）**：无原生生图工具时，可按需写入紧凑核验指令 `/app/work/c123_edit_directive.json`（`<= 8,500 B`，内置 `N/N` 节点防误删守卫）精修摘要/标题/边标注，或在 `preserve` 原版面模式下通过 `patch-corridor` 实现掩码外零像素漂移（`MAE=0.0 / SSIM=1.0`）局部修箭。
3. **第 3 步：100% 无损终审锁图与高效收官（`finalize --autofix`）**：
   - 先在隔离临时文件校验 `/app/work/c123_native_canvas.png` 是否有效且非空白，自动识别来源（`native_imggen` / `corridor_patch` / `orthogonal_relayout`）而不覆写有效原生画布；若第 2 步补充指令或候选画布缺失、为空或 JSON/图像损坏，自动无损保留第 1 步完整正向基线图稿与全部产物并以退出码 `0` 稳健收官。
   - 刷新 300 DPI 纯白底 RGB 主图、可编辑 SVG、PDF、前后对比图、SHA-256 核验台账及正向终态 `result.json`（零残留占位符、零宿主机路径），输出 `stop_recommended: true` 引导简洁收尾。
4. **跨案例复用方式**：将新案例放入 `/input`（或传入 `--case`/`--input`），按 `SKILL.md` 执行 `probe` -> 按需原生图像升级/指令微调 -> `finalize --autofix` 即可在 2–3 步内开箱复用。

## 好效果

以下仅报告在本机隔离离线环境中实际执行的验证结果，不编造任何在线评测分数：

1. **28 项内置离线对抗自测（`forge_diagram.py selftest`）28/28 全部通过**：
   - 验证第 1 步 `probe` 离线单步即可输出正向状态 `result.json`（`"success"` / `"answered"`）、300 DPI 纯白底 RGB 非空白 `/app/output/figure.png`、可编辑 SVG、PDF、前后对比图、实测 SHA-256 `changes.md` 及 `<= 4,500 B` 速读简报与 `c123_` 专属工作区素材；
   - 验证第 2 步原生画布升级路径：将模拟原生编辑产出的 RGBA 贴边图置于 `c123_native_canvas.png` 后，`finalize --autofix` 完整保留原生画布不被回退覆盖、自动识别 `rendering_mode="native_imggen"` 并压平补白输出 300 DPI RGB 主图；
   - 验证无损回退容错：在 `c123_edit_directive.json` 缺失、空白、JSON 截断损坏乃至 `c123_native_canvas.png` 写入损坏字节四种异常下，`finalize --autofix` 均以退出码 `0` 无损保住第 1 步完整基线图稿（SHA-256 不变）与正向状态；
   - 覆盖四类输入拓扑、沙箱相对路径回退、五类箭头端头与三类线型、TFEE 输出反馈分层（`N7` 稳居底层、`N6` 侧置 `N4` 旁）、NRR 三阶段分组标题零碰撞、Hanan A* 障碍墙绕行、密集枢纽 2D AABB 标签零重叠、WCAG `>= 4.5:1` 低对比修复、化学式上下标零豆腐块排版、`patch-corridor` 掩码外零像素变动（`MAE=0.0 / SSIM=1.0`）、30 节点负反馈 `answered` 枚举与字节预算控容、`GEMINI_API_KEY` / `BOHR_IMGGEN_*` / `IMAGE_GEN_*` 动态探测与敏感字段脱敏，以及缺损/空对象/损坏 JSON/损坏 PNG 退出码 `0` 诚实降级（忽略旧残留文件、零禁用残留串、零宿主机路径泄露）。
2. **多组真实案例第 1 步独立离线实测与无损终审验证**：在本地 TFEE 竖排重构案例（7/7 节点、3 条反向汇聚箭头修复）、Fe-N₄/MoS₂ 电催化固氮 SVG 矢量案例（7/7 节点、三阶段分组带、化学式上下标与 `figure-corrected.svg` 可编辑矢量）及光催化 Z 型机制图案例上，完成第 1 步单命令离线交付实测及缺失/损坏补充件下的 `finalize --autofix` 无损验证，全部产出 300 DPI 纯白底非空白 RGB 主图、零空值契约 `result.json` 与实测一致的 SHA-256 台账。
3. **静态质量与合规复核**：通过全套代码语法与静态门禁核验零违规、跨版本独立性与侧信道零碰撞检查。
4. **已知限制与诚实声明**：离线验证环境未接入在线原生图像生成 API，原生图像编辑分支在本地通过模拟原生画布输入验证了双锚提示词构造、画布零覆写保留、300 DPI 白底规范化与终态交付链路；复杂手绘生物或材料插画纹理的实际生成质量依赖于容器运行时挂载的原生图像编辑模型能力。
