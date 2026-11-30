"""
tests/test_signature_api.py
===========================
Integration tests for Tugas 3: PDF Digital Signature API endpoints.
"""

from __future__ import annotations

import io
import uuid

from fastapi.testclient import TestClient
import pytest

from core.asymmetric_engine import AsymmetricEngine
from database import init_db
from main import app
from tests.test_pdf_signature import _make_minimal_classic_pdf

client = TestClient(app)


@pytest.fixture(autouse=True)
def setup_database():
    init_db()
    yield


def _create_user(prefix: str, outlet_name: str):
    uniq = uuid.uuid4().hex[:8]
    username = f"{prefix}_{uniq}"
    email = f"{username}@martabak.id"
    password = "StrongPassphrase123!"

    reg = client.post(
        "/api/v1/auth/register",
        json={
            "username": username,
            "email": email,
            "password": password,
            "full_name": f"Manajer {prefix}",
            "outlet_name": outlet_name,
        },
    )
    assert reg.status_code == 200, reg.text

    login = client.post(
        "/api/v1/auth/login",
        data={"username": username, "password": password},
    )
    assert login.status_code == 200, login.text
    token = login.json()["access_token"]
    return {
        "id": login.json()["user"]["id"],
        "username": username,
        "headers": {"Authorization": f"Bearer {token}"},
    }


def test_key_status_and_sign_requires_keypair():
    user = _create_user("sig_nokey", "Cabang Solo")
    pdf = _make_minimal_classic_pdf("Kontrak Mitra Solo")

    # 1. Check key status -> False initially
    st = client.get("/api/v1/signature/key-status", headers=user["headers"])
    assert st.status_code == 200
    assert st.json()["has_keypair"] is False

    # 2. Attempting to sign without a registered keypair must fail cleanly
    stranger_kp = AsymmetricEngine.generate_keypair(2048)
    sign_fail = client.post(
        "/api/v1/signature/sign",
        headers=user["headers"],
        data={"private_key_pem": stranger_kp["private_key_pem"]},
        files={"file": ("kontrak.pdf", io.BytesIO(pdf), "application/pdf")},
    )
    assert sign_fail.status_code == 400
    assert "belum memiliki pasangan kunci" in sign_fail.json()["detail"].lower()


