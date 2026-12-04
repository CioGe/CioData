# CioData v3.6 — AI-assisted data filter

**Release date:** 2026-11-29 · **Previous release:** v3.4

CioData loads an Excel/CSV (or a Databricks query), lets you slice it with SQL or plain
English, and now also lets you **build the reporting slide right inside the app** — drag
charts, pivot tables, KPI cards and free text onto a 16:9 canvas, save the whole workspace
as one file, and export it to a native PowerPoint deck.

This release covers everything shipped since the last push: **v3.5** (the dashboard page +
PPT export) and **v3.6** (project files, AI-caption hardening, and a large interaction pass).

---

## Highlights

| Feature | What it gives you |
|---|---|
| 🖼 **Dashboard page** | A 16:9 canvas with four tile types — chart / pivot table / KPI / free text — with grid snapping, free resizing and a layout that survives restarts |
| 📽 **Native PPTX export** | Charts, tables and text become **real PowerPoint objects** (editable, data-backed), not a screenshot pasted onto a slide |
| 💾 **Project files** | Save *everything you have open* into a single `.cioproj` and reopen it later — or on another machine, or after the source file is gone |
| ✨ **AI captions that cannot contradict the data** | The model writes from a distilled fact sheet, then a deterministic check rejects invented numbers, wrong "highest", swapped aggregation or invented units |
| 🧩 **Semantic layer** | Business definitions live in YAML; the model only emits intent JSON and code compiles the SQL — with a per-question Run Log |
| 🔄 **Session restore** | Close the window, reopen, and continue: data source, SQL, ticked columns and page are all back |

---

## What's new

### 1. Dashboard page (16:9 canvas)

Switch with one click from the title bar; both pages stay alive, so your SQL, results,
column ticks, page number and chat are exactly where you left them — and the app reopens
on the page you left.

- Canvas locked to 16:9 and scaled proportionally, divided into **40 × 22 = 880 cells**;
  a tile's grid coordinates are the single source of truth, so the layout never distorts.
- Drop positions **snap to the grid**; tiles resize freely down to a usable minimum; new
  tiles land in the first free slot instead of stacking on top of each other.
- **Tiles draw no border by default** — this page is meant to be projected. Click one and
  it lights up with a 1 px accent border plus `✥` (drag) / `✕` (delete) / `◢` (resize).
- **Four tile types**, each with its own configurator:

| Tile | What you configure |
|---|---|
| **+ Chart** | type, axis, legend, one or more measures with per-measure aggregation, filters, sort, top N |
| **+ Table** | row fields (multi), column field, multiple measures × multiple aggregations, filters, totals on/off |
| **+ KPI** | absolute number or percentage (`÷` between two independently configured sides), aggregation, filter |
| **+ Text** | free text; `✨ AI write` drafts the caption from a tile's real numbers; own font size, always on top; **Transparent** drops the card background entirely |

- **Live preview + per-element colours** in the chart dialog: click a bar or a slice to
  recolour just that element; set title alignment, title font/size and table font/size.
- **Every tile gets a default name on insert** (Chart 1 / Table 1 / KPI 1 / Text 1 …,
  auto-incrementing past duplicates), saved with the layout and shown in the "Based on:"
  dropdown.
- **Table scrollbars appear only when content genuinely overflows** — measured from the
  widget's own viewport, not estimated, so the idle state stays clean.

### 2. Export to PowerPoint — native objects

`Export PPT` turns the canvas into a single 13.333 × 7.5 in slide where every tile is a
PowerPoint object:

- charts → **native charts** (bar / line / pie / scatter) with real series data,
- pivot tables → **native tables**,
- text blocks → **plain text boxes** (no card fill, so they sit over charts correctly),
- cards → rounded shapes with the same borderless look as the canvas.

Stacking order is preserved (text last, on top), Chinese fonts are set for both Latin and
East-Asian runs, and pivot tables are capped in columns/row height so they can never
spill outside their card.

