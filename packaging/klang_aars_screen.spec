# -*- mode: python ; coding: utf-8 -*-
# PyInstaller spec of the installed app, for the system it is run on (PyInstaller cannot build for another one):
#   Windows  dist/klang-aars-screen/ with two exes: KLang aaRS Screen.exe (the app's window, no console) and klang-aars-screen.exe (console: commands, scripts)   packaging/build.ps1
#   macOS    dist/KLang aaRS Screen.app (the window program, and beside it in Contents/MacOS the console program klang-aars-screen)                                   packaging/build-macos.sh
#   Linux    dist/klang-aars-screen/ with the one program klang-aars-screen (a terminal is its console)                                                              packaging/build-linux.sh
# The big optional packages (torch, Boltz, ESM, PLIP, UMAP ...) are left out on purpose: the tasks that need them say so on the admin page (AdminTask.requires). See packaging/README.md.
import os
import sys
from pathlib import Path

from PyInstaller.utils.hooks import collect_data_files, collect_submodules

ROOT = Path(SPECPATH).parent
sys.path.insert(0, str(ROOT))
from core.version import APP_NAME, __version__  # noqa: E402

BUNDLE_ID = "ch.ethz.klang.aarsscreen"  # the macOS bundle identifier

SKIP_DIRS = {"__pycache__", ".pytest_cache"}
ICON = str(ROOT / "packaging" / ("icon.icns" if sys.platform == "darwin" else "icon.ico"))  # made by packaging/make_icon.py (Linux takes the icon from the desktop entry)


def tree(folder: Path, target: str, suffixes: tuple[str, ...] | None = None):
    """(source, destination folder) pairs for the files below `folder`, without caches (and only `suffixes` when given)."""
    found = []
    for path in sorted(folder.rglob("*")):
        if path.is_file() and not (set(path.relative_to(folder).parts) & SKIP_DIRS) and (suffixes is None or path.suffix in suffixes):
            found.append((str(path), str(Path(target) / path.relative_to(folder).parent)))
    return found


datas = [
    *tree(ROOT / "frontend" / "dist", "frontend/dist"),  # the built SolidJS app
    *tree(ROOT / "migrations", "migrations"),  # alembic reads these as files, not as imports
    *tree(ROOT / "cluster", "cluster", (".py", ".sh", ".sbatch", ".txt")),  # the runner files that are copied next to the job folders
    *tree(ROOT / "scripts", "scripts", (".py",)),  # the admin tasks: run by `klang-aars-screen run-script`
    (str(ROOT / "alembic.ini"), "."),
]
datas += collect_data_files("rdkit")
datas += collect_data_files("reportlab")

hiddenimports = [
    *collect_submodules("core"),
    *collect_submodules("app"),
    *collect_submodules("uvicorn"),
    *collect_submodules("alembic"),
    "sqlalchemy.dialects.sqlite",
    "multipart",
    "email.mime.multipart",
]

# not in the installed app (optional extras of pyproject.toml); the code that uses them imports them where they are needed and the admin page marks those tasks unavailable
excludes = [
    "torch", "torchvision", "torchaudio", "boltz", "esm", "transformers", "accelerate", "huggingface_hub", "tokenizers", "safetensors",
    "plip", "openbabel", "posebusters", "Bio", "umap", "numba", "llvmlite", "pynndescent", "tensorflow",
    "matplotlib", "pandas", "IPython", "jupyter", "notebook", "tkinter", "pytest", "setuptools", "pip", "wheel",
]

a = Analysis(
    [str(ROOT / "klang_aars_screen.py")],
    pathex=[str(ROOT)],
    binaries=[],
    datas=datas,
    hiddenimports=hiddenimports,
    hookspath=[],
    runtime_hooks=[],
    excludes=excludes,
    noarchive=False,
)
pyz = PYZ(a.pure)
FLAGS = dict(debug=False, bootloader_ignore_signals=False, strip=False, upx=False)
if sys.platform == "win32":
    # two programs from one code base: the console one (commands, scripts, the admin worker: its window is the log) and the app's window (no console window)
    exe_cli = EXE(pyz, a.scripts, [], exclude_binaries=True, name="klang-aars-screen", console=True, icon=ICON, **FLAGS)
    exe_app = EXE(pyz, a.scripts, [], exclude_binaries=True, name="KLang aaRS Screen", console=False, icon=ICON, **FLAGS)
    coll = COLLECT(exe_cli, exe_app, a.binaries, a.datas, strip=False, upx=False, name="klang-aars-screen")
elif sys.platform == "darwin":
    # CODESIGN_IDENTITY ("Developer ID Application: ..."): sign with the hardened runtime (packaging/build-macos.sh notarizes); without it the build is ad-hoc signed, which is enough to run it
    identity = os.environ.get("CODESIGN_IDENTITY") or None
    signing = dict(codesign_identity=identity, entitlements_file=str(ROOT / "packaging" / "entitlements.plist") if identity else None)
    exe_app = EXE(pyz, a.scripts, [], exclude_binaries=True, name=APP_NAME, console=False, icon=ICON, **signing, **FLAGS)  # the program of the .app: the window
    exe_cli = EXE(pyz, a.scripts, [], exclude_binaries=True, name="klang-aars-screen", console=True, **signing, **FLAGS)  # beside it: what runs the admin tasks and the commands
    coll = COLLECT(exe_app, exe_cli, a.binaries, a.datas, strip=False, upx=False, name=APP_NAME)
    app = BUNDLE(
        coll,
        name=APP_NAME + ".app",
        icon=ICON,
        bundle_identifier=BUNDLE_ID,
        info_plist={
            "CFBundleName": APP_NAME,
            "CFBundleDisplayName": APP_NAME,
            "CFBundleShortVersionString": __version__,
            "CFBundleVersion": __version__,
            "LSMinimumSystemVersion": "11.0",
            "LSApplicationCategoryType": "public.app-category.education",
            "NSHighResolutionCapable": True,
            # the app shows http://localhost:<port>: the web view refuses plain http unless local networking is allowed
            "NSAppTransportSecurity": {"NSAllowsLocalNetworking": True},
            "NSHumanReadableCopyright": "KLang lab",
        },
    )
else:
    exe = EXE(pyz, a.scripts, [], exclude_binaries=True, name="klang-aars-screen", console=True, **FLAGS)
    coll = COLLECT(exe, a.binaries, a.datas, strip=False, upx=False, name="klang-aars-screen")
