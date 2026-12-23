"""Build temporary copies with startup probes and time how long until answers first appear."""

import os
import selectors
import shutil
import subprocess
import sys
import time
from pathlib import Path

PHASES = (
    "Launch to painted answers",
    "PyInstaller and embedded Python startup",
    "Python runtime hooks and imports",
    "PyInstaller runtime hooks",
    "Qt binding imports in the entry point",
    "QApplication initialization",
    "Calculon setup through show()",
    "Directory selection and checks",
    "Main window construction and evaluation",
    "Of which Pint initialization",
    "Pint import",
    "From show() to painted answers",
)
BOOT_PHASES = ("Native bootloader (diagnostic)", "Embedded Python startup (diagnostic)")
SOURCE_SUFFIXES = {".py", ".txt", ".spec", ".svg", ".ttf", ".png", ".ico", ".icns", ".json"}


def copy_packaged_sources(root: Path, target: Path) -> None:
    names = subprocess.check_output(
        [
            "git",
            "ls-files",
            "-z",
            "--cached",
            "--others",
            "--exclude-standard",
            "--",
            "calculon.spec",
            "calculon",
            "assets",
        ],
        cwd=root,
    )
    for name in os.fsdecode(names).split("\0"):
        path = root / name
        if path.suffix not in SOURCE_SUFFIXES:
            continue
        if path.is_file() and not path.is_symlink() and not path.name.startswith("."):
            dest = target / name
            dest.parent.mkdir(parents=True, exist_ok=True)
            shutil.copyfile(path, dest)


def add_probes(
    path: Path, replacements: dict[str, str], *, after: str = "", before: str = ""
) -> None:
    """Put the markers at the same places in both revisions. Raise ValueError if one is missing."""
    source = path.read_text(encoding="utf-8")
    prefix, separator, body = source.partition(after) if after else ("", "", source)
    if after and not separator:
        raise ValueError(f"Startup probe could not find {after!r} in {path}")
    body, end, suffix = body.partition(before) if before else (body, "", "")
    if before and not end:
        raise ValueError(f"Startup probe could not find {before!r} in {path}")
    for original, updated in replacements.items():
        if body.count(original) != 1:
            raise ValueError(f"Startup probe needs one occurrence of {original!r} in {path}")
        body = body.replace(original, updated)
    path.write_text(prefix + separator + body + end + suffix, encoding="utf-8")


def instrument(source: Path) -> None:
    # Apply the same instrumentation to the scratch copies, including older revisions.
    shutil.copyfile(Path(__file__).with_name("startup_probe.py"), source / "startup_trace.py")
    (source / "startup_hook.py").write_text(
        'from startup_trace import mark\nmark("runtime_hooks")\n', encoding="utf-8"
    )
    add_probes(
        source / "calculon.spec",
        {
            "runtime_hooks=[],": 'runtime_hooks=["startup_hook.py"],',
            "coll = COLLECT(exe,": (
                'diagnostic_options = exe_options | dict(name="calculon-debug", debug=True)\n'
                "diagnostic = EXE(pyz, a.scripts, [], "
                "exclude_binaries=True, **diagnostic_options)\n"
                "coll = COLLECT(exe, diagnostic,"
            ),
        },
    )
    entry = source / "calculon" / "__main__.py"
    add_probes(
        entry, {"import sys\n": 'from startup_trace import mark\n\nmark("entry")\n\nimport sys\n'}
    )
    add_probes(
        entry,
        {
            "    from PySide6.QtCore import QCoreApplication": (
                '    mark("qt_imports_start")\n    from PySide6.QtCore import QCoreApplication'
            ),
            "    from PySide6.QtWidgets import QApplication\n": (
                '    from PySide6.QtWidgets import QApplication\n    mark("qt_imports_end")\n'
            ),
            '    QCoreApplication.setOrganizationName("sprytnyk.dev")': (
                '    mark("entry_imports_end")\n'
                '    QCoreApplication.setOrganizationName("sprytnyk.dev")'
            ),
            "    app = QApplication(sys.argv)": (
                '    mark("qt_start")\n    app = QApplication(sys.argv)\n    mark("qt_end")'
            ),
            "    from calculon.ui.directory_dialog import choose_sheets_directory": (
                '    mark("directory_import_start")\n'
                "    from calculon.ui.directory_dialog import choose_sheets_directory\n"
                '    mark("directory_import_end")'
            ),
            "    settings = choose_sheets_directory()": (
                "    from startup_trace import accept_directory\n"
                '    mark("directory_start")\n    accept_directory()\n'
                '    settings = choose_sheets_directory()\n    mark("directory_end")'
            ),
            "    from calculon.ui.main_window import MainWindow": (
                '    mark("window_imports_start")\n'
                "    from calculon.ui.main_window import MainWindow\n"
                '    mark("window_imports_end")'
            ),
            "    window = MainWindow(settings)": (
                '    mark("window_start")\n'
                "    window = MainWindow(settings)\n"
                '    mark("window_end")'
            ),
            "    window.show()": '    window.show()\n    mark("shown")',
        },
        after="def _run_gui() -> int:",
    )
    add_probes(
        source / "calculon" / "ui" / "editor.py",
        {
            "    def paintEvent(self, event) -> None:  # noqa: N802\n        ed = self.editor": (
                "    def paintEvent(self, event) -> None:  # noqa: N802\n"
                "        self._paint_results(event)\n"
                "        from startup_trace import record_answers\n"
                "        record_answers(self.editor)\n\n"
                "    def _paint_results(self, event) -> None:\n        ed = self.editor"
            )
        },
        after="class ResultsArea(QWidget):",
        before="class LineNumbers(QWidget):",
    )
    add_probes(
        source / "calculon" / "engine" / "units.py",
        {
            "    from ._unit_registry import registry": (
                '    from startup_trace import mark\n\n    mark("pint_start")\n'
                '    from ._unit_registry import registry\n    mark("pint_end")'
            )
        },
    )
    add_probes(
        source / "calculon" / "engine" / "_unit_registry.py",
        {
            "from pint import UnitRegistry": (
                'from startup_trace import mark\n\nmark("pint_import_start")\n'
                'from pint import UnitRegistry\nmark("pint_import_end")'
            )
        },
    )


