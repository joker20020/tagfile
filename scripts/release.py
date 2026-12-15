"""Configure a checkout for stable releases and sign all platform installers."""

import argparse
import base64
import json
import os
from pathlib import Path
import re
import subprocess
import sys
import tempfile
import tomllib

ROOT = Path(__file__).resolve().parents[1]
DESKTOP = ROOT / "src-serpens"
VERSION = re.compile(r"(?:0|[1-9][0-9]*)(?:\.(?:0|[1-9][0-9]*)){2}")
REPOSITORY = "joker20020/tagfile"
RELEASES = f"https://github.com/{REPOSITORY}/releases"


def release_version():
    app = tomllib.loads((DESKTOP / "serpens.toml").read_text(encoding="utf-8"))["app"]
    python = tomllib.loads((DESKTOP / "pyproject.toml").read_text(encoding="utf-8"))["project"]
    npm = json.loads((ROOT / "package.json").read_text(encoding="utf-8"))
    version = app["version"]
    if app["id"] != "tagfile" or not VERSION.fullmatch(version) or python["version"] != version or npm["version"] != version:
        raise ValueError("Match the Tagfile x.y.z version in serpens.toml, pyproject.toml and package.json.")
    if os.environ.get("GITHUB_REF_TYPE") == "tag" and os.environ["GITHUB_REF_NAME"] != f"v{version}":
        raise ValueError("The release tag must match the checked-out Tagfile version.")
    if os.environ.get("GITHUB_ACTIONS") == "true" and os.environ["GITHUB_REPOSITORY"].casefold() != REPOSITORY:
        raise ValueError(f"Release updates must be published from {REPOSITORY}.")
    return version


def check_environment():
    key = base64.b64decode(os.environ.get("TAGFILE_UPDATE_PUBLIC_KEY", ""), validate=True)
    if len(key) != 32:
        raise ValueError("TAGFILE_UPDATE_PUBLIC_KEY must contain a Base64 Ed25519 public key.")
    return key


def configure():
    import tomlkit

    from importlib import metadata
    from serpens_updater.updater import Settings

    key = check_environment()
    metadata.distribution("serpens-updater")
    (DESKTOP / "updater.toml").write_text(
        f'endpoints = ["{RELEASES}/latest/download/latest.json"]\n'
        f'public_key = "{base64.b64encode(key).decode("ascii")}"\n'
        'channel = "stable"\ninterval_seconds = 3600\nauto_download = false\n'
        'request_timeout_seconds = 20\n', encoding="utf-8",
    )
    Settings.load(DESKTOP / "updater.toml")
    path = DESKTOP / "capabilities.toml"
    policy = tomlkit.parse(path.read_text(encoding="utf-8"))
    permission_names = ["updater:check", "updater:download", "updater:install"]
    # Development builds work before the owner has configured a release key.
    rule = next(
        item for item in policy["capabilities"]
        if list(item["windows"]) == ["main"] and item["origin"] == "app"
        and set(item["platforms"]) == {"windows", "linux"}
    )
    grants = rule["grants"]
    for name in permission_names:
        if not any(grant["permission"] == name for grant in grants):
            grant = tomlkit.table()
            grant.add("permission", name)
            grant.add("allow", ["stable"])
            grants.append(grant)
    path.write_text(tomlkit.dumps(policy), encoding="utf-8")
    config_path = DESKTOP / "serpens.toml"
    config = tomlkit.parse(config_path.read_text(encoding="utf-8"))
    plugins = config.setdefault("plugins", tomlkit.table())
    updater = plugins.setdefault("updater", tomlkit.table())
    updater.update({"enabled": True, "distribution": "serpens-updater"})
    config_path.write_text(tomlkit.dumps(config), encoding="utf-8")


def verify_previous(path, version):
    from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PublicKey
    from serpens_updater.manifest import parse_manifest, version_tuple

    public_key = Ed25519PublicKey.from_public_bytes(check_environment())
    raw = path.read_bytes()
    for platform in ("windows", "linux"):
        for mode in ("brownfield", "isolation"):
            target = f"{platform}-x86_64-{mode}"
            previous = parse_manifest(raw, public_key, "tagfile", "stable", target)
            if previous is None or version_tuple(previous.version) >= version_tuple(version):
                raise ValueError(f"Expected an earlier signed release for {target}")


def sign(directory, version):
    from cryptography.hazmat.primitives import serialization
    from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PrivateKey
    from serpens_updater.manifest import parse_manifest

    expected = check_environment()
    pem = os.environ.pop("TAGFILE_UPDATE_PRIVATE_KEY", "")
    if not pem:
        raise ValueError("Set the TAGFILE_UPDATE_PRIVATE_KEY release secret.")
    key = serialization.load_pem_private_key(pem.encode("ascii"), password=None)
    if not isinstance(key, Ed25519PrivateKey) or key.public_key().public_bytes_raw() != expected:
        raise ValueError("The signing key must match the public key embedded in Tagfile.")
    manifest = directory / "latest.json"
    artifacts = []
    targets = []
    for platform, suffix in (("windows", "setup.exe"), ("linux", "amd64.deb")):
        for mode in ("brownfield", "isolation"):
            target = f"{platform}-x86_64-{mode}"
            name = f"tagfile-{version}-{mode}-{suffix}"
            path = directory / name
            if not path.is_file() or not path.stat().st_size:
                raise ValueError(f"Missing release installer: {name}")
            artifacts.extend(["--artifact", target, str(path), f"{RELEASES}/download/v{version}/{name}"])
            targets.append(target)

    with tempfile.TemporaryDirectory() as temporary:
        private = Path(temporary) / "signing-key.pem"
        fd = os.open(private, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600)
        with os.fdopen(fd, "w", encoding="ascii") as stream:
            stream.write(pem)
        subprocess.run(
            [sys.executable, "-I", "-m", "serpens_updater", "sign", "--app", "tagfile",
             "--channel", "stable", "--version", version, "--private-key", str(private),
             "--notes", str(ROOT / "docs" / "releases" / f"v{version}.md"),
             "--output", str(manifest), *artifacts], check=True,
        )
    for target in targets:
        release = parse_manifest(manifest.read_bytes(), key.public_key(), "tagfile", "stable", target)
        if release is None or release.version != version:
            raise ValueError(f"Failed to verify the signed update for {target}")


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    commands = parser.add_subparsers(dest="action", required=True)
    commands.add_parser("configure")
    commands.add_parser("verify-previous").add_argument("manifest", type=Path)
    commands.add_parser("sign").add_argument("directory", type=Path)
    args = parser.parse_args()
    version = release_version()
    if args.action == "configure":
        configure()
    elif args.action == "verify-previous":
        verify_previous(args.manifest, version)
    else:
        sign(args.directory.resolve(strict=True), version)


if __name__ == "__main__":
    main()
