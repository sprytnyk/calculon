# Calculon

[![Latest release](https://img.shields.io/github/v/release/sprytnyk/calculon?label=release)](https://github.com/sprytnyk/calculon/releases/latest)
[![Platforms: Linux, Windows, and macOS](https://img.shields.io/badge/platform-Linux%2C_Windows%2C_macOS-blue)](#install)
[![License: MIT](https://img.shields.io/badge/license-MIT-blue)](LICENSE)
![Made in Ukraine](https://img.shields.io/badge/made_in-Ukraine-ffd700.svg?labelColor=0057b7)
[![Linux test coverage](https://codecov.io/gh/sprytnyk/calculon/branch/main/graph/badge.svg)](https://codecov.io/gh/sprytnyk/calculon)
![AI-assisted](https://img.shields.io/badge/AI-assisted-orange)

Calculon is a notepad that calculates as you type. Write `$19 for breakfast + $22 for the Uber`
and `$41.00` appears beside the line. Click the answer to copy it.

You can mix English and Ukrainian on the same sheet.
[See the examples](https://sprytnyk.github.io/calculon/#examples) or
[download Calculon](https://github.com/sprytnyk/calculon/releases/latest).

<picture>
  <source media="(prefers-color-scheme: light)" srcset="docs/demo-light.gif">
  <img src="docs/demo.gif" alt="A trip budget in Calculon with answers beside each line, shown in Glacier and Ember">
</picture>

## Install

Download the archive for your system from the
[latest release](https://github.com/sprytnyk/calculon/releases/latest).
In the table, `X.Y.Z` stands for the version number. Unpack the whole archive.
On Linux and Windows, keep `_internal` beside the executable.

| System | Archive | After unpacking |
| --- | --- | --- |
| Linux x64 | `calculon_X.Y.Z_linux_x64.tar.gz` | Run `./calculon` |
| Windows x64 | `calculon_X.Y.Z_windows_x64.zip` | Open `calculon.exe` |
| macOS, Apple silicon | `calculon_X.Y.Z_macos_arm64.zip` | Drag `Calculon.app` to Applications |
| macOS, Intel | `calculon_X.Y.Z_macos_x64.zip` | Drag `Calculon.app` to Applications |

Save `SHA256SUMS` and `SHA256SUMS.asc` from the same release beside the archive.
With the public signing key in your GPG keyring, verify the download there.

```sh
gpg --verify SHA256SUMS.asc SHA256SUMS && sha256sum --ignore-missing -c SHA256SUMS
```

Windows SmartScreen may warn you because the executable has no publisher signature.
Apple hasn't notarized the Mac app. If macOS can't verify the developer on first
launch and you trust your download, open Privacy & Security in System Settings
and click **Open Anyway**.

## Using Calculon

Choose **New Note** in the File menu and paste these lines.

```text
rent = $1,450
deposit = rent × 2
Movers: $380 for the truck + $45 tip
Sofa $1,200 - 15%
```

Change the rent to `$1,500` and the deposit goes from `$2,900` to `$3,000`.

The bottom bar adds up the money on the sheet, including subtotals. If there's
no money, it adds results with the most common kind of unit. If there are no
units either, it adds plain numbers.

| Task | What to type or choose |
| --- | --- |
| Convert currencies or units | `100 EUR in USD`, `10 km in miles` |
| Plan a trip | Start with `@from 2026-11-14`, then write `Lisbon: 3 days` and `@to 2026-11-18` on separate lines |
| Name a subtotal | Write `housing =` on a line of its own |
| Write notes without calculating | Choose Plain Mode in the View menu |
| Use Vim keys | Turn on Vim mode in Settings |

In Settings, open **Numbers** to choose the format for both input and answers.
When you change it, Calculon recalculates the sheet without changing what you typed.
Write numeric dates as `YYYY-MM-DD`. Separate function arguments with a semicolon,
as in `round(1234; 2)`.

Open the **Help** sheet for more examples. Calculon also understands most
[Soulver syntax](https://documentation.soulver.app/), including exported line references.

## Tabs and notes

Choose **New Note** (Ctrl+N) to start writing. When you choose **Save**,
Calculon asks for a name and creates a sheet. To name the sheet before
you start, choose **New Sheet**.

The File menu uses the current directory for new notes, sheets and
directories. To use a different directory, right-click it in the sidebar
and choose the action there. Ctrl+Shift+N creates a directory.

Click a sheet to preview it. Each new preview replaces the previous one.
Double-click a sheet or edit it to keep it open. Use Ctrl+Tab and
Ctrl+Shift+Tab to switch tabs, including on macOS.

Closing the window keeps your unsaved notes. Closing a note's tab lets
you save or discard it. When you switch back to a sheets directory in
Settings, Calculon restores its tabs, unsaved notes and expanded directories.

Each computer keeps its own tab layout. Calculon opens synced notes
when you reopen the sheets directory.

## Open a file from the command line

Run `calculon file.txt` to open a UTF-8 file in the same window.
**Calculon saves edits to the original file as you type**, even outside
the sheets directory. You can view read-only files. If the file doesn't
exist, Calculon starts a note and creates the file when you choose **Save**.

## Syntax highlighting

Run `calculon example.py` or `calculon data.json` to open a file. Calculon
selects the language from the file extension. It supports Bash, C, C++, Go,
JavaScript, JSON, Python, Rust, TOML, TypeScript and YAML.

For pasted code, click the language in the bottom right corner and choose
a language for the current tab. Choose **Automatic** to use the file extension
again. Files without a known extension use the default Plain Mode setting.

Code tabs skip calculations and spell check. Ctrl+/ toggles line comments
when the language supports them. Ctrl+Shift+P switches a code tab to plain
text and back. On ordinary sheets this shortcut still changes the default
Plain Mode setting. Calculon saves your selection with the tab on this computer.
The selection does not change the file name or contents.

## Sheets

Calculon saves each sheet as a `.txt` file as you type. On first launch, it
suggests `~/Documents/Calculon`. You can change the directory in Settings.

Include hidden files and directories when you sync or back up your sheets.
Calculon stores each unsaved note as a separate `.txt` file in `.notes/`.
It keeps pins and sort order in `.calculon.json` and deleted sheets in `.trash/`.

If another program changes a sheet or an external file while you edit it,
choose **Save a copy** to keep both versions. You can also reload the file
to discard your edits or overwrite the file with your changes.

If Windows blocks saving in Documents, allow Calculon in Windows Security
or choose another directory.

## Exchange rates

Calculon gets rates from [open.er-api.com](https://open.er-api.com) once a day.
If that fails, it tries [Frankfurter](https://frankfurter.dev). Offline, it uses
the last rates it saved or the rates that came with the app.

When you open **About Calculon**, the app checks GitHub for updates.

To use your own rates, open **Exchange Rates** in Settings and enter the final
URL of your source. The server should return JSON like this.

```json
{"base": "USD", "rates": {"EUR": 0.92, "UAH": 41.3}}
```

Each rate tells Calculon how much one unit of the base currency buys. Use
three-letter currency codes. The base defaults to USD unless you specify
`base` or `base_code`.

To include the update time, use `date` in `YYYY-MM-DD` format or
`time_last_update_unix` in seconds. The response must arrive within 15 seconds
and fit in 2 MB. Redirects must keep the same protocol, host and port.

## Spell check

Choose **Check Spelling** in the View menu. To pick an English dictionary,
open Spell Check in Settings.

- On Windows, Calculon uses the system spell checker. Open Language & region
  under Time & language, add the language and install **Basic typing**.
- On Debian and Ubuntu, install Hunspell and both dictionaries with
  `sudo apt install libhunspell-1.7-0 hunspell-en-us hunspell-uk`.
- On macOS, install Hunspell with `brew install hunspell` or `sudo port install hunspell`.
  Then download the English and Ukrainian dictionaries into `~/Library/Spelling`.

```bash
mkdir -p ~/Library/Spelling && cd ~/Library/Spelling
base=https://raw.githubusercontent.com/LibreOffice/dictionaries/master
curl -LO $base/en/en_US.aff -LO $base/en/en_US.dic
curl -LO $base/uk_UA/uk_UA.aff -LO $base/uk_UA/uk_UA.dic
```

For UK, Canadian or Australian English, replace `en_US` with `en_GB`, `en_CA` or
`en_AU`. Reopen Settings to see newly installed dictionaries.

## Develop

Install [uv](https://docs.astral.sh/uv/), then set up and run Calculon.
The checkout uses Python 3.14.11 or a later 3.14 patch release.

```sh
uv sync
uvx pre-commit install
make run
```

`make check` runs Ruff and pytest. `make build` creates a test build in `dist/`.
Run `make site` to refresh the website examples and colours, then `make docs` to
preview the site. See the [Makefile](Makefile) for other targets.

### Add a language

For a Pygments lexer, add one entry to [the language list](calculon/code_languages.py).
For example, use `language("lua", "Lua", ".lua", "--")`. The first argument is
the lexer alias and the saved tab key. Keep it stable. Separate extensions
with spaces and omit the last argument for languages without line comments.
Exact case takes priority, so `.C` selects C++ and `.c` selects C.

To use your own highlighter, create a [Syntax](calculon/syntax.py) with a
`highlight` function. Pass `SyntaxRegistry([syntax])` to `MainWindow` as
the `syntaxes` argument. The function runs on a worker thread and receives
the whole document. Keep Qt objects out of it.

Return one list per line, including empty lines. Each item is
`(start, end, style)`. Use Python character positions from the start of
the line, as in `line[start:end]`. For example, `(0, 3, "keyword")` colors
`def` in `def price():`. The [editor](calculon/ui/editor.py) converts positions
to Qt offsets and applies the theme.

Add a sample to [the syntax tests](tests/test_syntax.py). The packaged app's
`--self-test` also loads every registered language.

## Release

Pushing a `vX.Y.Z` tag starts [Release builds](.github/workflows/build.yml).
CI unpacks each archive, runs the app's self-test and collects all four archives
with `SHA256SUMS`. The [Codex release skill](.agents/skills/release/SKILL.md)
explains how to sign the tag and checksums locally and publish the release.

## License

Calculon's code uses the MIT license. Fira Code uses the SIL Open Font License in
`assets/fonts/OFL.txt`. The menu and sidebar use [Phosphor Icons](https://phosphoricons.com)
under the MIT license in `assets/icons/LICENSE.txt`.

> [!IMPORTANT]
> The app icon uses the *Futurama Calculon* vector logo from seeklogo.com. It comes with
> no license grant. See `assets/ICON-LICENSE.txt` for the credit to Matt Groening and Comedy
> Central. For anything beyond personal use, use the MIT-licensed robot in
> `assets/robot-icon.svg`.
