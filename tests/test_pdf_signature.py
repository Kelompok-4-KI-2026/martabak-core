"""
tests/test_pdf_signature.py
===========================
Unit tests for Tugas 3: Explicit ASN.1 DER / X.509 / PKCS#7 (CMS) engine
and PDF Incremental Update Digital Signature & Verification.
"""

from __future__ import annotations

import hashlib
import shutil
import subprocess
import tempfile
import zlib

import pytest

from core.asymmetric_engine import AsymmetricEngine
from core.asn1_der import (
    OID_SHA256,
    build_cms_signed_data,
    build_self_signed_x509,
    decode_oid,
    encode_oid,
    parse_and_verify_cms_signed_data,
    parse_der,
    parse_x509_certificate,
)
from core.pdf_signer import sign_pdf_bytes, verify_pdf_signature


def _make_minimal_classic_pdf(body_text: str = "Martabak Core Official SOP v1") -> bytes:
    """Build a valid minimal PDF 1.4 document with classic xref table."""
    stream_data = f"BT /F1 12 Tf 72 720 Td ({body_text}) Tj ET".encode("latin-1")
    objects = [
        b"1 0 obj\n<< /Type /Catalog /Pages 2 0 R >>\nendobj\n",
        b"2 0 obj\n<< /Type /Pages /Kids [3 0 R] /Count 1 >>\nendobj\n",
        (
            b"3 0 obj\n<< /Type /Page /Parent 2 0 R /MediaBox [0 0 612 792] "
            b"/Contents 4 0 R /Resources << /Font << /F1 5 0 R >> >> >>\nendobj\n"
        ),
        (
            f"4 0 obj\n<< /Length {len(stream_data)} >>\nstream\n".encode("ascii")
            + stream_data
            + b"\nendstream\nendobj\n"
        ),
        b"5 0 obj\n<< /Type /Font /Subtype /Type1 /BaseFont /Helvetica >>\nendobj\n",
    ]
    buf = bytearray(b"%PDF-1.4\n%\xe2\xe3\xcf\xd3\n")
    offsets = []
    for obj in objects:
        offsets.append(len(buf))
        buf.extend(obj)

    xref_pos = len(buf)
    buf.extend(f"xref\n0 {len(objects) + 1}\n".encode("ascii"))
    buf.extend(b"0000000000 65535 f \n")
    for off in offsets:
        buf.extend(f"{off:010d} 00000 n \n".encode("ascii"))
    buf.extend(
        f"trailer\n<< /Size {len(objects) + 1} /Root 1 0 R >>\nstartxref\n{xref_pos}\n%%EOF\n".encode("ascii")
    )
    return bytes(buf)


def _make_minimal_xref_stream_pdf() -> bytes:
    """Build a valid minimal PDF 1.7 document using an XRef stream and compressed /ObjStm Catalog."""
    buf = bytearray(b"%PDF-1.7\n%\xe2\xe3\xcf\xd3\n")

    # Object 1 (Catalog) and Object 2 (Pages) compressed inside Object 4 (/ObjStm)
    obj1_body = b"<< /Type /Catalog /Pages 2 0 R >>"
    obj2_body = b"<< /Type /Pages /Kids [3 0 R] /Count 1 >>"
    header = f"1 0 2 {len(obj1_body) + 1} ".encode("ascii")
    objstm_raw = header + obj1_body + b" " + obj2_body
    objstm_compressed = zlib.compress(objstm_raw)

    off3 = len(buf)
    buf.extend(b"3 0 obj\n<< /Type /Page /Parent 2 0 R /MediaBox [0 0 612 792] >>\nendobj\n")

    off4 = len(buf)
    buf.extend(
        f"4 0 obj\n<< /Type /ObjStm /N 2 /First {len(header)} /Filter /FlateDecode /Length {len(objstm_compressed)} >>\nstream\n".encode("ascii")
        + objstm_compressed
        + b"\nendstream\nendobj\n"
    )

    xref_off = len(buf)
    # XRef stream object 5 covering objects 0..5 with /W [1 4 1]
    entries = bytearray()
    entries.extend(b"\x00\x00\x00\x00\x00\xff")  # obj 0 free
    entries.extend(b"\x02\x00\x00\x00\x04\x00")  # obj 1 in ObjStm 4 idx 0
    entries.extend(b"\x02\x00\x00\x00\x04\x01")  # obj 2 in ObjStm 4 idx 1
    entries.extend(b"\x01" + off3.to_bytes(4, "big") + b"\x00")
    entries.extend(b"\x01" + off4.to_bytes(4, "big") + b"\x00")
    entries.extend(b"\x01" + xref_off.to_bytes(4, "big") + b"\x00")

    buf.extend(
        f"5 0 obj\n<< /Type /XRef /Size 6 /Root 1 0 R /W [1 4 1] /Length {len(entries)} >>\nstream\n".encode("ascii")
        + bytes(entries)
        + b"\nendstream\nendobj\n"
    )
    buf.extend(f"startxref\n{xref_off}\n%%EOF\n".encode("ascii"))
    return bytes(buf)


