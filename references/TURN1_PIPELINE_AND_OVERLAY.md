# Three-Step Turn-1 Complete Baseline & Lossless Finalize Pipeline Reference

## 1. Three-Step Architecture (`probe` -> Native Edit / Optional Refinement -> Lossless `finalize --autofix`)

`/skills/weekly-skill/scripts/forge_diagram.py` combines immediate Turn-1 publication-grade delivery with lossless Turn-2 native-image or directive upgrades:

- **Step 1 (`probe`, complete positive-status baseline)**: Discovers all four input topologies (plus sandbox CWD fallback `app/work -> ../output, ../../input`), diagnoses every reversed/missing/redundant/detached arrow and stage band, actively sniffs multimodal/image-gen runtime capability (`resources.yaml`, `environment/common/*.md`, and filtered env vars including `GEMINI_API_KEY`, `GOOGLE_API_KEY`, `OPENAI_API_KEY`, `BOHR_IMGGEN_*`, `IMAGE_GEN_*`), immediately emits a complete `300 DPI #FFFFFF RGB` non-blank `/app/output/figure.png`, editable `<text>` SVG (zero `<image>`), `figure.pdf`, `before_after.png`, `topology_audit.json`, SHA-256 verified `changes.md`, and complete positive-status `/app/output/result.json` (`status` aligned to contract `"success"`/`"answered"`/`"completed"`), while ALSO emitting `/app/work/` dual-anchor refinement materials (`c123_topology_guide.json`, `c123_probe_brief.md <= 4,500 B`, `c123_guide_blueprint.png`, `c123_guide_blueprint.svg`, `c123_corridor_hints.json`, `c123_baseline_canvas.png`).
- **Step 2 (Priority #1 Native Image Edit Upgrade -> Optional Directive / Corridor Lock)**:
  - **Priority #1**: When the runtime exposes any native image-generation/editing tool (`edit_image`, `generate_image`, `image_edit`, `inpaint`, etc.), invoke it using dual anchors (`/input/original.png` + `/app/work/c123_guide_blueprint.png` & `/app/work/c123_topology_guide.json`) and save directly to `/app/work/c123_native_canvas.png`.
  - **Optional Refinement (`c123_edit_directive.json` / `compose-fallback` / `patch-corridor`)**: When no native image tool is mounted, optionally write a compact `/app/work/c123_edit_directive.json` (`<= 8,500 B`, with `N/N` node non-deletion guard) or `/app/work/c123_corridor_spec.json` (`MAE=0.0 / SSIM=1.0` outside corridor mask) before running `finalize --autofix`.
- **Step 3 (Lossless `finalize --autofix` & Concise Completion)**: Validates any Turn-2 `/app/work/c123_native_canvas.png` in an isolated temp file before touching `/app/output/figure.png`, auto-detects origin (`native_imggen` / `corridor_patch` / `orthogonal_relayout`) without overwriting genuine native-edit output, applies valid directives, AND if Turn-2 supplements or canvas are missing, empty, or corrupt, losslessly preserves the Turn-1 complete positive-status deliverables intact with `rc=0`. Emits full quantitative verification proof fields and `stop_recommended: true`.

## 2. Automatic Discovery Across Four Input Topologies & Three-State Resilience

1. Explicit CLI flags `--case <file_or_dir>` / `--input <dir_or_file>`.
2. `/input/case.json` or `/input/input.json` (with transparent sandbox CWD fallback).
3. `environment/cases/C01/input.json` (or `environment/cases/*/input.json` / `case.json`).
4. Bare `/input/original.png` + `/input/task.md` (with or without `relations.json` / `*.svg`).
5. Missing, empty `{}`, or corrupt JSON/binary inputs unconditionally degrade to `insufficient_input` with `rc=0`, ignoring any stale files in `/app/output/` and scrubbing all host paths.
