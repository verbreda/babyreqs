# Troubleshooting

## wxPython fails to build on Linux

Symptoms: pip logs `configure: error: Package requirements (gtk+-3.0) were not
met` or `ERROR: Failed building wheel for wxPython`.

PyPI publishes no wxPython wheels for Linux, so pip tries to compile
wxWidgets. Either install the development headers:

```bash
sudo apt install libgtk-3-dev libwebkit2gtk-4.1-dev libjpeg-dev libtiff-dev libsdl2-dev
```

or use the prebuilt wheel published by the wxPython project:

```bash
pip install --find-links https://extras.wxpython.org/wxPython4/extras/linux/gtk3/ubuntu-24.04 "wxPython==4.2.2"
pip install "babyreqs[gui]"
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
