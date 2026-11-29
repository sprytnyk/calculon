"""Compare the current Calculon tree with a local commit using one Python environment."""

import argparse
import json
import os
import re
import shutil
import statistics
import subprocess
import sys
import tarfile
import tempfile
import time
from importlib.util import find_spec
from pathlib import Path
from xml.etree import ElementTree

ROOT = Path(__file__).resolve().parent.parent


def snapshot(revision: str, scratch: Path) -> Path:
    commit = subprocess.check_output(
        ["git", "rev-parse", "--verify", "--end-of-options", f"{revision}^{{commit}}"],
        cwd=ROOT,
        text=True,
    ).strip()
    archive = scratch / "base.tar"
    with archive.open("wb") as output:
        subprocess.run(["git", "archive", commit], cwd=ROOT, stdout=output, check=True)
    base = scratch / "base"
    with tarfile.open(archive) as tree:
        tree.extractall(base, filter="data")
    return base


def qt_environment(run: Path) -> dict[str, str]:
    runtime = run / "runtime"
    runtime.mkdir(parents=True, mode=0o700)
    return {
        "QT_QPA_PLATFORM": "offscreen",
        "XDG_CACHE_HOME": str(run / "cache"),
        "XDG_CONFIG_HOME": str(run / "config"),
        "XDG_DATA_HOME": str(run / "data"),
        "XDG_RUNTIME_DIR": str(runtime),
    }


def run_suite(source: Path, run: Path) -> dict[str, str]:
    env = qt_environment(run)
    env["COVERAGE_FILE"] = str(run / ".coverage")
    env["PYTHONDONTWRITEBYTECODE"] = "1"
    junit = run / "pytest.xml"
    coverage = run / "coverage.json"
    for args in (
        [
            "run",
            "--branch",
            "--source=calculon",
            "-m",
            "pytest",
            "-q",
            "--tb=short",
            "--durations=15",
            "-p",
            "no:cacheprovider",
            f"--junitxml={junit}",
        ],
        ["json", "-o", str(coverage)],
    ):
        subprocess.run(
            [sys.executable, "-m", "coverage", *args],
            cwd=source,
            env=env,
            stdout=subprocess.PIPE,
            stderr=subprocess.STDOUT,
            text=True,
            check=True,
        )

    suite = ElementTree.parse(junit).find("testsuite")
    if suite is None:
        raise ValueError(f"pytest did not record a test suite for {source}")
    skipped = int(suite.attrib["skipped"])
    passed = int(suite.attrib["tests"]) - skipped
    totals = json.loads(coverage.read_text(encoding="utf-8"))["totals"]
    branches = totals["covered_branches"] / totals["num_branches"]
    return {
        "Full suite": f"{passed:,} passed, {skipped:,} skipped",
        "Full suite time": f"{float(suite.attrib['time']):.2f} s",
        "Combined line and branch coverage": f"{totals['percent_covered']:.2f}%",
        "Branch coverage": f"{branches:.2%}",
    }


def x11_windows(env: dict[str, str]) -> set[str]:
    result = subprocess.run(
        ["xprop", "-root", "_NET_CLIENT_LIST"],
        env=env,
        capture_output=True,
        text=True,
        timeout=2,
        check=True,
    )
    if not result.stdout.startswith("_NET_CLIENT_LIST(WINDOW)"):
        raise ValueError("The X11 window manager does not provide _NET_CLIENT_LIST")
    ids = result.stdout.partition("#")[2]
    return set(ids.replace(",", " ").split())


def x11_environment() -> dict[str, str]:
    display = os.environ.get("DISPLAY", "")
    if sys.platform != "linux" or not re.fullmatch(r"(?:unix)?:\d+(?:\.\d+)?", display):
        raise ValueError(
            "Startup timing requires a local Linux X11 display. Use --suite-only without one."
        )
    if not shutil.which("xprop") or not shutil.which("xwininfo"):
        raise ValueError("Startup timing requires xprop and xwininfo from x11-utils")
    env = {"DISPLAY": display, "PATH": os.environ.get("PATH", os.defpath)}
    if authority := os.environ.get("XAUTHORITY"):
        env["XAUTHORITY"] = authority
    x11_windows(env)
    return env


def is_visible_main_window(window: str, pid: int, env: dict[str, str]) -> bool:
    properties = subprocess.run(
        ["xprop", "-id", window, "_NET_WM_PID", "_NET_WM_WINDOW_TYPE"],
        env=env,
        capture_output=True,
        text=True,
        timeout=2,
    )
    owner, _, window_type = properties.stdout.partition("\n")
    if (
        properties.returncode != 0
        or owner.partition(" = ")[2] != str(pid)
        or "_NET_WM_WINDOW_TYPE_NORMAL" not in window_type
    ):
        return False
    info = subprocess.run(
        ["xwininfo", "-id", window], env=env, capture_output=True, text=True, timeout=2
    )
    return info.returncode == 0 and "Map State: IsViewable" in info.stdout


