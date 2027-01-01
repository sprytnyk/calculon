<p align="center">
  <img src="docs/assets/icon.png" width="82" height="82" alt="">
  <picture>
    <source media="(prefers-color-scheme: dark)" srcset="docs/wordmark-dark.svg">
    <img src="docs/wordmark.svg" height="82" alt="Calculon">
  </picture>
</p>

<h1 align="center">Do the math right in your notes</h1>

<p align="center">
  <a href="https://github.com/sprytnyk/calculon/releases/latest"><img src="https://img.shields.io/github/v/release/sprytnyk/calculon?label=release&amp;color=007ec6" alt="Latest release"></a>
  <a href="#install"><img src="https://img.shields.io/badge/platforms-Linux_%7C_macOS_%7C_Windows-6a737d" alt="Platforms: Linux, macOS, Windows"></a>
  <a href="LICENSE"><img src="https://img.shields.io/badge/license-MIT-6a737d" alt="License: MIT"></a>
  <img src="https://img.shields.io/badge/AI-assisted-8250df" alt="AI-assisted">
  <img src="https://img.shields.io/badge/made_in-Ukraine-ffd700.svg?labelColor=0057b7" alt="Made in Ukraine">
  <br>
  <a href="https://github.com/sprytnyk/calculon/actions/workflows/coverage.yml"><img src="https://img.shields.io/github/actions/workflow/status/sprytnyk/calculon/coverage.yml?branch=main&amp;label=tests" alt="Test status"></a>
  <a href="https://github.com/sprytnyk/calculon/actions/workflows/build.yml"><img src="https://img.shields.io/github/actions/workflow/status/sprytnyk/calculon/build.yml?event=push&amp;label=release%20builds" alt="Release build status"></a>
  <a href="https://codecov.io/gh/sprytnyk/calculon"><img src="https://codecov.io/gh/sprytnyk/calculon/branch/main/graph/badge.svg" alt="Linux test coverage"></a>
</p>

Calculon is a notepad that calculates as you type.
Type `20% off $80` and Calculon puts `$64.00` beside the line.
Click the answer to copy it.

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
In the table, `X.Y.Z` stands for the version number.

| System | Archive | After unpacking |
| --- | --- | --- |
| Linux x64 | `calculon_X.Y.Z_linux_x64.tar.gz` | Run `./calculon` |
| Windows x64 | `calculon_X.Y.Z_windows_x64.zip` | Open `calculon.exe` |
| macOS, Apple silicon | `calculon_X.Y.Z_macos_arm64.zip` | Drag `Calculon.app` to Applications |
| macOS, Intel | `calculon_X.Y.Z_macos_x64.zip` | Drag `Calculon.app` to Applications |

<details>
<summary>Verify a download</summary>

Save `SHA256SUMS` and `SHA256SUMS.asc` from the same release beside the
archive. With the signing key in your GnuPG keyring, run this command in
that directory using GNU `sha256sum`.

```sh
gpg --verify SHA256SUMS.asc SHA256SUMS && sha256sum --ignore-missing -c SHA256SUMS
```

</details>

Unpack the whole archive. On Linux and Windows, keep `_internal` beside the executable.

Windows SmartScreen may warn you because the executable has no publisher signature.
If you trust the download, click **More info**, then **Run anyway**.
If Windows Security blocks saving in Documents, choose a different sheets
directory or allow Calculon through Controlled folder access.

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

## Sheets

Calculon saves each sheet as a `.txt` file as you type. On first launch, it
suggests `~/Documents/Calculon`. You can change the directory in Settings.

Include hidden files and directories when you sync or back up your sheets.
Calculon stores each unsaved note as a separate `.txt` file in `.notes/`.
It keeps pins and sort order in `.calculon.json` and deleted sheets in `.trash/`.

If another program changes a sheet or an external file while you edit it,
choose **Save a copy** to keep both versions. You can also reload the file
to discard your edits or overwrite the file with your changes.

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

### Test a build

After `make build`, run the executable's self-test and check the bundled
resources against the checkout.

```sh
uv run pytest tests/packaged --artifact dist/calculon/calculon -n 0
```

Use a trusted, unpacked build. On Windows pass `dist/calculon/calculon.exe`.
On macOS pass `dist/Calculon.app/Contents/MacOS/calculon`. Add `--artifact`
to `uv run pytest tests` to include these checks alongside the source tests.

### How the app fits together

Start with [application.py](calculon/application.py). Each time you open a
sheets directory, it connects a new workspace to its sheet store and tab
session. The sidebar and the workspace share one creation service so that a
new note remembers the directory you selected.

| When you need to change | Start in |
| --- | --- |
| Widget layout, menus, shortcuts or file watches | [ui](calculon/ui) |
| How an edit, tab switch or background result changes the window's state | [controllers](calculon/controllers) |
| Saving, recovering notes, calculating a sheet or retrying a rates request | [services](calculon/services) |
| File formats, atomic writes, settings, dictionaries or network requests | [repositories](calculon/repositories) |
| Expression syntax, arithmetic or formatting | [engine](calculon/engine) |

For example, when you save a sheet, `WorkspaceController` tracks which
version you saw in the conflict notice. `FileSyncService` compares the
editor text with the file. The repository checks the disk text again just
before replacing the file. You can test that whole path without starting
Qt in [test_workspace_controller.py](tests/test_workspace_controller.py).

To compare calculation results against local `HEAD` with the same clock
and rates, run `uv --no-cache run --offline --no-sync python -m scripts.compare_sheets`.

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
