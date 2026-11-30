"""
core/asn1_der.py
================
Explicit ASN.1 DER encoder/decoder, X.509 v3 self-signed certificate builder,
and PKCS#7 / CMS SignedData (RFC 5652) builder & verifier for Martabak Core
(Tugas 3: Digital Signature on PDF).

Design notes
------------
* Uses only low-level cryptographic primitives from ``pycryptodome``
  (``RSA``, ``SHA256``, ``pkcs1_15``) and standard Python libraries.
* Zero high-level PDF signing or CMS libraries are used.
* Produces RFC 5280 (X.509 v3) and RFC 5652 (CMS SignedData detached)
  structures compatible with OpenSSL and Adobe Acrobat Reader
  (``/SubFilter /adbe.pkcs7.detached``).
"""

from __future__ import annotations

from dataclasses import dataclass
from datetime import datetime, timedelta, timezone
import hashlib
import hmac
import secrets
from typing import Any

from Crypto.Hash import SHA256
from Crypto.PublicKey import RSA
from Crypto.Signature import pkcs1_15

# ---------------------------------------------------------------------------
# Standard ASN.1 Object Identifiers (OIDs)
# ---------------------------------------------------------------------------

OID_SHA256 = "2.16.840.1.101.3.4.2.1"
OID_RSA_ENCRYPTION = "1.2.840.113549.1.1.1"
OID_SHA256_WITH_RSA = "1.2.840.113549.1.1.11"

OID_PKCS7_DATA = "1.2.840.113549.1.7.1"
OID_PKCS7_SIGNED_DATA = "1.2.840.113549.1.7.2"

OID_ATTR_CONTENT_TYPE = "1.2.840.113549.1.9.3"
OID_ATTR_MESSAGE_DIGEST = "1.2.840.113549.1.9.4"
OID_ATTR_SIGNING_TIME = "1.2.840.113549.1.9.5"

OID_CN = "2.5.4.3"
OID_C = "2.5.4.6"
OID_O = "2.5.4.10"
OID_OU = "2.5.4.11"

OID_EXT_KEY_USAGE = "2.5.29.15"
OID_EXT_BASIC_CONSTRAINTS = "2.5.29.19"

OID_TO_NAME = {
    OID_CN: "CN",
    OID_C: "C",
    OID_O: "O",
    OID_OU: "OU",
}


# ---------------------------------------------------------------------------
# ASN.1 DER Primitives — Encoding
# ---------------------------------------------------------------------------

