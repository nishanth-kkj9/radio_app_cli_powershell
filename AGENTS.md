# AGENTS.md

## What this is

Windows-only internet radio CLI (`radio_ps`, Python 3.11+). Playback via **python-vlc** bindings — no subprocess hacks, that was the abandoned v1 design. Runs in PowerShell with UTF-8/sextant art.

## Commands

```powershell
pip install -e .[dev]          # setup
ruff check src tests scripts   # lint (CI gate 1)
pytest                         # unit + CLI tests (CI gate 2)
python scripts/selfcheck.py    # headless full-feature check
```

Run a single test: `pytest tests/test_cli.py -k name`. CI (windows-latest) also verifies `from radio_ps.main import main` imports cleanly.

## Testing quirks

- Tests run **without VLC installed**: `tests/conftest.py` injects a fake `vlc` module into `sys.modules` before any import. Only the surface `core/player.py` uses is faked — if you add libvlc API calls to player code, extend `_FakeMediaPlayer`/`_FakeInstance` or tests fail.
- `data_dir` fixture sets `RADIO_PS_DATA_DIR` to a tmp dir; `cli` fixture gives a wired `RadioCLI` with network calls stubbed out. Use them rather than hitting Radio Browser live.

## Conventions

- **Ruff, not Black** (CONTRIBUTING.md's "use Black" is stale). Line length 100. E701/E702 ignored deliberately — table-driven one-liners are an accepted style here; don't churn them into multiline.
- src layout: package lives in `src/radio_ps/`. Entry points: `python -m radio_ps [-c category] [--check]` and console script `radio`.
- Version is **dynamic**, read from `radio_ps.__version__` — bump it there, never in `pyproject.toml`.

## Gotchas

- VLC must match Python bitness (64-bit both); missing libvlc fails at runtime, not import — hence CI's explicit import check plus `selfcheck.py`.
- User data lives in `%APPDATA%\PowerShellRadioPro\` (favorites/recent/session JSON, recordings, logo cache, rotating log). Never write repo-local state files.
- Env vars: `RADIO_PS_DATA_DIR` (data dir override), `RADIO_PS_ART` (`sextant` | `sixel` | `half` renderer mode), `RADIO_PS_NO_CLICKS` (`1` disables Radio Browser click reporting).
- Terminal output must be UTF-8 safe (launcher sets `[Console]::OutputEncoding`; legacy conhost needs `RADIO_PS_ART=half`). Avoid non-Windows-terminal assumptions in UI code.

## graphify

This project has a knowledge graph at graphify-out/ with god nodes, community structure, and cross-file relationships.

When the user types `/graphify`, use the installed graphify skill or instructions before doing anything else.

Rules:
- When graphify-out/graph.json exists, use the graph before your first grep, search or source-file read for a codebase question, and put this rule in every subagent prompt that explores code. For a precise structural lookup, run a terse `file:line` command — `graphify def NAME`, `graphify callers NAME` / `graphify callees NAME` (add `--depth 3` for callers of callers), `graphify chain FROM TO`, `graphify importers FILE`, `graphify tests NAME`, or `graphify outline FILE`; `callers` already cross-checks with rg, so do not grep again to confirm. Use `graphify query "<question>"` for a broad question about how a feature spans files. Read raw files only for the lines these commands point to. Use `graphify path "<A>" "<B>"` for relationships and `graphify explain "<concept>"` for focused concepts. When the answer is under a Markdown heading, `graphify section "<heading>"` prints that section's text, so the .md need not be opened. These return a scoped subgraph, usually much smaller than GRAPH_REPORT.md or raw grep output.
- Dirty graphify-out/ files are expected after hooks or incremental updates; dirty graph files are not a reason to skip graphify. Only skip graphify if the task is about stale or incorrect graph output, or the user explicitly says not to use it.
- If graphify-out/wiki/index.md exists, use it for broad navigation instead of raw source browsing.
- Read graphify-out/GRAPH_REPORT.md only for broad architecture review or when query/path/explain do not surface enough context.
- After modifying code, run `graphify update .` to keep the graph current (AST-only, no API cost).
- A committed graphify-out/graph.json is rewritten whole on every build, so a large diff to it in a pull request is expected. Do not flag it as churn or suggest skipping the graph rebuild or its hooks.