def build(source: Path, scratch: Path) -> Path:
    instrument(source)
    env = {
        "PATH": os.environ.get("PATH", os.defpath),
        "XDG_CACHE_HOME": str(scratch / "cache"),
        "PYINSTALLER_CONFIG_DIR": str(scratch / "pyinstaller-cache"),
    }
    subprocess.run(
        [
            sys.executable,
            "-m",
            "PyInstaller",
            "--noconfirm",
            "--distpath",
            str(scratch / "dist"),
            "--workpath",
            str(scratch / "work"),
            "calculon.spec",
        ],
        cwd=source,
        env=env,
        stdout=subprocess.PIPE,
        stderr=subprocess.STDOUT,
        text=True,
        check=True,
    )
    return scratch / "dist" / "calculon"


def launch(executable: Path, env: dict[str, str]) -> dict[str, float]:
    started = time.monotonic_ns()
    points = {"spawn": started}
    logs: list[str] = []
    pending = b""
    exit_code = None
    with (
        subprocess.Popen(
            [executable],
            cwd=executable.parent,
            env=env,
            stdout=subprocess.PIPE,
            stderr=subprocess.STDOUT,
        ) as app,
        selectors.DefaultSelector() as io,
    ):
        assert app.stdout is not None
        io.register(app.stdout, selectors.EVENT_READ)
        try:
            deadline = time.monotonic() + 15
            while "painted" not in points and io.select(max(0, deadline - time.monotonic())):
                data = os.read(app.stdout.fileno(), 8192)
                observed = time.monotonic_ns()
                if not data:
                    break
                lines = (pending + data).split(b"\n")
                pending = lines.pop()
                for line in lines:
                    message = line.decode(errors="replace")
                    logs.append(message)
                    if message.startswith("CALCULON_STARTUP "):
                        _, label, when = message.split()
                        points[label] = int(when)
                    elif "pre-initializing embedded python interpreter" in message:
                        points["python_start"] = observed
                    elif (script := message.partition("LOADER: running ")[2]).startswith(
                        "pyi_rth_"
                    ):
                        points[script.removesuffix(".py")] = observed
                if time.monotonic() >= deadline:
                    break
            exit_code = app.poll()
        finally:
            if app.poll() is None:
                app.terminate()
                try:
                    app.wait(timeout=2)
                except subprocess.TimeoutExpired:
                    app.kill()
                    app.wait()
    if "painted" not in points:
        details = "\n".join(logs[-40:])
        reason = "timed out" if exit_code is None else f"process exited with code {exit_code}"
        raise ValueError(f"No painted answers in {executable} ({reason})\n{details}".rstrip())
    return durations(points)


def durations(points: dict[str, int]) -> dict[str, float]:
    def ms(start: str, finish: str) -> float:
        return (points[finish] - points[start]) / 1_000_000

    imports = ms("runtime_hooks", "entry_imports_end") + ms(
        "window_imports_start", "window_imports_end"
    )
    setup = (
        ms("entry_imports_end", "qt_start")
        + ms("qt_end", "window_imports_start")
        + ms("window_imports_end", "shown")
    )
    if points["directory_import_start"] > points["qt_end"]:
        directory_import = ms("directory_import_start", "directory_import_end")
        imports += directory_import
        setup -= directory_import
    values = (
        ms("spawn", "painted"),
        ms("spawn", "runtime_hooks"),
        imports,
        ms("runtime_hooks", "entry"),
        ms("qt_imports_start", "qt_imports_end"),
        ms("qt_start", "qt_end"),
        setup,
        ms("directory_start", "directory_end"),
        ms("window_start", "window_end"),
        ms("pint_start", "pint_end") if "pint_end" in points else 0,
        ms("pint_import_start", "pint_import_end") if "pint_import_end" in points else 0,
        ms("shown", "painted"),
    )
    result = dict(zip(PHASES, values, strict=True))
    if "python_start" in points:
        result[BOOT_PHASES[0]] = ms("spawn", "python_start")
        result[BOOT_PHASES[1]] = ms("python_start", "runtime_hooks")
        hooks = [point for point in points if point.startswith("pyi_rth_")] + ["entry"]
        for start, finish in zip(hooks, hooks[1:], strict=False):
            # Bootloader lines are timestamped when the parent reads them.
            result[f"Runtime hook {start} (diagnostic)"] = max(0, ms(start, finish))
    return result
