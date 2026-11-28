from datetime import datetime, timedelta
import hashlib
import io
import uuid

from fastapi.testclient import TestClient
import pytest

from core.asymmetric_engine import AsymmetricEngine
from database import SessionLocal, init_db
from main import app
from models.shared_access import SharedAccessGrant

client = TestClient(app)


@pytest.fixture(autouse=True)
def setup_database():
    init_db()
    yield


def _create_authenticated_user(prefix: str, outlet_name: str):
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
            "full_name": f"Pengelola {prefix}",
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
    user_id = login.json()["user"]["id"]
    return {
        "id": user_id,
        "username": username,
        "headers": {"Authorization": f"Bearer {token}"},
    }


def _upload_file(headers: dict, filename: str, content: bytes, cipher: str = "AES"):
    res = client.post(
        "/api/v1/vault/upload",
        headers=headers,
        data={"file_type": "office_doc", "cipher_choice": cipher},
        files={"file": (filename, io.BytesIO(content), "application/octet-stream")},
    )
    assert res.status_code == 200, res.text
    return res.json()["file_id"]


def test_public_key_registration_and_validation():
    user = _create_authenticated_user("pkuser", "Cabang Kemang")
    keypair = AsymmetricEngine.generate_keypair(2048)

    # Reject accidentally uploading private key
    bad = client.post(
        "/api/v1/share/public-key",
        headers=user["headers"],
        json={"public_key_pem": keypair["private_key_pem"]},
    )
    assert bad.status_code == 400

    # Accept valid RSA-2048 public key
    ok = client.post(
        "/api/v1/share/public-key",
        headers=user["headers"],
        json={"public_key_pem": keypair["public_key_pem"]},
    )
    assert ok.status_code == 200
    assert ok.json()["status"] == "success"

    status_res = client.get("/api/v1/share/public-key", headers=user["headers"])
    assert status_res.status_code == 200
    assert status_res.json()["has_public_key"] is True


def test_full_cross_user_share_approve_unlock_and_revoke_flow():
    hq = _create_authenticated_user("hq", "Kantor Pusat HQ")
    outlet = _create_authenticated_user("bintaro", "Outlet Bintaro")
    intruder = _create_authenticated_user("intruder", "Outlet Liar")

    secret_recipe = (
        b"FORMULA ADONAN MARTABAK MANIS V2 - GULA AREN + MENTEGA WIJSMAN\n" * 20
    )
    expected_sha256 = hashlib.sha256(secret_recipe).hexdigest()
    file_id = _upload_file(hq["headers"], "resep_inti_hq.txt", secret_recipe, cipher="AES")

    # Outlet generates keypair (server registers public key, returns private key once)
    keygen_res = client.post(
        "/api/v1/share/generate-keypair",
        headers=outlet["headers"],
        json={"key_size": 2048, "passphrase": "bintaro-key-pass", "register_public_key": True},
    )
    assert keygen_res.status_code == 200
    outlet_private_pem = keygen_res.json()["private_key_pem"]

    # Catalog shows HQ's file to Outlet, without leaking plaintext/key
    cat_res = client.get("/api/v1/share/catalog", headers=outlet["headers"])
    assert cat_res.status_code == 200
    assert any(item["file_id"] == file_id for item in cat_res.json())

    # Owner cannot request access to own file
    self_req = client.post(
        "/api/v1/share/request",
        headers=hq["headers"],
        json={"file_id": file_id, "reason": "self test"},
    )
    assert self_req.status_code == 400

    # Outlet submits request
    req_res = client.post(
        "/api/v1/share/request",
        headers=outlet["headers"],
        json={"file_id": file_id, "reason": "Audit operasional outlet Bintaro"},
    )
    assert req_res.status_code == 200
    request_id = req_res.json()["request_id"]

    # Duplicate pending request is blocked
    dup_res = client.post(
        "/api/v1/share/request",
        headers=outlet["headers"],
        json={"file_id": file_id, "reason": "Duplicate"},
    )
    assert dup_res.status_code == 400

    # Intruder cannot approve HQ's incoming request
    bad_approve = client.post(
        f"/api/v1/share/requests/{request_id}/approve",
        headers=intruder["headers"],
    )
    assert bad_approve.status_code == 403

    # Requester cannot self-approve
    self_approve = client.post(
        f"/api/v1/share/requests/{request_id}/approve",
        headers=outlet["headers"],
    )
    assert self_approve.status_code == 403

    # HQ approves request -> returns armored MARTABAK-SHARE- package
    approve_res = client.post(
        f"/api/v1/share/requests/{request_id}/approve",
        headers=hq["headers"],
    )
    assert approve_res.status_code == 200
    approve_data = approve_res.json()
    armored_token = approve_data["armored_oob_package"]
    grant_id = approve_data["grant_id"]
    assert armored_token.startswith("MARTABAK-SHARE-")

    # Verify stored grant has encrypted_symmetric_key and NOT plaintext key
    with SessionLocal() as db:
        grant_row = db.query(SharedAccessGrant).filter(SharedAccessGrant.id == grant_id).first()
        assert grant_row is not None
        assert len(bytes.fromhex(grant_row.encrypted_symmetric_key)) == 256  # RSA-2048 OAEP block

    # Intruder cannot unlock even if they somehow obtained the armored token & private key
    intruder_unlock = client.post(
        "/api/v1/share/unlock",
        headers=intruder["headers"],
        json={
            "armored_token": armored_token,
            "private_key_pem": outlet_private_pem,
            "passphrase": "bintaro-key-pass",
        },
    )
    assert intruder_unlock.status_code == 403

    # Wrong passphrase fails with 400
    wrong_pass = client.post(
        "/api/v1/share/unlock",
        headers=outlet["headers"],
        json={
            "armored_token": armored_token,
            "private_key_pem": outlet_private_pem,
            "passphrase": "wrong",
        },
    )
    assert wrong_pass.status_code == 400

    # Outlet unlocks with armored token + private key + passphrase
    unlock_res = client.post(
        "/api/v1/share/unlock",
        headers=outlet["headers"],
        json={
            "armored_token": armored_token,
            "private_key_pem": outlet_private_pem,
            "passphrase": "bintaro-key-pass",
        },
    )
    assert unlock_res.status_code == 200
    assert unlock_res.content == secret_recipe
    assert unlock_res.headers["x-content-sha256"] == expected_sha256

    # Outlet can also download via grant endpoint
    grant_dl = client.post(
        f"/api/v1/share/grants/{grant_id}/download",
        headers=outlet["headers"],
        json={"private_key_pem": outlet_private_pem, "passphrase": "bintaro-key-pass"},
    )
    assert grant_dl.status_code == 200
    assert grant_dl.content == secret_recipe

    # HQ revokes access -> subsequent unlock & download must be rejected
    revoke_res = client.post(
        f"/api/v1/share/requests/{request_id}/revoke",
        headers=hq["headers"],
    )
    assert revoke_res.status_code == 200

    after_revoke = client.post(
        "/api/v1/share/unlock",
        headers=outlet["headers"],
        json={
            "armored_token": armored_token,
            "private_key_pem": outlet_private_pem,
            "passphrase": "bintaro-key-pass",
        },
    )
    assert after_revoke.status_code == 403


