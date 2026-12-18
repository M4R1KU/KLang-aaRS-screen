# Packaging: the installed app (Windows, macOS, Linux)

The app can be installed like any other program: a setup wizard puts it in `%LOCALAPPDATA%\Programs\KLang aaRS Screen` (no administrator needed) and adds a Start-menu entry.
**KLang aaRS Screen** then opens in a window of its own (no browser tab, no console window). Nothing else has to be installed (no Python, no Node).

**The window (Windows)** is Microsoft Edge WebView2 (the Chromium that Edge uses), shown through pywebview. It is part of Windows 11 and of current Windows 10; where it is missing the setup downloads
Microsoft's small bootstrapper and runs it (needs a network once). The runtime is deliberately *not* inside the installer: a copy of Chromium would add 150-250 MB and would not get Microsoft's security
updates. If that is wanted anyway (a computer without network, say), pywebview can use a "fixed version" runtime from a folder (`webview.settings["WEBVIEW2_RUNTIME_PATH"]`) that the installer would carry.

**The icon** (a microplate with GFP-lit wells) is drawn by `packaging/make_icon.py` into `icon.ico` (the exes, the installer, the shortcuts), `icon.png` and
`frontend/public/favicon.png` (the browser tab); the files are committed, run the script only to change the picture.

PyInstaller cannot build for another system: each package is built on its own system. The code is the same on all three (one spec, `klang_aars_screen.spec`, with a branch per system):

