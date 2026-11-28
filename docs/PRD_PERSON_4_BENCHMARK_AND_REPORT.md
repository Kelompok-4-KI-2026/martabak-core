# 📄 PRD 4: Benchmark Evaluator & Technical Writer (Person 4)

* **Target Teammate:** Person 4 (Benchmark Analyst & Technical Writer)
* **Branch to Create:** `feature/benchmark-and-docs`
* **Files to Manage:** `benchmarks/runner.py`, `benchmarks/report_data.json`, and the final 2-Page A4 Report document.



---

### **1. Objective**

Run the performance benchmarks comparing **AES, DES, and RC4** across different file types (e.g., heavy SOP video vs. light recipe PDF), analyze what the metrics mean for the **Martabak Core** franchise scenario, and write the required **2-page A4 evaluation report**.

### **2. Strict Technical Constraints (Assignment Rules)**

* **Beyond Raw Numbers:** Do not just present raw numbers in tables; you *must* interpret what the results mean for real-world franchise data privacy and security trade-offs.


* **Report Length:** Maximum **2 pages A4**.


* **AI Interaction Log:** Must compile screenshots and chat links showing how AI tools were used during development.



---

### **3. Implementation Blueprint**

#### **Step A: Automated Benchmark Runner (`benchmarks/runner.py`)**

This script tests encryption/decryption execution speed and throughput for all three ciphers across varying data sizes:

```python
import time
import json
from core.cipher_engine import MartabakCipherEngine

def run_benchmarks():
    # Simulate test data of different sizes (Small text vs Heavy Video/PDF)
    test_payloads = {
        "Small PII Data (1 KB)": b"A" * 1024,
        "Medium Office Doc (500 KB)": b"B" * (500 * 1024),
        "Heavy SOP Video (5 MB)": b"C" * (5 * 1024 * 1024)
    }
    
    ciphers = ["AES", "DES", "RC4"]
    results = {}

    for label, data in test_payloads.items():
        results[label] = {}
        for cipher in ciphers:
            # Measure Encryption Time
            start_time = time.perf_counter()
            encrypted = MartabakCipherEngine.encrypt_data(data, cipher)
            enc_time = (time.perf_counter() - start_time) * 1000 # in ms
            
            # Measure Decryption Time
            start_time = time.perf_counter()
            MartabakCipherEngine.decrypt_data(
                encrypted["ciphertext"], 
                encrypted["key"], 
                cipher, 
                encrypted.get("iv")
            )
            dec_time = (time.perf_counter() - start_time) * 1000 # in ms
            
            results[label][cipher] = {
                "encryption_ms": round(enc_time, 3),
                "decryption_ms": round(dec_time, 3)
            }
            print(f"[{label}] {cipher} -> Enc: {enc_time:.2f}ms | Dec: {dec_time:.2f}ms")

    # Save output for report inclusion
    with open("benchmarks/report_data.json", "w") as f:
        json.dump(results, f, indent=4)
    print("\nBenchmarks completed successfully. Results saved to report_data.json.")

if __name__ == "__main__":
    run_benchmarks()

```

---

#### **Step B: Structure for the 2-Page A4 Report**



Person 4 should structure the final written report into these 4 concise sections:

1. **Scenario & Business Value:**
* Introduce **Martabak Core** (Franchise Secret Recipe & Merchant Vault) and explain why protecting franchisee KTP scans, financial reports, and kitchen SOP videos is vital under data privacy laws (GDPR / UU PDP).




2. **Architectural & Design Justifications:**
* Explain why FastAPI and PostgreSQL were chosen, and justify why non-ECB block cipher modes (CBC) were enforced over insecure alternatives.




3. **Cipher Evaluation & Analysis:**
* Insert the benchmark metrics from `report_data.json`. Interpret the trade-offs (e.g., why DES is slower and insecure despite legacy status, why RC4 is fast but deprecated, and why AES-256-CBC offers the optimal balance of speed and cryptographic security).




