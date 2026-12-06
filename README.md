# babyreqs

A graphical editor for requirements stored as one `REQ-*.yaml` file per
requirement in a git repository. It also ships a headless CLI for validation
and export.

## Features

- Grid + hierarchy tree with status colours, status visibility and root/leaf
  filter toggles, filtering and custom columns
- Markdown editing with math (`$...$`, `$$...$$`) and locally rendered
  PlantUML diagrams
- Atomic saves with a diff preview and custom commit messages
- Commits restricted to requirement files; unrelated work is left untouched
- Unreadable requirement files are preserved, never silently deleted
- Requirement IDs are immutable: they are never renamed or removed
- CSV import/export and a PDF export with a contents page, links and outline

## Installation

Python 3.9+ and git are required.

### Prebuilt bundles (easiest for end users)

Download the archive for your platform from the repository's **Releases** page,
extract it, and run `babyreqs`. The bundles include Python, wxPython and
matplotlib, so no Python installation is needed. `git` is still required at
runtime because repositories are git-backed.

### Install with pip

The desktop editor is an optional extra because wxPython is large and may need
to compile on some Linux configurations:

```bash
pip install "babyreqs[gui]"   # desktop editor + CLI
# or, in an isolated environment:
pipx install "babyreqs[gui]"
```

For the headless CLI only (no wxPython download):

```bash
pip install babyreqs
babyreqs-cli --help
```

From a checkout, install everything for development:

```bash
pip install -e ".[gui,math,dev]"
```

Optional extras:

```bash
pip install "babyreqs[math]"   # rendered math images (matplotlib)
pip install "babyreqs[all]"    # gui + math
```

### PlantUML (local rendering only)

babyreqs never sends diagram text to a remote server. Use one of:

```bash
# Option 1: plantuml on PATH
# Debian/Ubuntu: sudo apt install plantuml
# macOS:         brew install plantuml

# Option 2: a plantuml.jar with Java
export BABYREQS_PLANTUML_JAR=/path/to/plantuml.jar
```

Check the setup with `python babyreqs.py` → **Help > PlantUML Renderer Status**,
or `babyreqs-cli plantuml-status`.

## Usage

### GUI

```bash
python babyreqs.py [path/to/repository]
# after pip install -e .:
babyreqs [path/to/repository]
```

### CLI

```bash
babyreqs-cli validate path/to/repository [--strict]
babyreqs-cli list path/to/repository [--status Active] [--json]
babyreqs-cli export path/to/repository --csv out.csv --pdf out.pdf --json out.json
babyreqs-cli init path/to/new-repository
babyreqs-cli plantuml-status
```

The CLI does not import wxPython and is suitable for CI.

## File format

```yaml
id: REQ-0001
title: Bridge shall support VLAN-aware forwarding
reference: IEEE 802.1Q-2022, Clause 6
status: Active
rationale: ''
parents:
  - REQ-0002
notes: |
  Notes may contain Markdown.
owner: Systems
```

Only files named `REQ-*.yaml` (legacy `REQ_*.yaml` is also accepted) with an
`id` are editable. Files that match the name but cannot be parsed are reported as
warnings and preserved unchanged.

New repositories include an example `title.yaml` in the repository root. It
supplies title-page fields for PDF exports. `title` and `subtitle` are used as
the heading; other keys (or a nested `fields:` mapping) are printed as labelled
values. Use **File > Edit Title Page...** in the GUI to edit these fields;
saving writes and commits `title.yaml`.

## Development

```bash
pip install -e ".[gui,math,dev]"
python -m unittest discover -s tests -v
```

Build a wheel/sdist:

```bash
python -m build
```

Build a standalone desktop bundle (run on the target OS):

```bash
pyinstaller --noconfirm babyreqs.spec
```

The `Release` GitHub Actions workflow runs the tests, publishes wheels to PyPI
on a `v*` tag, and attaches Windows/macOS/Linux bundles to the GitHub Release.

Code layout:

- `babyreqs.py` — entry point, dependency check and GUI/CLI dispatch
- `babyreqs_gui/` — wxPython GUI split into dialogs, renderers and editor mixins
- `babyreqs_cli.py` — headless command line interface
- `babyreqs_core/` — repository/YAML, Markdown, PDF and shared data structures
  - `pdf.py` / `pdf_document.py` / `pdf_image.py` / `pdf_text.py` / `pdf_title.py` — PDF writer split into focused modules
