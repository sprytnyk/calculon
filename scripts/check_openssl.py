"""Verify the OpenSSL libraries in an unpacked release archive."""

import re
import sys
from pathlib import Path


def check_ubuntu(bundle: Path, system: Path) -> None:
    for prefix in ("libcrypto", "libssl"):
        name = f"{prefix}.so.3"
        library = bundle / "_internal" / name
        if not library.is_file() or library.is_symlink():
            raise SystemExit(f"Missing packaged library: {library}")
        for copy in bundle.rglob(f"{prefix}*.so*"):
            if copy != library:
                raise SystemExit(f"Unexpected OpenSSL library: {copy}")
        if library.read_bytes() != (system / name).read_bytes():
            raise SystemExit(f"{library} differs from Ubuntu's libssl3 package")
        print(library, "matches Ubuntu's libssl3 package")


def check_versions(bundle: Path) -> None:
    libraries = [p for p in bundle.rglob("libcrypto*") if not p.is_symlink()]
    if not libraries:
        raise SystemExit("Packaged libcrypto missing")
    banner = rb"OpenSSL (\d+\.\d+\.\d+) \d{1,2} [A-Z][a-z]{2} \d{4}"
    for library in libraries:
        versions = set(re.findall(banner, library.read_bytes()))
        if not versions:
            raise SystemExit(f"Unknown OpenSSL version in {library}")
        for version in versions:
            print(library, version.decode())
            if tuple(map(int, version.split(b"."))) < (3, 5, 10):
                raise SystemExit(f"Update OpenSSL in {library} to at least 3.5.10")


if __name__ == "__main__":
    archive = Path(sys.argv[1])
    if sys.platform == "linux":
        check_ubuntu(archive, Path("/usr/lib/x86_64-linux-gnu"))
    else:
        check_versions(archive)
