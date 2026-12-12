from datetime import UTC, datetime, timedelta
from hashlib import sha256
import json
import os
import ssl

from cryptography import x509
from cryptography.hazmat.primitives import serialization
from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PrivateKey, Ed25519PublicKey
from cryptography.x509.oid import NameOID


def canonical(value):
    return json.dumps(value, ensure_ascii=False, separators=(",", ":"), sort_keys=True, allow_nan=False).encode()


def public_key(pem):
    if not isinstance(pem, str) or len(pem) > 8192:
        raise ValueError("设备证书无效")
    key = x509.load_pem_x509_certificate(pem.encode("ascii")).public_key()
    if not isinstance(key, Ed25519PublicKey):
        raise ValueError("设备身份格式不受支持")
    return key


def fingerprint(key):
    return sha256(key.public_bytes(serialization.Encoding.Raw, serialization.PublicFormat.Raw)).hexdigest()


def verify(certificate, value, signature):
    public_key(certificate).verify(bytes.fromhex(signature), canonical(value))


class Identity:
    def __init__(self, directory):
        directory.mkdir(mode=0o700, parents=True, exist_ok=True)
        self.key_path = directory / "identity.key"
        self.cert_path = directory / "identity.pem"
        try:
            with self.key_path.open("rb") as stream:
                self.key = serialization.load_pem_private_key(stream.read(), password=None)
        except FileNotFoundError:
            self.key = Ed25519PrivateKey.generate()
            descriptor = os.open(self.key_path, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600)
            with os.fdopen(descriptor, "wb") as stream:
                stream.write(self.key.private_bytes(
                    serialization.Encoding.PEM, serialization.PrivateFormat.PKCS8, serialization.NoEncryption(),
                ))
                stream.flush()
                os.fsync(stream.fileno())
        self.device_id = fingerprint(self.key.public_key())
        if not self.cert_path.is_file():
            name = x509.Name([x509.NameAttribute(NameOID.COMMON_NAME, self.device_id)])
            now = datetime.now(UTC)
            certificate = (
                x509.CertificateBuilder().subject_name(name).issuer_name(name).public_key(self.key.public_key())
                .serial_number(x509.random_serial_number()).not_valid_before(now - timedelta(days=1))
                .not_valid_after(now + timedelta(days=3650))
                .add_extension(x509.BasicConstraints(ca=False, path_length=None), critical=True)
                .sign(self.key, algorithm=None)
            )
            staged = self.cert_path.with_suffix(".writing")
            staged.write_bytes(certificate.public_bytes(serialization.Encoding.PEM))
            staged.replace(self.cert_path)
        self.certificate = self.cert_path.read_text(encoding="ascii")

    def sign(self, value):
        return self.key.sign(canonical(value)).hex()

    def context(self, certificates, *, server):
        purpose = ssl.PROTOCOL_TLS_SERVER if server else ssl.PROTOCOL_TLS_CLIENT
        context = ssl.SSLContext(purpose)
        context.minimum_version = ssl.TLSVersion.TLSv1_3
        if not server:
            context.check_hostname = False
        context.verify_mode = ssl.CERT_REQUIRED
        context.load_cert_chain(self.cert_path, self.key_path)
        roots = "\n".join(certificates)
        if roots:
            context.load_verify_locations(cadata=roots)
        return context

    @staticmethod
    def authenticated(socket):
        certificate = x509.load_der_x509_certificate(socket.getpeercert(binary_form=True))
        return fingerprint(certificate.public_key())
