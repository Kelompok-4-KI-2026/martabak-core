# 📄 PRD 3: Frontend & UI/UX (Person 3)

* **Target Teammate:** Person 3 (Frontend & UI/UX Developer)
* **Branch to Create:** `feature/frontend-ui`
* **Files to Manage:** `templates/base.html`, `templates/dashboard.html`, `templates/login.html`

---

### **1. Objective**

Build the user-facing web dashboard for **Martabak Core** where franchise partners can upload sensitive franchise data (Personal Data, ID Scans, Secret Recipe Office Documents, and SOP Videos) and select their preferred encryption cipher (**AES, DES, or RC4**).

### **2. Strict Technical Constraints (Assignment Rules)**

* **Scenario Alignment:** Must reflect the "Martabak Core" franchise system styling and data categories (KTP/ID scans, franchise agreements, secret recipes, and kitchen SOP videos).
* **Clear Feedback:** Provide visible confirmation when a file is successfully encrypted, stored, or retrieved.

---

### **3. Implementation Blueprint**

#### **Step A: Base Layout Template (`templates/base.html`)**

This provides a clean, professional dark-mode Tailwind CSS layout for the whole app:

```html
<!DOCTYPE html>
<html lang="en">
<head>
    <meta charset="UTF-8">
    <meta name="viewport" content="width=device-width, initial-scale=1.0">
    <title>Martabak Core | Franchise Security Vault</title>
    <!-- Tailwind CSS via CDN for rapid agile development -->
    <script src="https://cdn.tailwindcss.com"></script>
</head>
<body class="bg-slate-950 text-slate-100 min-h-screen">
    <nav class="border-b border-slate-800 bg-slate-900 px-6 py-4 flex justify-between items-center">
        <div class="flex items-center space-x-3">
            <span class="text-2xl">🍫🥞</span>
            <span class="font-bold text-xl tracking-wide text-amber-400">Martabak Core Vault</span>
        </div>
        <div class="text-sm text-slate-400">Franchise Security Portal</div>
    </nav>

    <main class="max-w-6xl mx-auto px-6 py-8">
        {% block content %}{% endblock %}
    </main>
</body>
</html>

```

#### **Step B: Dashboard & Upload Form (`templates/dashboard.html`)**

This screen contains the form matching the required data types (`personal_data`, `id_scan`, `office_doc`, `video`) and cipher choices (`AES`, `DES`, `RC4`):

```html
{% extends "base.html" %}
{% block content %}
<div class="grid grid-cols-1 md:grid-cols-3 gap-8">
    
    <!-- Upload Form Card -->
    <div class="md:col-span-1 bg-slate-900 border border-slate-800 rounded-xl p-6 shadow-xl">
        <h2 class="text-lg font-semibold text-amber-400 mb-4">🔒 Secure Vault Upload</h2>
        
        <form action="/api/v1/vault/upload" method="POST" enctype="multipart/form-data" class="space-y-4">
            <div>
                <label class="block text-xs font-medium text-slate-400 mb-1">Select Data Category</label>
                <select name="file_type" class="w-full bg-slate-950 border border-slate-700 rounded-lg p-2.5 text-sm text-slate-200 focus:ring-2 focus:ring-amber-500">
                    <option value="personal_data">Personal Data (Franchisee PII)</option>
                    <option value="id_scan">Identity Document Scan (KTP / NPWP)</option>
                    <option value="office_doc">Office Document (Secret Recipe / PDF)</option>
                    <option value="video">SOP Video (Kitchen Masterclass)</option>
                </select>
            </div>

            <div>
                <label class="block text-xs font-medium text-slate-400 mb-1">Choose Encryption Cipher</label>
                <select name="cipher_choice" class="w-full bg-slate-950 border border-slate-700 rounded-lg p-2.5 text-sm text-slate-200 focus:ring-2 focus:ring-amber-500">
                    <option value="AES">AES-256 (Recommended High Security)</option>
                    <option value="DES">DES (Legacy Cipher)</option>
                    <option value="RC4">RC4 (Stream Cipher)</option>
                </select>
            </div>

            <div>
                <label class="block text-xs font-medium text-slate-400 mb-1">Upload File / Media</label>
                <input type="file" name="file" required class="w-full text-sm text-slate-400 file:mr-4 file:py-2 file:px-4 file:rounded-lg file:border-0 file:text-sm file:font-semibold file:bg-amber-500 file:text-slate-950 hover:file:bg-amber-400 cursor-pointer">
            </div>

            <button type="submit" class="w-full bg-amber-500 hover:bg-amber-400 text-slate-950 font-semibold py-2.5 rounded-lg transition-colors">
                Encrypt & Store Securely
            </button>
        </form>
    </div>

    <!-- Vault Files List -->
    <div class="md:col-span-2 bg-slate-900 border border-slate-800 rounded-xl p-6 shadow-xl">
        <h2 class="text-lg font-semibold text-amber-400 mb-4">📂 Franchise Encrypted Vault Registry</h2>
        <div class="overflow-x-auto">
            <table class="w-full text-left text-sm text-slate-400">
                <thead class="bg-slate-950 text-slate-300 uppercase text-xs">
                    <tr>
                        <th class="p-3">Filename</th>
                        <th class="p-3">Category</th>
                        <th class="p-3">Cipher Used</th>
                        <th class="p-3">Action</th>
                    </tr>
                </thead>
                <tbody class="divide-y divide-slate-800">
                    <!-- Placeholder row to be rendered dynamically via backend -->
                    <tr>
                        <td class="p-3 font-medium text-slate-200">secret_batter_recipe.pdf</td>
                        <td class="p-3">office_doc</td>
                        <td class="p-3"><span class="bg-emerald-950 text-emerald-400 px-2 py-0.5 rounded text-xs">AES</span></td>
                        <td class="p-3"><a href="#" class="text-amber-400 hover:underline">Download & Decrypt</a></td>
                    </tr>
                </tbody>
            </table>
        </div>
    </div>

</div>
{% endblock %}

```