4. **AI Usage Disclosure & Logs:**
* Provide the required links and screenshots documenting how AI assistance was leveraged and verified during the project.





---

### **4. Acceptance Criteria (Definition of Done)**

* [ ] Benchmark script executes cleanly (`python benchmarks/runner.py`) and generates `report_data.json`.
* [ ] Final 2-page A4 report draft is compiled, addressing all assignment criteria with human interpretation.
* [ ] AI interaction logs and screenshots are packaged for submission.

---

## 🚀 TUGAS 2: CROSS-USER DATA SHARING BENCHMARKING & 2-PAGE A4 REPORT SPECIFICATION

### **1. Role Overview & Objectives**
In **Tugas 2**, Martabak Core expands into cross-user decentralized sharing (franchisee requesting HQ proprietary recipes, HQ requesting franchisee verification scans). Person 4 is responsible for:
1. **Hybrid Cryptography & Sharing Flow Benchmarking**: Measuring the performance characteristics of RSA-OAEP key wrapping, key generation, and the end-to-end request-approval-decrypt lifecycle.
2. **Authoring the Official 2-Page A4 Academic/Technical Report (`docs/LAPORAN_TUGAS_2.md`)**: Rigorously addressing the three assignment prompts (Business Scenario & Need, Architectural Design Justifications, and Security Threat Analysis of "What Can Go Wrong").
3. **AI Documentation Package**: Curating AI interaction links, verification logs, and human-in-the-loop audit records.

---

### **2. Benchmark Suite: `benchmarks/share_runner.py`**

#### **2.1 Metrics to Capture**
Create `benchmarks/share_runner.py` measuring:
1. **Asymmetric Keypair Generation Latency**:
   - RSA-2048 vs RSA-3072 vs RSA-4096 (Mean, Median, P95 across 20 iterations).
2. **Key Wrapping & Unwrapping Performance**:
   - RSA-OAEP (SHA-256) wrapping of 256-bit AES ephemeral keys.
   - Processing time (microseconds / ms) and memory footprint.
3. **Payload & Armoring Overhead**:
   - Raw binary key (32 bytes) vs RSA-OAEP ciphertext (256 bytes for 2048-bit key) vs Base64/ASCII-armored token (`MARTABAK-SHARE-V1-...`, ~380 chars).
   - Delivery suitability analysis for WhatsApp (SMS/text length limits, character escaping).
4. **End-to-End Latency Breakdown**:
   - Request creation -> Owner approval & key generation -> RSA wrapping -> Simulated recipient unwrap -> Decryption of 100KB, 5MB, and 25MB sample files.

#### **2.2 Execution & Outputs**
- Command: `python benchmarks/share_runner.py`
- Output: `benchmarks/share_benchmark_data.json`
- Visualization: Generates formatted ASCII comparison tables and optional Markdown summary tables for direct inclusion in the final report.

---

### **3. Two-Page A4 Report Structure (`docs/LAPORAN_TUGAS_2.md`)**

The report must adhere strictly to a 2-page A4 density constraint, concise academic/technical Indonesian phrasing, and cover the three required sections:

#### **Section 1: Skenario Bisnis & Kebutuhan Berbagi Data (Business Context)**
- **Konteks Operasional Martabak Core**:
  - Jaringan waralaba martabak modern memiliki hierarki: Kantor Pusat (HQ) dan Mitra Cabang (Franchisees).
  - Dokumen sensitif terbagi:
    1. *Aset Rahasia HQ*: Resep bumbu inti martabak manis/asin, rasio fermentasi adonan, video SOP teknik memanggang.
    2. *Data Privat Mitra*: Scan KTP penanggung jawab cabang, NPWP badan usaha, laporan omzet harian mentah.
- **Mengapa Berbagi Data Dibutuhkan**:
  - Mitra baru butuh akses bertahap ke resep spesifik tanpa mengekspos master vault HQ secara permanen.
  - HQ membutuhkan verifikasi identitas mitra untuk perpanjangan lisensi waralaba atas dasar *need-to-know*.
