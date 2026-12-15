# Installation

babyreqs needs **Python 3.9+** and **git** on `PATH`. The desktop editor also
needs **wxPython 4.2+**, which is installed through the `gui` extra.

## Prebuilt bundles (no Python required)

Download the archive for your platform from the
[Releases](https://github.com/verbreda/babyreqs/releases) page, extract it and
run `babyreqs`. Bundles include Python, wxPython and matplotlib.

| Platform | Archive | Notes |
| --- | --- | --- |
| Windows | `babyreqs-windows.zip` | Unzip and run `babyreqs.exe`. |
| macOS | `babyreqs-macos.zip` | Unsigned; see [[Troubleshooting]]. |
| Linux | `babyreqs-linux.tar.gz` | Built on Ubuntu 24.04 (GTK3). Other distributions may need `libgtk-3-0` and matching system libraries. |

`git` is still required at runtime.

## pip and pipx

```bash
pip install "babyreqs[gui]"      # desktop editor + CLI
pipx install "babyreqs[gui]"     # isolated install
```

Headless CLI only, without downloading wxPython:

```bash
pip install babyreqs
babyreqs-cli --help
```

From a checkout:

```bash
pip install -e ".[gui,math,dev]"
```

## Extras

| Extra | Adds | Use case |
| --- | --- | --- |
| `gui` | wxPython | Desktop editor |
| `math` | matplotlib | Rendered math images |
| `all` | wxPython + matplotlib | Everything at runtime |
| `dev` | pytest, matplotlib, PyInstaller | Contributing, packaging |
| `cli` | PyYAML only | Kept for backwards compatibility |

## wxPython on Linux

PyPI publishes no wxPython wheels for Linux, so pip may compile wxWidgets from
source and require GTK development headers (`libgtk-3-dev`). Prefer the bundle,
or install the prebuilt wheel for your Ubuntu release first:

```bash
# Ubuntu 24.04
python3 -m pip install --find-links https://extras.wxpython.org/wxPython4/extras/linux/gtk3/ubuntu-24.04 "wxPython==4.2.2"

# Ubuntu 20.04, including WSL
python3 -m pip install --find-links https://extras.wxpython.org/wxPython4/extras/linux/gtk3/ubuntu-20.04 "wxPython==4.2.2"

python3 -m pip install "babyreqs[gui]"
```

Use the wheel that matches your Ubuntu release. A 24.04 wheel or an older
distro wxPython on Ubuntu 20.04/WSL can render Markdown tables incorrectly in
grid cells. Confirm the active version with:

```bash
python3 -c "import wx; print(wx.version())"
```

It should report wxPython 4.2 or newer.

## Verify the install

```bash
babyreqs-cli plantuml-status   # optional: reports the local PlantUML renderer
babyreqs                       # opens the editor
```

In the editor, **Help > About babyreqs...** shows the release version.