### 3. Project files — `.cioproj`

A **Project** card at the top of the sidebar:

- **Save Project As…** — opens the system save dialog (defaulting to your last-used folder,
  Documents the first time) and packs the loaded data, every dashboard tile, the SQL, the
  ticked columns and the page number into one file.
- **Open Project…** — restores all of it in one go.

A project is a plain zip (rename to `.zip` and unzip): `meta.json` (source, SQL, ticked
columns, paging, column names + type table, preferences, SQL snippet slots), `layout.json`
(canvas layout and every tile spec) and `data.csv` (a snapshot of the data). Because **the
data travels inside
the file**, a project still opens on another machine or after the original spreadsheet was
deleted.

- **SQL snippet slots now travel with the project.** The right-rail slot list (name + SQL)
  moved out of `settings.json` and into `meta.json`, so snippets follow the project to another
  machine or to a colleague. Two consequences worth knowing: leftover `sql_snippets` /
  `sql_snippet_slots` keys in an old `settings.json` are dropped on the next save, and slots
  are **not** kept if you close the app without ever saving a project. Loading an older
  project that lacks the field simply resets the panel to ten empty slots.
- **Closing the window now offers to save.** Because snippets and the dashboard live only in
  the project file, quitting after editing them used to lose the work silently. If either
  changed during the session, `✕` now opens a three-way prompt — *Save / Don't save / Cancel*.
  Save writes straight into the current project (or opens *Save Project As* when there is
  none) and quits only once the file is on disk; a failed save or Cancel leaves the window
  open. Switching language or theme rebuilds the UI but does **not** count as a change, and
  with no data loaded there is nothing to save so the prompt is skipped.

- The result table is **not** stored — it is recomputed by replaying the last SQL against
  the restored data, so the view can never disagree with the data.
- Writes go to a temp file and are atomically swapped in: a crash cannot corrupt the
  previous project.
- Types are restored column by column (integers stay integers, dates stay dates, blanks
  stay blanks) via the type table in `meta.json`.
- Bad files, missing data and files written by a newer version each produce one clear
  message instead of a crash.

### 4. AI captions with a fact audit

Free text tiles can write themselves from a tile's numbers. Four layers make that safe:

1. **Structured facts** — the tile is distilled into measures, aggregation, ranked values,
   extremes *with their owner*, ties and the total, using exact values (never "1.22万").