- **Bagaimana Pengguna Memanfaatkannya**:
  - Alur berbasis permohonan (*pull-request model*): Mitra meminta akses file tertentu dengan alasan bisnis jelas.
  - Pemilik data memegang kendali penuh persetujuan (*owner-centric authorization*).

#### **Section 2: Justifikasi Keputusan Desain Arsitektur & Kriptografi**
- **1. Arsitektur Kriptografi Hibrida (Hybrid Cryptography)**:
  - Mengapa simetris untuk file (AES-256-CBC) dan asimetris untuk kunci (RSA-2048 OAEP): Kinerja enkripsi file besar tetap instan, sedangkan distribusi kunci aman tanpa *shared secret* awal.
- **2. Distribusi Kunci Di Luar Aplikasi (Out-of-Band via WhatsApp/Email)**:
  - Mengapa kunci tidak dikirimkan/disimpan mentah di server: Prinsip *Separation of Channels*. Jika database server Martabak Core diretas (data leak), penyerang tetap tidak memiliki kunci enkripsi karena kunci dikirimkan melalui kanal terpisah langsung ke pengguna.
- **3. Enkripsi Kunci Simetris Menggunakan Kunci Publik Penerima**:
  - Walaupun dikirim via WhatsApp (pihak ketiga yang tidak tepercaya), token kunci aman karena dienkripsi asimetris dengan RSA Public Key penerima. Pihak penyadap atau WhatsApp Meta tidak dapat membaca kunci tersebut.
- **4. Penggunaan Kunci Simetris Ephemeral per Permohonan**:
  - Pemilik dokumen tidak membagikan Master Vault Key miliknya, melainkan mendekripsi file lokal dan mengenkripsinya kembali dengan *Ephemeral Share Key* unik per penerima. Jika satu kunci mitra bocor, brankas pribadi pemilik tetap aman (*isolation of compromise*).

#### **Section 3: Analisis Keamanan — "Apa Saja yang Dapat Salah?" (Threat Modeling)**
Lakukan analisis ancaman komprehensif terhadap skenario berbagi data:
1. **Penyadapan Saluran Out-of-Band (WhatsApp/Email Eavesdropping)**:
   - *Risiko*: WhatsApp diintip atau email forward bocor.
   - *Mitigasi Desain*: Token dilindungi RSA-OAEP SHA-256. Hanya Private Key milik pemohon yang dapat membukanya di browser lokal.
2. **Kompromi Server Martabak Core (Untrusted/Compromised Central Server)**:
   - *Risiko*: Server database dikuasai peretas.
   - *Mitigasi Desain*: Server hanya menyimpan ciphertext terenkripsi dan permohonan akses berstatus. Server tidak pernah menerima atau menyimpan Private Key pengguna.
3. **Pemberian Akses Berlebih & Kegagalan Pencabutan (Access Revocation & Replay)**:
   - *Risiko*: Mitra yang sudah putus kontrak masih menyimpan salinan token.
   - *Mitigasi Desain*: Status grant dapat dicabut (`revoked`) di database sehingga server menolak unduhan ciphertext file bersama.
4. **Kebocoran File di Sisi Klien Penerima (Malicious / Negligent Recipient)**:
   - *Risiko*: Mitra yang berhak mengunduh file kemudian membocorkan file plaintext ke publik.
   - *Mitigasi & Batasan*: Masalah fundamental DRM. Solusi prosedural: Watermarking metadata pemilik pada file terdekripsi dan perjanjian kerahasiaan hukum (NDA).

---

### **4. Deliverables & Definition of Done**
- [ ] `benchmarks/share_runner.py` implemented and verified with accurate metrics.
- [ ] `docs/LAPORAN_TUGAS_2.md` written in professional Indonesian, structured to fit exactly 2 A4 pages.
- [ ] Verification tables (latency, payload sizes) embedded in the report.
- [ ] AI conversation archive and prompt documentation validated for academic integrity.
