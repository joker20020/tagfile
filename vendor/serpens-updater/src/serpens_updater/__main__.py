"""Generate an Ed25519 signing key and publish signed Serpens update manifests."""

from argparse import ArgumentParser
import base64
import hashlib
import os
from pathlib import Path

from cryptography.hazmat.primitives import serialization
from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PrivateKey

from .manifest import TARGETS, sign_manifest


def main():
    parser = ArgumentParser(prog="python -m serpens_updater")
    commands = parser.add_subparsers(dest="action", required=True)
    keygen = commands.add_parser("keygen")
    keygen.add_argument("--private-key", required=True, type=Path)
    sign = commands.add_parser("sign")
    sign.add_argument("--private-key", required=True, type=Path)
    sign.add_argument("--app", required=True)
    sign.add_argument("--version", required=True)
    sign.add_argument("--channel", default="stable")
    sign.add_argument("--notes", type=Path)
    sign.add_argument("--output", required=True, type=Path)
    sign.add_argument("--artifact", required=True, action="append", nargs=3,
                      metavar=("TARGET", "FILE", "HTTPS_URL"))
    args = parser.parse_args()

    try:
        if args.action == "keygen":
            key = Ed25519PrivateKey.generate()
            with open(args.private_key, "xb", opener=_private_file) as file:
                file.write(key.private_bytes(serialization.Encoding.PEM,
                                             serialization.PrivateFormat.PKCS8,
                                             serialization.NoEncryption()))
            print(base64.b64encode(key.public_key().public_bytes_raw()).decode("ascii"))
            return 0

        key = serialization.load_pem_private_key(args.private_key.read_bytes(), password=None)
        if not isinstance(key, Ed25519PrivateKey):
            raise ValueError("Expected an Ed25519 private key")
        artifacts = {}
        for target, filename, url in args.artifact:
            if target not in TARGETS or target in artifacts:
                raise ValueError(f"Unknown or duplicate update target {target}")
            platform, _, mode = target.split("-")
            suffix = {"windows": "-setup.exe", "linux": "-amd64.deb", "macos": ".app.zip"}[platform]
            path = Path(filename)
            if path.name != f"{args.app}-{args.version}-{mode}{suffix}":
                raise ValueError(f"{path.name} does not match the Serpens package for {target}")
            with path.open("rb") as file:
                digest = hashlib.file_digest(file, "sha256").hexdigest()
                size = os.fstat(file.fileno()).st_size
            artifacts[target] = {"url": url, "sha256": digest, "size": size}
        payload = {
            "schema": 1, "app": args.app, "version": args.version, "channel": args.channel,
            "notes": args.notes.read_text(encoding="utf-8") if args.notes else "", "artifacts": artifacts,
        }
        signed = sign_manifest(payload, key)
        with args.output.open("xb") as file:
            file.write(signed + b"\n")
        return 0
    except (OSError, TypeError, ValueError) as error:
        parser.error(str(error))


def _private_file(path, flags):
    return os.open(path, flags, 0o600)


if __name__ == "__main__":
    raise SystemExit(main())
