# CioData v3.7 — AI-assisted data filter

**Release date:** 2026-12-23 · **Previous release:** v3.6

CioData loads an Excel / CSV file (or a Databricks query), lets you slice it with SQL or plain
language, and now lets you **work on the columns themselves** — rename, hide, reorder and compute
new ones right in the results table without writing a query. The semantic layer gains **derived
metrics** and a few deterministic guardrails so small models can't answer the wrong question, and
the whole engine is now reachable from outside through a small **MCP server**.

---

## Highlights

| Feature | What it gives you |
|---|---|
| 📋 **Column operations** | Headers read `A · name`; right-click to sort / rename / hide / add a calculated column; hold & drag a header to reorder |
| 🧮 **Calculated columns** | Letter-based arithmetic (`ROUND((B - C) / B * 100, 1)`), whitelisted functions, live validation and preview; appended as a real column |
| 🧩 **Derived metrics** | A semantic-layer metric can define `expression` (row-level arithmetic) instead of `value_column` |
| 🧠 **Answer guardrails** | Rejects a metric that doesn't match the question's wording; no stale SQL in intent history; out-of-list values fail fast to fallback |
| 🔌 **MCP server** | `mcp_server.py` exposes the same engine to MCP clients over stdio — zero dependencies |
| 🖥 **Small-screen fixes** | Chart config dialogs scroll everything (swatches / preview / buttons), are resizable and clamp to the screen; new *Show categories* toggle |
| 💾 **Project safety** | SQL snippets live in the project file; closing with unsaved snippet or dashboard changes asks *Save / Don't save / Cancel* |
| 📜 **Run log order** | Newest step at the bottom and auto-scrolled, like the chat |

---

## What's new

### 1. Data-page column operations

Results-table headers now read "**A · column name**": the letter is the column's **positional ID**
(just like Excel) and is what calculated-column formulas reference — renaming a column never
breaks a formula. Left-clicking a header **no longer sorts** (no more accidents); column actions
live in the **right-click menu**:

- **Sort** ascending / descending / clear — menu only
- **Rename** — display name only; the letter, formulas and AI references stay intact
- **Hide this column** — gone from the current view, re-check it under *Visible Fields*; hidden
  columns keep their letters
- **＋ Add calculated column** — see below
- **? Help** — the table toolbar opens a quick cheat-sheet (letters / menu / drag / calculated columns)

**Reorder by dragging**: hold a header for about half a second (or press and move), drop it on
another column — the left half inserts before it, the right half after. Letters follow the
position, like Excel.

### 2. Calculated columns

Pick **＋ Add calculated column**, write an arithmetic expression using **column letters**
(e.g. `ROUND((B - C) / B * 100, 1)`), give it a name, and it is appended to the current result as
a real column — exportable and chartable.

- Supports `+ - * / %`, parentheses and a **function whitelist** (ROUND / ABS / COALESCE /
  IFNULL / NULLIF / CAST / LENGTH / UPPER / LOWER / SUBSTR / REPLACE / TRIM / MIN / MAX)
- **Aggregates** (SUM / AVG / COUNT / MIN / MAX) are allowed and **materialized as a constant
  column** (e.g. "total of B") instead of collapsing the table to one row
- Dialog offers letter and function chips (hovering a letter shows its column name), live
  validation and a **Preview** of the first rows
- Same trust model as the semantic layer: letters only, whitelisted functions only, comparison
  operators and semicolons rejected outright — an injection payload is locked inside a string
  literal and the read-only check still passes

### 3. Semantic layer: derived metrics and guardrails

- **Derived metrics (`expression`)**: a metric can define a row-level arithmetic expression
  instead of `value_column` (the two are mutually exclusive); with `aggregation: sum`,
  `expression: sale_price - unit_cost` compiles to `SUM((sale_price - unit_cost))`. Aggregates
  are not allowed inside the expression. With `meta.columns` declared, columns are validated at
  load time; otherwise at compile time against the real data.
- **Metric-wording guardrail**: if the question points at one metric but the model picked
  another (e.g. asks about *failed* but selects *success*), the deterministic check rejects the
  intent and lets the existing retry / fallback handle it.
- **No stale SQL in intent history**: previous assistant turns that contain generated SQL are
  stripped from the intent-routing history; the current question is wrapped in `【当前问题】` so
  small models don't anchor on the previous metric. The Text-to-SQL fallback still sees the full
  history.
- **Out-of-list values fail fast**: when validation reports a value outside the enum whitelist,
  the intent step skips retry (a model would otherwise "correct" it to a look-alike value) and
  goes straight to fallback.
