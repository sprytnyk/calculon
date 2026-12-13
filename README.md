# Calculon

[![Latest release](https://img.shields.io/github/v/release/sprytnyk/calculon?label=release)](https://github.com/sprytnyk/calculon/releases/latest)
[![Platforms: Linux, Windows, and macOS](https://img.shields.io/badge/platform-Linux%2C_Windows%2C_macOS-blue)](#install)
[![License: MIT](https://img.shields.io/badge/license-MIT-blue)](LICENSE)
![Made in Ukraine](https://img.shields.io/badge/made_in-Ukraine-ffd700.svg?labelColor=0057b7)
[![Linux test coverage](https://codecov.io/gh/sprytnyk/calculon/branch/main/graph/badge.svg)](https://codecov.io/gh/sprytnyk/calculon)
![AI-assisted](https://img.shields.io/badge/AI-assisted-orange)

A notepad that calculates as you type. Write lines with money, units and dates, and see
the answers beside each line. Try `$19 for breakfast + $22 for the Uber` to get `$41.00`.
Most sheets that use [Soulver's syntax](https://documentation.soulver.app/) work in Calculon too.

<picture>
  <source media="(prefers-color-scheme: light)" srcset="docs/demo-light.gif">
  <img src="docs/demo.gif" alt="A trip budget in Calculon with answers beside each line, shown in Glacier and Ember">
</picture>

## Features

- Mix words and maths in a line. Try `20% off $80`, `10 km in miles` or `today + 3 weeks`.
- Reuse earlier answers and name subtotals. Write `housing =` on its own to give the
  subtotal above it a name.
- The bottom bar adds results from the whole sheet, including subtotals. It adds
  money if there is any. Otherwise, it adds results with the most common kind of
  unit, or plain numbers if there are no units.
- Start a list item with `1.`, `1)` or `•`. Calculon skips the list marker. It also reads
  line references from Soulver exports, such as `[$1 000,00](line2)`.
- The results pane shortens large answers, for example to `$386.8M`. Click an answer
  to copy the full number and return to where you left off in the sheet.
- Start a trip with `@from` and add a duration for each stay or leg to see when it ends.
  Use `@to` to see how much time is left before a date. These commands are specific to
  Calculon. Soulver sets the trip's start and end in its interface.
- Convert about 160 currencies with daily exchange rates.
- Write in English or Ukrainian. The app menus and messages are available in both languages.
- Organise sheets in directories, pin the ones you use often, and restore deleted sheets
  from Trash.
- Sheets save as you type. Press <kbd>Ctrl</kbd>+<kbd>S</kbd>
  (<kbd>Cmd</kbd>+<kbd>S</kbd> on macOS) to save immediately. In Vim mode, use `:w` to
  save, `:q` to quit or `:wq` to save and quit.
  If the file on disk and your open sheet both change, choose **Reload from disk**,
  **Save a copy**, or **Overwrite file**.
- Choose Glacier or Ember, then choose light mode, dark mode or the system setting.
  Glacier is the default.
- Use Focus Mode in the View menu to hide the sidebar, menu bar and rates date.
  The macOS menu bar remains at the top of the screen. The View menu also has
  Always on Top.
- Use Plain Mode in the View menu to pause calculations, hide answers and formula
  highlighting, and turn off autocomplete. With spell check on, Calculon checks formulas as
  text. Press <kbd>Ctrl</kbd>+<kbd>Shift</kbd>+<kbd>P</kbd> to switch modes, or
  <kbd>Cmd</kbd>+<kbd>Shift</kbd>+<kbd>P</kbd> on macOS. Turn Plain Mode off to calculate
  the sheet again.
- Turn on Vim mode in Settings to use Normal, Insert and Visual modes. Calculon uses
  [side-vim](https://github.com/sprytnyk/side-vim).

> [!TIP]
> Open the Help sheet in the sidebar for worked examples. Choose Keyboard Shortcuts in the
> Help menu to see the keys, including Vim shortcuts when the mode is on.

| Action | Windows / Linux | macOS |
| --- | --- | --- |
| Open the help sheet | <kbd>F1</kbd> | <kbd>Cmd</kbd>+<kbd>Shift</kbd>+<kbd>H</kbd> |
| Open keyboard shortcuts | <kbd>Shift</kbd>+<kbd>F1</kbd> | <kbd>Cmd</kbd>+<kbd>Shift</kbd>+<kbd>K</kbd> |

## Calculon, Soulver and Numara

Numara uses Math.js with a smaller set of plain-English phrases. Some lines in a
Calculon sheet need rewriting when pasted into Numara.

|                       | Calculon                                     | Soulver 4                             | Numara                                             |
| --------------------- | -------------------------------------------- | ------------------------------------- | -------------------------------------------------- |
| Words in calculations | `$19 for breakfast + $22 for the Uber`       | Same syntax                           | Use a label, as in `Breakfast and Uber: $19 + $22` |
| Named subtotals       | Type `housing =` on its own line             | Type `housing =` on a subtotal line   | Type `housing = subtotal`                          |
| Trip planning         | Type `@from` and `@to` around your itinerary | Set trip dates in the app             | Date arithmetic                                    |
| Function plots        | No                                           | No                                    | Interactive plots with SVG export                  |
| Platforms             | Linux, Windows, macOS                        | macOS, iPhone, iPad                   | Linux, Windows, macOS, web                         |
| Price                 | Free                                         | $59 once, 60-day free trial           | Free                                               |
| Licence               | MIT, open source                             | Proprietary                           | MIT, open source                                   |
| Languages             | English, Ukrainian, in sheets and menus      | 9, in sheets too, mixed with English  | English in menus and calculation keywords          |
| Variables             | Any letters, as in `оренда = 2400`           | Words and phrases, letters not stated | Unicode letters, as in `ücret = 2400`              |
| Currencies            | About 160, daily rates                       | 190, stocks with a paid data plan     | Frankfurter rates, adjustable update interval      |
| Sync                  | Plain files, any tool                        | iCloud                                | Local directory with `.num` files on desktop       |
| CLI                   | No                                           | Yes                                   | No                                                 |

Prices and features are from [soulver.app](https://soulver.app), the
[Soulver docs](https://documentation.soulver.app/documentation/getting-started), the
[SoulverCore README](https://github.com/soulverteam/SoulverCore), the
[Numara repository](https://github.com/bornova/numara-calculator) and the
[Numara feature guide](https://github.com/bornova/numara-calculator/wiki/Features) in November 2026.

## Numbers, dates and times

The default number format is `1,234.56`. The format you choose in Settings applies
to both input and answers, regardless of the interface language.

You can group digits in threes or leave them ungrouped. Formats that use spaces
accept ordinary and non-breaking spaces. You can omit the leading zero in a decimal,
as in `.5` or `,5`.
Use semicolons between list items and function arguments, as in `total of 10; 20; 30`
and `round(1234; 2)`.

`0x41 as char` and `65 as char` both show `A`. Calculon still uses 65 in calculations.
For whitespace and other non-printing characters, Calculon shows the Unicode code.
For example, `10 as char` shows `U+000A` for a newline.

`0x74657374696E67 as text` reads UTF-8 bytes and shows `testing`. To get the hex bytes
back, type `"testing" as hex`. Single quotes work too. For example, `'c' as hex` shows
`0x63`. When you decode text, control characters appear as escapes like `\n`.

Write numeric dates as `YYYY-MM-DD`, including in ranges such as
`2026-11-18 to 2026-11-20`. Add a time after a space, as in `2026-11-18 15:00`.
If a calculation looks like a date, put spaces around its operators, as in `18 / 11 / 2026`.
You can write `18 Jan 2026` or `January 18, 2026`. Leave out the year to use the current year.
Calculon shows times in 24-hour format by default. Choose 12-hour display in Settings.

Hover over a red underline or a red `!` in the results pane to see the warning.
In Vim Normal mode, press <kbd>K</kbd> to show or hide the warning at the cursor.

> [!IMPORTANT]
> Changing the number format recalculates the open sheet and keeps its text intact.
> In older sheets, you may need to update numbers, replace commas between arguments
> or list items with semicolons, and rewrite dates in formats such as `18/11/2026`.

## Install

Download the archive for your system from [Releases](https://github.com/sprytnyk/calculon/releases)
and unpack it. Calculon runs on Linux and Windows x64 and on Intel and Apple Silicon Macs.

- **Linux.** Run `./calculon`.
- **Windows.** Run `calculon.exe`.
- **macOS.** Pick `macos_arm64` for Apple Silicon or `macos_x64` for Intel, and drag
  `Calculon.app` into Applications.

If the archive has an `_internal` directory, keep it beside the executable.

> [!WARNING]
> The builds aren't code-signed or notarized, so the first start takes an extra step.
>
> - **Windows.** SmartScreen may ask you to confirm. Click More info, then Run anyway.
> - **macOS.** macOS blocks the app. Try to open it, then go to System Settings, open
>   Privacy & Security and click Open Anyway. Or run
>   `xattr -dr com.apple.quarantine /Applications/Calculon.app`.

> [!TIP]
> Use the signed checksums to verify the download.
>
> ```bash
> gpg --verify SHA256SUMS.asc SHA256SUMS && sha256sum --ignore-missing -c SHA256SUMS
> ```

## Sheets

On first start, Calculon asks where to keep your sheets and suggests
`~/Documents/Calculon`. Each sheet is a plain `.txt` file in that directory. You can pick
another directory later in Settings.

The sidebar shows directories on disk. Use your usual tools to sync,
search or back up your sheets. Calculon keeps pins and the custom sort order in
`.calculon.json` and moves deleted items to `.trash/`. It skips links and Windows
junctions such as `My Music` in Documents.

Calculon creates the directory if needed and writes a test file. If that fails, it asks
you to choose another directory. On Windows, Controlled folder access can block the
test. Allow Calculon in Windows Security or choose a directory outside Documents.

> [!WARNING]
> If Calculon can't save, it keeps your edits open. Save them before closing the window,
> switching sheets or changing the sheets directory. On Windows, Calculon retries brief
> file-access errors before reporting them.

If the file changed on disk while you were editing, choose Save a copy. Calculon saves
your edits to a new sheet in the same directory and opens it.

## Exchange rates

Calculon downloads rates once a day from [open.er-api.com](https://open.er-api.com).
If that fails, it tries [Frankfurter](https://frankfurter.dev) for European Central Bank
rates. When you're offline, Calculon uses the last rates it saved or the rates that came
with the app on first launch.
If a sheet total needs a rate Calculon doesn't have, the status bar names the currency.

To use another source, enter its URL on the Exchange Rates page in Settings. The URL
must return JSON in this format.

```json
{"base": "USD", "rates": {"EUR": 0.92, "UAH": 41.3, "GBP": 0.79}}
```

- Set `base` or `base_code` to the currency the rates use as their base. Calculon defaults to USD.
- In `rates`, give the amount of each currency that one unit of the base currency buys.
- Write currency codes as three ASCII letters, such as `EUR`. Calculon rejects a reply
  with any other code.
- To show when rates last changed, include `time_last_update_unix` in seconds or `date`
  in `YYYY-MM-DD` format. Calculon rejects a reply with a timestamp it can't read, so
  fix it or leave it out.
- Calculon follows a redirect only if it keeps the same protocol, host and port. A
  redirect from `http://` to `https://` fails, so enter the final URL.
- The reply must be 2 MB or less and arrive within 15 seconds.

You can use the URL of your own Frankfurter server.

> [!NOTE]
> Calculon goes online to get rates. When you open About, it checks GitHub for a new
> version.

## Spell check

Choose Check Spelling in the View menu or turn it on in Settings. Calculon draws a wavy line
under misspelled words. Right-click one for suggestions, Add to Dictionary or Ignore.
It skips numbers, units, currencies and variable names, and checks only the words
around them. Words you add go to `words.txt` in Calculon's settings directory, one per
line: `~/.config/sprytnyk.dev/Calculon` on Linux,
`~/Library/Application Support/sprytnyk.dev/Calculon` on macOS and
`%AppData%\sprytnyk.dev\Calculon` on Windows. If you used an older Calculon, it keeps
using your old files. On Linux, `words.txt` stays in `~/.local/share/sprytnyk.dev/Calculon`.

Calculon uses Hunspell on Linux and macOS and the built-in spell checker on Windows.
It uses your system's dictionaries for English and Ukrainian.

In Settings, open **Spell Check** and choose an **English spelling** dictionary
for all your sheets. Calculon looks for US, UK, Canadian, Australian and generic
English dictionaries. **Automatic** uses the first match. Windows tries them in
that order. Hunspell does the same in each directory, starting with `$DICPATH`.

If spell check is on and your saved dictionary is missing, Calculon tells you which
dictionary it uses instead or says that English spell check is off. Calculon keeps
your choice and uses it again when the dictionary returns.

**Linux.** On Debian and Ubuntu:

```bash
sudo apt install libhunspell-1.7-0 hunspell-en-us hunspell-uk
```

Use `hunspell-en-gb` for UK English, `hunspell-en-ca` for Canadian English or
`hunspell-en-au` for Australian English. Install several to switch between them in Settings.

Other Linux distributions may use different package names. Calculon looks for
dictionaries in `/usr/share/hunspell`, `/usr/share/myspell`, `~/.local/share/hunspell`
and any directory in `$DICPATH`.

**macOS.** Install Hunspell with [Homebrew](https://brew.sh):

```bash
brew install hunspell
```

Or install it with [MacPorts](https://www.macports.org):

```bash
sudo port install hunspell
```

Then put the dictionaries in `~/Library/Spelling`:

```bash
mkdir -p ~/Library/Spelling && cd ~/Library/Spelling
base=https://raw.githubusercontent.com/LibreOffice/dictionaries/master
curl -LO $base/en/en_US.aff -LO $base/en/en_US.dic
curl -LO $base/uk_UA/uk_UA.aff -LO $base/uk_UA/uk_UA.dic
```

For UK English, also in `~/Library/Spelling`:

```bash
curl -LO "$base/en/en_GB.aff" -LO "$base/en/en_GB.dic"
```

Use `en_CA` or `en_AU` in the download command for Canadian or Australian English.

**Windows.** Open **Language & region** under **Time & language** in Windows Settings.
Add the language and install **Basic typing**. Calculon lists the English variants
that Windows can check.

> [!TIP]
> Reopen Settings after installing dictionaries to see the available choices.
> `calculon --self-test` also lists the English spelling options it finds.

## Develop

Calculon uses PySide6. Install [uv](https://docs.astral.sh/uv/) to set up the project.
It reads the Python version from `.python-version`.

```bash
uv sync                 # install dependencies
uvx pre-commit install  # ruff and file checks before each commit
make run                # start the app
make check              # ruff and pytest
make build              # build a test package in dist/
make clean              # remove build outputs and local caches
make icons              # remake assets/icon.png, .ico and .icns from icon-source.png
make site               # remake the website's example sheets and colours in docs/
make docs               # serve the website from docs/ at http://127.0.0.1:8000
make gif                # remake the dark and light demos and screenshots (needs ffmpeg)
```

`make clean` deletes `build/` and `dist/`, including any release archives in `dist/`.

Pytest runs with up to eight workers. Use `uv run pytest -n 0` to run in one process.

To check a Linux build, run `dist/calculon/calculon --self-test`. On Windows, run
`dist/calculon/calculon.exe --self-test`. On macOS, run
`dist/Calculon.app/Contents/MacOS/calculon --self-test`. The self-test runs the help sheet
examples to check unit data, time zones and exchange rates. It also checks the fonts,
icons, Qt translations and any installed spell checker.

The calculator engine is in `calculon/engine/` and runs without Qt.

On each push to `main`, GitHub Actions runs the Linux test suite and updates the
coverage badge. The test log lists the 15 slowest setup, test or cleanup steps.

GitHub Pages serves the website from `docs/` on `main`. The engine generates the website's
example answers. The site test checks that those answers are up to date.

## Release

Pushing a `vX.Y.Z` tag starts the *Release builds* workflow. It runs the checks and builds
Linux x64 and Windows x64 binaries and `Calculon.app` for macOS x64 and arm64. The macOS
job installs Hunspell and checks that both dictionaries work. The Windows job tests the
built-in spell checker.

The workflow takes the version from the tag and uploads the builds with `SHA256SUMS`.
See the `release` skill in `.claude/skills/release/` for signing the tag and checksums,
writing release notes and publishing a release on GitHub.

## License

Calculon's code uses the MIT license. Fira Code uses the SIL Open Font License in
`assets/fonts/OFL.txt`. The menu and sidebar use [Phosphor Icons](https://phosphoricons.com)
under the MIT license in `assets/icons/LICENSE.txt`.

> [!IMPORTANT]
> The app icon uses the *Futurama Calculon* vector logo from seeklogo.com. It comes with
> no license grant. See `assets/ICON-LICENSE.txt` for the credit to Matt Groening and Comedy
> Central. For anything beyond personal use, use the MIT-licensed robot in
> `assets/robot-icon.svg`.