2. **A rendered fact sheet** — one line per fact, ending with explicit notes ("these are
   sums, not averages", "no unit is given", "the total row is not a category").
3. **A hard-constrained prompt** — seven rules; temperature 0.1.
4. **A deterministic check** — invented numbers, a "highest" that does not match the sheet,
   an extreme attributed to the wrong subject, two different values claimed as a tie,
   sum↔average swaps and invented units are all rejected; one retry with the violations
   spelled out, then a factual data summary is used instead.

Also in this release:

- **Cross-tabs and multi-measure charts are grouped per measure.** When a table has both
  row and column fields, or a chart has a legend plus several measures, values are attached
  to the right measure and labelled "row / column" (e.g. "Shanghai / Online") — a cost
  figure is never reported under sales.
- **The trailing notes are never truncated.** If a fact sheet exceeds its length budget
  only the body is trimmed; the constraint lines always survive, plus an explicit
  "the sheet was truncated, do not infer a global ranking" hint.

### 5. Semantic layer and Run Log

- Business definitions in YAML (`meta` / `metrics` / `dimensions` / `time_presets`); the
  model only returns **intent JSON**, and code compiles the SQL deterministically.
- Whitelisted operators and aggregations; an out-of-whitelist value returns
  `__OUT_OF_LIST__` and triggers a clearly tagged fallback. Compiled SQL is never
  auto-executed — you choose "Adopt & Run" or "Adopt only".
- **`value_map`** lets one logical value stand for many detail values
  (`Wave1 => wave LIKE 'Wave1%'`). As of this release it is understood by all comparison
  filters: `=` → `(fragment)`, `!=` → `NOT (fragment)`, `IN` → mapped fragments OR'd with
  exact matches for unmapped values, `NOT IN` → the negation of that; `> >= < <= LIKE` are
  deliberately left unmapped. Mapping keys must appear in the dimension's `enum_values` —
  a key the model can never emit is rejected when the YAML loads instead of failing
  silently later.
- **Run Log**: every question is recorded step by step (YAML node → validation → compiled
  SQL) in collapsible cards. In-memory only, cleared on exit.

### 6. Session restore

Closing the window normally means the next launch continues where you left off: the data
source reference, the SQL editor text, the last successfully executed SQL (replayed), the
ticked columns, the page and the page size. No DataFrame is serialised — the snapshot is a
few KB — and **the AI chat is deliberately not restored**, so a new session never answers
against a stale schema.

### 7. Charts from the results table

One-click charting with column profiling and smart defaults (chart type, axes,
aggregation, sort, top N), a remembered setup, and sane caps (30 bars, 12 pie slices,
400 line points, 5 000 scatter points) so a large file cannot freeze the UI.

### 8. Offline YAML editor

A single-file `YAML编辑器.html` that opens in the browser with no build step, no network
and no uploads: form-based editing, live validation (missing required fields, duplicate
IDs, aggregation without a value column, `value_map` keys outside the enum), recent-file
switching and a Chinese/English toggle.

### 9. UI and housekeeping

- **Dify backend removed**; the editable system prompts are gone too — the four prompt
  templates now live in `config.py`, which is why output is far more stable.
- Window icon is the project's own `icon.ico` (customtkinter's blue square no longer
  flashes in).
- **392 fully paired Chinese/English UI strings** (159 before), covering every new screen.
- Window geometry, theme, language and the current page are all remembered.

### 10. Interaction fixes (second pass)

Six things that only show up in daily use:

- **The chat input no longer vanishes on a small window.** At the 1100×680 minimum the
  input box used to be squeezed to a single pixel because Tk's `pack` hands out space in
  queue order and the input row queued last. It now claims the bottom edge first, and the
  snippet column above the right rail gives up height first (at most 30%, 160–300 px).
- **The Run Log actually shows the run.** Cards appear the moment you send and refresh
  step by step — semantic hit, the **candidate options** that go into the prompt, the full
  system prompt, the model's **raw reply**, the parsed intent JSON (indented), and the
  compiled SQL or its error. A "Running" badge tells a stall apart from a slow model, the
  header shows `6 steps · 829 ms`, and steps you expanded stay expanded through refreshes.
- **Charts default to one colour per data point.** A single-series bar/pie walks the
  palette element by element instead of drawing everything in the same indigo; multiple
  series take one colour each. PPT export now shares that palette instead of falling back
  to PowerPoint's theme blue.
- **Value labels and category names are adjustable and draggable.** *Show values* /
  *Label size* / *Category size* / *Reset positions* sit above the live preview, and you can
  **drag any number or category name in the preview** to move it — bars, lines, pie
  percentages, pie rim labels and x-axis ticks. Values are our own annotations, so moving
  them is a plain `set_position`; category names are placed by matplotlib (and would snap
  back on the next draw), so they get an offset transform instead — they still travel with
  their axis, they just sit where you put them. Offsets are saved with the layout and
  *Reset positions* clears both kinds at once. Labels are skipped entirely above 40 elements
  per chart, and the plot reserves 10% headroom so they never clip the frame.
- **Category names can be hidden outright.** A new *Show categories* checkbox drops the pie
  rim labels and blanks the x-axis ticks (matplotlib would otherwise fall back to its own
  numeric ticks). The setting is saved with the layout, and the key is omitted entirely when
  it is at its default — old layouts upgrade without growing.
