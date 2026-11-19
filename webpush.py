"""Send Web Push notifications (what a home-screen web app on an iPhone receives).

A notification travels: Pi -> the phone maker's push service (Apple's, for
an iPhone) -> the phone. It's encrypted so only the phone can read it
(RFC 8291), and signed so the push service knows it came from this server
(VAPID, RFC 8292). This is the one part of Pi Calendar that needs an extra
package: sudo apt install python3-cryptography
"""
import base64
import hashlib
import hmac
import json
import os
import struct
import time
import urllib.error
import urllib.request
from pathlib import Path
from urllib.parse import urlsplit

from cryptography.hazmat.primitives import hashes, serialization
from cryptography.hazmat.primitives.asymmetric import ec
from cryptography.hazmat.primitives.asymmetric.utils import decode_dss_signature
from cryptography.hazmat.primitives.ciphers.aead import AESGCM

# Push services want a way to reach whoever runs the server.
CONTACT = os.environ.get("PI_CAL_PUSH_CONTACT", "mailto:pi-calendar@example.com")
RECORD_SIZE = 4096


def b64url(data):
    return base64.urlsafe_b64encode(data).rstrip(b"=").decode()


def unb64url(text):
    return base64.urlsafe_b64decode(text + "=" * (-len(text) % 4))


def public_bytes(key):
    """A P-256 public key as the 65 raw bytes push uses."""
    return key.public_bytes(serialization.Encoding.X962, serialization.PublicFormat.UncompressedPoint)


def hkdf_step(salt, ikm, info, length):
    """One extract + expand round of HKDF-SHA256 (all Web Push needs)."""
    prk = hmac.new(salt, ikm, hashlib.sha256).digest()
    return hmac.new(prk, info + b"\x01", hashlib.sha256).digest()[:length]


class Keys:
    """The server's own signing key pair, made once and kept in a file."""

    def __init__(self, path):
        path = Path(path)
        if path.exists():
            self.private = serialization.load_pem_private_key(path.read_bytes(), password=None)
        else:
            self.private = ec.generate_private_key(ec.SECP256R1())
            path.write_bytes(self.private.private_bytes(
                serialization.Encoding.PEM, serialization.PrivateFormat.PKCS8,
                serialization.NoEncryption()))
            path.chmod(0o600)        # only this user can read the private key
        self.public = b64url(public_bytes(self.private.public_key()))

    def vapid_header(self, endpoint):
        """Sign a short-lived token saying "this server may push to this service"."""
        parts = urlsplit(endpoint)
        header = b64url(json.dumps({"typ": "JWT", "alg": "ES256"}).encode())
        claims = b64url(json.dumps({"aud": f"{parts.scheme}://{parts.netloc}",
                                    "exp": int(time.time()) + 12 * 3600,
                                    "sub": CONTACT}).encode())
        signed = f"{header}.{claims}".encode()
        r, s = decode_dss_signature(self.private.sign(signed, ec.ECDSA(hashes.SHA256())))
        signature = b64url(r.to_bytes(32, "big") + s.to_bytes(32, "big"))
        return f"vapid t={header}.{claims}.{signature}, k={self.public}"


def encrypt(message, phone_key, auth_secret, salt=None, server_key=None):
    """Encrypt `message` (bytes) so only the subscribed phone can read it."""
    salt = salt or os.urandom(16)
    server_key = server_key or ec.generate_private_key(ec.SECP256R1())
    phone_public = ec.EllipticCurvePublicKey.from_encoded_point(ec.SECP256R1(), phone_key)
    shared = server_key.exchange(ec.ECDH(), phone_public)
    server_public = public_bytes(server_key.public_key())

    ikm = hkdf_step(auth_secret, shared, b"WebPush: info\x00" + phone_key + server_public, 32)
    key = hkdf_step(salt, ikm, b"Content-Encoding: aes128gcm\x00", 16)
    nonce = hkdf_step(salt, ikm, b"Content-Encoding: nonce\x00", 12)
    # \x02 marks the last (and only) record
    body = AESGCM(key).encrypt(nonce, message + b"\x02", None)
    header = salt + struct.pack(">IB", RECORD_SIZE, len(server_public)) + server_public
    return header + body


def send(keys, subscription, payload):
    """Push one notification. Returns the push service's HTTP status;
    404 or 410 mean the phone unsubscribed and the subscription can go."""
    body = encrypt(json.dumps(payload).encode(), unb64url(subscription["p256dh"]),
                   unb64url(subscription["auth"]))
    request = urllib.request.Request(subscription["endpoint"], data=body, method="POST", headers={
        "Authorization": keys.vapid_header(subscription["endpoint"]),
        "Content-Encoding": "aes128gcm",
        "Content-Type": "application/octet-stream",
        "TTL": "3600",              # give up if the phone is unreachable for an hour
        "Urgency": "high",
    })
    try:
        with urllib.request.urlopen(request, timeout=15) as res:
            return res.status
    except urllib.error.HTTPError as err:
        return err.code
