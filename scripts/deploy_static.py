"""Deploy only a freshly verified browser-only site to this project's Free app."""

import argparse
import os
import subprocess
from hashlib import sha256
from pathlib import Path
from tempfile import TemporaryDirectory

from azure_static import checked_model, export

from massey_rag_demo.bundle import PublicBundle
from massey_rag_demo.ingestion import build
from massey_rag_demo.models import Manifest

GROUP = "rg-massey-rag-free"
APP = "massey-rag-demo"
ROOT = Path.cwd()
AZ = ROOT / ".cache/az-bin/az"
SWA = ROOT / ".cache/az-web/node_modules/.bin/swa"


def inventory(site: Path) -> dict[str, str]:
    if not site.is_dir() or site.is_symlink():
        raise ValueError("Use an ordinary release directory")
    files = {}
    for path in site.rglob("*"):
        if path.is_symlink() or not (path.is_dir() or path.is_file()):
            raise ValueError("Unexpected link or device")
        if path.is_file():
            files[str(path.relative_to(site))] = sha256(path.read_bytes()).hexdigest()
    return files


def verify(site: Path):
    """Compare against a fresh export. No directory from the checkout is uploaded."""
    register = Path("data/azure/manifest.json").read_bytes()
    if sha256(register).hexdigest() != (site.parent / "approved.sha256").read_text():
        raise ValueError("Approval register changed")
    manifest = Manifest.model_validate_json(register)
    bundle = PublicBundle(site.parent / "release", checked_model())
    if Manifest.model_validate_json(bundle.manifest) != manifest:
        raise ValueError("Rebuild against the current approval register")
    if bundle.snapshot != build(manifest, Path("local_data")):
        raise ValueError("Rebuild after source or extraction changes")
    with TemporaryDirectory() as tmp:
        export(bundle, Path(tmp))
        expected = inventory(Path(tmp))
    if inventory(site) != expected:
        raise ValueError("Refusing stale, modified or extra files")
    if Path("data/azure/manifest.json").read_bytes() != register:
        raise ValueError("Approvals changed")
    print(
        f"Verified {len(expected)} files including {len(manifest.sources)} approved PDFs",
        flush=True,
    )
    return expected


def azure(*args):
    return subprocess.check_output(
        [
            str(AZ),
            "staticwebapp",
            *args,
            "--only-show-errors",
            "-g",
            GROUP,
            "-n",
            APP,
            "-o",
            "tsv",
        ],
        text=True,
    ).strip()


def deploy(site: Path, expected: dict[str, str]):
    os.environ["AZURE_CONFIG_DIR"] = str(ROOT / ".cache/azure")
    os.environ["AZURE_CORE_COLLECT_TELEMETRY"] = "0"
    if (
        azure("show", "--query", "sku.name") != "Free"
        or azure("show", "--query", "tags.purpose") != "massey-rag-free"
    ):
        raise ValueError("Expected the project Free app")
    host = azure("show", "--query", "defaultHostname")
    register = Path("data/azure/manifest.json").read_bytes()
    manifest = Manifest.model_validate_json(register)
    if any(
        str(s.source_url) != f"https://{host}/pdf/{s.source_id}.pdf"
        for s in manifest.sources
    ):
        raise ValueError("Manifest URLs must match the public host")
    token = azure("secrets", "list", "--query", "properties.apiKey")
    if not token:
        raise ValueError("Missing deployment token")
    home = ROOT / ".cache/swa-home"
    home.mkdir(mode=0o700, exist_ok=True)
    if (
        inventory(site) != expected
        or sha256(register).hexdigest() != (site.parent / "approved.sha256").read_text()
    ):
        raise ValueError("Release changed before upload")
    # The upload client must run outside the site. Only site/ is its output.
    result = subprocess.run(
        [
            str(SWA),
            "deploy",
            site.name,
            "--app-location",
            ".",
            "--swa-config-location",
            site.name,
            "--env",
            "production",
        ],
        check=False,
        cwd=site.parent,
        env={
            "HOME": str(home),
            "PATH": os.environ["PATH"],
            "CI": "true",
            # The SWA deployment client uses .NET on minimal WSL installations.
            "DOTNET_SYSTEM_GLOBALIZATION_INVARIANT": "1",
            "SWA_CLI_TELEMETRY_OPTOUT": "1",
            "SWA_CLI_DEPLOYMENT_TOKEN": token,
        },
        stdout=subprocess.PIPE,
        stderr=subprocess.STDOUT,
        text=True,
    )
    print(result.stdout.replace(token, "[redacted]")[-1200:])
    result.check_returncode()
    print(f"Target https://{host}")


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("site", type=Path)
    parser.add_argument("--publish", action="store_true")
    args = parser.parse_args()
    verified = verify(args.site)
    if args.publish:
        deploy(args.site.resolve(), verified)