- **Chart dialogs no longer get cut off on a small screen.** Everything in the config dialog
  — colour swatches, preview and the bottom buttons — now lives in the same scroll region, so
  the scrollbar really reaches the bottom instead of scrolling a strip while the rest is
  clipped by the window. The dialog is resizable (double-click the title bar to maximise) and
  its size is clamped to the screen, so it can never open with a slice already off-screen. The
  value-format and pivot dialogs had the same three-band layout and the same defect; both are
  fixed too.
- **Tables look right in dark mode too.** Windows' default ttk theme (vista) paints the
  heading and the scrollbar troughs itself and ignores `background` / `troughcolor`, which
  left a white band above the grid plus white strips down the right and along the bottom.
  ttk now runs on **clam** with the tree, its heading and both scrollbars styled
  explicitly: soft-black rows (`#24242C`, not pure black), white text, a slightly lighter
  header and matching scrollbars — light mode is unchanged.
- **A text block can drop its background.** Tick **Transparent** in the text dialog and
  the card disappears: the text floats over the chart and the bars, value labels and axis
  ticks show through between the letters. Drag it by the text itself and drop it anywhere;
  clicking a transparent gap passes straight through to the chart underneath, so it never
  blocks your work. Selection handles become three solid squares (transparent pixels are
  click-through by design, so a hollow frame could not be grabbed). Tk has no per-pixel
  alpha for child widgets, so this is a separate colour-keyed window: it follows the main
  window, re-colours with the theme, and steps aside for dialogs, page switches and
  minimise. Never tick it and no window is created. PPT export already drew text without a
  card, so the screen and the deck now match.

---

## Upgrading

- **`settings.json` is forward compatible.** New keys have defaults; old files just work.
  Migrations are idempotent: `local` → `ollama`, the previously shared LLM keys are split
  per backend, and the retired Dify keys are dropped.
- **Old session snapshots (v1) still load**; their chat fields are ignored.
- **Old dashboard layouts are sanitised**: ids are filled in, coordinates clamped, unknown
  tile kinds dropped, and un-named tiles get a default name.
- **New dependencies:** `matplotlib`, `PyYAML`, `python-pptx`. The portable build bundles
  them; the source build installs them via `launcher.py`.

## Install

**Portable (recommended)** — no Python, no admin rights, works offline:

1. Download and unzip `CioData_portable_win64.zip`.
2. Run `启动 CioData.bat`.
3. A self-check prints the bundled library versions, then the app opens.

**From source** — `python launcher.py` (creates `.venv`, installs dependencies with mirror
fallback). Databricks is built in for the portable build; source users run
`install_databricks.bat` once.

## Verification

- **524 self-checks pass** without opening a window (pure logic: pivot/aggregation, chart
  series, default palettes, value labels, dashboard layout, per-kind minimum tile size,
  sidebar icon assets, transparent-text plumbing, fact-sheet auditing, semantic
  compilation, project archive, session normalisation).
- Windowed smoke tests cover tile drag/resize, selection affordances, the config dialogs,
  language switching (no duplicated UI), and the AI caption chain end to end.
- The portable archive is repacked and verified (`testzip`) on every change.

## Known limitations

- AI captions need a configured model. Small local models frequently fail the audit — in
  that case you get the **data summary** instead of the model's text. That is by design.
- The exported `.pptx` is a one-shot snapshot: charts inside it are native objects but are
  not linked back to the app's data.
- Project files store a CSV snapshot. Standard types (int/float/bool/date/text) round-trip
  exactly; exotic cell contents (nested lists, objects) come back as text.
- A Databricks source is never reconnected automatically on restore — for safety and
  startup speed you reconnect manually.

---

*Chinese release notes with per-commit detail: [`未推送变更说明.md`](未推送变更说明.md) ·
User manual: [`使用手册.md`](使用手册.md)*