def test_reject_and_expired_grant_enforcement():
    owner = _create_authenticated_user("owner", "Outlet Pusat")
    requester = _create_authenticated_user("req", "Outlet Depok")
    kp = AsymmetricEngine.generate_keypair(2048)

    client.post(
        "/api/v1/share/public-key",
        headers=requester["headers"],
        json={"public_key_pem": kp["public_key_pem"]},
    )

    file_id = _upload_file(owner["headers"], "ktp_mitra.png", b"PNG_BINARY_STUB_DATA", cipher="AES")

    # 1. Rejection flow + state machine check
    req1 = client.post(
        "/api/v1/share/request",
        headers=requester["headers"],
        json={"file_id": file_id, "reason": "Permintaan 1"},
    ).json()["request_id"]

    rej = client.post(f"/api/v1/share/requests/{req1}/reject", headers=owner["headers"])
    assert rej.status_code == 200

    # Rejected request cannot be approved or revoked
    assert (
        client.post(f"/api/v1/share/requests/{req1}/approve", headers=owner["headers"]).status_code
        == 400
    )
    assert (
        client.post(f"/api/v1/share/requests/{req1}/revoke", headers=owner["headers"]).status_code
        == 400
    )

    # 2. Expired grant enforcement
    req2 = client.post(
        "/api/v1/share/request",
        headers=requester["headers"],
        json={"file_id": file_id, "reason": "Audit sementara"},
    ).json()["request_id"]

    approve = client.post(
        f"/api/v1/share/requests/{req2}/approve",
        headers=owner["headers"],
        json={"expires_in_hours": 1},
    )
    assert approve.status_code == 200
    token2 = approve.json()["armored_oob_package"]
    grant2_id = approve.json()["grant_id"]

    # Force grant expiration in DB
    with SessionLocal() as db:
        grant = db.query(SharedAccessGrant).filter(SharedAccessGrant.id == grant2_id).first()
        grant.expires_at = datetime.utcnow() - timedelta(minutes=5)
        db.commit()

    expired_unlock = client.post(
        "/api/v1/share/unlock",
        headers=requester["headers"],
        json={"armored_token": token2, "private_key_pem": kp["private_key_pem"]},
    )
    assert expired_unlock.status_code == 403
    assert "expired" in expired_unlock.json()["detail"].lower()
