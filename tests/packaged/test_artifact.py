import subprocess
from pathlib import Path

import pytest

from scripts.dev_report import qt_environment


@pytest.fixture(scope="session")
def artifact(pytestconfig) -> Path:
    path = pytestconfig.getoption("artifact")
    if not path or not Path(path).is_file():
        raise pytest.UsageError("Pass --artifact with the path to the unpacked Calculon executable")
    return Path(path).resolve()


def test_self_test(artifact, tmp_path, monkeypatch):
    for key, value in qt_environment(tmp_path).items():
        monkeypatch.setenv(key, value)
    for key in ("HOME", "USERPROFILE", "APPDATA", "LOCALAPPDATA"):
        monkeypatch.setenv(key, str(tmp_path))
    subprocess.run([artifact, "--self-test"], cwd=tmp_path, check=True, timeout=60)


def test_bundled_resources(artifact, pytestconfig):
    root = artifact.parent / "_internal"
    if artifact.parent.name == "MacOS":
        root = artifact.parents[1] / "Resources"
    source = pytestconfig.rootpath
    for pattern in (
        "assets/rates-fallback.json",
        "assets/icon.png",
        "assets/icon.ico",
        "assets/ICON-LICENSE.txt",
        "assets/fonts/*.ttf",
        "assets/fonts/OFL.txt",
        "assets/icons/*.svg",
        "assets/icons/LICENSE.txt",
        "assets/arrows/*.svg",
        "assets/styles/*.qss",
        "calculon/help/*.txt",
    ):
        for path in source.glob(pattern):
            relative = path.relative_to(source)
            assert (root / relative).read_bytes() == path.read_bytes(), relative
