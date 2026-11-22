# Prompt Perbaikan Convertly

> **Cara pakai:** salin seluruh isi file ini ke asisten coding (Claude Code, Cursor, Codex, dll.) yang dibuka di folder proyek `konversi-file`.

---

## Daftar Isi

1. [Peran dan Konteks](#1-peran-dan-konteks)
2. [Ringkasan Masalah](#2-ringkasan-masalah)
3. [Rincian Perbaikan](#3-rincian-perbaikan)
4. [Kriteria Penerimaan](#4-kriteria-penerimaan)
5. [Aturan Pengerjaan](#5-aturan-pengerjaan)

---

## 1. Peran dan Konteks

Kamu adalah **engineer Python senior**. Perbaiki proyek **Convertly** (aplikasi konversi file lokal berbasis Streamlit) di folder ini.

### Syarat umum

- Semua pemrosesan harus tetap **100% lokal**, tanpa koneksi internet saat dipakai.
- Aplikasi dipakai di **Windows**, jadi semua perbaikan harus jalan di Windows (path, font, dan program eksternal).
- Pertahankan signature fungsi publik, format return tuple, dan pesan error berbahasa Indonesia lewat `ConversionError`.
- Jangan ubah tampilan UI dan gaya ikon (ikuti `desain.md`).
- Jangan sentuh fitur **EXE ke PDF**.
- Semua tes lama harus tetap lolos.

### Peta kode

| File | Fungsi |
| --- | --- |
| `src/exe_to_pdf/converters.py` | Logika konversi. Fungsi utama `convert(source: bytes, source_name: str, target: str)` mengembalikan tuple `(data, ekstensi, mime)` |
| `src/exe_to_pdf/web_app.py` | Antarmuka Streamlit |
| `tests/test_converters.py`, `tests/test_core.py` | Tes |
| `pyproject.toml` | Dependensi |
| `desain.md` | Panduan tampilan dan ikon |

Fungsi pendukung di `converters.py`: `_image_to_image`, `_load_image`, `edit_image`, `_pdf_to_images`, `_pdf_to_docx`, `_pdf_to_xlsx`, `_docx_to_pdf`, `_xlsx_to_pdf`, `_text_to_pdf`, `_exe_to_pdf`, `output_name`.

---

## 2. Ringkasan Masalah

Hasil audit menunjukkan konversi ke gambar sudah akurat, tetapi konversi dokumen kehilangan isi atau formatting.

| # | Masalah | Dampak | Prioritas |
| --- | --- | --- | --- |
| 1 | PDF banyak halaman ditolak saat ke PNG/JPG | Tidak bisa konversi PDF > 1 halaman | **Utama** |
| 2 | Rotasi EXIF diabaikan | Foto HP keluar tidur | Tinggi |
| 3 | PNG transparan jadi background hitam di JPG/PDF | Logo dan stiker rusak | Tinggi |
| 4 | Kualitas gambar belum dioptimalkan | Hasil JPG/WEBP kurang tajam | Sedang |
| 5 | DOCX ke PDF membuang formatting dan gambar | Dokumen jadi teks polos | Tinggi |
| 6 | XLSX ke PDF: kolom sempit, kata terpecah | Sulit dibaca | Sedang |
| 7 | TXT/CSV ke PDF memotong data, tab dan non-Latin rusak | **Data hilang** | Tinggi |
| 8 | PDF ke DOCX hanya teks | Gambar, tabel, dan layout hilang | Sedang |
| 9 | PDF ke XLSX tidak membentuk kolom | Tabel tidak jadi kolom | Sedang |
| 10 | PDF rusak memunculkan error mentah | Pengalaman pengguna buruk | Rendah |

---

## 3. Rincian Perbaikan

### 3.1 PDF ke PNG/JPG: satu halaman per gambar (PERMINTAAN UTAMA)

**Kondisi sekarang:** `_pdf_to_images` menolak PDF lebih dari 1 halaman dengan `ConversionError`.

**Ubah menjadi:**

| Kasus | Perilaku |
| --- | --- |
| PDF 1 halaman | Tetap mengembalikan 1 file gambar langsung (perilaku lama) |
| PDF lebih dari 1 halaman | Render **setiap halaman jadi 1 gambar**, kembalikan semuanya dalam **1 file ZIP** (ekstensi `zip`, mime `application/zip`) |

**Ketentuan:**

- Nama file di dalam ZIP: `{nama_asli}_halaman-001.png`, `-002`, dan seterusnya (zero-padded minimal 3 digit).
- Render **satu halaman per iterasi** dan tulis langsung ke ZIP. Jangan simpan semua pixmap di memori sekaligus, supaya PDF ratusan halaman tidak membuat memori habis.
- Resolusi default tetap 2x (sekitar 144 dpi). Tambahkan parameter opsional `dpi` di `convert()` (default sama seperti sekarang).
- Beri batas pengaman ukuran piksel per halaman agar tidak crash pada halaman raksasa.
- Kualitas JPG minimal 92.
- Nama hasil ZIP: `{nama}_png.zip` atau `{nama}_jpg.zip` (sesuaikan `output_name`).

**Perubahan di `web_app.py`:**

- Tombol download, preview, dan pesan harus menangani hasil ZIP (tampilkan jumlah halaman, misalnya "12 halaman, diunduh sebagai ZIP").
- Pada mode banyak file, tiap file bisa menghasilkan gambar tunggal atau ZIP, dan "unduh semua" tetap berfungsi.
- Hapus teks UI dan README yang menyebut batasan "satu halaman per file".

---

### 3.2 Foto dari HP tampil miring (EXIF orientation)

**Kondisi sekarang:** foto JPG dengan tag EXIF orientasi 6 keluar tidur (400×200, seharusnya 200×400).

**Perbaikan:**

- Terapkan `PIL.ImageOps.exif_transpose` di `_image_to_image` dan `_load_image` (sehingga `edit_image` juga benar).
- Hapus tag orientasi EXIF dari hasil agar tidak terputar dua kali.

---

### 3.3 PNG transparan menjadi background hitam di JPG/PDF

**Kondisi sekarang:** area transparan PNG/WEBP berubah hitam saat dikonversi ke JPG atau PDF.

**Perbaikan:**

- Gabungkan dulu di atas background **putih** `(255, 255, 255)`.
- Tangani mode `RGBA`, `LA`, dan `P` dengan transparansi.
- Untuk output PNG dan WEBP, **alpha tetap dipertahankan**.

---

### 3.4 Kualitas gambar

| Format | Pengaturan |
| --- | --- |
| JPG | kualitas 92, `optimize=True` |
| WEBP | kualitas 90 |
| PNG | lossless |

Pertahankan ICC profile bila ada.

---

### 3.5 DOCX ke PDF membuang formatting

**Kondisi sekarang:** tebal, miring, warna, ukuran font, heading, bullet, nomor list, dan gambar hilang. Hanya teks polos dan tabel yang tersisa.

**Target:** hasil PDF mirip dokumen Word asli. Implementasi bertingkat dengan fallback otomatis:

| Urutan | Engine | Syarat |
| --- | --- | --- |
| a | **LibreOffice** (`soffice --headless --convert-to pdf`) | Terpasang. Cari `soffice` di PATH dan lokasi umum Windows (`C:\Program Files\LibreOffice\program\soffice.exe`). Pakai folder temp, profil user sementara, dan timeout |
| b | **docx2pdf** | Microsoft Word terpasang di Windows |
| c | **Renderer ReportLab bawaan (diperbaiki)** | Fallback terakhir |

**Renderer bawaan (opsi c) harus mendukung:**

- Bold, italic, underline, warna, dan ukuran font per run (lewat markup inline `Paragraph`)
- Style Heading 1-9 dan Title
- Alignment paragraf
- Bullet dan numbered list dengan simbol/nomor yang benar
- Gambar inline (diskalakan sesuai lebar halaman)
- Tabel dengan border dan sel gabungan
- Page break
- Urutan elemen asli (paragraf dan tabel tetap berurutan seperti di dokumen)

**UI:** tampilkan engine mana yang dipakai. Bila jatuh ke renderer bawaan, tampilkan catatan bahwa tampilan bisa sedikit berbeda dan sarankan memasang LibreOffice.

---

### 3.6 XLSX ke PDF

**Kondisi sekarang:** semua kolom dipaksa sama lebar sehingga kata terpotong (misalnya "Kol-om-0").

**Perbaikan tata letak:**

- Lebar kolom mengikuti isi atau lebar kolom di Excel. **Tidak boleh memecah kata di tengah.**
- Jika kolom terlalu banyak untuk satu halaman, bagi kolom ke beberapa halaman (header baris diulang) atau skala otomatis. **Jangan pernah ada data yang hilang.**
- Pertahankan header tebal, format angka/tanggal/persen sesuai `number_format`, dan merged cells.
- Muat workbook tanpa `read_only` agar info lebar kolom dan format tersedia (perhatikan performa file besar).

**Penanganan rumus:**

- Tetap pakai nilai cache (`data_only=True`).
- Jika sel rumus tidak punya nilai cache (file dibuat lewat script, belum pernah disimpan Excel): tampilkan **peringatan di UI** dan hitung ulang lewat LibreOffice bila ada. Kalau tidak ada, tampilkan teks rumusnya beserta peringatan.
- Jika LibreOffice tersedia, boleh dipakai sebagai engine utama (seperti poin 3.5) dengan renderer bawaan sebagai fallback.

---

### 3.7 TXT dan CSV ke PDF memotong data

**Kondisi sekarang:** baris lebih dari 120 karakter dipotong (data hilang), CSV banyak kolom terpotong, tab dan huruf non-Latin (Jepang, Arab, Cyrillic) berubah jadi huruf "I".

**TXT:**

- Word-wrap otomatis
- Tab di-expand (4 spasi)
- Paginasi benar
- Font yang mendukung Unicode

**CSV:**

- Parse dengan modul `csv` (kutip dan koma di dalam sel harus benar)
- Deteksi delimiter (koma, titik koma, tab)
- Tampilkan sebagai tabel dengan lebar kolom otomatis dan wrap teks
- Header diulang tiap halaman
- Landscape bila kolom banyak, bagi kolom ke beberapa halaman bila sangat lebar

**Encoding:** coba berurutan `utf-8-sig`, `utf-16`, lalu `cp1252` sebagai cadangan. Jangan memakai `errors="replace"` secara diam-diam.

**Font Unicode:**

- Sertakan font bundel (mis. DejaVu Sans atau Noto Sans) di `src/exe_to_pdf/fonts`. Cek lisensinya mengizinkan distribusi.
- Untuk CJK, coba font sistem Windows (`msyh.ttc`, `YuGothic`, `malgun.ttf`) lalu fallback per karakter.
- Untuk Arab, gunakan `arabic-reshaper` dan `python-bidi` bila tersedia (best-effort).
- Pakai font yang sama untuk renderer bawaan DOCX/XLSX ke PDF.

---

### 3.8 PDF ke DOCX hanya mengambil teks

**Target:** layout, gambar, dan tabel ikut terbawa.

- Pakai **`pdf2docx`** sebagai konverter utama (tambahkan ke `pyproject.toml`, cek lisensinya, catat di README).
- Bila gagal atau tidak terpasang, fallback ke ekstraksi teks yang sekarang.
- Untuk halaman tanpa teks (PDF hasil scan), jangan buat dokumen kosong diam-diam. Tampilkan pesan jelas bahwa PDF berupa gambar scan, dan tawarkan OCR jika `pytesseract` dan Tesseract terpasang (opsional, deteksi otomatis).

---

### 3.9 PDF ke XLSX tidak membentuk kolom

**Kondisi sekarang:** satu baris teks menjadi satu sel.

**Perbaikan:**

- Gunakan `page.find_tables()` dari PyMuPDF untuk mendeteksi tabel.
- Tulis tiap tabel dengan sel di kolom yang benar (satu sheet per tabel atau per halaman, nama jelas, misalnya `Hal1_Tabel1`).
- Teks di luar tabel masuk sheet `Teks` dengan kolom `Halaman` dan `Baris`.
- PDF scan tanpa teks: pesan jelas seperti poin 3.8.

---

### 3.10 PDF rusak menampilkan error mentah

**Kondisi sekarang:** PDF rusak atau bukan PDF memunculkan `fitz.FileDataError` mentah.

**Perbaikan:**

- Tangkap dan ubah menjadi `ConversionError` ramah ("File PDF tidak valid atau rusak").
- Tangani PDF terenkripsi/berpassword (pesan jelas, jangan crash).
- Tangani PDF 0 halaman.

---

## 4. Kriteria Penerimaan

Jadikan tes otomatis di `tests/test_converters.py`. Bangun file uji secara sintetis dengan `fitz`, `PIL`, `python-docx`, dan `openpyxl`.

| # | Skenario | Hasil yang harus terpenuhi |
| --- | --- | --- |
| 1 | PDF 3 halaman ke PNG dan JPG | ZIP berisi tepat 3 gambar bernama `..._halaman-001/002/003`; teks tiap halaman benar. PDF 1 halaman tetap menghasilkan 1 gambar langsung |
| 2 | Akurasi PDF ke PNG | PSNR ≥ 35 dB terhadap render independen (`pdftoppm` atau `fitz` di dpi yang sama) |
| 3 | JPG EXIF orientasi 6 (400×200) | PNG hasil 200×400, PDF hasil portrait |
| 4 | PNG transparan ke JPG dan PDF | Piksel area transparan = `(255, 255, 255)`. PNG dan WEBP tetap menyimpan alpha |
| 5 | DOCX kaya format ke PDF | Ada teks bold dan italic (cek flags span PyMuPDF), warna merah, lebih dari 1 ukuran font, tanda bullet/nomor, dan tepat 1 gambar tertanam |
| 6 | XLSX 30 kolom dan 60 baris berumus | Token `Kolom0` sampai `Kolom29` muncul utuh (tidak terpecah). Nilai rumus benar pada file yang disimpan LibreOffice |
| 7 | TXT dan CSV | Baris 180 karakter berakhir `END`: `END` ada di PDF. Tab dan `日本語 Привет` tidak berubah jadi "I". CSV 12 kolom: semua kolom ada. Sel berkoma dalam kutip terbaca benar |
| 8 | PDF 3 halaman bertabel dan bergambar ke DOCX dan XLSX | DOCX: `len(inline_shapes) >= 1` dan tabel jadi objek tabel Word. XLSX: sel tabel di kolom terpisah |
| 9 | PDF rusak, PDF teks biasa, PDF terenkripsi, PDF kosong | `ConversionError` dengan pesan Indonesia, bukan exception mentah |
| 10 | Regresi | Semua tes lama tetap lolos. Tes yang butuh LibreOffice atau Word otomatis di-skip jika tidak tersedia, dan jalur fallback tetap diuji |

---

## 5. Aturan Pengerjaan

1. Kerjakan **bertahap per poin**, jalankan `pytest` setiap selesai satu poin.
2. Perbarui file pendukung:
   - `pyproject.toml`: dependensi baru
   - `README.md`: daftar fitur, batasan, dan saran memasang LibreOffice
   - `web_app.py`: UI untuk ZIP, peringatan engine, peringatan rumus, dan pesan PDF scan
3. Setelah selesai, lakukan **verifikasi manual**: konversi file contoh nyata, render hasil PDF ke PNG, lalu cek tampilannya secara visual. Jangan hanya mengandalkan tes teks.
4. Akhiri dengan ringkasan:
   - Apa yang diubah per file
   - Hasil `pytest`
   - Batasan yang masih ada
   - Langkah menjalankan aplikasi di Windows:

```powershell
py -m venv .venv
.venv\Scripts\python -m pip install -e .
.venv\Scripts\streamlit run src\exe_to_pdf\web_app.py
```

---

## Catatan

- Poin **3.5** dan **3.6** hasilnya paling bagus jika **LibreOffice** (gratis) terpasang di PC. Tanpa itu, aplikasi tetap jalan memakai renderer bawaan yang sudah diperbaiki, tetapi tampilannya bisa sedikit berbeda dari Word atau Excel asli.
- Poin **3.1**, **3.2**, **3.3**, dan **3.7** paling cepat dikerjakan dan paling terasa dampaknya.