@pytest.fixture(scope="module")
def rsa_keypair_2048():
    return AsymmetricEngine.generate_keypair(key_size=2048)


@pytest.fixture(scope="module")
def rsa_keypair_encrypted():
    return AsymmetricEngine.generate_keypair(key_size=2048, passphrase="rahasia-martabak-2026")


def test_asn1_oid_roundtrip():
    encoded = encode_oid(OID_SHA256)
    node, end = parse_der(encoded, 0)
    assert end == len(encoded)
    assert node.tag == 0x06
    assert decode_oid(node.value) == OID_SHA256


def test_x509_and_cms_signed_data_roundtrip(rsa_keypair_2048):
    rsa_key = AsymmetricEngine._import_rsa_key(rsa_keypair_2048["private_key_pem"])
    cert_der = build_self_signed_x509(
        rsa_key,
        common_name="mitra_jakarta",
        organizational_unit="Outlet Kemang",
    )
    cert_info = parse_x509_certificate(cert_der)
    assert cert_info["certificate_signature_valid"] is True
    assert cert_info["subject"]["CN"] == "mitra_jakarta"
    assert cert_info["subject"]["OU"] == "Outlet Kemang"

    payload = b"Kontrak Kemitraan Martabak Core 2026"
    digest = hashlib.sha256(payload).digest()
    cms_der = build_cms_signed_data(digest, rsa_key, cert_der)

    verified = parse_and_verify_cms_signed_data(
        cms_der, digest, expected_public_key_pem=rsa_keypair_2048["public_key_pem"]
    )
    assert verified["digest_match"] is True
    assert verified["signature_valid"] is True
    assert verified["certificate_signature_valid"] is True
    assert verified["expected_key_match"] is True


def test_sign_and_verify_classic_pdf_roundtrip(rsa_keypair_2048):
    pdf = _make_minimal_classic_pdf()
    sign_res = sign_pdf_bytes(
        pdf_bytes=pdf,
        private_key_pem=rsa_keypair_2048["private_key_pem"],
        signer_name="Budi Santoso",
        signer_outlet="Cabang Bandung Dago",
        reason="Persetujuan SOP Dapur",
        location="Bandung, Indonesia",
    )

    signed_pdf = sign_res["signed_pdf_bytes"]
    assert signed_pdf.startswith(pdf)  # Incremental update preserves original bytes verbatim
    assert b"/SubFilter /adbe.pkcs7.detached" in signed_pdf
    assert b"/ByteRange [" in signed_pdf

    verify_res = verify_pdf_signature(
        signed_pdf, expected_public_key_pem=rsa_keypair_2048["public_key_pem"]
    )
    assert verify_res["is_valid"] is True
    assert verify_res["status"] == "VALID"
    assert verify_res["digest_match"] is True
    assert verify_res["signature_valid"] is True
    assert verify_res["covers_whole_document"] is True
    assert verify_res["wraps_contents_tightly"] is True
    assert verify_res["expected_key_match"] is True
    assert verify_res["signer_name"] == "Budi Santoso"
    assert verify_res["reason"] == "Persetujuan SOP Dapur"
    assert verify_res["location"] == "Bandung, Indonesia"
    assert verify_res["document_sha256"] == sign_res["document_sha256"]


def test_sign_and_verify_encrypted_private_key(rsa_keypair_encrypted):
    pdf = _make_minimal_classic_pdf("Resep Adonan Rahasia")
    with pytest.raises(ValueError, match="passphrase"):
        sign_pdf_bytes(pdf, rsa_keypair_encrypted["private_key_pem"], signer_name="Chef HQ")

    sign_res = sign_pdf_bytes(
        pdf_bytes=pdf,
        private_key_pem=rsa_keypair_encrypted["private_key_pem"],
        passphrase="rahasia-martabak-2026",
        signer_name="Chef HQ",
    )
    verify_res = verify_pdf_signature(sign_res["signed_pdf_bytes"])
    assert verify_res["is_valid"] is True
    assert verify_res["status"] == "VALID"


def test_sign_and_verify_modern_xref_stream_pdf(rsa_keypair_2048):
    modern_pdf = _make_minimal_xref_stream_pdf()
    sign_res = sign_pdf_bytes(
        pdf_bytes=modern_pdf,
        private_key_pem=rsa_keypair_2048["private_key_pem"],
        signer_name="Admin Pusat",
    )
    signed_pdf = sign_res["signed_pdf_bytes"]
    assert b"/Type /XRef" in signed_pdf[len(modern_pdf) :]

    verify_res = verify_pdf_signature(signed_pdf)
    assert verify_res["is_valid"] is True
    assert verify_res["status"] == "VALID"
    assert verify_res["covers_whole_document"] is True


