# User Guide

## Opening a repository

- **File > Open Repository...** (`Ctrl+O`) — pick a git repository directory.
- **File > Create New Repository...** (`Ctrl+N`) — initialises a repository with
  a `README.md` and an example `title.yaml`.
- **File > Create Demo Requirements Repository...** — generates a four-level,
  62-requirement IEEE 802.1Q / RFC 1812 sample.
- **Edit > Discard / Reload** (`Ctrl+R`, `F5`) — reread the YAML files.

Switching repositories prompts to save or discard pending changes.

## The main window

The window opens maximized with the full hierarchy expanded. Use
**View > Expand Tree / Collapse Tree** to change the tree state.

The grid lists every requirement; the tree on the left shows the hierarchy and
stays in sync with the grid selection. A requirement can appear more than once in
the tree when it has multiple parents.

![The main window showing the demo repository](https://raw.githubusercontent.com/wiki/verbreda/babyreqs/images/babyreqs-demo-overview.png)

*The demo repository: hierarchy on the left, editable grid on the right, with
status colours, relations, custom columns, Markdown, math and PlantUML.*

## Editing

- `reference`, `status` and custom columns are edited directly in the grid.
- `title`, `rationale` and `notes` open a multi-line Markdown editor
  (**Edit > Edit Text...**, `Ctrl+E`, or double-click the cell).
- `id`, `parents` and `children` are read-only. Ids are immutable.
- **Edit Parents...** (`Ctrl+P`) and **Edit Children...** (`Ctrl+Shift+P`)
  manage the hierarchy; cycles are prevented.
- **Edit > Add Custom Column... / Remove Custom Column...** manage user-defined
  columns.
- **Insert** adds a row, **Ctrl+Shift+D** duplicates the selected row and
  **Ctrl+D** marks it `Deleted`.

Markdown supports bold, italic, strikethrough, headings, nested lists, tables,
quotes, fenced code, links, math (`$...$`, `$$...$$`) and fenced `plantuml`
blocks.

## Filtering

- The text filter matches every visible column. Use the filter column list to
  restrict it to one column.
- The toolbar status toggles show or hide requirements by status. `Deferred`
  and `Deleted` start hidden.
- **Roots** and **Leaves** narrow the grid to top-level and/or childless
  requirements; both can be combined with a text filter.
- The same filters apply to the hierarchy tree and to exports.

## Saving and history

- **File > Save and Commit** (`Ctrl+S`) validates ids, titles and statuses,
  previews the diff, asks for a commit message and writes files atomically.
- Only requirement files involved in the save are staged and committed. Other
  changes in the working tree are left alone.
- Files that could not be loaded are preserved unchanged and listed as
  warnings instead of being deleted.
- There is no separate draft state: saving means committing.

## Import and export

- **File > Import CSV...** (`Ctrl+I`) adds requirements in memory; use
  **Save and Commit** to write them.
- **File > Export CSV...** (`Ctrl+Shift+E`) writes the currently visible rows and
  columns.
- **File > Generate PDF Document...** produces a PDF with title page, contents
  page, clickable entries, PDF outline, status summary and one section per
  visible requirement. Markdown, math images and local PlantUML diagrams are
  included.

## Title page

If the repository contains `title.yaml` (or `title.yml`), its `title`,
`subtitle` and remaining fields appear on the PDF title page. Use
**File > Edit Title Page...** to edit those fields; clearing every field removes
the file.

<p align="center">
  <img src="https://raw.githubusercontent.com/wiki/verbreda/babyreqs/images/babyreqs-demo-title-page.png" alt="PDF title page generated from the demo repository" width="520">
</p>

*The demo repository's `title.yaml` rendered as the first page of the PDF
export.*

## Status colours

| Status | Colour |
| --- | --- |
| Draft | amber |
| In Review | purple |
| Active | green |
| Deferred | yellow |
| Deleted | red |
| Unknown | neutral gray |

PDF output uses print-friendly light colours.

## Keyboard shortcuts

| Shortcut | Action |
| --- | --- |
| `Ctrl+O` | Open repository |
| `Ctrl+N` | Create new repository |
| `Ctrl+I` | Import CSV |
| `Ctrl+Shift+E` | Export CSV |
| `Ctrl+S` | Save and commit |
| `Insert` | Add row |
| `Ctrl+Shift+D` | Duplicate row |
| `Ctrl+D` | Delete selected |
| `Ctrl+E` | Edit text |
| `Ctrl+P` | Edit parents |
| `Ctrl+Shift+P` | Edit children |
| `Ctrl+R` | Discard / reload |
| `Ctrl+T` | Show / hide tree |
| `F5` | Discard / reload |
| `F1` | In-app documentation |
| `Esc` | Cancel cell edit or clear filter |