---

### **4. Acceptance Criteria (Definition of Done)**

* [ ] Pages render cleanly without missing styles using Tailwind CDN.
* [ ] Upload form successfully sends file payloads to FastAPI backend (`/api/v1/vault/upload`).
* [ ] Atomic git commits made during development.

---

## 🚀 TUGAS 2: SECURE CROSS-USER DATA SHARING EXTENSION

* **Target Teammate:** Person 3 (Frontend & UI/UX Developer)
* **Branch to Create:** `feature/frontend-sharing-ui`
* **Files to Update/Create:** `templates/dashboard.html`, `templates/base.html`, `templates/share_modals.html`

### **1. Tugas 2 Context & Objective**

In Tugas 2, Person 3 designs and integrates the user-facing interface for cross-user private data sharing in **Martabak Core**. Franchise managers need an intuitive, high-trust workflow to:
1. Browse shareable catalog assets from other outlets and submit an access request with business justification.
2. View incoming requests from peers and approve them with one click.
3. Obtain the **armored asymmetric ciphertext** with a one-click "Salin untuk WhatsApp / Email" button to send out-of-band.
4. Unlock shared documents received via WhatsApp/Email by pasting the token, decrypting with their private key, and viewing/downloading the file.

All UI additions must seamlessly maintain the **"night-market ledger"** design system (Young Serif headlines, Schibsted Grotesk UI text, Martian Mono data text, 2px radius, zero emojis, WCAG contrast $\ge$ 4.5:1).

### **2. Strict Technical Constraints (Tugas 2 Rules)**

* **Strict Design System Adherence:** Zero emojis (use stroke-1.5 inline SVGs). No default Tailwind color names (use tokens `--ink`, `--paper`, `--accent`, `--rule`). Exactly one radius language (2px).
* **High-Trust Out-of-Band UX:** Clearly communicate that the key is encrypted with the recipient's public key and safe to send through WhatsApp or Email without risking credential leakage.
* **Responsive Ledger View:** Provide tabs or toggle views for "Katalog Arsip Waralaba", "Permintaan Masuk", and "Berkas Dibagikan ke Saya".
* **No Scroll Locking:** Modals and drawers must scroll gracefully on short screens (`min-h`, accessible focus rings).

### **3. UI Component Blueprint**

#### **Step A: Out-of-Band Key Dispatch Modal (`templates/dashboard.html` / `share_modals.html`)**

When an owner approves a share request, this modal surfaces the armored token:

