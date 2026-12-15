# babyreqs wiki

![babyreqs logo](https://raw.githubusercontent.com/wiki/verbreda/babyreqs/images/babyreqs-logo.png)

**babyreqs** is a desktop editor for requirements kept as one YAML file per
requirement inside a git repository. Every save is validated, written atomically
and committed, so the repository history is the audit trail.

- PyPI: <https://pypi.org/project/babyreqs/>
- Releases: <https://github.com/verbreda/babyreqs/releases>
- Source: <https://github.com/verbreda/babyreqs>
- Issues: <https://github.com/verbreda/babyreqs/issues>

## Screenshots

![babyreqs editing the demo repository](https://raw.githubusercontent.com/wiki/verbreda/babyreqs/images/babyreqs-demo-overview.png)

*The bundled IEEE 802.1Q / RFC 1812 demo repository: hierarchy tree,
colour-coded statuses, relations and custom columns, with Markdown, math and
PlantUML diagrams rendered in the grid.*

## Contents

- [[Installation]] — prebuilt bundles, pip extras and platform notes
- [[User Guide]] — grid, hierarchy, editing, filters, saving and export
- [[File Format]] — `REQ-*.yaml`, `title.yaml`, custom columns and ids
- [[CLI Reference]] — `babyreqs-cli` commands and exit codes
- [[Troubleshooting]] — wxPython, GTK, Markdown tables on Ubuntu 20.04/WSL, PlantUML, math and macOS bundles
- [[Development]] — tests, packaging, releasing and project layout

## At a glance

```bash
# Install the desktop editor
pip install "babyreqs[gui]"

# Create and open a repository
babyreqs-cli init my-requirements
babyreqs my-requirements

# Validate in CI (never imports wxPython)
babyreqs-cli validate my-requirements --strict
```

## Where things live

| Path | Purpose |
| --- | --- |
| `REQ-0001.yaml` | One requirement, named after its immutable `id` |
| `title.yaml` | Optional title-page metadata for PDF exports |
| `README.md` | Any notes; ignored by the loader |

Anything that does not match `REQ-*.yaml` or `REQ_*.yaml` is left alone, so a
repository can hold documentation, diagrams and scripts next to the
requirements.

## Core guarantees

- **Immutable ids** — requirements are never renamed or removed; deleting only
  marks a requirement `Deleted`.
- **Narrow commits** — only the requirement files involved in a save are staged.
- **No data loss** — files that fail to load are preserved verbatim and
  reported as warnings.
- **Local rendering** — math and PlantUML never send content to a remote service.
