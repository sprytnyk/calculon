from pathlib import Path

import pytest

from scripts.check_openssl import check_ubuntu, check_versions


def test_ubuntu_checks_both_libraries_against_the_updated_package(tmp_path: Path) -> None:
    system = tmp_path / "system"
    bundle = tmp_path / "bundle"
    system.mkdir()
    internal = bundle / "_internal"
    internal.mkdir(parents=True)
    for name in ("libcrypto.so.3", "libssl.so.3"):
        (system / name).write_bytes(b"OpenSSL 3.0.2 with Ubuntu fixes")
        (internal / name).write_bytes((system / name).read_bytes())

    check_ubuntu(bundle, system)
    extra = bundle / "plugins" / "libcrypto.so.3"
    extra.parent.mkdir()
    extra.write_bytes(b"outdated copy")
    with pytest.raises(SystemExit, match="libcrypto.so.3"):
        check_ubuntu(bundle, system)
    extra.unlink()
    (internal / "libssl.so.3").write_bytes(b"OpenSSL 3.0.2 without fixes")
    with pytest.raises(SystemExit, match="libssl.so.3"):
        check_ubuntu(bundle, system)
    (internal / "libssl.so.3").unlink()
    with pytest.raises(SystemExit, match="libssl.so.3"):
        check_ubuntu(bundle, system)


def test_every_bundled_openssl_copy_must_pass(tmp_path: Path) -> None:
    (tmp_path / "libcrypto-3.dll").write_bytes(b"OpenSSL 3.5.10 1 Dec 2026")
    check_versions(tmp_path)
    (tmp_path / "libcrypto-3-x64.dll").write_bytes(b"OpenSSL 3.5.9 29 Sep 2026")
    with pytest.raises(SystemExit, match="libcrypto-3-x64.dll"):
        check_versions(tmp_path)
