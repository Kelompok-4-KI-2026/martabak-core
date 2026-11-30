"""
core/pdf_signer.py
==================
Explicit PDF Digital Signature engine for Martabak Core (Tugas 3).

Standards & Security Properties
-------------------------------
* ISO 32000-1 (PDF 1.7) Incremental Update — never mutates original PDF bytes.
* Supports both classic cross-reference tables (PDF 1.0–1.4) and
  cross-reference streams / compressed object streams (PDF 1.5–2.0).
* Embeds a standards-compliant Signature Dictionary:
  ``/Type /Sig``, ``/Filter /Adobe.PPKLite``, ``/SubFilter /adbe.pkcs7.detached``,
  ``/ByteRange [0 len1 off2 len2]``, and ``/Contents <PKCS#7_DER_HEX>``.
* Explicit verification recomputes SHA-256 over ``/ByteRange``, enforces
  whole-document coverage (blocking PDF Shadow Attacks / trailing byte
  injection), parses the embedded CMS SignedData & X.509 certificate, and
  verifies the RSA PKCS#1 v1.5 signature explicitly.
"""

from __future__ import annotations

from datetime import datetime, timezone
import hashlib
import re
from typing import Any
import zlib

from core.asymmetric_engine import AsymmetricEngine
from core.asn1_der import (
    build_cms_signed_data,
    build_self_signed_x509,
    parse_and_verify_cms_signed_data,
    parse_der,
)

# 8192 bytes (16384 hex characters) comfortably holds RSA-2048/4096 CMS SignedData + X.509 cert
SIGNATURE_PLACEHOLDER_BYTES = 8192
SIGNATURE_PLACEHOLDER_HEX_LEN = SIGNATURE_PLACEHOLDER_BYTES * 2
BYTERANGE_PLACEHOLDER = b"[0 0000000000 0000000000 0000000000]"


# ---------------------------------------------------------------------------
# PDF Lexical & Structure Helpers (Explicit, Zero High-Level Signing Libs)
# ---------------------------------------------------------------------------

def _escape_pdf_string(value: str) -> bytes:
    """Escape a string for use inside a PDF literal string ``(...)``."""
    safe = (
        value.replace("\\", "\\\\")
        .replace("(", "\\(")
        .replace(")", "\\)")
        .replace("\r", " ")
        .replace("\n", " ")
    )
    return safe.encode("latin-1", errors="replace")


def _unescape_pdf_string(raw: bytes) -> str:
    text = raw.decode("latin-1", errors="replace")
    return text.replace("\\(", "(").replace("\\)", ")").replace("\\\\", "\\")


def _format_pdf_date(dt: datetime) -> bytes:
    dt_utc = dt.astimezone(timezone.utc) if dt.tzinfo else dt.replace(tzinfo=timezone.utc)
    return f"D:{dt_utc.strftime('%Y%m%d%H%M%S')}+00'00'".encode("ascii")


def _extract_balanced_dict(data: bytes, start_pos: int) -> tuple[bytes, int]:
    """
    Starting at ``<<`` (index *start_pos*), return ``(full_dict_bytes, end_pos)``
    handling nested ``<< ... >>`` dictionaries and literal strings ``(...)``.
    """
    if data[start_pos : start_pos + 2] != b"<<":
        raise ValueError("Expected PDF dictionary starting with '<<'")

    depth = 0
    in_string = False
    escaped = False
    i = start_pos
    n = len(data)

    while i < n:
        ch = data[i]
        if in_string:
            if escaped:
                escaped = False
            elif ch == ord("\\"):
                escaped = True
            elif ch == ord(")"):
                in_string = False
            i += 1
            continue

        if ch == ord("("):
            in_string = True
            i += 1
            continue

        if data[i : i + 2] == b"<<":
            depth += 1
            i += 2
            continue

        if data[i : i + 2] == b">>":
            depth -= 1
            i += 2
            if depth == 0:
                return data[start_pos:i], i
            continue

        i += 1

    raise ValueError("Unterminated PDF dictionary '<< ... >>'")


