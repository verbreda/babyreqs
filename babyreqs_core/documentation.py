"""In-app documentation shown by the Help dialog."""

DOCUMENTATION = """# babyreqs Documentation

## Overview
babyreqs is a graphical editor for requirements stored as YAML files in a
git repository. Each requirement is one `REQ-*.yaml` file named after its id
(the legacy `REQ_*.yaml` form is also accepted). Files that do not match are
ignored, so `README.md` and other notes are safe to keep alongside
requirements. Saving validates the changes, writes the affected files
atomically and commits them; the repository history is the audit trail.

A headless `babyreqs-cli` command is also available for validation, listing and
exporting repositories without starting the GUI. See the project README for
installation options, including prebuilt bundles.

**Ubuntu 20.04 / WSL:** if Markdown tables render as raw pipes or cells lose
their formatting, install the Ubuntu 20.04 wxPython 4.2 wheel, then reinstall
babyreqs:

```bash
python3 -m pip install --find-links https://extras.wxpython.org/wxPython4/extras/linux/gtk3/ubuntu-20.04 "wxPython==4.2.2"
python3 -m pip install -U "babyreqs[gui]"
```

The Ubuntu 24.04 wheel or bundle is not suitable on Ubuntu 20.04.

## Repository file format
Each requirement file is a YAML mapping with requirement fields.

```yaml
id: REQ-0001
title: Bridge shall support VLAN-aware forwarding
reference: IEEE 802.1Q-2022, Clause 6
status: Active
rationale: ''
parents:
  - REQ-0002
notes: |
  Notes go here and may span multiple paragraphs.
```

Parent links are written into each child requirement's `parents` list. Child
links are derived automatically and are not duplicated in the files, so
`parents` and `children` are read-only grid columns. Custom columns are stored
as additional top-level keys; any key that is not a base field becomes a custom
column the next time the repository is loaded.

Requirement ids are immutable. They are never renamed or removed, and their
file name always matches the id.

## Opening or creating repositories
- **Open Repository...** selects an existing git repository directory.
- **Create New Repository...** creates and initializes a new repository with a
  `README.md` file and an example `title.yaml`.
- **Create Demo Requirements Repository...** generates a sample repo that
  demonstrates hierarchy, statuses, Markdown, math, PlantUML, custom columns
  and a PDF title page from `title.yaml`.
- The window title shows the current repository; switching repositories
  prompts to save or discard pending changes.

## Editing requirements
- The grid edits `reference`, `status`, and custom columns directly.
- `title`, `rationale`, and `notes` support multi-line Markdown in the edit
  dialog: bold, italic, strikethrough, headings, lists (including nested
  lists), tables, quotes, fenced code, links, math and PlantUML diagrams.
- Math uses `$...$` or `$$...$$` and is rendered locally with matplotlib when
  installed. If matplotlib is missing, the formula is shown as code.
- PlantUML diagrams use fenced blocks:

  ```plantuml
  @startuml
  Alice -> Bob: hello
  @enduml
  ```

  Rendering is local only: install `plantuml` on `PATH`, or set
  `BABYREQS_PLANTUML_JAR` (or `PLANTUML_JAR`) to a `plantuml.jar` file and have
  `java` available. No diagram data is sent to a remote service. If no renderer
  is configured, the source is displayed with an explanation.
- `id`, `parents`, `children`, `title`, `rationale`, and `notes` are read-only in
  the grid; use **Edit Text...** (or double-click `title`/`rationale`/`notes`)
  for multi-line editing. Requirement IDs are immutable: they are never renamed
  or removed, and **Delete Selected** only marks a requirement as `Deleted`.
- Use **Edit > Add Custom Column... / Remove Custom Column...** to manage
  user-defined columns.
- **Edit Parents...** and **Edit Children...** manage the hierarchy. Cycles are
  prevented.
- The toolbar provides filter, edit and view shortcuts. Its status toggle
  buttons show or hide requirements by status; Deferred and Deleted start
  hidden. Use the toolbar's **Deleted** toggle to show deleted requirements.
  The same filters apply to the grid and hierarchy tree.
- The text filter matches every displayed column. Use the filter column list
  to restrict it to one column.
- The toolbar's **Roots** and **Leaves** buttons narrow the grid to top-level
  and/or childless requirements. Select either or both; any text filter also
  applies to the result.
- The hierarchy tree on the left stays in sync with grid selection.

## Saving and history
- **Save and Commit** validates ids/titles/statuses, previews the diff, asks
  for a commit message, and writes files atomically.
- Only requirement files involved in the save are staged and committed; other
  changes in the repository are left alone.
- Files that could not be loaded are preserved unchanged and listed as
  warnings instead of being deleted.
- There is no separate uncommitted save state: saving means committing.
- **Discard / Reload** rereads the YAML requirement files from disk.
- Switching repositories prompts to save or discard unsaved changes.

## Status colors
- **Draft** - amber
- **In Review** - purple
- **Active** - green
- **Deferred** - yellow
- **Deleted** - red
- **Unknown** - neutral gray

Grid rows use a subtle tint, status cells use a high-contrast pair, and tree
labels use matching text colors. PDF output uses print-friendly light colors.

## CSV and PDF
- **Import CSV...** adds requirements in memory; use **Save and Commit** to
  write them.
- **Export CSV...** writes the currently visible rows and columns.
- **Generate PDF Document...** creates a PDF with a title page, a contents page,
  clickable entries, a PDF outline, a status summary and one section per
  currently visible requirement (the same filter as CSV export). Markdown
  formatting, math images and locally rendered PlantUML diagrams are included
  in the PDF.
- If the repository contains `title.yaml` (or `title.yml`), its `title`,
  `subtitle` and remaining fields are printed on the title page before the
  contents. Nested `fields`/`details` mappings are supported.
- **Edit Title Page...** edits the title, subtitle and additional fields in
  the dialog, then saves and commits `title.yaml`. Clearing every field removes
  the title file.

## Help menu
- **Documentation...** (`F1`) opens this page.
- **PlantUML Renderer Status...** reports which local renderer was detected and
  how to configure one if none was found.
- **About babyreqs...** shows the release version, Python version and wxPython
  version. The startup splash screen also shows the release version. The value
  is defined in `babyreqs_core/version.py` and kept in sync with
  `pyproject.toml` for each release.

## Keyboard shortcuts
- `Ctrl+O` - Open repository
- `Ctrl+N` - New repository
- `Ctrl+I` - Import CSV
- `Ctrl+Shift+E` - Export CSV
- `Ctrl+S` - Save and commit
- `Insert` - Add row
- `Ctrl+Shift+D` - Duplicate row
- `Ctrl+D` - Delete selected requirement
- `Ctrl+E` - Edit text
- `Ctrl+P` - Edit parents
- `Ctrl+Shift+P` - Edit children
- `Ctrl+R` - Discard / reload
- `Ctrl+T` - Show/hide tree
- `F5` - Discard / reload
- `Esc` - Cancel cell edit or clear filter
- `F1` - Show this documentation
"""