def time_visible_launch(
    source: Path, env: dict[str, str], display: dict[str, str], log: Path
) -> float:
    before = x11_windows(display)
    with log.open("w+", encoding="utf-8", errors="replace") as output:
        visible_window = None
        started = time.monotonic_ns()
        with subprocess.Popen(
            [sys.executable, "-m", "calculon"],
            cwd=source,
            env=env,
            stdout=output,
            stderr=subprocess.STDOUT,
        ) as app:
            try:
                while time.monotonic_ns() - started < 12_000_000_000 and app.poll() is None:
                    for window in x11_windows(display) - before:
                        if is_visible_main_window(window, app.pid, display):
                            visible_window = window
                            return (time.monotonic_ns() - started) / 1_000_000
                    time.sleep(0.02)
                if app.returncode is None:
                    reason = "Timed out waiting for the main window"
                else:
                    reason = f"Calculon exited with code {app.returncode} before showing its window"
            finally:
                if app.poll() is None:
                    app.terminate()
                    try:
                        app.wait(timeout=2)
                    except subprocess.TimeoutExpired:
                        app.kill()
                        app.wait()
                if visible_window is not None:
                    wait_for_window_close(visible_window, display)
        output.seek(0)
        raise ValueError(f"{reason} in {source}\n{output.read().strip()}".rstrip())


def wait_for_window_close(window: str, display: dict[str, str]) -> None:
    deadline = time.monotonic() + 2
    while window in x11_windows(display):
        if time.monotonic() >= deadline:
            raise ValueError("The X11 window manager kept the previous Calculon window in its list")
        time.sleep(0.02)


ARITHMETIC_SHEET = "rent = $900\nfood = $300\nrent + food\n"


def launch_environment(
    run: Path, rates_cache: str, display: dict[str, str], sheet: str | None
) -> tuple[dict[str, str], Path]:
    env = qt_environment(run)
    env.update(display, QT_QPA_PLATFORM="xcb")
    config = run / "config"
    app_config = config / "sprytnyk.dev" / "Calculon"
    app_config.mkdir(parents=True)
    (app_config / "rates-cache.json").write_text(rates_cache, encoding="utf-8")
    documents = run / "Documents"
    documents.mkdir()
    (config / "user-dirs.dirs").write_text(f'XDG_DOCUMENTS_DIR="{documents}"\n', encoding="utf-8")
    sheets = documents / "Calculon"
    if sheet is None:
        env["CALCULON_BENCHMARK_SHEETS"] = str(sheets)
    else:
        sheets.mkdir()
        (sheets / "Budget.txt").write_text(sheet, encoding="utf-8")
        (app_config / "settings.ini").write_text(
            f"[General]\nsheets_dir={sheets}\nlast_sheet=Budget.txt\n", encoding="utf-8"
        )
    return env, sheets


def launch(
    source: Path, scratch: Path, rates_cache: str, display: dict[str, str], *, first_launch: bool
) -> float:
    with tempfile.TemporaryDirectory(dir=scratch, prefix="launch-") as directory:
        run = Path(directory)
        env, sheets = launch_environment(
            run, rates_cache, display, None if first_launch else ARITHMETIC_SHEET
        )
        env["PYTHONPYCACHEPREFIX"] = str(scratch / "bytecode")
        if first_launch:
            env["PYTHONPATH"] = str(scratch / "probe")
        try:
            elapsed = time_visible_launch(source, env, display, run / "startup.log")
        except ValueError as exc:
            mode = "First launch" if first_launch else "Saved settings"
            raise ValueError(f"{mode}: {exc}") from exc
        if first_launch and not (sheets / "Welcome.txt").is_file():
            raise ValueError(f"{source} did not create Welcome.txt on first launch")
        return elapsed


def make_rates_cache(source: Path) -> str:
    rates = json.loads((source / "assets" / "rates-fallback.json").read_text(encoding="utf-8"))
    return json.dumps({"fetched_at": time.time(), "table": rates})


def measure_startup(
    base: Path, scratch: Path, samples: int, display: dict[str, str]
) -> list[tuple[str, str, str]]:
    probe = scratch / "probe"
    probe.mkdir()
    shutil.copyfile(Path(__file__).with_name("startup_probe.py"), probe / "sitecustomize.py")
    rates_cache = make_rates_cache(base)
    sources = (base, ROOT)
    rows = []
    for label, first_launch in (
        ("Median desktop startup with existing settings", False),
        ("Median desktop first launch", True),
    ):
        timings = {source: [] for source in sources}
        for source in sources:
            launch(source, scratch, rates_cache, display, first_launch=first_launch)
        for sample in range(samples):
            order = sources if sample % 2 == 0 else reversed(sources)
            for source in order:
                timings[source].append(
                    launch(source, scratch, rates_cache, display, first_launch=first_launch)
                )
        committed = statistics.median(timings[base])
        updated = statistics.median(timings[ROOT])
        rows.append((label, f"{committed:.1f} ms", f"{updated:.1f} ms"))
    return rows