```html
<!-- Modal Pengiriman Kunci Out-of-Band (WhatsApp / Email) -->
<div id="oob-dispatch-modal" class="fixed inset-0 z-50 bg-[#1e1915]/70 backdrop-blur-[2px] hidden flex items-center justify-center p-4">
    <div class="surface-paper border border-paper-rule p-6 sm:p-8 max-w-lg w-full rounded shadow-xl space-y-5 stagger-in">
        <div class="border-b border-paper-rule pb-3">
            <span class="text-[13px] text-paper-muted font-medium">Enkripsi Asimetris Selesai</span>
            <h3 class="font-display text-2xl text-paper-primary mt-0.5">Kunci Siap Dikirim</h3>
        </div>

        <p class="text-[14px] text-paper-muted leading-relaxed">
            Kunci simetris telah dibangkitkan dan dilindungi enkripsi RSA-OAEP menggunakan kunci publik pemohon. Kunci ini aman dikirim melalui saluran eksternal (WhatsApp / Email).
        </p>

        <div>
            <label class="ui-label">Paket Kunci Terenkripsi (Armored Token)</label>
            <textarea
                id="oob-armored-text"
                readonly
                rows="4"
                class="w-full data-mono text-[13px] bg-[#eae5da] border border-paper-rule rounded p-3 text-paper-primary focus:border-ink outline-none select-all"
            ></textarea>
        </div>

        <div class="flex flex-col sm:flex-row gap-3 pt-2">
            <button
                type="button"
                onclick="copyOOBToClipboard()"
                id="btn-copy-oob"
                class="btn-core flex-1"
            >
                <svg width="16" height="16" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.5">
                    <rect x="9" y="9" width="13" height="13" rx="2" ry="2"/>
                    <path d="M5 15H4a2 2 0 0 1-2-2V4a2 2 0 0 1 2-2h9a2 2 0 0 1 2 2v1"/>
                </svg>
                <span id="copy-btn-label">Salin untuk WhatsApp / Email</span>
            </button>
            <button
                type="button"
                onclick="closeOOBModal()"
                class="px-4 py-2 border border-paper-rule text-[14px] text-paper-primary hover:bg-[#eae5da] rounded transition-colors"
            >
                Tutup
            </button>
        </div>
    </div>
</div>
```

#### **Step B: Shared Document Unlocker Modal (For Requester)**

```html
<!-- Modal Buka Berkas Terbagi via Kunci WhatsApp / Email -->
<div id="unlock-shared-modal" class="fixed inset-0 z-50 bg-[#1e1915]/70 backdrop-blur-[2px] hidden flex items-center justify-center p-4">
    <div class="surface-paper border border-paper-rule p-6 sm:p-8 max-w-lg w-full rounded shadow-xl space-y-5 stagger-in">
        <div class="border-b border-paper-rule pb-3">
            <span class="text-[13px] text-paper-muted font-medium">Akses Dokumen Kemitraan</span>
            <h3 class="font-display text-2xl text-paper-primary mt-0.5">Buka Berkas Bersama</h3>
        </div>

        <p class="text-[14px] text-paper-muted leading-relaxed">
            Tempelkan token terenkripsi yang Anda terima dari pemilik berkas melalui WhatsApp atau Email, lalu masukkan passphrase kunci privat Anda.
        </p>

        <form id="unlock-shared-form" onsubmit="handleUnlockShared(event)" class="space-y-4">
            <div>
                <label class="ui-label">Token Rahasia dari WhatsApp / Email</label>
                <textarea
                    id="input-armored-token"
                    required
                    placeholder="MARTABAK-SHARE-..."
                    rows="3"
                    class="w-full data-mono text-[13px] bg-[#eae5da] border border-paper-rule rounded p-3 text-paper-primary focus:border-ink outline-none"
                ></textarea>
            </div>

            <div>
                <label class="ui-label">Kunci Privat RSA (PEM Format)</label>
                <textarea
                    id="input-private-key"
                    required
                    placeholder="-----BEGIN RSA PRIVATE KEY-----..."
                    rows="3"
                    class="w-full data-mono text-[13px] bg-[#eae5da] border border-paper-rule rounded p-3 text-paper-primary focus:border-ink outline-none"
                ></textarea>
            </div>

            <div class="flex gap-3 pt-2">
                <button type="submit" id="btn-unlock-execute" class="btn-core flex-1">
                    Dekripsi &amp; Tampilkan Berkas
                </button>
                <button type="button" onclick="closeUnlockModal()" class="px-4 py-2 border border-paper-rule text-[14px] text-paper-primary hover:bg-[#eae5da] rounded">
                    Batal
                </button>
            </div>
        </form>
    </div>
</div>
```

#### **Step C: Incoming & Outgoing Requests Ledger on Dashboard**

On `templates/dashboard.html`, add tabbed navigation in the main table:
* **Tab 1: Berkas Saya (My Vault)**
* **Tab 2: Berbagi & Permintaan (Share Requests)**
  * Incoming: List of requests from peers with requester outlet name, requested file name, request justification, and "Setujui" / "Tolak" actions.
  * Outgoing: Requests sent to other outlets with status pills (`PENDING`, `APPROVED`, `REJECTED`).

### **4. Tugas 2 Acceptance Criteria (Person 3)**

* [ ] Request access button and modal functional for all catalog assets.
* [ ] Incoming requests list displays requester identity and triggers approval dialog cleanly.
* [ ] OOB Dispatch Modal displays copyable armored string with toast/visual confirmation on clipboard copy.
* [ ] Requester can input armored token + private key to preview and download decrypted asset.
* [ ] 100% adherence to night-market ledger styling: zero emojis, no default Tailwind palette colors, WCAG contrast $\ge$ 4.5:1.