def test_full_sign_verify_tamper_and_history_flow():
    user = _create_user("sig_owner", "Cabang Jakarta Pusat")
    pdf = _make_minimal_classic_pdf("Perjanjian Franchise Rp 250.000.000")

    # 1. Generate RSA keypair for user
    gen = client.post(
        "/api/v1/share/generate-keypair",
        headers=user["headers"],
        json={"key_size": 2048, "register_public_key": True},
    )
    assert gen.status_code == 200, gen.text
    kp = gen.json()

    # 2. Check key status -> True with fingerprint
    st = client.get("/api/v1/signature/key-status", headers=user["headers"])
    assert st.status_code == 200
    st_body = st.json()
    assert st_body["has_keypair"] is True
    assert st_body["key_bits"] == 2048
    assert st_body["public_key_fingerprint"]

    # 3. Reject signing with a mismatched private key
    wrong_kp = AsymmetricEngine.generate_keypair(2048)
    mismatch_res = client.post(
        "/api/v1/signature/sign",
        headers=user["headers"],
        data={"private_key_pem": wrong_kp["private_key_pem"]},
        files={"file": ("kontrak.pdf", io.BytesIO(pdf), "application/pdf")},
    )
    assert mismatch_res.status_code == 400
    assert "tidak cocok" in mismatch_res.json()["detail"].lower()

    # 4. Sign uploaded PDF & save a copy to Vault
    sign_res = client.post(
        "/api/v1/signature/sign",
        headers=user["headers"],
        data={
            "private_key_pem": kp["private_key_pem"],
            "reason": "Persetujuan Resmi HQ",
            "location": "Jakarta",
            "save_to_vault": "true",
            "cipher_choice": "AES",
        },
        files={"file": ("kontrak_mitra.pdf", io.BytesIO(pdf), "application/pdf")},
    )
    assert sign_res.status_code == 200, sign_res.text
    assert sign_res.headers["content-type"] == "application/pdf"
    assert "X-Document-SHA256" in sign_res.headers
    assert "X-Vault-File-Id" in sign_res.headers
    signed_pdf_bytes = sign_res.content
    assert signed_pdf_bytes.startswith(b"%PDF-")

    # 5. Public verification (NO Authorization header — third-party verifier!)
    verify_ok = client.post(
        "/api/v1/signature/verify",
        files={"file": ("kontrak_mitra_signed.pdf", io.BytesIO(signed_pdf_bytes), "application/pdf")},
    )
    assert verify_ok.status_code == 200, verify_ok.text
    v_body = verify_ok.json()
    assert v_body["is_valid"] is True
    assert v_body["status"] == "VALID"
    assert v_body["digest_match"] is True
    assert v_body["signature_valid"] is True
    assert v_body["covers_whole_document"] is True
    assert v_body["registered_signer"] is not None
    assert v_body["registered_signer"]["username"] == user["username"]
    assert v_body["registered_signer"]["outlet_name"] == "Cabang Jakarta Pusat"

    # 6. Tamper the signed PDF and verify publicly -> TAMPERED!
    tampered_pdf = signed_pdf_bytes.replace(b"Rp 250.000.000", b"Rp 950.000.000")
    verify_tampered = client.post(
        "/api/v1/signature/verify",
        files={"file": ("tampered.pdf", io.BytesIO(tampered_pdf), "application/pdf")},
    )
    assert verify_tampered.status_code == 200
    vt_body = verify_tampered.json()
    assert vt_body["is_valid"] is False
    assert vt_body["status"] == "TAMPERED"
    assert vt_body["digest_match"] is False

    # 7. Check signature history audit trail
    hist = client.get("/api/v1/signature/history", headers=user["headers"])
    assert hist.status_code == 200
    records = hist.json()
    assert len(records) >= 1
    assert records[0]["original_filename"] == "kontrak_mitra.pdf"
    assert records[0]["signed_filename"] == "kontrak_mitra_signed.pdf"
    assert records[0]["subfilter"] == "adbe.pkcs7.detached"


def test_sign_existing_vault_pdf():
    user = _create_user("sig_vault", "Cabang Surabaya")
    pdf = _make_minimal_classic_pdf("SOP Dapur Cabang Surabaya")

    gen = client.post(
        "/api/v1/share/generate-keypair",
        headers=user["headers"],
        json={"key_size": 2048, "register_public_key": True},
    )
    kp = gen.json()

    # Upload PDF into Vault first
    up = client.post(
        "/api/v1/vault/upload",
        headers=user["headers"],
        data={"file_type": "office_doc", "cipher_choice": "AES"},
        files={"file": ("sop_dapur.pdf", io.BytesIO(pdf), "application/pdf")},
    )
    assert up.status_code == 200
    file_id = up.json()["file_id"]

    # Sign directly from Vault
    sign_res = client.post(
        f"/api/v1/signature/sign-vault/{file_id}",
        headers=user["headers"],
        data={
            "private_key_pem": kp["private_key_pem"],
            "reason": "Otorisasi SOP",
        },
    )
    assert sign_res.status_code == 200, sign_res.text
    verify_res = client.post(
        "/api/v1/signature/verify",
        files={"file": ("sop_dapur_signed.pdf", io.BytesIO(sign_res.content), "application/pdf")},
    )
    assert verify_res.status_code == 200
    assert verify_res.json()["is_valid"] is True
    assert verify_res.json()["status"] == "VALID"


def test_public_verify_html_page_renders_without_login():
    resp = client.get("/verify")
    assert resp.status_code == 200
    assert "Verifikasi keabsahan" in resp.text
    assert "/api/v1/signature/verify" in resp.text
