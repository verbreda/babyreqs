# Troubleshooting

## Markdown tables render incorrectly on Ubuntu 20.04 or WSL

Symptoms include tables appearing as raw pipes, inline bold/links/code missing
inside cells, or table rows clipped in the grid. The Markdown parser is usually
fine; the GTK/wxPython build is what renders tables in the editor.

1. Confirm you are running `babyreqs` 0.3.1 or newer. The table fix is not in
   earlier releases.
2. Install the wxPython wheel that matches Ubuntu 20.04:

   ```bash
   python3 -m pip install --find-links https://extras.wxpython.org/wxPython4/extras/linux/gtk3/ubuntu-20.04 "wxPython==4.2.2"
   python3 -m pip install -U "babyreqs[gui]"
   ```

3. Confirm the active version:

   ```bash
   python3 -c "import wx; print(wx.version())"
   ```

Do not use the Ubuntu 24.04 wheel on Ubuntu 20.04/WSL. The 24.04 Linux bundle
is also built against newer system libraries and is not recommended there.

## wxPython fails to build on Linux

Symptoms: pip logs `configure: error: Package requirements (gtk+-3.0) were not
met` or `ERROR: Failed building wheel for wxPython`.

PyPI publishes no wxPython wheels for Linux, so pip tries to compile
wxWidgets. Either install the development headers:

```bash
sudo apt install libgtk-3-dev libwebkit2gtk-4.1-dev libjpeg-dev libtiff-dev libsdl2-dev
```

or use the prebuilt wheel published by the wxPython project for your Ubuntu
release:

```bash
# Ubuntu 24.04
python3 -m pip install --find-links https://extras.wxpython.org/wxPython4/extras/linux/gtk3/ubuntu-24.04 "wxPython==4.2.2"

# Ubuntu 20.04, including WSL
python3 -m pip install --find-links https://extras.wxpython.org/wxPython4/extras/linux/gtk3/ubuntu-20.04 "wxPython==4.2.2"

python3 -m pip install "babyreqs[gui]"
```

The easiest option is the prebuilt Linux bundle from the Releases page.

## The Linux bundle does not start

The Linux bundle is built on Ubuntu 24.04 against GTK3. On other distributions
install the GTK runtime and common desktop libraries, for example:

```bash
sudo apt install libgtk-3-0 libwebkit2gtk-4.1-0
```

Then run `./babyreqs` from the extracted directory.

## macOS: "app is damaged" or unidentified developer

The macOS bundle is unsigned and not notarised. Allow it explicitly:

```bash
xattr -dr com.apple.quarantine /path/to/babyreqs.app
```

or right-click the app and choose **Open** once.

## Math is shown as source code

Math rendering needs matplotlib:

```bash
pip install "babyreqs[math]"
```

Without it, `$...$` formulas are displayed as code instead of failing.

## PlantUML diagrams show their source

Run the status command:

```bash
babyreqs-cli plantuml-status
```

It reports which renderer was found. To configure one:

```bash
sudo apt install plantuml            # Debian/Ubuntu
brew install plantuml                # macOS

# or point at a jar (java must be on PATH)
export BABYREQS_PLANTUML_JAR=/path/to/plantuml.jar
```

Rendering is local only — no diagram text is sent to any remote service.

## "not a git repository"

The CLI and GUI require a git repository:

```bash
babyreqs-cli init my-requirements
# or, in an existing directory:
git init
```

## A requirement file is reported as a warning and not loaded

A file matching `REQ-*.yaml` that cannot be parsed, or has no `id`, is listed as
a warning and deliberately left untouched. Fix the YAML and reload with
`Ctrl+R`; the file is never deleted automatically.

## Requirements with a duplicate id

Ids must be unique. `babyreqs-cli validate` reports duplicates; rename the extra
file (and its `id`) or remove it manually. The GUI will not rename ids for you,
because ids are immutable by design.