def _find_last_startxref(pdf_bytes: bytes) -> int:
    """Locate the byte offset pointed to by the final ``startxref`` marker."""
    matches = list(re.finditer(rb"startxref\s+(\d+)\s+%%EOF", pdf_bytes))
    if not matches:
        raise ValueError("Invalid PDF structure: missing 'startxref ... %%EOF' trailer")
    return int(matches[-1].group(1))


def _parse_trailer_info(pdf_bytes: bytes, startxref_offset: int) -> dict[str, Any]:
    """
    Parse the PDF trailer at *startxref_offset*, supporting both:
    * Classic cross-reference tables (``xref`` ... ``trailer << ... >>``)
    * PDF 1.5+ cross-reference streams (``N G obj << /Type /XRef ... >>``)
    """
    tail = pdf_bytes[startxref_offset:]
    stripped_tail = tail.lstrip()

    uses_xref_stream = False
    if stripped_tail.startswith(b"xref"):
        trailer_match = re.search(rb"trailer\s*<<", tail)
        if not trailer_match:
            raise ValueError("Invalid PDF structure: missing 'trailer' dictionary after xref")
        dict_start = startxref_offset + trailer_match.end() - 2
        trailer_dict_bytes, _ = _extract_balanced_dict(pdf_bytes, dict_start)
    else:
        # PDF 1.5+ XRef stream object
        obj_match = re.match(rb"\s*(\d+)\s+(\d+)\s+obj\s*<<", tail)
        if not obj_match:
            raise ValueError(
                "Invalid PDF structure: unrecognized cross-reference section at startxref"
            )
        uses_xref_stream = True
        dict_start = startxref_offset + obj_match.end() - 2
        trailer_dict_bytes, _ = _extract_balanced_dict(pdf_bytes, dict_start)

    size_match = re.search(rb"/Size\s+(\d+)", trailer_dict_bytes)
    root_match = re.search(rb"/Root\s+(\d+)\s+(\d+)\s+R", trailer_dict_bytes)
    id_match = re.search(rb"/ID\s*\[[^\]]+\]", trailer_dict_bytes)

    if not size_match or not root_match:
        raise ValueError("Invalid PDF trailer: missing required /Size or /Root entries")

    return {
        "uses_xref_stream": uses_xref_stream,
        "size": int(size_match.group(1)),
        "root_num": int(root_match.group(1)),
        "root_gen": int(root_match.group(2)),
        "id_entry": id_match.group(0) if id_match else None,
        "startxref_offset": startxref_offset,
    }