| | Build on | Script | Result | The window |
|---|---|---|---|---|
| Windows | Windows | `build.ps1` | `KLang-aaRS-Screen-setup-<version>.exe` (Inno Setup) | Edge WebView2 |
| macOS | a Mac (Apple Silicon makes the arm64 app, Intel the x86_64 one) | `build-macos.sh` | `KLang aaRS Screen.app` in `KLang-aaRS-Screen-<version>-<arch>.dmg` | WKWebView (part of macOS) |
| Linux | Linux, ideally the oldest system you want to support (the app needs a glibc at least as new as the build machine's) | `build-linux.sh` | `KLang-aaRS-Screen-<version>-linux-<arch>.tar.gz` with `install.sh` | your browser (a terminal is the log) |

Everything below is about Windows unless a macOS or Linux heading says otherwise.

## macOS

`packaging/build-macos.sh` (needs `uv`, Node; a Mac) freezes the app into `KLang aaRS Screen.app` and wraps it in a `.dmg` (drag the app to Applications). The app opens in its own window (WKWebView, which is part of
macOS, so there is nothing to install); like on Windows, closing the window stops the server, the log is `logs/klang-aars-screen.log` in the user folder, and questions and errors are dialogs (`osascript`).
The console program `klang-aars-screen` sits beside the app's own program in `Contents/MacOS` (`core/commands.py: console_program`) and runs the admin tasks and the commands:
`"/Applications/KLang aaRS Screen.app/Contents/MacOS/klang-aars-screen" upgrade-db`. The settings folder is `~/Library/Application Support/KLang aaRS Screen`.

- **Not signed**: the app is ad-hoc signed (needed for Apple Silicon to run it at all), which Gatekeeper does not accept for a downloaded app: the first time, right-click the app, Open, Open (or *System Settings, Privacy & Security, Open Anyway*;
  `xattr -dr com.apple.quarantine "/Applications/KLang aaRS Screen.app"` does it from a terminal). To remove that, sign and notarize with an Apple Developer account (about 100 USD a year):
  `CODESIGN_IDENTITY="Developer ID Application: Name (TEAMID)" NOTARY_PROFILE=<profile of xcrun notarytool store-credentials> packaging/build-macos.sh` signs with the hardened runtime
  (`entitlements.plist`), notarizes the `.dmg` and staples the ticket.
- **One build per processor type**: arm64 (Apple Silicon) and x86_64 (Intel) are built on a Mac of each kind (the file name says which).
- **Not tried yet**: this was written on a Windows computer. The shell script is syntax-checked and the pieces that do not need a Mac are tested (`tests/test_packaging.py`), but the first real build on a Mac may need small fixes
  (the `Info.plist` keys, what `BUNDLE` does with two programs, the signing flags). The web view needs `NSAllowsLocalNetworking` (set) because the app is `http://localhost:<port>`.

## Linux

`packaging/build-linux.sh` (needs `uv`, Node; Linux) makes a `.tar.gz`: unpack it and run `./install.sh` for a per-user install (no root: the program in `~/.local/opt/klang-aars-screen`, the command `klang-aars-screen` in
`~/.local/bin`, an entry in the application menu); `./install.sh --uninstall` removes it and leaves the settings and data. The app is one program and opens in your default browser (no window library is bundled: WebKitGTK
and PyGObject are system packages that do not freeze well). The menu entry starts it in a terminal, which is the log: closing the terminal stops the app. Questions and errors are `zenity` / `kdialog` boxes if
present, else the terminal. The settings folder is `~/.local/share/KLang aaRS Screen`. Tested on Ubuntu 24.04 (WSL): install, the server, an admin task run through the installed program, the browser fallback and the uninstall.

## What is in it, and what is not

The installed app is the whole web app: the catalogue, plates, plate-reader upload and analysis, dashboard and analysis pages, atlas (PCA and t-SNE), reports, the
Boltz job creator, the result import, and the admin tasks that need nothing big. Its Python and libraries are frozen with PyInstaller (`klang_aars_screen.spec`).

Left out, because they are several GB and only some tasks need them (the optional extras of `pyproject.toml`):

| extra | packages | what needs them |
|---|---|---|
| `boltz` | boltz, torch | the MSA cache task (`scripts/cache_msas.py`); the job creator checks the atom order of a ligand with Boltz's own `standardize` when it can (without it that note is left out) |
| `metrics` | plip, posebusters, biopython (and Open Babel) | the structure metrics task (`scripts/compute_boltz_metrics.py`) |
| `esmc` | torch, esm, transformers, accelerate, huggingface-hub | the ESMC embeddings task (needs a GPU as well) |
| `umap` | umap-learn | the UMAP projection of the atlas |

A task that needs a missing package is shown as "not available" on the admin page with the reason (`AdminTask.requires`), and the atlas does not offer UMAP. Those tasks are run
from a developer install (`uv sync` installs everything), on the computer that has the GPU. The results (embeddings, metrics, MSAs) go to the shared data folder like always, so
everybody who uses it sees them.

## Where things live (as in the developer install)

- `config.json` (name, initials, data folder, user folder): always in `%LOCALAPPDATA%\KLang aaRS Screen`. The first start asks for them.
- The **data folder** is the shared one (database `klang_aaRS_screen.db`, structures, MSAs ...): the setup page asks for the folder that holds the database; the installer does not
  contain one. Without any data folder setting the installed app would use `data\` next to `config.json`.
- The **user folder** (job folders for the cluster, backups, model weights): next to `config.json` unless chosen otherwise in Settings.
- The installer and the uninstaller never touch these. Uninstalling removes only the program.

## Starting, and the database schema

`KLang aaRS Screen.exe` runs the server in itself and shows the app in its window; closing the window stops the server. Its log is `logs\klang-aars-screen.log` in the user folder (it has no console), and a question
(the database needs an upgrade) or an error is a message box. Each start takes its own port from 8000 up. `klang-aars-screen.exe` beside it is the same program with a console, for the commands below
and for the programs the app starts itself (the admin tasks). Command line:

```
klang-aars-screen.exe [app] [--port 8000]                          the app in its window (what the Start-menu entry does)
klang-aars-screen.exe serve [--port 8000] [--host 127.0.0.1] [--no-browser]   only the server; opens the default browser
klang-aars-screen.exe upgrade-db [--yes]
klang-aars-screen.exe run-script scripts\<name>.py [arguments]     what the admin page does
klang-aars-screen.exe --version
```

**The database schema.** The database is shared, and each version of the app needs a schema (Alembic revision). At every start the app compares them:

- the database is **behind** (a newer version of the app than the one that last used it): the app says so and asks (a message box, or in the console), whether to back the database up
  (into `backups\` of the user folder) and upgrade it. After the upgrade everybody who uses that database needs this version or a newer one: **update everyone together**.
  Without a terminal it stops and tells you to run `klang-aars-screen.exe upgrade-db`.
- the database is **too old** (from before the migrations were squashed into the baseline `d4a1e7b3c952`): this version cannot upgrade it; it says which revision to bring it to and that the version of the app from before the squash does that (Git history of `migrations/versions/`).
- the database is **ahead** (a newer version of the app upgraded it): the app refuses to start, because an older version could damage it. Install the newer version.

## Building

Needs: `uv` (the dependencies), Node (the frontend) and, for the installer, [Inno Setup 6](https://jrsoftware.org/isinfo.php) (`winget install JRSoftware.InnoSetup`).

```powershell
packaging\build.ps1            # frontend, the frozen app, and the installer if Inno Setup is installed
packaging\build.ps1 -SkipFrontend -SkipInstaller   # only freeze again
```

Results: `build\dist\klang-aars-screen\` (the app as a folder: it runs from anywhere, so it can also be copied or zipped; `KLang aaRS Screen.exe` is the app) and `build\installer\KLang-aaRS-Screen-setup-<version>.exe`.
`build\` is not in Git. The version is `core/version.py` (the same as `pyproject.toml`; `tests/test_packaging.py` checks that); change both for a release.

The installer is not code-signed, so Windows SmartScreen shows "unknown publisher" the first time: "More info" then "Run anyway". A signing certificate would take that away.

## How it works

- Names: the product is "KLang aaRS Screen" (`core/version.py: APP_NAME`: window title, installer, Start menu, and the settings folder `%LOCALAPPDATA%\KLang aaRS Screen`; a folder of the old name `aaRS-explorer` is renamed to it on first use, so nobody loses their settings). The programs are `klang-aars-screen.exe` (console) and `KLang aaRS Screen.exe` (the window), in the folder `klang-aars-screen`.
- `klang_aars_screen.py` is the program (PyInstaller's entry point; the spec makes two exes of it: the window one without a console, the console one). The installed app has no Python to start, so the programs the app starts by itself (the admin tasks and their worker) are
  the same exe with `run-script` / `admin-worker` (`core/commands.py`; from a checkout they are `python scripts\x.py` and `python -m core.admin.worker` as before).
- `core/paths.py`: when frozen, `PROJECT_ROOT` is the folder PyInstaller unpacks the resources to (`frontend\dist`, `migrations`, `cluster`, `scripts`, `alembic.ini`).
- `core/migrations.py`: the schema check, the backup and the upgrade.
- `tests/test_packaging.py` checks the paths of a frozen app (simulated), the launcher, the schema check and that no module of `core/` or `app/` imports a package the spec leaves out at
  module level (inside a function is fine). The frozen build itself is checked by hand with `build.ps1` (its smoke test starts the exe).
