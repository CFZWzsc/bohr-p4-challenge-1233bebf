# Turn-1 Deterministic Pipeline, 4 Input Topologies, and Non-Destructive Overlay Reference

## 1. Why Turn-1 Standalone Completeness Matters

In bounded-token reasoning containers (16,384 tokens per response including hidden chain-of-thought), waiting until Turn 3 to ask an agent to emit a large JSON plan or hand-write `result.json` risks output truncation (`finish_reason=length`). `scripts/forge_diagram.py run-all` solves this structurally:

- **Turn 1 (`run-all`)** auto-discovers inputs, repairs arrow topology, runs the Hanan A* orthogonal layout engine, renders every required raster/vector/PDF/audit artifact to `/app/output/`, syncs all on-disk SHA-256 hashes into `changes.md` Section VI and `topology_audit.json`, writes minified `/app/output/result.json` (`< 7,400 B` for path-object contracts, `<= 18,500 B` for structured large graphs, positive terminal status `"success"` or `"answered"`), and outputs compact `/app/work/brief.md` (`<= 4,500 B`).
- **Turn 2 (`read_file /app/work/brief.md`)** lets the agent inspect metrics, node/edge fixes, and mounted image-gen status cheaply.
- **Turn 3 (Optional, `<= 2,500 B`)** allows either a tiny semantic override `/app/work/agent_overlay.json`, a dual-anchor Path-A raster normalized via `normalize`, or an in-place corridor repair via `patch-corridor`.
- **Turn 4 (`finalize --autofix`)** non-destructively merges a valid overlay and re-syncs all SHA-256 digests; if `agent_overlay.json` is missing, empty, or truncated/corrupt JSON, Turn-1 deliverables and `result.json` remain bit-exact intact (`rc=0`).

## 2. Automatic Discovery Across Four Input Topologies

`TopologyIngestor.discover_manifest` probes in strict order with zero swallowed exceptions:
1. Explicit CLI flags `--case <file_or_dir>` / `--input <dir_or_file>`.
2. `/input/case.json` (standard Harbor case manifest).
3. `/input/input.json` (alternate Harbor/task runner manifest).
4. `environment/cases/C01/input.json` (or `environment/cases/*/input.json` / `case.json` relative to `/app`, CWD, or `/input`), plus bare Wenyon `/input/original.png` + `/input/task.md` (with or without `relations.json` / `*.svg`) even when no `case.json` exists.

## 3. Output Contract & Three-State Guarantees

- Path-object contracts (`{"type": "path", "value": "figure.png"}`) preserve exact typed object structure and stay strictly `< 7,400 B`.
- Structured contracts (`arrow_validation`, `layout_report`, `before_after_diff`, `corrected_svg`, `topology_audit`) offload verbose arrays to sidecar JSONs when needed while preserving every root key inside `<= 18,500 B`.
- Status enums (`success`, `answered`, `complete`, `partial`, `insufficient_input`, `failed`) align dynamically to `output_contract.status`.
- Missing directories, empty `{}` JSON, or corrupt JSON return `rc=0` with honest `insufficient_input`, zero fabricated figures, and zero host path leaks.
