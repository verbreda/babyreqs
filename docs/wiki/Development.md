# Development

## Setup

```bash
git clone https://github.com/verbreda/babyreqs.git
cd babyreqs
pip install -e ".[gui,math,dev]"
```

Python 3.9+ and git are required.

## Tests

```bash
python -m unittest discover -s tests -v
```

The suite covers the repository/YAML layer, Markdown and PlantUML rendering,
PDF structure, CLI behaviour and git safety guarantees. It does not need a
display.

## Project layout

| Path | Purpose |
| --- | --- |
| `babyreqs.py` | Entry point: dependency checks and GUI dispatch |
| `babyreqs_cli.py` | Headless command line interface |
| `babyreqs_core/` | Model, repository/YAML, Markdown, PDF, git helpers, version |
| `babyreqs_core/pdf_*.py` | PDF writer split into focused modules |
| `babyreqs_gui/` | wxPython dialogs, renderers and editor mixins |
| `babyreqs_gui/assets/` | Application icon and logo (packaged with the wheel) |
| `docs/images/` | Artwork used by the README and wiki |
| `scripts/generate_logo_assets.py` | Regenerates image assets from `babyreqs_logo.jpg` |
| `babyreqs_demo_sample/` | Example repository (62 requirements) |
| `tests/` | Unit tests |
| `babyreqs.spec` | PyInstaller build specification |
| `.github/workflows/release.yml` | Tests, PyPI publish and bundle builds |

`babyreqs_core` has no GUI dependency and is safe to import on a headless
machine. `babyreqs_gui` is only imported by `babyreqs.py`.

## Branding assets

The mascot artwork lives in `babyreqs_logo.jpg` at the repository root. The
derived PNG/ICO/ICNS files are committed, so neither building nor running the
application needs Pillow. To regenerate them after changing the artwork:

```bash
pip install pillow
python scripts/generate_logo_assets.py
```

The script keys out the flat background and writes `babyreqs_gui/assets/`,
`docs/images/` and `docs/wiki/images/`. The app icon and in-app logo are loaded
through `babyreqs_gui/resources.py`, which works from a source checkout, a
wheel and a PyInstaller bundle.

## Building distributions

```bash
python -m build          # produces dist/*.whl and dist/*.tar.gz
```

## Building standalone bundles

PyInstaller cannot cross-compile, so build on each target OS:

```bash
pip install ".[gui,math]" pyinstaller
pyinstaller --noconfirm babyreqs.spec
```

Outputs live in `dist/`:

- Windows: `dist/babyreqs/babyreqs.exe`
- macOS: `dist/babyreqs.app`
- Linux: `dist/babyreqs/babyreqs`

## Releasing

1. Bump `version` in `pyproject.toml` (and the `_FALLBACK_VERSION` in
   `babyreqs_core/version.py`).
2. Commit and push `main`.
3. Tag and push:

   ```bash
   git tag v0.2.2
   git push origin v0.2.2
   ```

The `Release` workflow then runs the tests, builds the sdist and wheel,
publishes to PyPI (using the `PYPI_API_TOKEN` repository secret), builds the
Windows/macOS/Linux bundles and attaches everything to the GitHub Release.

`skip-existing: true` makes re-running a tag safe when the version is already
published.

### PyPI token vs. Trusted Publishing

The current workflow authenticates with a repository secret named
`PYPI_API_TOKEN`. To switch to PyPI Trusted Publishing instead:

1. Add a pending publisher on PyPI for owner `verbreda`, repository
   `babyreqs`, workflow `release.yml`, environment `pypi`.
2. Add `id-token: write` to the job permissions.
3. Remove the `password:` input from the publish step.

## Notes on Linux bundling

`wxPython` has no manylinux wheels, so the workflow installs the Ubuntu 24.04
wheel from `extras.wxpython.org` with `--find-links` before PyInstaller runs.
