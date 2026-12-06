# CLI Reference

`babyreqs-cli` is the headless interface. It never imports wxPython, so it runs
on servers and in CI.

```bash
babyreqs-cli <command> [options]
```

## `validate`

```bash
babyreqs-cli validate PATH [--strict]
```

Loads every requirement file, checks ids, titles, statuses and parent links,
prints one line per issue and a summary:

```
Validated 62 requirement(s), 61 parent link(s), 0 issue(s).
```

| Exit code | Meaning |
| --- | --- |
| `0` | No errors (warnings only, unless `--strict`) |
| `1` | Errors, or any issue with `--strict` |
| `2` | `PATH` is not a git repository |

## `list`

```bash
babyreqs-cli list PATH [--status STATUS] [--json]
```

Prints `id`, `status` and `title` separated by tabs, or the full row objects as
JSON. Includes the derived `parents` and `children` columns.

```bash
babyreqs-cli list repo --status Active
babyreqs-cli list repo --json
```

Exit code `2` when `PATH` is not a git repository.

## `export`

```bash
babyreqs-cli export PATH [--csv FILE] [--json FILE] [--pdf FILE]
```

At least one output must be given. Exports every requirement in the repository
(the CLI has no GUI filter).

- `--csv` writes the base columns, custom columns and virtual `parents` /
  `children` columns.
- `--json` writes the same rows as JSON.
- `--pdf` writes a document with title page, contents, outline and rendered
  Markdown.

Exit code `2` if no output option is given or `PATH` is not a git repository.

## `init`

```bash
babyreqs-cli init PATH
```

Creates and initialises a git repository at `PATH` with a `README.md`, an
example `title.yaml` and an initial commit.

## `plantuml-status`

```bash
babyreqs-cli plantuml-status
```

Prints the detected PlantUML renderer and exits `0` when one is available, or
explains what is missing and exits `1`.

## Environment variables

| Variable | Purpose | Default |
| --- | --- | --- |
| `BABYREQS_PLANTUML_JAR` | Path to `plantuml.jar` (alias `PLANTUML_JAR`) | unset |
| `BABYREQS_PLANTUML_TIMEOUT` | Render timeout in seconds | `60` |

## CI example

```yaml
- name: Validate requirements
  run: |
    pip install babyreqs
    babyreqs-cli validate requirements/ --strict
```