def measure_packaged_startup(
    base: Path, scratch: Path, samples: int, display: dict[str, str]
) -> list[tuple[str, str, str]]:
    from scripts import packaged_startup as profile

    rates_cache = make_rates_cache(base)
    updated = scratch / "updated"
    profile.copy_packaged_sources(ROOT, updated)
    bundles = (
        profile.build(base, scratch / "package-base"),
        profile.build(updated, scratch / "package-updated"),
    )

    def runs(sheet: str | None, launcher: str) -> dict[Path, list[dict[str, float]]]:
        def trial(bundle: Path) -> dict[str, float]:
            with tempfile.TemporaryDirectory(dir=scratch, prefix="launch-") as directory:
                env, sheets = launch_environment(Path(directory), rates_cache, display, sheet)
                result = profile.launch(bundle / launcher, env)
                if sheet is None and not (sheets / "Welcome.txt").is_file():
                    raise ValueError(f"{bundle} did not create Welcome.txt on first launch")
                return result

        timings: dict[Path, list[dict[str, float]]] = {}
        for bundle in bundles:
            trial(bundle)
            timings[bundle] = []
        for sample in range(samples):
            for bundle in bundles if sample % 2 == 0 else reversed(bundles):
                timings[bundle].append(trial(bundle))
        return timings

    def rows_for(
        label: str, timings: dict[Path, list[dict[str, float]]], phases: tuple[str, ...]
    ) -> list[tuple[str, str, str]]:
        def median(bundle: Path, phase: str) -> str:
            values = [run[phase] for run in timings[bundle] if phase in run]
            return f"{statistics.median(values):.1f} ms" if values else "—"

        return [
            (f"{label} · {phase}", median(bundles[0], phase), median(bundles[1], phase))
            for phase in phases
        ]

    rows = []
    for label, sheet in (
        ("Saved arithmetic", ARITHMETIC_SHEET),
        ("First launch", None),
        ("Saved unit conversion", ARITHMETIC_SHEET + "10 km in miles\n"),
    ):
        rows.extend(rows_for(label, runs(sheet, "calculon"), profile.PHASES))
    diagnostic = runs(ARITHMETIC_SHEET, "calculon-debug")
    if not all(
        phase in run
        for timings in diagnostic.values()
        for run in timings
        for phase in profile.BOOT_PHASES
    ):
        raise ValueError("PyInstaller did not log the start of embedded Python")
    rows.extend(rows_for("Saved arithmetic", diagnostic, profile.BOOT_PHASES))
    hooks = {
        phase
        for timings in diagnostic.values()
        for run in timings
        for phase in run
        if phase.startswith("Runtime hook ")
    }
    rows.extend(rows_for("Saved arithmetic", diagnostic, tuple(sorted(hooks))))
    return rows


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument(
        "--base", default="HEAD", help="local commit to compare against (default HEAD)"
    )
    parser.add_argument(
        "--samples", type=int, default=7, help="timed runs per startup path and revision"
    )
    mode = parser.add_mutually_exclusive_group()
    mode.add_argument("--suite-only", action="store_true", help="compare tests and coverage")
    mode.add_argument("--startup-only", action="store_true", help="compare startup times")
    mode.add_argument(
        "--packaged-startup", action="store_true", help="build and profile packaged startup"
    )
    args = parser.parse_args()
    if args.samples < 1:
        parser.error("--samples must be positive")
    measure_suite = not (args.startup_only or args.packaged_startup)
    if measure_suite and find_spec("coverage") is None:
        parser.error("Coverage.py is missing from this Python environment; see AGENTS.md")
    if args.packaged_startup and find_spec("PyInstaller") is None:
        parser.error("Packaged startup timing requires PyInstaller in this Python environment")

    try:
        display = None if args.suite_only else x11_environment()
        with tempfile.TemporaryDirectory(prefix="calculon-report-") as directory:
            scratch = Path(directory)
            base = snapshot(args.base, scratch)
            rows = []
            if measure_suite:
                committed = run_suite(base, scratch / "suite-base")
                updated = run_suite(ROOT, scratch / "suite-updated")
                rows.extend((key, value, updated[key]) for key, value in committed.items())
            if args.packaged_startup:
                rows.extend(measure_packaged_startup(base, scratch, args.samples, display))
            elif display is not None:
                rows.extend(measure_startup(base, scratch, args.samples, display))
    except subprocess.CalledProcessError as exc:
        if exc.stdout:
            print(exc.stdout.rstrip(), file=sys.stderr)
        if exc.stderr:
            print(exc.stderr.rstrip(), file=sys.stderr)
        parser.exit(1, f"{exc}\n")
    except (subprocess.TimeoutExpired, ValueError) as exc:
        parser.exit(1, f"{exc}\n")

    print("| Check | Committed revision | Updated |")
    print("|---|---:|---:|")
    for check, committed, updated in rows:
        print(f"| {check} | {committed} | {updated} |")


if __name__ == "__main__":
    main()
