# babyreqs

<p align="center">
  <img src="https://raw.githubusercontent.com/verbreda/babyreqs/main/docs/images/babyreqs-logo.png" alt="babyreqs logo" width="220">
</p>

[![PyPI version](https://img.shields.io/pypi/v/babyreqs.svg)](https://pypi.org/project/babyreqs/)
[![Python versions](https://img.shields.io/pypi/pyversions/babyreqs.svg)](https://pypi.org/project/babyreqs/)
[![License: MIT](https://img.shields.io/badge/license-MIT-blue.svg)](LICENSE)
[![Release workflow](https://github.com/verbreda/babyreqs/actions/workflows/release.yml/badge.svg)](https://github.com/verbreda/babyreqs/actions/workflows/release.yml)

A desktop editor for requirements stored as **one YAML file per requirement**
inside a **git repository**. The repository itself is the source of truth:
every save is validated, written atomically and committed with a message you
choose. A headless CLI is included for validation, listing and export in CI.

- **Package:** <https://pypi.org/project/babyreqs/>
- **Releases:** <https://github.com/verbreda/babyreqs/releases>
- **Wiki:** <https://github.com/verbreda/babyreqs/wiki>
- **Issues:** <https://github.com/verbreda/babyreqs/issues>

## Features

- **Grid + hierarchy tree** with status colours, status visibility toggles,
  root/leaf filters, text filtering and custom columns.
- **Markdown everywhere** — bold, italic, strikethrough, headings, nested
  lists, tables, quotes, fenced code, links, math and PlantUML diagrams.
- **Math rendering** with `$...$` and `$$...$$` (matplotlib, optional).
- **PlantUML diagrams** rendered strictly locally — no diagram text ever
  leaves the machine.
- **Atomic saves** with a diff preview and a custom commit message. Only the
  requirement files involved in the save are staged and committed, so unrelated
  work in the repository is left untouched.
- **Safe by design** — unreadable requirement files are preserved verbatim,
  requirement IDs are immutable, and destructive actions are reversible through
  git history.
- **CSV import/export** and a **PDF export** with a title page, contents page,
  clickable links, PDF outline, status summary and rendered diagrams.
- **Optional `title.yaml`** for document metadata on the PDF title page.

## Requirements

- Python **3.9+**
- **git** on `PATH` (the application shells out to `git`)
- The desktop editor also needs **wxPython 4.2+** (installed by the `gui` extra)
- Optional: **matplotlib** for math images, **PlantUML** for diagrams

## Installation

### Prebuilt bundles (no Python required)

Download the archive for your platform from the
[Releases](https://github.com/verbreda/babyreqs/releases) page, extract it and
run `babyreqs`. The bundles include Python, wxPython and matplotlib.

| Platform | Archive | Notes |
| --- | --- | --- |
| Windows | `babyreqs-windows.zip` | Unzip and run `babyreqs.exe`. |
| macOS | `babyreqs-macos.zip` | Unsigned; see [Troubleshooting](#troubleshooting). |
| Linux | `babyreqs-linux.tar.gz` | Built on Ubuntu 24.04 (GTK3). Other distributions may need `libgtk-3-0` and matching system libraries. |

`git` is still required at runtime, because repositories are git-backed.

### pip / pipx

The desktop editor is an optional extra, so the CLI-only install stays small
and does not pull in a GUI toolkit:

```bash
pip install "babyreqs[gui]"      # desktop editor + CLI
pipx install "babyreqs[gui]"     # isolated install
```

Headless CLI only (no wxPython download):

```bash
pip install babyreqs
babyreqs-cli --help
```

Optional extras:

| Extra | Adds | Use case |
| --- | --- | --- |
| `gui` | wxPython | Desktop editor |
| `math` | matplotlib | Rendered math images |
| `all` | wxPython + matplotlib | Everything at runtime |
| `dev` | pytest, matplotlib, PyInstaller | Contributing, packaging |
| `cli` | PyYAML only | Kept for backwards compatibility |

```bash
pip install "babyreqs[math]"
pip install "babyreqs[all]"
```

From a checkout:

```bash
pip install -e ".[gui,math,dev]"
```

> **Linux note:** PyPI publishes no wxPython wheels for Linux, so
> `pip install "babyreqs[gui]"` may compile wxWidgets and needs GTK development
> headers (`libgtk-3-dev`). Prefer the prebuilt bundle, or install the prebuilt
> wheel that matches your Ubuntu release first:
>
> | Ubuntu | Install wxPython first |
> | --- | --- |
> | 24.04 | `python3 -m pip install --find-links https://extras.wxpython.org/wxPython4/extras/linux/gtk3/ubuntu-24.04 "wxPython==4.2.2"` |
> | 20.04 (including WSL) | `python3 -m pip install --find-links https://extras.wxpython.org/wxPython4/extras/linux/gtk3/ubuntu-20.04 "wxPython==4.2.2"` |
>
> Then install the application with `python3 -m pip install "babyreqs[gui]"`.
> Using a wheel for the wrong Ubuntu release, or an older distro wxPython, can
> make Markdown tables render incorrectly in grid cells even when the Markdown
> parser itself is fixed. Check with `python3 -c "import wx; print(wx.version())"`
> and use wxPython 4.2 or newer.

## Quick start

Create a repository and open it in the editor:

```bash
babyreqs-cli init my-requirements
babyreqs my-requirements
```

No repository yet? **File > Create Demo Requirements Repository...** generates a
four-level, 62-requirement IEEE 802.1Q / RFC 1812 sample that demonstrates the
hierarchy, statuses, Markdown, math, PlantUML and a PDF title page. A ready-made
copy lives in [`babyreqs_demo_sample/`](babyreqs_demo_sample).

## Usage

### GUI

```bash
babyreqs [path/to/repository]        # installed console script
python babyreqs.py [path/to/repository]   # from a checkout
```

Keyboard shortcuts:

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

**Help > About babyreqs...** and the startup splash screen show the application
version. The version is defined in `babyreqs_core/version.py` and kept in sync
with `project.version` in `pyproject.toml` for each release.

### CLI

The CLI never imports wxPython, so it is safe on servers and in CI.

```bash
# Validate every requirement file (exits non-zero on errors)
babyreqs-cli validate path/to/repository
babyreqs-cli validate path/to/repository --strict   # warnings fail too

# List requirements
babyreqs-cli list path/to/repository
babyreqs-cli list path/to/repository --status Active
babyreqs-cli list path/to/repository --json

# Export CSV / JSON / PDF
babyreqs-cli export path/to/repository --csv out.csv
babyreqs-cli export path/to/repository --pdf out.pdf --json out.json

# Create a new repository
babyreqs-cli init path/to/new-repository

# Show the PlantUML renderer status (exit code 1 when unavailable)
babyreqs-cli plantuml-status
```

## File format

Each requirement is a YAML file named after its id, e.g. `REQ-0001.yaml`.
The legacy underscore form (`REQ_0001.yaml`) is still read for older
repositories.

```yaml
id: REQ-0001
title: Bridge shall support VLAN-aware forwarding
reference: IEEE 802.1Q-2022, Clause 6
status: Active
rationale: ''
parents:
  - REQ-0002
notes: |
  Notes may contain **Markdown**, math like $O(n \log n)$ and PlantUML blocks.
owner: Systems
```

- `id` is immutable. Deletion only marks a requirement `Deleted`; ids are never
  renamed or removed.
- `status` is one of `Draft`, `In Review`, `Active`, `Deferred`, `Deleted`.
- `parents` is the only stored relationship direction. Child links are derived
  and shown as the read-only `children` column.
- Any additional top-level key becomes a **custom column** (`owner` above).

Only files matching `REQ-*.yaml` (or `REQ_*.yaml`) with an `id` are editable.
Other files, including `README.md`, are ignored. A matching file that cannot be
parsed is reported as a warning and left untouched.

### `title.yaml`

A repository may contain `title.yaml` (or `title.yml`) in its root with
title-page data for PDF exports:

```yaml
title: Babyreqs Requirements
subtitle: Layer 3 Router / Bridge
version: 1.0
author: Systems Engineering
```

`title` and `subtitle` become the heading; remaining keys are printed as
labelled values, and a nested `fields:`/`details:` mapping is also supported.
Use **File > Edit Title Page...** in the GUI, or create the file by hand.
Clearing all fields removes the file.

## PlantUML and math

Diagram and formula rendering is entirely local.

```bash
# PlantUML on PATH
sudo apt install plantuml      # Debian/Ubuntu
brew install plantuml          # macOS

# ...or point at a jar (requires java on PATH)
export BABYREQS_PLANTUML_JAR=/path/to/plantuml.jar
```

| Variable | Purpose | Default |
| --- | --- | --- |
| `BABYREQS_PLANTUML_JAR` | Path to `plantuml.jar` (alias: `PLANTUML_JAR`) | unset |
| `BABYREQS_PLANTUML_TIMEOUT` | Render timeout in seconds | `60` |

Without a renderer the diagram source is shown with an explanation; nothing
fails. Math is rendered with matplotlib when installed and shown as code
otherwise.

## Troubleshooting

- **wxPython build failure on Linux** — no manylinux wheels exist, so pip tried
  to compile. Install the prebuilt wheel (see the Linux note above) or use the
  standalone Linux bundle.
- **Markdown tables or formatting render incorrectly on Ubuntu 20.04/WSL** —
  this is usually a wxPython/wxHTML mismatch, not a Markdown parser problem.
  First confirm you are running `babyreqs` 0.3.1 or newer, then install the
  Ubuntu 20.04 wxPython 4.2 wheel from the Linux note above and reinstall with
  `python3 -m pip install -U "babyreqs[gui]"`. Check the active version with
  `python3 -c "import wx; print(wx.version())"`.
- **Linux bundle does not start** — install GTK3 (`libgtk-3-0`) and the usual
  desktop libraries; the bundle is built against Ubuntu 24.04.
- **macOS says the app is damaged or from an unidentified developer** —
  the bundles are unsigned. Right-click → **Open**, or run
  `xattr -dr com.apple.quarantine /path/to/babyreqs.app`.
- **Math shows as code** — install the `math` extra (`pip install "babyreqs[math]"`).
- **PlantUML shows source** — run `babyreqs-cli plantuml-status`; it explains
  what is missing.
- **"not a git repository"** — `babyreqs-cli` requires a git repository; run
  `babyreqs-cli init <path>` or `git init`.

## Development

```bash
pip install -e ".[gui,math,dev]"
python -m unittest discover -s tests -v
```

Build distributions:

```bash
python -m build
```

Build a standalone desktop bundle on the target OS:

```bash
pyinstaller --noconfirm babyreqs.spec
```

### Release process

Pushing a `v*` tag runs `.github/workflows/release.yml`, which:

1. runs the unit tests,
2. builds the sdist and wheel,
3. publishes to PyPI (requires the `PYPI_API_TOKEN` repository secret),
4. builds Windows, macOS and Linux bundles,
5. attaches everything to the GitHub Release.

```bash
# bump version in pyproject.toml (and babyreqs_core/version.py fallback)
git tag v0.2.2
git push origin v0.2.2
```

Re-running a tag is safe: `skip-existing` prevents failures when a version is
already on PyPI.

### Project layout

| Path | Purpose |
| --- | --- |
| `babyreqs.py` | Entry point: dependency checks and GUI dispatch |
| `babyreqs_cli.py` | Headless command line interface |
| `babyreqs_core/` | Repository/YAML, model, Markdown, PDF, git helpers |
| `babyreqs_core/pdf_*.py` | PDF writer split into focused modules |
| `babyreqs_gui/` | wxPython dialogs, renderers and editor mixins |
| `babyreqs_demo_sample/` | Example repository (62 requirements) |
| `tests/` | Unit test suite |
| `babyreqs.spec` | PyInstaller build specification |

## Contributing

Issues and pull requests are welcome at
<https://github.com/verbreda/babyreqs>. Run the test suite before opening a PR:

```bash
python -m unittest discover -s tests -v
```

## License

MIT — see [LICENSE](LICENSE).