def test_tamper_detection_content_modification(rsa_keypair_2048):
    pdf = _make_minimal_classic_pdf("Nilai Kontrak: Rp 100.000.000")
    signed_pdf = sign_pdf_bytes(
        pdf, rsa_keypair_2048["private_key_pem"], signer_name="Direktur"
    )["signed_pdf_bytes"]

    # Tamper a single character in the PDF content stream
    tampered_pdf = signed_pdf.replace(b"Rp 100.000.000", b"Rp 900.000.000")
    assert tampered_pdf != signed_pdf

    verify_res = verify_pdf_signature(tampered_pdf)
    assert verify_res["is_valid"] is False
    assert verify_res["status"] == "TAMPERED"
    assert verify_res["digest_match"] is False


def test_tamper_detection_trailing_bytes_shadow_attack(rsa_keypair_2048):
    pdf = _make_minimal_classic_pdf("Perjanjian Franchise")
    signed_pdf = sign_pdf_bytes(
        pdf, rsa_keypair_2048["private_key_pem"], signer_name="Mitra A"
    )["signed_pdf_bytes"]

    # Append unauthorized bytes after %%EOF (outside signed ByteRange)
    shadow_tampered = signed_pdf + b"\n% injected unsigned incremental data\n"
    verify_res = verify_pdf_signature(shadow_tampered)
    assert verify_res["is_valid"] is False
    assert verify_res["status"] == "TAMPERED"
    assert verify_res["covers_whole_document"] is False
    assert verify_res["trailing_unsigned_bytes"] > 0


def test_tamper_detection_corrupted_signature_bytes(rsa_keypair_2048):
    pdf = _make_minimal_classic_pdf()
    signed_pdf = bytearray(
        sign_pdf_bytes(pdf, rsa_keypair_2048["private_key_pem"], signer_name="Mitra B")[
            "signed_pdf_bytes"
        ]
    )

    # Flip a hex nibble inside /Contents <...> near the end of the CMS signature bytes
    idx = signed_pdf.find(b"/Contents <") + len(b"/Contents <") + 40
    signed_pdf[idx] = ord("F") if signed_pdf[idx] != ord("F") else ord("0")

    verify_res = verify_pdf_signature(bytes(signed_pdf))
    assert verify_res["is_valid"] is False
    assert verify_res["status"] in {"CORRUPTED_SIGNATURE", "INVALID_SIGNATURE", "TAMPERED"}


def test_verify_key_mismatch_and_unsigned_and_invalid_pdf(rsa_keypair_2048, rsa_keypair_encrypted):
    pdf = _make_minimal_classic_pdf()
    assert verify_pdf_signature(pdf)["status"] == "UNSIGNED"
    assert verify_pdf_signature(b"Not a PDF file")["status"] == "INVALID_PDF"

    signed_pdf = sign_pdf_bytes(
        pdf, rsa_keypair_2048["private_key_pem"], signer_name="Signer A"
    )["signed_pdf_bytes"]

    res = verify_pdf_signature(
        signed_pdf, expected_public_key_pem=rsa_keypair_encrypted["public_key_pem"]
    )
    assert res["is_valid"] is False
    assert res["status"] == "KEY_MISMATCH"
    assert res["expected_key_match"] is False


@pytest.mark.skipif(shutil.which("openssl") is None, reason="openssl CLI not available")
def test_openssl_cms_interoperability_on_signed_pdf(rsa_keypair_2048):
    """Verify the exact /ByteRange + /Contents embedded in our PDF using OpenSSL CMS."""
    pdf = _make_minimal_classic_pdf("OpenSSL Interop Check")
    sign_res = sign_pdf_bytes(
        pdf, rsa_keypair_2048["private_key_pem"], signer_name="Interop Tester"
    )
    signed_pdf = sign_res["signed_pdf_bytes"]
    r0, r1, r2, r3 = sign_res["byte_range"]

    signed_data_bytes = signed_pdf[r0 : r0 + r1] + signed_pdf[r2 : r2 + r3]
    contents_hex = signed_pdf[r1 + 1 : r2 - 1]
    raw_contents = bytes.fromhex(contents_hex.decode("ascii"))
    _, der_end = parse_der(raw_contents, 0)
    cms_der = raw_contents[:der_end]

    with tempfile.NamedTemporaryFile(suffix=".p7s") as f_cms, tempfile.NamedTemporaryFile(
        suffix=".bin"
    ) as f_content:
        f_cms.write(cms_der)
        f_cms.flush()
        f_content.write(signed_data_bytes)
        f_content.flush()

        proc = subprocess.run(
            [
                "openssl",
                "cms",
                "-verify",
                "-binary",
                "-inform",
                "DER",
                "-in",
                f_cms.name,
                "-content",
                f_content.name,
                "-noverify",
                "-out",
                "/dev/null",
            ],
            capture_output=True,
            text=True,
        )
        assert proc.returncode == 0, f"OpenSSL CMS verification failed: {proc.stderr}"
