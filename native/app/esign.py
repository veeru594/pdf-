"""
Embedded digital-signature check (Stage C) — local, no API, no new dependency.

For each PDF signature (/ByteRange + /Contents):
  covers_file  the signed byte ranges reach the end of the file (nothing appended after signing)
  digest_ok    a hash of the signed bytes appears inside the signature blob, i.e. the
               signed content is unchanged since signing (None = blob unreadable)
  signer       certificate subject CN; self_issued = certificate issued by itself

ponytail: this proves INTEGRITY (content unchanged since signing), not cryptographic
validity of the signature or the signer's identity. Full CMS verification needs pyHanko /
asn1crypto (a new dependency) — add it if identity ever has to be confirmed.
ponytail: signature dicts are found by regex on the raw bytes; a /ByteRange inside a
compressed object stream would be missed (rare: viewers expect it uncompressed).
"""
import hashlib
import re

_BR = re.compile(rb"/ByteRange\s*\[\s*(\d+)\s+(\d+)\s+(\d+)\s+(\d+)\s*\]")


def _der(blob: bytes) -> bytes:
    """Trim the zero padding after a definite-length DER SEQUENCE. Indefinite length
    (30 80, common from Adobe) is returned as-is — it cannot be measured from the header."""
    if len(blob) < 2 or blob[0] != 0x30 or blob[1] == 0x80:
        return blob
    n = blob[1]
    if n < 0x80:
        return blob[:2 + n]
    k = n & 0x7F
    length = int.from_bytes(blob[2:2 + k], "big")
    return blob[:2 + k + length]


def _cert_info(blob: bytes) -> tuple:
    from cryptography.hazmat.primitives.serialization import pkcs7
    from cryptography.x509.oid import NameOID
    certs = None
    import warnings
    for cand in (_der(blob), blob.rstrip(b"\0") + b"\0\0", blob):   # DER, BER-indefinite, raw
        try:
            with warnings.catch_warnings():
                warnings.simplefilter("ignore")      # Adobe writes BER; cryptography warns but parses
                certs = pkcs7.load_der_pkcs7_certificates(cand)
            break
        except Exception:
            continue
    if not certs:
        return None, None
    if not certs:
        return None, None
    issuers = {c.issuer for c in certs}
    leaf = next((c for c in certs if c.subject not in issuers), certs[0])   # not anyone's issuer
    cn = leaf.subject.get_attributes_for_oid(NameOID.COMMON_NAME)
    return (cn[0].value if cn else leaf.subject.rfc4514_string()), leaf.subject == leaf.issuer


def check(file_bytes: bytes) -> list[dict]:
    sigs = []
    for m in _BR.finditer(file_bytes):
        a, b, c, d = map(int, m.groups())
        sig = {"covers_file": c + d == len(file_bytes), "digest_ok": None, "signer": None, "self_issued": None}
        try:
            hexblob = file_bytes[a + b:c].strip().strip(b"<>")
            blob = bytes.fromhex(hexblob.decode("ascii"))     # untrimmed: digest search is safe on padding
            signed = file_bytes[a:a + b] + file_bytes[c:c + d]
            sig["digest_ok"] = any(h(signed).digest() in blob
                                   for h in (hashlib.sha256, hashlib.sha1, hashlib.sha384, hashlib.sha512))
            sig["signer"], sig["self_issued"] = _cert_info(blob)
        except Exception:
            pass
        sigs.append(sig)
    return sigs
