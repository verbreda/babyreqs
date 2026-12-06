# File Format

## One file per requirement

Each requirement is a YAML mapping stored in a file named after its `id`:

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

The canonical file name is `REQ-0001.yaml`. The legacy `REQ_0001.yaml` spelling
is still read, and the file name always mirrors the id.

## Fields

| Field | Notes |
| --- | --- |
| `id` | Immutable; never renamed or removed. |
| `title` | Multi-line Markdown. |
| `reference` | Free text, edited in the grid. |
| `status` | `Draft`, `In Review`, `Active`, `Deferred` or `Deleted`. |
| `rationale` | Multi-line Markdown. |
| `notes` | Multi-line Markdown. |
| `parents` | List of parent ids (the only stored relationship direction). |
| `children` | Derived, read-only column. |
| *other keys* | Become custom columns. |

Deleting a requirement only sets `status: Deleted`; ids are never removed, so
references from other requirements stay valid.

## Which files are loaded

Only files matching `REQ-*.yaml` (or the legacy `REQ_*.yaml`) that contain an
`id` are editable. Everything else — `README.md`, diagrams, scripts — is
ignored. A file that matches the pattern but cannot be parsed is reported as a
warning and preserved unchanged, never deleted.

## `title.yaml`

An optional file in the repository root that supplies PDF title-page metadata:

```yaml
title: Babyreqs Requirements
subtitle: Layer 3 Router / Bridge
version: 1.0
author: Systems Engineering
```

`title` and `subtitle` become the heading; remaining keys are printed as
labelled values. A nested `fields:` or `details:` mapping is also supported.
Clearing every field through **File > Edit Title Page...** removes the file.

## Repository layout example

```
my-requirements/
├── README.md
├── title.yaml
├── REQ-0001.yaml
├── REQ-0002.yaml
└── REQ-0003.yaml
```

## Validation rules

`babyreqs-cli validate` reports:

- duplicate ids,
- missing or empty titles,
- unknown status values,
- parent links that point at missing requirements or form cycles,
- files that could not be parsed.

Errors fail the command; warnings fail it only with `--strict`.