def encode_length(length: int) -> bytes:
    """Encode an ASN.1 DER length field."""
    if length < 0:
        raise ValueError("DER length cannot be negative")
    if length < 0x80:
        return bytes([length])
    length_bytes = length.to_bytes((length.bit_length() + 7) // 8, "big")
    return bytes([0x80 | len(length_bytes)]) + length_bytes


def encode_tlv(tag: int, value: bytes) -> bytes:
    """Encode a single Tag-Length-Value ASN.1 DER element."""
    return bytes([tag]) + encode_length(len(value)) + value


def encode_boolean(value: bool) -> bytes:
    return encode_tlv(0x01, b"\xff" if value else b"\x00")


def encode_integer(value: int) -> bytes:
    """Encode a non-negative integer as ASN.1 DER INTEGER."""
    if value < 0:
        raise ValueError("Only non-negative integers are supported")
    if value == 0:
        return encode_tlv(0x02, b"\x00")
    raw = value.to_bytes((value.bit_length() + 7) // 8, "big")
    if raw[0] & 0x80:
        raw = b"\x00" + raw
    return encode_tlv(0x02, raw)


def encode_bit_string(data: bytes, unused_bits: int = 0) -> bytes:
    if not (0 <= unused_bits <= 7):
        raise ValueError("unused_bits must be between 0 and 7")
    return encode_tlv(0x03, bytes([unused_bits]) + data)


def encode_octet_string(data: bytes) -> bytes:
    return encode_tlv(0x04, data)


def encode_null() -> bytes:
    return b"\x05\x00"


def encode_oid(oid_str: str) -> bytes:
    """Encode a dotted OID string (e.g. '2.16.840.1.101.3.4.2.1') as DER."""
    parts = [int(p) for p in oid_str.strip().split(".")]
    if len(parts) < 2:
        raise ValueError(f"Invalid OID: {oid_str!r}")
    first, second = parts[0], parts[1]
    if first > 2 or (first < 2 and second >= 40):
        raise ValueError(f"Invalid OID arc: {oid_str!r}")
    out = bytearray([40 * first + second])
    for arc in parts[2:]:
        if arc < 0:
            raise ValueError(f"Negative OID component in {oid_str!r}")
        if arc == 0:
            out.append(0)
            continue
        chunks: list[int] = []
        v = arc
        while v > 0:
            chunks.append(v & 0x7F)
            v >>= 7
        chunks.reverse()
        for idx, chunk in enumerate(chunks):
            if idx < len(chunks) - 1:
                out.append(chunk | 0x80)
            else:
                out.append(chunk)
    return encode_tlv(0x06, bytes(out))


def encode_utf8_string(text: str) -> bytes:
    return encode_tlv(0x0C, text.encode("utf-8"))


def encode_printable_string(text: str) -> bytes:
    return encode_tlv(0x13, text.encode("ascii"))


def encode_utc_time(dt: datetime) -> bytes:
    dt_utc = dt.astimezone(timezone.utc) if dt.tzinfo else dt.replace(tzinfo=timezone.utc)
    formatted = dt_utc.strftime("%y%m%d%H%M%SZ").encode("ascii")
    return encode_tlv(0x17, formatted)


def encode_sequence(*items: bytes) -> bytes:
    return encode_tlv(0x30, b"".join(items))


def encode_set(*items: bytes) -> bytes:
    """Encode a DER SET OF (elements strictly sorted lexicographically)."""
    sorted_items = sorted(items)
    return encode_tlv(0x31, b"".join(sorted_items))


def encode_context_explicit(tag_num: int, *items: bytes) -> bytes:
    return encode_tlv(0xA0 | tag_num, b"".join(items))


def encode_context_implicit(tag_num: int, body: bytes, constructed: bool = True) -> bytes:
    base = 0xA0 if constructed else 0x80
    return encode_tlv(base | tag_num, body)


def encode_algorithm_identifier(oid: str, include_null: bool = True) -> bytes:
    if include_null:
        return encode_sequence(encode_oid(oid), encode_null())
    return encode_sequence(encode_oid(oid))


# ---------------------------------------------------------------------------
# ASN.1 DER Primitives — Decoding
# ---------------------------------------------------------------------------

@dataclass
class DerNode:
    tag: int
    value: bytes
    raw: bytes
    children: list["DerNode"]


def parse_der(data: bytes, offset: int = 0) -> tuple[DerNode, int]:
    """Parse one ASN.1 DER TLV node starting at *offset*."""
    if offset >= len(data):
        raise ValueError("Unexpected end of DER input")

    start = offset
    tag = data[offset]
    offset += 1
    if (tag & 0x1F) == 0x1F:
        raise ValueError("High-tag-number DER tags are not supported")

    if offset >= len(data):
        raise ValueError("Truncated DER length byte")

    first_len = data[offset]
    offset += 1
    if first_len < 0x80:
        length = first_len
    else:
        num_octets = first_len & 0x7F
        if num_octets == 0:
            raise ValueError("Indefinite-length BER encoding is not valid DER")
        if offset + num_octets > len(data):
            raise ValueError("Truncated DER multi-byte length")
        length = int.from_bytes(data[offset : offset + num_octets], "big")
        offset += num_octets

    end = offset + length
    if end > len(data):
        raise ValueError("DER element length exceeds available data")

    value = data[offset:end]
    raw = data[start:end]
    children: list[DerNode] = []

    # Constructed bit (bit 5 = 0x20) indicates nested TLV children
    if tag & 0x20:
        pos = 0
        while pos < len(value):
            child, pos = parse_der(value, pos)
            children.append(child)

    return DerNode(tag=tag, value=value, raw=raw, children=children), end


def decode_oid(value: bytes) -> str:
    if not value:
        raise ValueError("Empty OID value")
    first = value[0]
    if first < 40:
        arcs = [0, first]
    elif first < 80:
        arcs = [1, first - 40]
    else:
        arcs = [2, first - 80]

    acc = 0
    for b in value[1:]:
        acc = (acc << 7) | (b & 0x7F)
        if not (b & 0x80):
            arcs.append(acc)
            acc = 0
    return ".".join(str(a) for a in arcs)


def decode_integer(value: bytes) -> int:
    if not value:
        raise ValueError("Empty INTEGER value")
    return int.from_bytes(value, "big", signed=True)


def decode_time(node: DerNode) -> datetime:
    text = node.value.decode("ascii")
    if node.tag == 0x17:  # UTCTime: YYMMDDHHMMSSZ
        yy = int(text[0:2])
        year = 2000 + yy if yy < 50 else 1900 + yy
        return datetime(
            year,
            int(text[2:4]),
            int(text[4:6]),
            int(text[6:8]),
            int(text[8:10]),
            int(text[10:12]),
            tzinfo=timezone.utc,
        )
    if node.tag == 0x18:  # GeneralizedTime: YYYYMMDDHHMMSSZ
        return datetime(
            int(text[0:4]),
            int(text[4:6]),
            int(text[6:8]),
            int(text[8:10]),
            int(text[10:12]),
            int(text[12:14]),
            tzinfo=timezone.utc,
        )
    raise ValueError(f"Unsupported ASN.1 time tag: 0x{node.tag:02x}")


def _decode_name_node(name_node: DerNode) -> dict[str, str]:
    result: dict[str, str] = {}
    for rdn in name_node.children:
        for atv in rdn.children:
            if len(atv.children) >= 2 and atv.children[0].tag == 0x06:
                oid = decode_oid(atv.children[0].value)
                label = OID_TO_NAME.get(oid, oid)
                result[label] = atv.children[1].value.decode("utf-8", errors="replace")
    return result


# ---------------------------------------------------------------------------
# X.509 v3 Self-Signed Certificate Builder & Parser
# ---------------------------------------------------------------------------

def _encode_rdn(oid: str, value: str, printable: bool = False) -> bytes:
    val_der = encode_printable_string(value) if printable else encode_utf8_string(value)
    return encode_set(encode_sequence(encode_oid(oid), val_der))


def build_self_signed_x509(
    rsa_key: RSA.RsaKey,
    common_name: str,
    organization: str = "Martabak Core Franchise",
    organizational_unit: str | None = None,
    country: str = "ID",
    valid_days: int = 365,
    not_before: datetime | None = None,
) -> bytes:
    """
    Build a DER-encoded X.509 v3 self-signed certificate signed with
    SHA256withRSA (PKCS#1 v1.5).
    """
    if not rsa_key.has_private():
        raise ValueError("An RSA private key is required to sign an X.509 certificate")

    now = (
        not_before.astimezone(timezone.utc)
        if not_before and not_before.tzinfo
        else (not_before.replace(tzinfo=timezone.utc) if not_before else datetime.now(timezone.utc))
    )
    # Backdate notBefore slightly (5 minutes) to tolerate clock skew in verifiers
    valid_from = now - timedelta(minutes=5)
    valid_to = now + timedelta(days=valid_days)

    # Positive 127-bit serial number (RFC 5280 §4.1.2.2)
    serial_number = secrets.randbits(127) | 1

    rdns = [
        _encode_rdn(OID_C, country[:2].upper(), printable=True),
        _encode_rdn(OID_O, organization),
    ]
    if organizational_unit:
        rdns.append(_encode_rdn(OID_OU, organizational_unit))
    rdns.append(_encode_rdn(OID_CN, common_name))
    name_der = encode_sequence(*rdns)

    # SubjectPublicKeyInfo DER from pycryptodome
    spki_der = rsa_key.public_key().export_key(format="DER")

    # X.509 v3 Extensions:
    # 1. BasicConstraints (critical=True, cA=FALSE -> empty SEQUENCE)
    ext_basic_constraints = encode_sequence(
        encode_oid(OID_EXT_BASIC_CONSTRAINTS),
        encode_boolean(True),
        encode_octet_string(encode_sequence()),
    )
    # 2. KeyUsage (critical=True, digitalSignature (bit 0) + nonRepudiation (bit 1) = 0xC0, 6 unused bits)
    ext_key_usage = encode_sequence(
        encode_oid(OID_EXT_KEY_USAGE),
        encode_boolean(True),
        encode_octet_string(encode_bit_string(b"\xc0", unused_bits=6)),
    )
    extensions_der = encode_context_explicit(
        3, encode_sequence(ext_basic_constraints, ext_key_usage)
    )

    sig_alg_der = encode_algorithm_identifier(OID_SHA256_WITH_RSA, include_null=True)

    tbs_certificate = encode_sequence(
        encode_context_explicit(0, encode_integer(2)),  # version = v3 (2)
        encode_integer(serial_number),
        sig_alg_der,
        name_der,  # issuer
        encode_sequence(encode_utc_time(valid_from), encode_utc_time(valid_to)),
        name_der,  # subject
        spki_der,
        extensions_der,
    )

    tbs_hash = SHA256.new(tbs_certificate)
    cert_signature = pkcs1_15.new(rsa_key).sign(tbs_hash)

    return encode_sequence(
        tbs_certificate,
        sig_alg_der,
        encode_bit_string(cert_signature, unused_bits=0),
    )


def public_key_fingerprint_sha256(public_key_pem: str) -> str:
    """Compute colon-separated uppercase SHA-256 fingerprint of an RSA public key's DER SPKI."""
    key = RSA.import_key(public_key_pem)
    spki_der = key.public_key().export_key(format="DER")
    digest = hashlib.sha256(spki_der).hexdigest().upper()
    return ":".join(digest[i : i + 2] for i in range(0, len(digest), 2))


def parse_x509_certificate(cert_der: bytes) -> dict[str, Any]:
    """
    Parse a DER-encoded X.509 certificate and explicitly verify its signature
    against its embedded SubjectPublicKeyInfo (self-signed verification).
    """
    root, end = parse_der(cert_der, 0)
    if root.tag != 0x30 or len(root.children) != 3:
        raise ValueError("Invalid X.509 Certificate structure")

    tbs_node, sig_alg_node, sig_val_node = root.children
    if tbs_node.tag != 0x30 or sig_val_node.tag != 0x03:
        raise ValueError("Malformed TBSCertificate or signatureValue")

    idx = 0
    # Optional explicit version [0]
    if tbs_node.children[idx].tag == 0xA0:
        idx += 1

    serial_node = tbs_node.children[idx]
    serial_number = decode_integer(serial_node.value)
    idx += 1

    # tbs.signature AlgorithmIdentifier
    idx += 1

    issuer_node = tbs_node.children[idx]
    issuer_dict = _decode_name_node(issuer_node)
    idx += 1

    validity_node = tbs_node.children[idx]
    not_before = decode_time(validity_node.children[0])
    not_after = decode_time(validity_node.children[1])
    idx += 1

    subject_node = tbs_node.children[idx]
    subject_dict = _decode_name_node(subject_node)
    idx += 1

    spki_node = tbs_node.children[idx]
    spki_der = spki_node.raw
    rsa_pub = RSA.import_key(spki_der)
    pub_pem = rsa_pub.public_key().export_key(format="PEM").decode("utf-8")
    spki_fp = hashlib.sha256(spki_der).hexdigest().upper()
    spki_fp_fmt = ":".join(spki_fp[i : i + 2] for i in range(0, len(spki_fp), 2))

    # Signature algorithm OID
    sig_alg_oid = decode_oid(sig_alg_node.children[0].value)

    # Signature bytes (strip leading unused-bits byte of BIT STRING)
    if not sig_val_node.value or sig_val_node.value[0] != 0:
        raise ValueError("Invalid certificate signature BIT STRING")
    sig_bytes = sig_val_node.value[1:]

    # Verify self-signature using SHA-256 + RSA PKCS#1 v1.5
    cert_sig_valid = False
    if sig_alg_oid == OID_SHA256_WITH_RSA:
        try:
            pkcs1_15.new(rsa_pub).verify(SHA256.new(tbs_node.raw), sig_bytes)
            cert_sig_valid = True
        except (ValueError, TypeError):
            cert_sig_valid = False

    return {
        "serial_number": serial_number,
        "serial_node_raw": serial_node.raw,
        "issuer_node_raw": issuer_node.raw,
        "issuer": issuer_dict,
        "subject": subject_dict,
        "not_before": not_before,
        "not_after": not_after,
        "public_key_pem": pub_pem,
        "public_key_bits": rsa_pub.size_in_bits(),
        "public_key_fingerprint": spki_fp_fmt,
        "signature_algorithm_oid": sig_alg_oid,
        "certificate_signature_valid": cert_sig_valid,
    }


# ---------------------------------------------------------------------------
# PKCS#7 / CMS SignedData (RFC 5652, detached) Builder & Verifier
# ---------------------------------------------------------------------------

def build_cms_signed_data(
    document_digest: bytes,
    rsa_key: RSA.RsaKey,
    cert_der: bytes,
    signing_time: datetime | None = None,
) -> bytes:
    """
    Explicitly build a DER-encoded PKCS#7 / CMS SignedData (detached) structure
    for PDF ``/SubFilter /adbe.pkcs7.detached``.
    """
    if len(document_digest) != 32:
        raise ValueError("document_digest must be a 32-byte SHA-256 digest")
    if not rsa_key.has_private():
        raise ValueError("RSA private key is required to generate CMS signature")

    cert_info = parse_x509_certificate(cert_der)
    sign_dt = (
        signing_time.astimezone(timezone.utc)
        if signing_time and signing_time.tzinfo
        else (signing_time.replace(tzinfo=timezone.utc) if signing_time else datetime.now(timezone.utc))
    )

    # SignedAttributes (RFC 5652 §5.3)
    attr_content_type = encode_sequence(
        encode_oid(OID_ATTR_CONTENT_TYPE),
        encode_set(encode_oid(OID_PKCS7_DATA)),
    )
    attr_signing_time = encode_sequence(
        encode_oid(OID_ATTR_SIGNING_TIME),
        encode_set(encode_utc_time(sign_dt)),
    )
    attr_message_digest = encode_sequence(
        encode_oid(OID_ATTR_MESSAGE_DIGEST),
        encode_set(encode_octet_string(document_digest)),
    )

    # DER SET requires lexicographical ordering of encoded Attribute elements
    sorted_attrs = sorted([attr_content_type, attr_signing_time, attr_message_digest])
    sorted_attrs_body = b"".join(sorted_attrs)

    # RFC 5652 §5.4: For signature computation, EXPLICIT SET OF tag (0x31) MUST be used
    signed_attrs_for_hash = encode_tlv(0x31, sorted_attrs_body)
    attrs_hash = SHA256.new(signed_attrs_for_hash)
    signature_bytes = pkcs1_15.new(rsa_key).sign(attrs_hash)

    # Inside SignerInfo, signedAttrs is tagged [0] IMPLICIT (0xA0)
    signed_attrs_implicit = encode_context_implicit(0, sorted_attrs_body, constructed=True)

    issuer_and_serial = encode_sequence(
        cert_info["issuer_node_raw"],
        cert_info["serial_node_raw"],
    )

    sha256_alg = encode_algorithm_identifier(OID_SHA256, include_null=True)
    rsa_alg = encode_algorithm_identifier(OID_RSA_ENCRYPTION, include_null=True)

    signer_info = encode_sequence(
        encode_integer(1),  # CMSVersion v1 (IssuerAndSerialNumber)
        issuer_and_serial,
        sha256_alg,
        signed_attrs_implicit,
        rsa_alg,
        encode_octet_string(signature_bytes),
    )

    signed_data = encode_sequence(
        encode_integer(1),  # version = 1
        encode_set(sha256_alg),  # digestAlgorithms
        encode_sequence(encode_oid(OID_PKCS7_DATA)),  # detached encapContentInfo
        encode_context_implicit(0, cert_der, constructed=True),  # certificates [0] IMPLICIT
        encode_set(signer_info),  # signerInfos
    )

    content_info = encode_sequence(
        encode_oid(OID_PKCS7_SIGNED_DATA),
        encode_context_explicit(0, signed_data),
    )
    return content_info


def parse_and_verify_cms_signed_data(
    cms_der: bytes,
    expected_document_digest: bytes,
    expected_public_key_pem: str | None = None,
) -> dict[str, Any]:
    """
    Explicitly parse a DER-encoded PKCS#7 / CMS SignedData payload and verify:
    1. Embedded X.509 certificate structure and self-signature.
    2. Message digest in SignedAttributes matches *expected_document_digest*
       using constant-time comparison.
    3. RSA PKCS#1 v1.5 (SHA-256) signature over DER(SET OF SignedAttributes).
    4. Optional match against *expected_public_key_pem*.
    """
    root, _ = parse_der(cms_der, 0)
    if root.tag != 0x30 or len(root.children) < 2:
        raise ValueError("Invalid CMS ContentInfo structure")

    content_type_oid = decode_oid(root.children[0].value)
    if content_type_oid != OID_PKCS7_SIGNED_DATA:
        raise ValueError(f"Expected CMS SignedData OID, got {content_type_oid}")

    if root.children[1].tag != 0xA0 or not root.children[1].children:
        raise ValueError("Missing SignedData explicit [0] wrapper")

    signed_data = root.children[1].children[0]
    if signed_data.tag != 0x30 or len(signed_data.children) < 4:
        raise ValueError("Malformed CMS SignedData sequence")

    # Locate optional certificates [0] IMPLICIT and signerInfos SET
    certificates: list[dict[str, Any]] = []
    signer_infos_node: DerNode | None = None

    for child in signed_data.children[3:]:
        if child.tag == 0xA0:
            for cert_node in child.children:
                certificates.append(parse_x509_certificate(cert_node.raw))
        elif child.tag == 0x31:
            signer_infos_node = child

    if not certificates:
        raise ValueError("CMS SignedData does not contain an embedded X.509 certificate")
    if signer_infos_node is None or not signer_infos_node.children:
        raise ValueError("CMS SignedData does not contain any SignerInfo entries")

    signer_info = signer_infos_node.children[0]
    if signer_info.tag != 0x30 or len(signer_info.children) < 5:
        raise ValueError("Malformed CMS SignerInfo structure")

    # Parse SignerInfo fields
    # [0]=version, [1]=sid, [2]=digestAlgorithm, [3]=optional signedAttrs [0], next=sigAlg, next=signature
    sid_node = signer_info.children[1]
    digest_alg_node = signer_info.children[2]
    digest_alg_oid = decode_oid(digest_alg_node.children[0].value)
    if digest_alg_oid != OID_SHA256:
        raise ValueError(f"Unsupported CMS digest algorithm OID: {digest_alg_oid}")

    idx = 3
    signed_attrs_node: DerNode | None = None
    if signer_info.children[idx].tag == 0xA0:
        signed_attrs_node = signer_info.children[idx]
        idx += 1

    if idx + 1 >= len(signer_info.children):
        raise ValueError("Truncated CMS SignerInfo: missing signatureAlgorithm or signature")

    sig_alg_node = signer_info.children[idx]
    sig_alg_oid = decode_oid(sig_alg_node.children[0].value)
    signature_node = signer_info.children[idx + 1]
    if signature_node.tag != 0x04:
        raise ValueError("CMS SignerInfo signature must be an OCTET STRING")
    signature_bytes = signature_node.value

    if sig_alg_oid not in {OID_RSA_ENCRYPTION, OID_SHA256_WITH_RSA}:
        raise ValueError(f"Unsupported CMS signature algorithm OID: {sig_alg_oid}")

    # Match SignerIdentifier (IssuerAndSerialNumber) against embedded certificates
    matched_cert = certificates[0]
    if sid_node.tag == 0x30 and len(sid_node.children) == 2:
        sid_issuer_raw = sid_node.children[0].raw
        sid_serial_raw = sid_node.children[1].raw
        for cert in certificates:
            if (
                cert["issuer_node_raw"] == sid_issuer_raw
                and cert["serial_node_raw"] == sid_serial_raw
            ):
                matched_cert = cert
                break

    # Extract SignedAttributes
    embedded_digest: bytes | None = None
    signing_time: datetime | None = None
    attr_content_type: str | None = None

    if signed_attrs_node is None:
        raise ValueError("CMS SignerInfo is missing required signedAttrs")

    for attr in signed_attrs_node.children:
        if attr.tag != 0x30 or len(attr.children) < 2:
            continue
        attr_oid = decode_oid(attr.children[0].value)
        attr_vals = attr.children[1]
        if not attr_vals.children:
            continue
        first_val = attr_vals.children[0]
        if attr_oid == OID_ATTR_MESSAGE_DIGEST and first_val.tag == 0x04:
            embedded_digest = first_val.value
        elif attr_oid == OID_ATTR_SIGNING_TIME and first_val.tag in (0x17, 0x18):
            signing_time = decode_time(first_val)
        elif attr_oid == OID_ATTR_CONTENT_TYPE and first_val.tag == 0x06:
            attr_content_type = decode_oid(first_val.value)

    if embedded_digest is None:
        raise ValueError("CMS signedAttrs is missing messageDigest attribute")

    digest_match = hmac.compare_digest(embedded_digest, expected_document_digest)

    # RFC 5652 §5.4: Re-tag signedAttrs from [0] IMPLICIT (0xA0) to SET OF (0x31)
    signed_attrs_set_der = encode_tlv(0x31, signed_attrs_node.value)
    rsa_pub = RSA.import_key(matched_cert["public_key_pem"])

    signature_valid = False
    try:
        pkcs1_15.new(rsa_pub).verify(SHA256.new(signed_attrs_set_der), signature_bytes)
        signature_valid = True
    except (ValueError, TypeError):
        signature_valid = False

    expected_key_match: bool | None = None
    if expected_public_key_pem:
        expected_fp = public_key_fingerprint_sha256(expected_public_key_pem)
        expected_key_match = hmac.compare_digest(
            expected_fp, matched_cert["public_key_fingerprint"]
        )

    return {
        "digest_match": digest_match,
        "signature_valid": signature_valid,
        "certificate_signature_valid": matched_cert["certificate_signature_valid"],
        "expected_key_match": expected_key_match,
        "embedded_digest_hex": embedded_digest.hex(),
        "computed_digest_hex": expected_document_digest.hex(),
        "signing_time": signing_time.isoformat() if signing_time else None,
        "content_type_oid": attr_content_type,
        "digest_algorithm": "SHA-256",
        "signature_algorithm": "RSA-PKCS1v1.5-SHA256",
        "signer_subject": matched_cert["subject"],
        "certificate_not_before": matched_cert["not_before"].isoformat(),
        "certificate_not_after": matched_cert["not_after"].isoformat(),
        "public_key_pem": matched_cert["public_key_pem"],
        "public_key_bits": matched_cert["public_key_bits"],
        "public_key_fingerprint": matched_cert["public_key_fingerprint"],
    }
