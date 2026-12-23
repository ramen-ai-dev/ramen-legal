"""Generate Microsoft AppSource production manifests from localhost dev manifests.

Emits word-addin/manifest.prod.xml and outlook-addin/manifest.prod.xml pointed at
https://legal.ramenai.dev with distinct AppSource <Id> GUIDs so dev localhost and
production AppSource add-ins coexist side by side cleanly.
"""

from __future__ import annotations

import argparse
from pathlib import Path
from urllib.parse import urlparse

REPO_ROOT = Path(__file__).resolve().parent.parent

DEFAULT_PROD_ORIGIN = "https://legal.ramenai.dev"
DEFAULT_SUPPORT_URL = "https://ramenai.dev/privacy"
DEFAULT_LEARN_MORE_URL = "https://ramenai.dev/solutions/legal"
DEFAULT_CONTACT_EMAIL = "mailto:contact@ramenai.dev"

WORD_DEV_GUID = "8f6c4a21-3d9b-4e17-a852-91c4e7b6301f"
WORD_PROD_GUID = "b4e2910a-7c53-4f82-9a14-6d3e8f1c20b7"

OUTLOOK_DEV_GUID = "3b9d72e4-61c0-4a8e-9c14-7f20e8d45b12"
OUTLOOK_PROD_GUID = "9c7a51e8-42b6-4d03-8f91-2e5b7a3d4c68"


def _normalize_https_origin(origin: str) -> str:
    cleaned = origin.strip().rstrip("/")
    parsed = urlparse(cleaned)
    if parsed.scheme != "https" or not parsed.netloc:
        raise ValueError(f"Production origin must be an https:// URL, got {origin!r}")
    if parsed.hostname in {"localhost", "127.0.0.1"}:
        raise ValueError("Production AppSource manifests must not target loopback hosts.")
    return cleaned


def render_prod_manifest(
    dev_xml: str,
    *,
    dev_guid: str,
    prod_guid: str,
    origin: str = DEFAULT_PROD_ORIGIN,
    support_url: str = DEFAULT_SUPPORT_URL,
) -> str:
    """Transform a localhost dev Office Add-in XML manifest into a production AppSource manifest."""
    prod_origin = _normalize_https_origin(origin)
    parsed_support = urlparse(support_url.strip())
    if parsed_support.scheme != "https" or not parsed_support.netloc:
        raise ValueError(f"SupportUrl must be an https:// URL, got {support_url!r}")

    if f"<Id>{dev_guid}</Id>" not in dev_xml:
        raise ValueError(f"Expected dev GUID {dev_guid} not found in source manifest.")
    if dev_guid == prod_guid:
        raise ValueError("Production GUID must be distinct from dev GUID.")

    out = dev_xml.replace(f"<Id>{dev_guid}</Id>", f"<Id>{prod_guid}</Id>", 1)
    out = out.replace("https://localhost:8790", prod_origin)
    out = out.replace(
        f'<SupportUrl DefaultValue="{DEFAULT_LEARN_MORE_URL}"/>',
        f'<SupportUrl DefaultValue="{support_url.strip()}"/>',
        1,
    )

    lines = [line for line in out.splitlines() if "127.0.0.1:8790" not in line]
    rendered = "\n".join(lines) + "\n"

    if "localhost" in rendered.lower() or "127.0.0.1" in rendered:
        raise ValueError("Rendered production manifest still contains loopback references.")
    return rendered


def build_prod_manifests(
    *,
    repo_root: Path = REPO_ROOT,
    origin: str = DEFAULT_PROD_ORIGIN,
    support_url: str = DEFAULT_SUPPORT_URL,
) -> tuple[Path, Path]:
    """Write word-addin/manifest.prod.xml and outlook-addin/manifest.prod.xml."""
    word_dev_path = repo_root / "word-addin" / "manifest.xml"
    word_prod_path = repo_root / "word-addin" / "manifest.prod.xml"
    outlook_dev_path = repo_root / "outlook-addin" / "manifest.xml"
    outlook_prod_path = repo_root / "outlook-addin" / "manifest.prod.xml"

    word_prod_xml = render_prod_manifest(
        word_dev_path.read_text(encoding="utf-8"),
        dev_guid=WORD_DEV_GUID,
        prod_guid=WORD_PROD_GUID,
        origin=origin,
        support_url=support_url,
    )
    outlook_prod_xml = render_prod_manifest(
        outlook_dev_path.read_text(encoding="utf-8"),
        dev_guid=OUTLOOK_DEV_GUID,
        prod_guid=OUTLOOK_PROD_GUID,
        origin=origin,
        support_url=support_url,
    )

    word_prod_path.write_text(word_prod_xml, encoding="utf-8")
    outlook_prod_path.write_text(outlook_prod_xml, encoding="utf-8")
    return word_prod_path, outlook_prod_path


def main(argv: list[str] | None = None) -> None:
    parser = argparse.ArgumentParser(
        description="Build AppSource production Word and Outlook add-in manifests.",
    )
    parser.add_argument(
        "--origin",
        default=DEFAULT_PROD_ORIGIN,
        help=f"Production HTTPS origin (default: {DEFAULT_PROD_ORIGIN}).",
    )
    parser.add_argument(
        "--support-url",
        default=DEFAULT_SUPPORT_URL,
        help=f"AppSource SupportUrl (default: {DEFAULT_SUPPORT_URL}).",
    )
    args = parser.parse_args(argv)
    word_out, outlook_out = build_prod_manifests(
        origin=args.origin,
        support_url=args.support_url,
    )
    print(f"Wrote {word_out.relative_to(REPO_ROOT)}")
    print(f"Wrote {outlook_out.relative_to(REPO_ROOT)}")


if __name__ == "__main__":
    main()
