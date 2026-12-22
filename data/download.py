"""Download the Northwind SQLite database and verify it is exactly the expected file.

Run:  python data/download.py
Source: https://github.com/jpwhite3/northwind-SQLite3 (MIT, see NORTHWIND_LICENSE).
The commit and the SHA-256 are pinned, so everyone works on identical data.
"""

import hashlib
import os
import tempfile
import urllib.request
from pathlib import Path

COMMIT = "4f56e7f5906dfd23b25244c5bfe8fb5da6402efd"
URL = f"https://raw.githubusercontent.com/jpwhite3/northwind-SQLite3/{COMMIT}/dist/northwind.db"
SHA256 = "2f4f5c68dfcd33ba27373eae48c7a4869800c68095ee0f9f0da494f83382a877"
DB_PATH = Path(__file__).resolve().parent / "northwind.db"


def sha256_of(path: Path) -> str:
    """Return the SHA-256 of a file."""
    with path.open("rb") as handle:
        return hashlib.file_digest(handle, "sha256").hexdigest()


def ensure_database(path: Path = DB_PATH) -> Path:
    """Return the database path, downloading and verifying the file if it is missing."""
    if path.exists():
        return path
    fd, name = tempfile.mkstemp(dir=path.parent, suffix=".part")
    os.close(fd)
    partial = Path(name)
    try:
        with urllib.request.urlopen(URL, timeout=60) as response:  # noqa: S310 (fixed https URL)
            partial.write_bytes(response.read())
        if sha256_of(partial) != SHA256:
            raise RuntimeError("Northwind download does not match the expected SHA-256")
        partial.replace(path)  # atomic: a half-downloaded file is never used
    finally:
        partial.unlink(missing_ok=True)
    return path


if __name__ == "__main__":
    target = ensure_database()
    if sha256_of(target) != SHA256:
        raise SystemExit(f"{target} exists but is not the expected file. Delete it and run again.")
    print(f"OK: {target}")
