# 子命令协议、验收标准与契约落盘规范

本文档定义 `scripts/arrow_workbench.py` 各子命令的输入输出约定、Stage-2 非阻断验收策略、`/app/output/result.json` 字段映射规则以及三态容错退出机制。

## 1. CLI 子命令一览（标准输出严格 `<= 2 KB` 紧凑 JSON）

| 子命令 | 核心参数 | 产出物 | 退出码 |
|---|---|---|---|
| `scan-topology` | `--case`, `--work`, `[--orientation]` | `/app/work/topology_dossier.json`, `/app/work/imggen_brief.md`, `/app/work/structure_guide.png`, `/app/work/structure_guide.svg`, `/app/work/layout_audit.json` | `0` |
| `build-layout` | `--case`, `--work`, `--out`, `[--orientation]`, `[--out-png]`, `[--out-svg]` | `/app/output/<figure.png>`（300 DPI RGB）, `/app/output/<figure.svg>`（可编辑 `<text>`）, `/app/work/layout_audit.json` | `0` |
| `normalize-image` | `--in`, `--out`, `[--expected-orientation]`, `[--case]` | 规范化纯白 RGB 300 DPI PNG（含 2px 防裁切自动留白与可选 OCR 召回统计） | `0` |
| `patch-corridor` | `--image`, `--patches`, `--out` | 局部走廊重绘 PNG + 走廊外像素锁统计（`outside_changed_pixels`, `outside_mae`, `outside_ssim`） | `0` |
| `finalize-audit` | `--case`, `--work`, `--out`, `[--expected-orientation]`, `[--rendering-mode]` | 非阻断自动修复图稿、自动补齐或保留 `changes.md`、紧凑 `/app/output/result.json` | `0` |
| `safe-run` | `--case`, `--work`, `--out`, `[--orientation]` | 完整端到端确定性执行或三态安全降级落盘 | `0` |
| `--selftest` | 无 | 在隔离临时目录运行 13 项离线自测，验证全部模块、边界输入与路径卫生 | `0`（全通过） |

## 2. Stage-2 非阻断自动修复与验收门槛

`scripts/flowkit/delivery_verifier.py` 在 `finalize-audit` 中执行以下验收项：
1. **位图交付物检查与无损自动修复**：
   - 验证图稿存在、可解码、非空白（`is_blank == false`）。
   - 若检测到 `RGBA`/`LA`/`P` 透明通道、DPI `< 290` 或 2px 边缘非白像素比例 `> 0.004`，自动执行纯白背景合成、300 DPI 标记写入或安全白边扩展，绝不覆盖破坏原生生图模型的主体视觉内容。
   - **状态判定纪律**：对可正常交付的合法图稿，始终写入契约成功状态（默认 `"success"`），**严禁**因原生生图模型纵横比微差而误判为 `"partial"`。
2. **矢量 SVG 检查（当配套输出 `.svg` 时）**：
   - 验证 XML 良构、`text_element_count > 0`（全可编辑 `<text>` 节点）、箭头 `<marker>` 完整、无轮廓化路径文字风险。
3. **中文 `changes.md` 保护与补齐**：
   - 若执行体已手写实质内容（`>= 180` 字节且非占位草稿），原样保留绝不覆盖；否则自动生成包含执行路径、全量 `N/N` 节点保留表、逐条 `Before -> After` 箭头校正表、几何/图像核验指标与能力边界说明的完整中文报告。

## 3. `/app/output/result.json` 契约映射与体积上限

- 顶层必含：`case_id`、`status`、`rendering_mode`、`quality_checks`、`issues`（通过时显式为空列表 `[]`）、`uncertainties`（通过时显式为空列表 `[]`）以及 `case.json` 中 `output_contract` 声明的 **100% 全部字段**。
- `image_audit` 包含最终交付位图 `sha256`、四边白边距 `margins_px`（`top`/`bottom`/`left`/`right`）、分辨率、DPI、色彩模式与无裁切核验；`svg_audit` 使用纯相对路径（如 `"figure.svg"`），记录 `editable_text`、`raster_image_tags`、`node_groups`、`edge_groups` 与 `wcag_min_contrast`，绝不写入宿主机临时路径。
- 当 `output_contract.<key>` 为 `{"type": "path", "value": "figure.png"}` 结构时，顶层严格保持 `{"type": "path", "value": "figure.png"}` 对象形态，确保下游路径解析器 100% 兼容。
- 体积硬控：`ContractFinalizer` 保证序列化后的 `result.json <= 20,500` 字节（远低于 22,528 字节硬上限）；如诊断数组偏大，按优先级裁剪非必填诊断项，绝不删除 `case_id`、`status` 或任何 `output_contract` 键。

## 4. 三态容错优雅退出约定

| 输入状态 | 判定标志 (`input_health`) | `result.json` 状态 | 进程退出码 |
|---|---|---|---|
| 正常有效案例（原图 + 关系或 SVG/JSON） | `ok` | `"success"`（或契约定义成功枚举） | `0` |
| 案例文件缺失 / 目录为空 | `missing_case` / `missing_source_and_graph` | `"insufficient_input"`（附诚实诊断 `changes.md`） | `0` |
| 损坏 JSON / 空拓扑 / 不可读输入 | `corrupt_case` / `empty_topology` | `"insufficient_input"`（附诚实诊断 `changes.md`） | `0` |