- **GUI YAML editor** gained the matching "Derived expression" field with mutual-exclusion
  validation; `semantic_layer.example.yaml` documents it.

### 4. MCP server

`mcp_server.py` in the package root speaks MCP over **stdio** (JSON-RPC 2.0, one message per
line, protocol version `2025-06-18`) and needs **no third-party packages** — just run
`python mcp_server.py` from an MCP client. Tools: `load_data`, `load_semantic`, `list_options`,
`compile_sql`, `execute_sql`, `get_schema`. The client's own model performs the intent step
(`list_options` → intent JSON → `compile_sql`); the server keeps the same read-only and semantic
guardrails as the desktop app. Without a path argument, `load_data` / `load_semantic` reuse the
last source and YAML path from `settings.json`; `execute_sql` caps rows at 1000.

### 5. Small-screen dialog fixes + Show categories

- **Chart config dialog**: colour swatches, preview and the bottom buttons all live in the same
  scroll region, so the scrollbar really reaches the bottom on a short screen. The dialog is
  resizable (double-click the title bar to maximise) and its size is clamped to the screen.
- **Value-format and pivot dialogs** had the same three-band layout and the same defect; both
  are fixed too.
- **Show categories**: a new checkbox drops the pie rim labels and x-axis tick labels outright.
  The setting is saved with the layout and omitted when at its default, so old layouts upgrade
  without growing.

### 6. SQL snippets live in the project; closing asks to save

- SQL snippet slots no longer read or write `settings.json`; they travel inside the project file
  (`.cioproj` `meta.json`). Old leftover keys in `settings.json` are dropped on the next save.
  Loading an older project without the field simply resets the panel to 10 empty slots.
- Switching language rebuilds the UI, so slots are snapshotted and restored around the rebuild —
  they are never lost.
- If the SQL snippets or the dashboard changed during the session, clicking `✕` first asks
  **Save / Don't save / Cancel**. Save writes straight into the current project (or opens *Save
  Project As* when there isn't one) and quits only once the file is on disk; a failed save or
  Cancel keeps the window open. With no data loaded the prompt is skipped.

### 7. Fixes and hardening

- **Read-only check**: `sql_engine` now blocks `REPLACE INTO` / `CONVERT TO` / `TRUNCATE TABLE`
  patterns instead of the bare keywords (so read-only function names like `REPLACE(...)` keep
  working) and also covers backtick-quoted identifiers.
- **Run log**: steps are listed newest at the bottom and auto-scroll there, matching the chat.
- **Dashboard**: `_as_float` accepts pandas Series values, fixing KPI number formatting.
- **Dependencies**: `requirements.txt` pins `pandas==2.2.2` to match the portable runtime.

---

## Verification

- **569 self-checks pass** without opening a window (`python selfcheck.py`), including the new
  column-operations, calculated-column, `expression` metric, metric-wording guardrail and
  read-only checks.
- **425 fully paired Chinese / English UI strings** (`i18n.py`).
- The portable archive is repacked and verified (`testzip`) on every change.

---

## Install

**Portable (recommended)** — no Python, no admin rights, works offline:

1. Download and unzip `CioData_portable_win64.zip`.
2. Run `启动 CioData.bat`.
3. A self-check prints the bundled library versions, then the app opens.

**From source** — `python launcher.py` (creates `.venv`, installs dependencies with mirror
fallback). Databricks is built in for the portable build; source users run
`install_databricks.bat` once.

---

## Upgrade notes

- Existing `.cioproj` files open unchanged; an old project without `sql_snippets` resets the
  snippet panel to ten empty slots.
- SQL snippet slots no longer persist in `settings.json` — save a project to keep them.
- Chart dialogs open with their new size clamp; `Show categories` defaults to on.

---

## Known limitations

- **Calculated columns append to the current result** — they are not written back to the
  source file (CioData stays read-only).
- **Column letters are positional**: reordering columns renumbers them, so a formula typed for
  the old order points at the new position.
- `expression` metrics disallow aggregate functions inside the expression (declare the
  aggregation with `aggregation:` instead).
- The MCP server runs on stdio and keeps loaded data in memory for the life of the process.

---

*Chinese per-change detail: [`未推送变更说明.md`](未推送变更说明.md) ·
User manual: [`使用手册.md`](使用手册.md) · Previous release: [`RELEASE_NOTES_v3.6.md`](RELEASE_NOTES_v3.6.md)*