def _find_object_dict(pdf_bytes: bytes, obj_num: int, obj_gen: int = 0) -> bytes:
    """
    Locate the dictionary of indirect object ``<obj_num> <obj_gen> obj`` in
    *pdf_bytes*. If the object is compressed inside an ``/ObjStm`` (PDF 1.5+),
    explicitly decompress the object stream to retrieve its dictionary.
    """
    pattern = re.compile(
        rf"(?:^|[\r\n])\s*{obj_num}\s+{obj_gen}\s+obj\b".encode("ascii")
    )
    matches = list(pattern.finditer(pdf_bytes))
    if matches:
        # Always use the latest revision of the object (last match in file)
        pos = matches[-1].end()
        dict_idx = pdf_bytes.find(b"<<", pos, pos + 64)
        if dict_idx != -1:
            dict_bytes, _ = _extract_balanced_dict(pdf_bytes, dict_idx)
            return dict_bytes

    # Fallback: search inside /ObjStm compressed object streams (PDF 1.5+)
    for stm_match in re.finditer(rb"(\d+)\s+0\s+obj\s*<<", pdf_bytes):
        dict_start = stm_match.end() - 2
        try:
            stm_dict, dict_end = _extract_balanced_dict(pdf_bytes, dict_start)
        except ValueError:
            continue
        if b"/Type" not in stm_dict or b"/ObjStm" not in stm_dict:
            continue
        first_m = re.search(rb"/First\s+(\d+)", stm_dict)
        n_m = re.search(rb"/N\s+(\d+)", stm_dict)
        len_m = re.search(rb"/Length\s+(\d+)", stm_dict)
        if not (first_m and n_m and len_m):
            continue
        first_off = int(first_m.group(1))
        n_objs = int(n_m.group(1))
        stm_len = int(len_m.group(1))

        stm_kw = re.search(rb"stream\r?\n", pdf_bytes[dict_end : dict_end + 32])
        if not stm_kw:
            continue
        raw_start = dict_end + stm_kw.end()
        raw_stream = pdf_bytes[raw_start : raw_start + stm_len]
        if b"/FlateDecode" in stm_dict:
            try:
                decompressed = zlib.decompress(raw_stream)
            except zlib.error:
                continue
        else:
            decompressed = raw_stream

        header_tokens = decompressed[:first_off].decode("ascii", errors="ignore").split()
        for k in range(min(n_objs, len(header_tokens) // 2)):
            cur_num = int(header_tokens[2 * k])
            cur_rel_off = int(header_tokens[2 * k + 1])
            if cur_num == obj_num:
                abs_off = first_off + cur_rel_off
                dict_idx = decompressed.find(b"<<", abs_off, abs_off + 32)
                if dict_idx != -1:
                    dict_bytes, _ = _extract_balanced_dict(decompressed, dict_idx)
                    return dict_bytes

    raise ValueError(f"Could not locate PDF object {obj_num} {obj_gen} R")


def _update_catalog_with_acroform(
    catalog_dict: bytes, widget_obj_num: int
) -> bytes:
    """
    Return a copy of the PDF Catalog dictionary with ``/AcroForm`` updated
    (preserving any existing ``/Fields`` entries) and ``/SigFlags 3`` set.
    """
    inner = catalog_dict[2:-2]  # strip outer '<<' and '>>'
    new_field_ref = f"{widget_obj_num} 0 R".encode("ascii")

    # Check if /AcroForm already exists as an inline dictionary
    acro_match = re.search(rb"/AcroForm\s*<<", inner)
    if acro_match:
        acro_dict_start = acro_match.end() - 2
        acro_dict, acro_dict_end = _extract_balanced_dict(inner, acro_dict_start)
        fields_match = re.search(rb"/Fields\s*\[([^\]]*)\]", acro_dict)
        if fields_match:
            existing_fields = fields_match.group(1).strip()
            combined = (
                existing_fields + b" " + new_field_ref
                if existing_fields
                else new_field_ref
            )
            updated_acro = (
                acro_dict[: fields_match.start()]
                + b"/Fields ["
                + combined
                + b"]"
                + acro_dict[fields_match.end() :]
            )
        else:
            updated_acro = acro_dict[:-2] + b" /Fields [" + new_field_ref + b"] >>"

        if b"/SigFlags" not in updated_acro:
            updated_acro = updated_acro[:-2] + b" /SigFlags 3 >>"

        updated_inner = (
            inner[: acro_match.start()]
            + b"/AcroForm "
            + updated_acro
            + inner[acro_dict_end:]
        )
        return b"<<" + updated_inner + b">>"

    # Remove indirect /AcroForm ref if any (rare) and append inline /AcroForm
    inner = re.sub(rb"/AcroForm\s+\d+\s+\d+\s+R", b"", inner)
    return (
        b"<<"
        + inner.rstrip()
        + b"\n/AcroForm << /Fields ["
        + new_field_ref
        + b"] /SigFlags 3 >>\n>>"
    )


def _find_first_page_ref(pdf_bytes: bytes, catalog_dict: bytes) -> bytes | None:
    """Best-effort lookup of the first page object reference for Widget /P."""
    pages_match = re.search(rb"/Pages\s+(\d+)\s+(\d+)\s+R", catalog_dict)
    if not pages_match:
        return None
    try:
        pages_dict = _find_object_dict(
            pdf_bytes, int(pages_match.group(1)), int(pages_match.group(2))
        )
    except ValueError:
        return None

    kids_match = re.search(rb"/Kids\s*\[\s*(\d+)\s+(\d+)\s+R", pages_dict)
    if not kids_match:
        return None
    return f"{kids_match.group(1).decode()} {kids_match.group(2).decode()} R".encode("ascii")


def _build_classic_xref_section(
    entries: list[tuple[int, int]],
    new_size: int,
    root_num: int,
    root_gen: int,
    prev_startxref: int,
    id_entry: bytes | None,
) -> bytes:
    """Build a classic PDF incremental ``xref`` table and ``trailer``."""
    lines = [b"xref\n"]
    for obj_num, offset in sorted(entries, key=lambda x: x[0]):
        lines.append(f"{obj_num} 1\n".encode("ascii"))
        lines.append(f"{offset:010d} 00000 n \n".encode("ascii"))

    trailer_parts = [
        f"/Size {new_size}".encode("ascii"),
        f"/Root {root_num} {root_gen} R".encode("ascii"),
        f"/Prev {prev_startxref}".encode("ascii"),
    ]
    if id_entry:
        trailer_parts.append(id_entry)

    lines.append(b"trailer\n<< " + b" ".join(trailer_parts) + b" >>\n")
    return b"".join(lines)


def _build_xref_stream_object(
    xref_obj_num: int,
    entries: list[tuple[int, int]],
    new_size: int,
    root_num: int,
    root_gen: int,
    prev_startxref: int,
    id_entry: bytes | None,
) -> bytes:
    """
    Build a PDF 1.5+ Cross-Reference Stream object (``/Type /XRef``) with
    ``/W [1 4 1]`` for incremental updates on modern PDFs.
    """
    sorted_entries = sorted(entries, key=lambda x: x[0])
    index_tokens: list[bytes] = []
    stream_body = bytearray()

    for obj_num, offset in sorted_entries:
        index_tokens.append(f"{obj_num} 1".encode("ascii"))
        stream_body.append(1)  # type 1: uncompressed object at byte offset
        stream_body.extend(offset.to_bytes(4, "big"))
        stream_body.append(0)  # generation 0

    dict_parts = [
        b"/Type /XRef",
        f"/Size {new_size}".encode("ascii"),
        f"/Root {root_num} {root_gen} R".encode("ascii"),
        f"/Prev {prev_startxref}".encode("ascii"),
        b"/W [1 4 1]",
        b"/Index [" + b" ".join(index_tokens) + b"]",
        f"/Length {len(stream_body)}".encode("ascii"),
    ]
    if id_entry:
        dict_parts.append(id_entry)

    return (
        f"{xref_obj_num} 0 obj\n<< ".encode("ascii")
        + b" ".join(dict_parts)
        + b" >>\nstream\n"
        + bytes(stream_body)
        + b"\nendstream\nendobj\n"
    )


# ---------------------------------------------------------------------------
# Public API — PDF Signing & Verification
# ---------------------------------------------------------------------------

def sign_pdf_bytes(
    pdf_bytes: bytes,
    private_key_pem: str,
    signer_name: str,
    passphrase: str | None = None,
    signer_outlet: str | None = None,
    reason: str = "Dokumen resmi ditandatangani secara digital melalui Martabak Core",
    location: str = "Martabak Core Vault",
    signing_time: datetime | None = None,
) -> dict[str, Any]:
    """
    Explicitly sign *pdf_bytes* using the signer's RSA private key and embed a
    standards-compliant PKCS#7 / CMS detached signature (``/ByteRange`` +
    ``/Contents``) via PDF Incremental Update.

    Returns
    -------
    dict with keys:
        ``signed_pdf_bytes``, ``document_sha256``, ``byte_range``,
        ``signer_name``, ``signer_fingerprint``, ``signing_time``,
        ``cms_size_bytes``, ``subfilter``.
    """
    if not isinstance(pdf_bytes, (bytes, bytearray)) or not pdf_bytes.startswith(b"%PDF-"):
        raise ValueError("File yang diunggah bukan dokumen PDF yang valid (header %PDF- tidak ditemukan)")

    raw_pdf = bytes(pdf_bytes)
    rsa_key = AsymmetricEngine._import_rsa_key(private_key_pem, passphrase=passphrase)
    if not rsa_key.has_private():
        raise ValueError("Kunci yang diberikan bukan RSA Private Key")

    sign_dt = (
        signing_time.astimezone(timezone.utc)
        if signing_time and signing_time.tzinfo
        else (signing_time.replace(tzinfo=timezone.utc) if signing_time else datetime.now(timezone.utc))
    )

    # 1. Inspect existing PDF structure explicitly
    old_startxref = _find_last_startxref(raw_pdf)
    trailer_info = _parse_trailer_info(raw_pdf, old_startxref)

    orig_size = trailer_info["size"]
    root_num = trailer_info["root_num"]
    root_gen = trailer_info["root_gen"]
    uses_xref_stream = trailer_info["uses_xref_stream"]

    catalog_dict = _find_object_dict(raw_pdf, root_num, root_gen)
    first_page_ref = _find_first_page_ref(raw_pdf, catalog_dict)

    # 2. Allocate object numbers for incremental update
    sig_obj_num = orig_size
    widget_obj_num = orig_size + 1
    if uses_xref_stream:
        xref_obj_num = orig_size + 2
        new_size = orig_size + 3
    else:
        xref_obj_num = None
        new_size = orig_size + 2

    # 3. Assemble incremental update buffer with fixed-length /ByteRange & /Contents placeholders
    buf = bytearray(raw_pdf)
    if not buf.endswith(b"\n"):
        buf.extend(b"\n")

    # 3a. Signature Value Dictionary (/Type /Sig)
    sig_offset = len(buf)
    pdf_date = _format_pdf_date(sign_dt)
    contents_placeholder = b"<" + (b"0" * SIGNATURE_PLACEHOLDER_HEX_LEN) + b">"

    sig_obj_header = (
        f"{sig_obj_num} 0 obj\n<<\n".encode("ascii")
        + b"/Type /Sig\n"
        + b"/Filter /Adobe.PPKLite\n"
        + b"/SubFilter /adbe.pkcs7.detached\n"
        + b"/ByteRange "
    )
    buf.extend(sig_obj_header)
    byterange_pos = len(buf)
    buf.extend(BYTERANGE_PLACEHOLDER)
    buf.extend(b"\n/Contents ")
    contents_lt_pos = len(buf)
    buf.extend(contents_placeholder)
    contents_gt_pos = len(buf) - 1
    buf.extend(
        b"\n/M (" + pdf_date + b")\n"
        + b"/Name (" + _escape_pdf_string(signer_name) + b")\n"
        + b"/Reason (" + _escape_pdf_string(reason) + b")\n"
        + b"/Location (" + _escape_pdf_string(location) + b")\n"
        + b">>\nendobj\n"
    )

    # 3b. Signature Field / Widget Annotation (/FT /Sig)
    widget_offset = len(buf)
    field_name = f"MartabakSig_{sign_dt.strftime('%Y%m%d%H%M%S')}"
    widget_parts = [
        b"/Type /Annot",
        b"/Subtype /Widget",
        b"/FT /Sig",
        b"/T (" + _escape_pdf_string(field_name) + b")",
        f"/V {sig_obj_num} 0 R".encode("ascii"),
        b"/Rect [0 0 0 0]",
        b"/F 132",
    ]
    if first_page_ref:
        widget_parts.append(b"/P " + first_page_ref)
    buf.extend(
        f"{widget_obj_num} 0 obj\n<< ".encode("ascii")
        + b" ".join(widget_parts)
        + b" >>\nendobj\n"
    )

    # 3c. Updated Catalog (/Root) referencing /AcroForm
    catalog_offset = len(buf)
    updated_catalog = _update_catalog_with_acroform(catalog_dict, widget_obj_num)
    buf.extend(
        f"{root_num} {root_gen} obj\n".encode("ascii")
        + updated_catalog
        + b"\nendobj\n"
    )

    # 3d. Incremental Cross-Reference Section + startxref + %%EOF
    new_startxref = len(buf)
    xref_entries = [
        (root_num, catalog_offset),
        (sig_obj_num, sig_offset),
        (widget_obj_num, widget_offset),
    ]

    if uses_xref_stream and xref_obj_num is not None:
        xref_entries.append((xref_obj_num, new_startxref))
        xref_bytes = _build_xref_stream_object(
            xref_obj_num=xref_obj_num,
            entries=xref_entries,
            new_size=new_size,
            root_num=root_num,
            root_gen=root_gen,
            prev_startxref=old_startxref,
            id_entry=trailer_info["id_entry"],
        )
    else:
        xref_bytes = _build_classic_xref_section(
            entries=xref_entries,
            new_size=new_size,
            root_num=root_num,
            root_gen=root_gen,
            prev_startxref=old_startxref,
            id_entry=trailer_info["id_entry"],
        )

    buf.extend(xref_bytes)
    buf.extend(f"startxref\n{new_startxref}\n%%EOF\n".encode("ascii"))

    # 4. Patch exact /ByteRange values in-place (preserving total buffer length)
    r0 = 0
    r1 = contents_lt_pos
    r2 = contents_gt_pos + 1
    r3 = len(buf) - r2

    actual_br = f"[{r0} {r1} {r2} {r3}]".encode("ascii")
    if len(actual_br) > len(BYTERANGE_PLACEHOLDER):
        raise ValueError("PDF file is too large for fixed-width /ByteRange placeholder")
    padded_br = actual_br + b" " * (len(BYTERANGE_PLACEHOLDER) - len(actual_br))
    buf[byterange_pos : byterange_pos + len(BYTERANGE_PLACEHOLDER)] = padded_br

    # 5. Explicitly compute SHA-256 over the two signed byte ranges
    hasher = hashlib.sha256()
    hasher.update(buf[r0 : r0 + r1])
    hasher.update(buf[r2 : r2 + r3])
    document_digest = hasher.digest()

    # 6. Build X.509 v3 certificate & PKCS#7 / CMS SignedData DER explicitly
    cert_der = build_self_signed_x509(
        rsa_key=rsa_key,
        common_name=signer_name,
        organization="Martabak Core Franchise",
        organizational_unit=signer_outlet,
        not_before=sign_dt,
    )
    cms_der = build_cms_signed_data(
        document_digest=document_digest,
        rsa_key=rsa_key,
        cert_der=cert_der,
        signing_time=sign_dt,
    )

    cms_hex = cms_der.hex().upper().encode("ascii")
    if len(cms_hex) > SIGNATURE_PLACEHOLDER_HEX_LEN:
        raise ValueError(
            f"CMS signature ({len(cms_der)} bytes) exceeds /Contents placeholder capacity "
            f"({SIGNATURE_PLACEHOLDER_BYTES} bytes)"
        )

    # 7. Embed hex-encoded PKCS#7 DER into /Contents <...> (zero-padded to exact slot size)
    padded_cms_hex = cms_hex + b"0" * (SIGNATURE_PLACEHOLDER_HEX_LEN - len(cms_hex))
    buf[contents_lt_pos + 1 : contents_gt_pos] = padded_cms_hex

    # Compute public key fingerprint for audit trail
    spki_der = rsa_key.public_key().export_key(format="DER")
    fp_raw = hashlib.sha256(spki_der).hexdigest().upper()
    fingerprint = ":".join(fp_raw[i : i + 2] for i in range(0, len(fp_raw), 2))

    return {
        "signed_pdf_bytes": bytes(buf),
        "document_sha256": document_digest.hex(),
        "byte_range": [r0, r1, r2, r3],
        "signer_name": signer_name,
        "signer_outlet": signer_outlet,
        "signer_fingerprint": fingerprint,
        "signing_time": sign_dt.isoformat(),
        "cms_size_bytes": len(cms_der),
        "subfilter": "adbe.pkcs7.detached",
    }


def _extract_signature_dictionaries(pdf_bytes: bytes) -> list[dict[str, Any]]:
    """
    Explicitly scan *pdf_bytes* for embedded PDF Signature Dictionaries
    containing both ``/ByteRange`` and ``/Contents <hex>``.
    """
    results: list[dict[str, Any]] = []
    # Match /ByteRange [r0 r1 r2 r3] anywhere inside a signature dictionary
    br_pattern = re.compile(
        rb"/ByteRange\s*\[\s*(\d+)\s+(\d+)\s+(\d+)\s+(\d+)\s*\]"
    )
    for br_match in br_pattern.finditer(pdf_bytes):
        # Walk backwards to find enclosing '<<' of this signature dictionary
        search_start = max(0, br_match.start() - 2048)
        dict_open = pdf_bytes.rfind(b"<<", search_start, br_match.start())
        if dict_open == -1:
            continue
        try:
            sig_dict_bytes, sig_dict_end = _extract_balanced_dict(pdf_bytes, dict_open)
        except ValueError:
            continue

        contents_match = re.search(rb"/Contents\s*<([0-9A-Fa-f\s]+)>", sig_dict_bytes)
        if not contents_match:
            continue

        # Absolute offsets of '<' and '>' of /Contents in pdf_bytes
        hex_start_in_dict = contents_match.start(1)
        hex_end_in_dict = contents_match.end(1)
        contents_lt_offset = dict_open + hex_start_in_dict - 1
        contents_gt_offset = dict_open + hex_end_in_dict

        byte_range = [int(br_match.group(i)) for i in range(1, 5)]
        hex_clean = re.sub(rb"\s+", b"", contents_match.group(1))

        # Optional metadata fields from PDF signature dictionary
        name_m = re.search(rb"/Name\s*\(([^)]*)\)", sig_dict_bytes)
        reason_m = re.search(rb"/Reason\s*\(([^)]*)\)", sig_dict_bytes)
        loc_m = re.search(rb"/Location\s*\(([^)]*)\)", sig_dict_bytes)
        subfilter_m = re.search(rb"/SubFilter\s*/([^\s/<>\[\]]+)", sig_dict_bytes)
        date_m = re.search(rb"/M\s*\(([^)]*)\)", sig_dict_bytes)

        results.append(
            {
                "byte_range": byte_range,
                "contents_lt_offset": contents_lt_offset,
                "contents_gt_offset": contents_gt_offset,
                "contents_hex": hex_clean,
                "pdf_name": _unescape_pdf_string(name_m.group(1)) if name_m else None,
                "pdf_reason": _unescape_pdf_string(reason_m.group(1)) if reason_m else None,
                "pdf_location": _unescape_pdf_string(loc_m.group(1)) if loc_m else None,
                "subfilter": subfilter_m.group(1).decode("ascii", errors="replace") if subfilter_m else None,
                "pdf_date": date_m.group(1).decode("ascii", errors="replace") if date_m else None,
                "dict_end": sig_dict_end,
            }
        )

    return results


def verify_pdf_signature(
    pdf_bytes: bytes,
    expected_public_key_pem: str | None = None,
) -> dict[str, Any]:
    """
    Explicitly verify an embedded PDF digital signature:
    1. Locate ``/ByteRange`` and ``/Contents`` in the PDF structure.
    2. Verify that ``/ByteRange`` starts at byte 0, tightly wraps ``/Contents``,
       and covers the entire file up to EOF (detects Shadow Attacks / appended data).
    3. Recompute SHA-256 over the exact signed byte ranges.
    4. Parse and cryptographically verify the embedded PKCS#7 / CMS SignedData
       and X.509 certificate.
    """
    if not isinstance(pdf_bytes, (bytes, bytearray)) or not pdf_bytes.startswith(b"%PDF-"):
        return {
            "is_valid": False,
            "status": "INVALID_PDF",
            "message": "File yang diunggah bukan dokumen PDF yang valid (header %PDF- tidak ditemukan).",
            "signature_count": 0,
        }

    raw_pdf = bytes(pdf_bytes)
    sig_dicts = _extract_signature_dictionaries(raw_pdf)
    if not sig_dicts:
        return {
            "is_valid": False,
            "status": "UNSIGNED",
            "message": "Dokumen PDF ini tidak memiliki tanda tangan digital tertanam (/ByteRange & /Contents).",
            "signature_count": 0,
        }

    # Verify the outermost (latest) signature dictionary
    sig = sig_dicts[-1]
    r0, r1, r2, r3 = sig["byte_range"]
    total_len = len(raw_pdf)

    # Strict ByteRange sanity & anti-tamper boundary checks
    bounds_valid = (
        r0 == 0
        and r1 > 0
        and r2 > r1
        and r3 > 0
        and (r0 + r1) <= total_len
        and (r2 + r3) <= total_len
    )
    wraps_contents_tightly = (
        r1 == sig["contents_lt_offset"] and r2 == sig["contents_gt_offset"] + 1
    )
    covers_whole_document = (r2 + r3) == total_len
    trailing_bytes = max(0, total_len - (r2 + r3)) if bounds_valid else -1

    if not bounds_valid:
        return {
            "is_valid": False,
            "status": "TAMPERED",
            "message": "Struktur /ByteRange pada PDF tidak valid atau di luar batas file (indikasi manipulasi).",
            "signature_count": len(sig_dicts),
            "byte_range": sig["byte_range"],
            "covers_whole_document": False,
            "wraps_contents_tightly": False,
            "trailing_unsigned_bytes": trailing_bytes,
        }

    # Recompute SHA-256 over the signed byte ranges
    hasher = hashlib.sha256()
    hasher.update(raw_pdf[r0 : r0 + r1])
    hasher.update(raw_pdf[r2 : r2 + r3])
    computed_digest = hasher.digest()

    # Decode PKCS#7 / CMS DER payload (ignoring trailing 0x00 padding via DER length)
    try:
        raw_contents = bytes.fromhex(sig["contents_hex"].decode("ascii"))
        der_root, der_end = parse_der(raw_contents, 0)
        cms_der = raw_contents[:der_end]
        cms_result = parse_and_verify_cms_signed_data(
            cms_der=cms_der,
            expected_document_digest=computed_digest,
            expected_public_key_pem=expected_public_key_pem,
        )
    except Exception as exc:
        return {
            "is_valid": False,
            "status": "CORRUPTED_SIGNATURE",
            "message": f"Struktur tanda tangan PKCS#7/CMS rusak atau tidak dapat dibaca: {exc}",
            "signature_count": len(sig_dicts),
            "byte_range": sig["byte_range"],
            "covers_whole_document": covers_whole_document,
            "wraps_contents_tightly": wraps_contents_tightly,
            "trailing_unsigned_bytes": trailing_bytes,
        }

    digest_match = cms_result["digest_match"]
    signature_valid = cms_result["signature_valid"]
    cert_valid = cms_result["certificate_signature_valid"]
    expected_key_match = cms_result["expected_key_match"]

    # Determine final verification verdict
    if not digest_match:
        verdict = "TAMPERED"
        is_valid = False
        message = (
            "PERINGATAN: Isi dokumen PDF telah diubah/dimodifikasi setelah ditandatangani! "
            "Hash SHA-256 dokumen tidak cocok dengan digest di dalam tanda tangan."
        )
    elif not covers_whole_document or not wraps_contents_tightly:
        verdict = "TAMPERED"
        is_valid = False
        message = (
            f"PERINGATAN: Terdeteksi {trailing_bytes} byte tambahan di luar cakupan /ByteRange "
            "atau manipulasi batas /Contents (potensi PDF Shadow Attack / incremental tampering)."
        )
    elif not signature_valid or not cert_valid:
        verdict = "INVALID_SIGNATURE"
        is_valid = False
        message = (
            "Tanda tangan kriptografi RSA atau sertifikat X.509 tertanam TIDAK VALID "
            "(tanda tangan rusak atau dipalsukan)."
        )
    elif expected_key_match is False:
        verdict = "KEY_MISMATCH"
        is_valid = False
        message = (
            "Tanda tangan secara matematis utuh, namun TIDAK berasal dari kunci publik "
            "penandatangan yang diharapkan."
        )
    else:
        verdict = "VALID"
        is_valid = True
        message = (
            "Tanda tangan digital VALID dan integritas dokumen PDF terjamin 100% "
            "(tidak ada perubahan sejak ditandatangani)."
        )

    return {
        "is_valid": is_valid,
        "status": verdict,
        "message": message,
        "signature_count": len(sig_dicts),
        "byte_range": sig["byte_range"],
        "covers_whole_document": covers_whole_document,
        "wraps_contents_tightly": wraps_contents_tightly,
        "trailing_unsigned_bytes": trailing_bytes,
        "digest_match": digest_match,
        "signature_valid": signature_valid,
        "certificate_signature_valid": cert_valid,
        "expected_key_match": expected_key_match,
        "document_sha256": cms_result["computed_digest_hex"],
        "embedded_sha256": cms_result["embedded_digest_hex"],
        "digest_algorithm": cms_result["digest_algorithm"],
        "signature_algorithm": cms_result["signature_algorithm"],
        "subfilter": sig["subfilter"],
        "signer_name": sig["pdf_name"] or cms_result["signer_subject"].get("CN"),
        "signer_subject": cms_result["signer_subject"],
        "reason": sig["pdf_reason"],
        "location": sig["pdf_location"],
        "signing_time": cms_result["signing_time"],
        "public_key_bits": cms_result["public_key_bits"],
        "public_key_fingerprint": cms_result["public_key_fingerprint"],
        "public_key_pem": cms_result["public_key_pem"],
    }
