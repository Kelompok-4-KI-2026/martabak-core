# Chat Conversation

Note: _This is purely the output of the chat conversation and does not contain any raw data, codebase snippets, or local environment paths._

_Session Date: 2026-11-30 | Repository: `martabak-core` | Topik: Tugas 3 — Digital Signature PDF (`/ByteRange` & `/Contents` PKCS#7/CMS)_

---

### User Input

Halo, saya ingin meminta bantuan Anda untuk mengerjakan Tugas 3 dengan melanjutkan pengembangan aplikasi web yang sudah ada di repositori `martabak-core`. Tolong pastikan skenario aplikasi tetap konsisten dengan tugas-tugas sebelumnya yang sudah berjalan di repositori ini.

Sebelum Anda menulis kode apa pun, silakan baca dan pahami terlebih dahulu seluruh struktur direktori, alur aplikasi, manajemen pengguna, dan fitur pengelolaan dokumen yang sudah ada di `martabak-core`.

Berikut adalah spesifikasi fitur dan aturan teknis yang harus Anda terapkan untuk Tugas 3:

1. Manajemen Pasangan Kunci:
   - Aplikasi harus bisa mengecek apakah pengguna sudah memiliki pasangan kunci kriptografi (kunci publik dan kunci privat).
   - Jika pengguna belum memilikinya, sediakan fitur agar aplikasi dapat membangkitkan pasangan kunci tersebut untuk pengguna.

2. Penandatanganan dan Penyematan pada PDF:
   - Pengguna harus dapat menandatangani dokumen PDF yang diunggah menggunakan kunci privat miliknya.
   - Tanda tangan digital tersebut wajib disematkan (embedded) langsung ke dalam struktur internal file PDF, bukan disimpan sebagai file terpisah atau sekadar tempelan gambar.
   - Sebagai target nilai tambah, usahakan struktur penyematan tanda tangan menggunakan standar struktur PDF (seperti dictionary signature dengan `/ByteRange` dan `/Contents` berformat PKCS#7/CMS) sehingga tanda tangan tersebut juga bisa dikenali dan diverifikasi oleh aplikasi pembaca PDF pihak ketiga seperti Adobe Acrobat Reader.

3. Verifikasi Tanda Tangan:
   - Sediakan fitur di dalam aplikasi agar pengguna maupun pihak lain dapat memverifikasi keabsahan tanda tangan digital pada dokumen PDF tersebut.
   - Pastikan sistem mampu mendeteksi jika isi dokumen PDF telah diubah atau dimodifikasi setelah proses penandatanganan dilakukan.

4. Batasan Teknis yang Wajib Dipatuhi:
   - Anda diperbolehkan menggunakan library untuk membangkitkan pasangan kunci, menghitung nilai hash, melakukan enkripsi/dekripsi kriptografi dasar, serta membaca atau memanipulasi struktur dasar file PDF.
   - Namun, logika inti penandatanganan (menentukan rentang byte dokumen, menghitung hash dokumen, membentuk muatan tanda tangan, dan menyematkannya ke dalam PDF) serta logika verifikasinya harus Anda tulis sendiri secara eksplisit. Jangan gunakan library instan yang langsung menyediakan fungsi tanda tangan PDF siap pakai.

5. Alur Kerja dan Dokumentasi:
   - Jelaskan terlebih dahulu rencana arsitektur dan keputusan desain Anda kepada saya setelah Anda selesai memeriksa kode di `martabak-core`, lengkap dengan alasan mengapa pendekatan tersebut aman dan tepat.
   - Kerjakan implementasi secara bertahap. Setiap kali Anda menyelesaikan satu bagian fungsionalitas atau modul penting, lakukan `git commit` dengan pesan yang jelas dan bermakna karena riwayat commit akan dinilai.
   - Setelah implementasi dan pengujian selesai, buatkan juga ringkasan teknis mengenai justifikasi desain serta analisis keamanan (potensi celah saat penandatanganan/verifikasi dan bagaimana desain Anda menanganinya) untuk membantu saya menyusun laporan akhir.

Silakan mulai dengan memeriksa isi repositori `martabak-core` sekarang dan sampaikan analisis awal Anda kepada saya.

---

### Planner Response

Saya telah selesai memeriksa seluruh struktur direktori, alur aplikasi, manajemen pengguna, penyimpanan dokumen, dan implementasi kriptografi yang sudah ada di repositori `martabak-core`. Berikut adalah analisis awal beserta rencana arsitektur untuk **Tugas 3 (Tanda Tangan Digital pada PDF)**.

#### 1. Analisis Kondisi Repositori `martabak-core` Saat Ini

* **Skenario & Domain Aplikasi:** **Martabak Core | Franchise Security Vault** — aplikasi web FastAPI + Jinja2 (tema *night-market ledger* berbahasa Indonesia) untuk mengamankan aset waralaba (data PII & perjanjian mitra, scan KTP/NPWP, resep rahasia/dokumen operasional, dan video SOP).
* **Manajemen Pengguna & Autentikasi (`models/user.py`, `routers/auth_router.py`, `core/auth_security.py`):**
  * Autentikasi menggunakan password hash `bcrypt` dan session token bertanda tangan HMAC-SHA256 (`session_token` cookie / Bearer token).
  * Model `User` sudah memiliki kolom `full_name`, `outlet_name`, dan **`public_key_pem`** (ditambahkan pada Tugas 2).
* **Manajemen Kunci Asimetris yang Sudah Ada (`core/asymmetric_engine.py`, `routers/share_router.py`):**
  * Sudah tersedia `AsymmetricEngine` berbasis `pycryptodome` yang membangkitkan pasangan kunci **RSA-2048 / RSA-4096** (mendukung enkripsi PKCS#8 passphrase `scryptAndAES128-CBC`).
  * Sudah tersedia endpoint `GET/POST /api/v1/share/public-key` dan `POST /api/v1/share/generate-keypair`, dengan prinsip keamanan **zero-knowledge private key**: server hanya menyimpan kunci publik di database, sedangkan kunci privat diunduh dan dipegang langsung oleh pengguna.
* **Pengelolaan Dokumen & Storage (`routers/vault_router.py`, `core/storage_client.py`, `core/key_manager.py`):**
  * Dokumen dienkripsi dengan `AES-256-CBC`, `DES-CBC`, atau `RC4`, lalu disimpan melalui abstraksi `get_storage()` (mendukung folder lokal saat development maupun **Supabase Storage** untuk deployment Vercel yang *read-only filesystem*).
* **Dependensi Saat Ini (`requirements.txt`):**
  * `pycryptodome==3.20.0` sudah terpasang (menyediakan primitif `RSA`, `SHA256`, dan `pkcs1_15`). Belum ada library manipulasi PDF maupun library signing PDF.

#### 2. Rencana Arsitektur & Keputusan Desain Tugas 3

Agar selaras dengan arsitektur *Martabak Core* dan memenuhi seluruh aturan teknis (termasuk target nilai tambah kompatibilitas **Adobe Acrobat Reader** tanpa library signing instan), berikut desain yang diusulkan:

##### A. Manajemen Pasangan Kunci (Konsisten dengan Tugas 2)
* **Re-use Identitas RSA Pengguna:** Tidak membuat sistem kunci terpisah yang membingungkan. Sistem akan memeriksa `User.public_key_pem` melalui endpoint baru `GET /api/v1/signature/key-status` (menampilkan status aktif/belum, panjang bit, dan SHA-256 *fingerprint* kunci publik).
* **Pembangkitan Kunci Terintegrasi:** Jika pengguna belum memiliki pasangan kunci, UI penandatanganan PDF langsung menampilkan peringatan dan tombol untuk membangkitkan pasangan kunci RSA-2048/4096 (memanfaatkan modal/endpoint yang sudah ada, lengkap dengan opsi passphrase PKCS#8 dan unduh `.pem`).
* **Model *Client-Held Private Key*:** Kunci privat tetap **tidak disimpan di database maupun disk server**. Saat menandatangani PDF, pengguna mengunggah/menempelkan kunci privat `.pem` (beserta passphrase jika terenkripsi); kunci hanya dipakai di memori sementara selama request berlangsung lalu dibuang.

##### B. Penandatanganan & Penyematan PDF Standar ISO 32000-1 (`/ByteRange` + `/Contents` PKCS#7/CMS)
Seluruh logika inti penandatanganan akan ditulis **secara eksplisit dari nol** menggunakan primitif kriptografi `pycryptodome` (`SHA256`, `RSA`, `pkcs1_15`), tanpa memakai library signing PDF instan (`pyHanko`, `endesive`, dll.):

1. **Encoder & Decoder ASN.1 DER Eksplisit (`core/asn1_der.py`):**
   * Menulis encoder/decoder DER mandiri untuk membentuk:
     * **Sertifikat X.509 v3 (Self-Signed)** secara deterministik dari pasangan kunci RSA pengguna, memuat identitas penandatangan (`CN=<full_name/username>`, `OU=<outlet_name>`, `O=Martabak Core Franchise`).
     * **CMS / PKCS#7 `SignedData` (`RFC 5652`)** dengan format *detached signature* (`/SubFilter /adbe.pkcs7.detached`), mencakup `SignedAttributes` (`contentType`, `signingTime`, `messageDigest` SHA-256), `certificates` (X.509), dan `signerInfos` (tanda tangan RSA-PKCS#1 v1.5 + SHA-256 atas `DER(SignedAttributes)`).
2. **PDF Incremental Update & Signature Embedding (`core/pdf_signer.py`):**
   * **Membaca struktur dasar PDF** secara eksplisit: validasi header `%PDF-`, membaca `startxref`, tabel `xref` (maupun `XRef` stream pada PDF 1.5+), `/Root` Catalog, `/Size`, dan referensi halaman pertama (`/Pages` → `/Kids`).
   * **Menambahkan Incremental Update** di akhir byte asli PDF (tanpa mengubah 1 byte pun dari konten asli PDF):
     * Objek **Signature Dictionary**: `/Type /Sig`, `/Filter /Adobe.PPKLite`, `/SubFilter /adbe.pkcs7.detached`, `/ByteRange [0 <len1> <off2> <len2>]`, `/Contents <hex_placeholder_8192_bytes>`, `/M (D:...)`, `/Name (...)`, `/Reason (...)`, `/Location (...)`.
     * Objek **Signature Field Widget**: `/Type /Annot /Subtype /Widget /FT /Sig` yang terhubung ke `/V` (Signature Dictionary).
     * Pembaruan objek **Catalog (`/Root`)** dengan menambahkan `/AcroForm << /Fields [...] /SigFlags 3 >>`.
     * Penambahan tabel **incremental `xref`**, `trailer` dengan `/Prev <old_startxref>`, `startxref` baru, dan `%%EOF`.
   * **Perhitungan `/ByteRange` & Hash Eksplisit:** Menghitung offset tepat sebelum `<` dan tepat sesudah `>` pada `/Contents`, mem-patch angka `/ByteRange` dengan padding spasi tetap, lalu menghitung `SHA-256` atas gabungan `pdf[0 : len1] + pdf[off2 : off2 + len2]`.
   * **Penyematan Muatan PKCS#7:** Mengubah DER CMS `SignedData` menjadi string heksadesimal, mem-pad dengan `00` sesuai ukuran slot `/Contents`, dan menyisipkannya langsung ke dalam struktur PDF.

##### C. Verifikasi Tanda Tangan & Deteksi Modifikasi (`core/pdf_signer.py`)
Logika verifikasi ditulis secara eksplisit dan dapat diakses baik oleh **pengguna terdaftar maupun pihak ketiga tanpa login**:
1. Memeriksa validitas struktur PDF dan mengekstrak seluruh dictionary signature (`/ByteRange` dan `/Contents`).
2. **Validasi Cakupan `/ByteRange`:** Memastikan rentang dimulai di byte `0`, tepat mengapit nilai `<...>` pada `/Contents`, dan berakhir tepat di `len(pdf_bytes)`. Jika ada byte tambahan di luar `/ByteRange` (misal *PDF Shadow Attack* / *incremental tampering* setelah `%%EOF`), sistem langsung menolaknya sebagai **TIDAK VALID / DIMODIFIKASI**.
3. **Verifikasi Integritas Hash:** Menghitung ulang `SHA-256` dari rentang byte dokumen, lalu membandingkannya dengan `messageDigest` di dalam CMS `SignedAttributes` secara *constant-time* (`hmac.compare_digest`). Perubahan 1 bit saja pada dokumen akan langsung terdeteksi.
4. **Verifikasi Kriptografi RSA & Sertifikat:** Mem-parse ASN.1 DER CMS `SignedData`, mengekstrak kunci publik RSA dari sertifikat X.509 di dalamnya, memverifikasi *self-signature* sertifikat, lalu memverifikasi tanda tangan RSA (`pkcs1_15`) atas `DER(SignedAttributes)`.
5. **Cross-Check Identitas Martabak Core:** Mencocokkan *fingerprint* kunci publik pada sertifikat PDF terhadap `User.public_key_pem` di database Martabak Core (serta mendukung opsi unggah kunci publik eksternal secara manual untuk verifikasi independen).

##### D. Struktur Modul, Database, API, dan UI
* **Core:**
  * `core/asn1_der.py` — Encoder/decoder ASN.1 DER, pembentuk X.509 v3 & PKCS#7/CMS `SignedData`.
  * `core/pdf_signer.py` — Parser struktur dasar PDF, *incremental update* signer, dan verifier.
* **Model & Schema:**
  * `models/signature_record.py` — Tabel `signature_records` untuk audit trail penandatanganan (nama dokumen, `document_sha256`, `signer_key_fingerprint`, alasan, lokasi, waktu).
  * `schemas/signature_schema.py` — Skema Pydantic untuk status kunci, hasil verifikasi, dan riwayat tanda tangan.
* **Router API (`routers/signature_router.py` — prefix `/api/v1/signature`):**
  * `GET /api/v1/signature/key-status` — Cek kepemilikan kunci RSA pengguna.
  * `POST /api/v1/signature/sign` — Unggah PDF + kunci privat PEM (+ passphrase opsional, alasan, lokasi) → hasilkan PDF bertanda tangan (opsi langsung unduh atau simpan juga ke Vault terenkripsi).
  * `POST /api/v1/signature/sign-vault/{file_id}` — Tandatangani langsung dokumen PDF yang sudah ada di Vault pengguna.
  * `POST /api/v1/signature/verify` — **Publik (tanpa wajib login)** & terautentikasi: unggah PDF (+ kunci publik opsional) → laporan verifikasi integritas & keabsahan tanda tangan.
  * `GET /api/v1/signature/history` — Daftar riwayat penandatanganan pengguna.
* **Antarmuka Web (`templates/`):**
  * Halaman publik **`/verify`** (`templates/verify.html`) yang dapat diakses pihak ketiga maupun dari navigasi utama untuk memverifikasi PDF.
  * Panel/tab **Tanda Tangan PDF** pada `templates/dashboard.html` (terintegrasi dengan status kunci RSA & riwayat tanda tangan), tetap konsisten dengan desain *night-market ledger*.

#### 3. Mengapa Pendekatan Ini Aman & Tepat?

1. ***Non-Repudiation* (Anti-Penyangkalan):** Kunci privat tidak pernah disimpan di server, sehingga server maupun admin tidak dapat memalsukan tanda tangan pengguna.
2. **Tahan Modifikasi & *Shadow Attack*:** Penggunaan `SHA-256` atas keseluruhan `/ByteRange` ditambah validasi ketat bahwa `ByteRange` mencakup byte `0` hingga `EOF` memastikan baik perubahan isi di tengah file maupun penambahan objek tersembunyi di akhir file langsung terdeteksi.
3. **Kompatibilitas Pembaca PDF Pihak Ketiga (Adobe Acrobat Reader):** Dengan menggunakan `/SubFilter /adbe.pkcs7.detached`, struktur CMS RFC 5652, dan sertifikat X.509 tertanam, Adobe Acrobat Reader dapat mengenali keberadaan tanda tangan digital, menampilkan identitas penandatangan, serta memvalidasi integritas dokumen secara independen (jika file diubah, Acrobat akan langsung menandainya *invalid*).
4. **Kompatibel dengan Serverless (Vercel):** Seluruh pemrosesan PDF dilakukan *in-memory* (`bytes`) tanpa menulis file sementara ke disk lokal.

#### 4. Rencana Implementasi Bertahap & Strategi Git Commit

Pengerjaan akan dilakukan di branch fitur baru **`feature/pdf-digital-signature`** dengan commit bertahap:

1. **Tahap 1 — ASN.1 DER, X.509 v3 & PKCS#7/CMS Engine:** Implementasi `core/asn1_der.py` + unit test dasar → `git commit`.
2. **Tahap 2 — PDF Incremental Signer & Verifier Engine:** Implementasi `core/pdf_signer.py` (`/ByteRange`, `/Contents`, verifikasi & deteksi tampering) + unit test komprehensif (`tests/test_pdf_signature.py`) → `git commit`.
3. **Tahap 3 — Database Model, Schema & Backend API:** Implementasi `models/signature_record.py`, `schemas/signature_schema.py`, `routers/signature_router.py`, dan registrasi di `main.py` + integration test (`tests/test_signature_api.py`) → `git commit`.
4. **Tahap 4 — Frontend UI (Dashboard Signing & Halaman Publik `/verify`):** Integrasi antarmuka penandatanganan di dashboard dan halaman verifikasi publik → `git commit`.
5. **Tahap 5 — Pengujian End-to-End, Ringkasan Teknis & Analisis Keamanan:** Menjalankan seluruh test suite (Tugas 1, 2, dan 3), memverifikasi struktur PDF hasil tanda tangan, serta menyusun ringkasan teknis & analisis keamanan untuk laporan akhir.

---

### User Input

saya setuju dengan plan anda, lanjutkan

---

### Planner Response

Implementasi **Tugas 3 (Tanda Tangan Digital pada PDF)** telah diselesaikan secara bertahap pada branch `feature/pdf-digital-signature` dengan riwayat commit atomik dan seluruh pengujian otomatis lulus **100% (93 passed, 0 failed)**.

#### Ringkasan Implementasi & Riwayat Commit

1. **Tahap 1 — ASN.1 DER, X.509 v3 & PKCS#7/CMS Engine (`core/asn1_der.py`):**
   * Menulis encoder/decoder ASN.1 DER secara eksplisit, pembentuk sertifikat X.509 v3 (*self-signed* dengan ekstensi `BasicConstraints: CA=FALSE` dan `KeyUsage: digitalSignature, nonRepudiation`), serta pembentuk dan verifikator **PKCS#7 / CMS `SignedData` (RFC 5652, detached)** menggunakan primitif `pycryptodome` (`RSA`, `SHA256`, `pkcs1_15`).
   * Terverifikasi kompatibel langsung menggunakan `openssl x509` dan `openssl cms -verify -binary`.
2. **Tahap 2 — PDF Incremental Signer & Verifier (`core/pdf_signer.py`, `tests/test_pdf_signature.py`):**
   * Mengimplementasikan parser struktur PDF eksplisit yang mendukung baik tabel `xref` klasik (PDF 1.0–1.4) maupun *Cross-Reference Stream* (`/Type /XRef`) dan *Object Stream* terkompresi (`/ObjStm`, PDF 1.5–2.0).
   * Menyematkan tanda tangan melalui **PDF Incremental Update** (ISO 32000-1) dengan `/Filter /Adobe.PPKLite`, `/SubFilter /adbe.pkcs7.detached`, `/ByteRange`, `/Contents`, Widget Annotation (`/FT /Sig`), serta pembaruan `/AcroForm` (`/SigFlags 3`).
   * Mengimplementasikan engine verifikasi eksplisit dengan pengecekan cakupan penuh `/ByteRange`, perbandingan hash `SHA-256` *constant-time*, verifikasi tanda tangan RSA atas `DER(SignedAttributes)`, dan deteksi modifikasi/tampering.
3. **Tahap 3 — Model, Schema & Backend API (`models/signature_record.py`, `schemas/signature_schema.py`, `routers/signature_router.py`, `main.py`, `tests/test_signature_api.py`):**
   * Menambahkan tabel audit `signature_records` (tanpa menyimpan kunci privat).
   * Menyediakan endpoint `/api/v1/signature/key-status`, `/api/v1/signature/sign`, `/api/v1/signature/sign-vault/{file_id}`, `/api/v1/signature/verify` (dapat diakses publik tanpa login), dan `/api/v1/signature/history`.
   * Menegakkan validasi bahwa pengguna harus memiliki pasangan kunci RSA terdaftar dan kunci privat yang digunakan harus cocok secara matematis dengan kunci publik akunnya.
4. **Tahap 4 — Frontend UI (`templates/verify.html`, `templates/signature_modal.html`, `templates/dashboard.html`, `templates/base.html`):**
   * Menambahkan tombol & modal **Tandatangani PDF** serta tab **Tanda Tangan PDF** (audit log) di Dashboard yang terintegrasi dengan pengecekan/pembangkitan kunci RSA.
   * Menambahkan halaman publik **`/verify`** agar siapa pun (pengguna maupun pihak ketiga tanpa login) dapat mengunggah PDF dan memeriksa laporan forensik integritas dan keabsahan tanda tangan.

#### Hasil Pengujian Otomatis (`pytest`)

* `tests/test_pdf_signature.py`: **10 passed** (ASN.1 OID, X.509/CMS round-trip, PDF 1.4 classic xref, PDF 1.7 XRef stream + `/ObjStm`, kunci PKCS#8 terenkripsi passphrase, deteksi ubah 1 byte isi dokumen, deteksi *Shadow Attack* / trailing bytes setelah `%%EOF`, deteksi korupsi `/Contents`, *key mismatch*, dan interoperabilitas `openssl cms -verify -binary`).
* `tests/test_signature_api.py`: **4 passed** (cek status kunci, penolakan tanpa keypair/key mismatch, sign + simpan ke Vault + verifikasi publik + deteksi tamper + audit history, sign langsung dari Vault, dan rendering halaman publik `/verify`).
* Total seluruh suite repositori (Tugas 1, 2, dan 3): **93 passed, 0 failed**.

#### Ringkasan Teknis: Justifikasi Desain & Analisis Keamanan

##### 1. Justifikasi Desain
* **PDF Incremental Update + `/SubFilter /adbe.pkcs7.detached`:** Mempertahankan byte dokumen asli tanpa mutasi dan mengikuti standar ISO 32000-1 & RFC 5652, sehingga tanda tangan langsung dikenali oleh pembaca PDF pihak ketiga seperti Adobe Acrobat Reader dan OpenSSL.
* **Client-Held Private Key (Zero-Knowledge Server):** Kunci privat RSA tidak pernah disimpan di database atau storage server, menjaga properti *non-repudiation* (anti-penyangkalan) dan konsisten dengan arsitektur Tugas 2.
* **Pemrosesan In-Memory (`bytes`):** Seluruh proses penandatanganan dan verifikasi berjalan di memori tanpa menulis file sementara ke disk, sehingga 100% kompatibel dengan lingkungan *serverless read-only* (Vercel).

##### 2. Analisis Keamanan & Mitigasi Potensi Celah
| Potensi Celah / Serangan | Dampak Jika Tidak Ditangani | Mitigasi dalam Desain |
|---|---|---|
| **Modifikasi Isi Dokumen (*Content Tampering*)** | Penyerang mengubah nominal kontrak atau teks SOP setelah ditandatangani. | Hash `SHA-256` dihitung ulang atas `/ByteRange` dan dibandingkan secara *constant-time* (`hmac.compare_digest`) terhadap `messageDigest` di dalam `SignedAttributes` CMS yang terlindungi tanda tangan RSA. Perubahan 1 bit langsung menghasilkan status `TAMPERED`. |
| **PDF Shadow Attack / *Incremental Tampering*** | Penyerang menempelkan objek PDF baru setelah `%%EOF` di luar cakupan `/ByteRange` untuk mengubah tampilan visual dokumen tanpa merusak hash lama. | Verifikator memvalidasi secara ketat bahwa `ByteRange` dimulai dari offset `0`, mengapit persis batas `<...>` dari `/Contents`, dan berakhir tepat di `len(pdf_bytes)` (`r2 + r3 == total_len`). Adanya 1 byte pun di luar `/ByteRange` langsung ditolak sebagai `TAMPERED`. |
| **Pemalsuan Identitas Penandatangan (*Key Substitution / Account Spoofing*)** | Pengguna login mencoba menandatangani dokumen memakai kunci privat milik pihak lain atau kunci acak yang tidak terikat akunnya. | Endpoint `/api/v1/signature/sign` memverifikasi bahwa *fingerprint* SHA-256 dari kunci publik turunan kunci privat cocok secara *constant-time* dengan `User.public_key_pem` di database; verifikator juga mencocokkan *fingerprint* sertifikat tertanam ke registri user Martabak Core. |
| **Kebocoran Kunci Privat di Server** | Jika database/storage diretas, penyerang dapat memalsukan tanda tangan semua mitra. | Server tidak pernah menyimpan kunci privat di database maupun disk. Pengguna juga dapat melindungi file `.pem` lokalnya dengan passphrase PKCS#8 (`scryptAndAES128-CBC`). |
| **Algoritma Lemah / Kunci RSA Terlalu Pendek** | Kunci RSA `< 2048` bit atau hash MD5/SHA-1 rentan kolisi dan pemfaktoran. | Ditegakkan minimal **RSA-2048 bit** (mendukung 4096-bit) dan algoritma hash **SHA-256** dengan skema tanda tangan `RSA-PKCS#1 v1.5 + SHA-256` (`OID 1.2.840.113549.1.1.11`). |
