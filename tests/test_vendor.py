"""What is shipped from outside is exactly what was checked: the wheels in vendor/ and HTMX."""

import hashlib
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
VENDOR = ROOT / "vendor"
HTMX = ROOT / "ticketdepot" / "web" / "statisch" / "htmx.min.js"
HTMX_VERSION = "2.0.4"
HTMX_SHA256 = "e209dda5c8235479f3166defc7750e1dbcd5a5c1808b7792fc2e6733768fb447"


def test_checksums_match_the_wheels():
    lines = (VENDOR / "SHA256SUMS").read_text(encoding="utf-8").splitlines()
    listed = set()
    for line in lines:
        digest, name = line.split()
        assert hashlib.sha256((VENDOR / name).read_bytes()).hexdigest() == digest, name
        listed.add(name)
    assert listed == {p.name for p in VENDOR.glob("*.whl")}  # no wheel without a checksum


def test_one_wheel_each():
    for package in ("zugang", "gefuehl", "melden"):
        assert len(list(VENDOR.glob(f"{package}-*.whl"))) == 1, package


def test_htmx_is_the_checked_version():
    body = HTMX.read_bytes()
    assert hashlib.sha256(body).hexdigest() == HTMX_SHA256
    assert f'version:"{HTMX_VERSION}"'.encode() in body
