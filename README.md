# PDF Studio

PDF reader & editor desktop untuk Windows: buka banyak dokumen sekaligus (multi-tab), edit teks langsung di atas kertas, anotasi, OCR halaman scan, isi & buat formulir, kelola halaman/gambar, ekspor Word (`.docx`), kunci password AES-256, serta tanda tangan digital PAdES & verifikasinya — tanpa langganan.

Frontend desktop dibangun dengan **Rust + egui/eframe**. Mesin dokumen tetap **Python + PyMuPDF + pyHanko**, berjalan dalam proses terpisah. PySide6 dipakai oleh layanan cetak/gambar, bukan sebagai window editor.

![ikon](assets/app.ico)

## Download rilis stabil (Windows 64-bit)

- **Installer Wizard (.exe) — Direkomendasikan:**
  [**Download PDFStudio-Setup-1.2.exe**](https://github.com/glenbayu/PDFStudio/releases/latest/download/PDFStudio-Setup-1.2.exe)
- **Semua versi & paket portable (.zip):**
  [Halaman GitHub Releases](https://github.com/glenbayu/PDFStudio/releases/latest)

> Klik dua kali **`PDFStudio-Setup-1.2.exe`** untuk menjalankan wizard instalasi Windows (tanpa perlu hak Admin, mendukung shortcut Desktop/Start Menu dan integrasi *Open with* / *Default Apps* untuk file `.pdf`).
> Jika Windows SmartScreen menampilkan peringatan karena `.exe` belum ditandatangani sertifikat komersial, klik **More info → Run anyway**.

Source saat ini memakai frontend native hybrid **2.0.1**. Tautan download di atas tetap menunjuk rilis stabil **1.2** sampai paket baru diterbitkan.

## Fitur

| Kategori | Fitur |
|---|---|
| Workspace & Desktop | Multi-tab (`Ctrl+W` untuk menutup tab), single-instance IPC (buka PDF dari Explorer langsung di tab baru), asosiasi file `.pdf`, panel yang bisa diubah ukuran/sisinya, layar awal dengan Dokumen Terbaru, pantau perubahan file eksternal (*reload banner*) |
| Melihat | Gulir kontinu, satu halaman, **dua halaman berdampingan (Two-Page)**, filter baca **Normal / Mode Malam / Sepia**, hyperlink internal & eksternal dengan konfirmasi keamanan, zoom (`Ctrl+scroll`), fit width, thumbnail halaman, tema gelap/terang |
| Anotasi | Sorot, garis bawah, coret, squiggly, catatan tempel, tinta bebas, kotak, elips, garis, panah, callout, stempel teks, gambar |
| Kelola anotasi | Pilih dengan klik, pindahkan dengan drag, ubah ukuran lewat 8 handle, ubah warna/isi/opasitas, hapus (`Delete`), panel Komentar |
| Edit teks | Edit kata/baris/sel/paragraf dengan gaya campuran **tebal**/*miring*, `Ctrl+B`/`Ctrl+I`, `Enter` baris baru, `Ctrl+Enter` terapkan, `Esc` batal. Font dipertahankan per bagian; pengganti hanya lewat pilihan eksplisit. Preview PDF tidak mengubah dokumen |
| Cari & ganti | Hasil pencarian dengan konteks per halaman, **Case-sensitive (`Aa`)**, **Whole-word (`Kata`)**, dan regex. Replace All mempertahankan font per bagian; jika satu target gagal, seluruh perubahan dibatalkan |
| Tanda tangan | Pustaka tanda tangan tersimpan persisten (`%LOCALAPPDATA%\PDFStudio\signatures`), gambar di layar / impor PNG |
| TTD digital | Tanda tangan PAdES multi-penanda tangan dengan sertifikat `.pfx`/`.p12` (bisa buat self-signed), **banner & dialog Verifikasi Tanda Tangan** (cek integritas & deteksi tamper) |
| Formulir | Isi field AcroForm (teks, checkbox, radio, dropdown) & **Pembuat Field Formulir** baru di halaman |
| Halaman & Gambar | Putar, **Potong Margin / Auto-Crop**, hapus, sisip halaman kosong, pindah urutan, duplikat, sisip halaman dari PDF lain, ambil/pisah, gabung PDF, **Buat PDF dari Gambar**, ganti/ekstrak/hapus gambar tertanam |
| Tata letak dokumen | Watermark teks (tetap bisa diseleksi), nomor halaman, header & footer dengan placeholder `{page}`/`{total}`/`{title}`/`{date}` |
| Navigasi dokumen | Outline/bookmark (buat dari daftar halaman), panel outline, tautan halaman, lampiran (embed & ekstrak file dengan sanitasi nama) |
| Produktivitas | Command palette (`Ctrl+K`), proses banyak file sekaligus (batch), bandingkan teks dua PDF, sanitasi metadata/JavaScript/lampiran; pekerjaan mesin dokumen tidak memblokir proses UI |
| Ekspor & Berkas | Simpan / Simpan Sebagai (atomic lintas drive/NAS), kompres, **Ekspor ke Word (`.docx`)**, **Ekspor ke Teks (`.txt`)**, ekspor PNG, properti dokumen, cetak (rentang halaman & batas 300 DPI) |
| Keamanan | Proteksi password AES-256 + izin cetak/salin/ubah, hapus password, OCR in-memory tanpa skrip `%TEMP%`, stdio privat untuk backend dan token acak untuk single-instance IPC, konfirmasi tautan eksternal |
| Pemulihan | Autosave snapshot berkala + dialog pulihkan otomatis kalau aplikasi mati mendadak |
| Scan | OCR halaman hasil scan (bawaan Windows 10/11 atau Tesseract) menambah layer teks agar bisa dicari, diseleksi, dan disalin; bukan mengubah piksel teks pada gambar |
| Lain | Undo/redo (20 langkah), drag & drop banyak PDF / gambar, redaksi permanen, flatten anotasi, hapus latar stabilo / shadow abu-abu |

## Cara pakai (versi terinstal)

1. Unduh **`PDFStudio-Setup-1.2.exe`** dari [GitHub Releases](https://github.com/glenbayu/PDFStudio/releases/latest)
2. Klik dua kali **`PDFStudio-Setup-1.2.exe`** dan ikuti wizard instalasi
3. Aplikasi terpasang di `%LOCALAPPDATA%\Programs\PDFStudio` (tanpa butuh hak Admin), shortcut dibuat di Desktop + Start Menu, dan terdaftar di *Open with* / *Default Apps* untuk file `.pdf`.
4. Uninstall lewat *Settings → Apps → PDF Studio*.

Alternatif paket zip portable: ekstrak `PDFStudio-Setup-1.2.zip` lalu jalankan `PDFStudio\PDFStudio.exe` atau `Install PDF Studio.cmd`.

## Cara pakai (portable)

Jalankan langsung `dist\PDFStudio\PDFStudio.exe` — tidak perlu instalasi.

## Edit teks langsung di halaman

1. Klik **Edit a PDF** di All tools atau pilih tab **Edit**.
2. **Klik teks yang mau diubah** untuk membuka editor baris/field. Klik kanan pada halaman untuk memilih **Edit word**, **Edit line**, **Edit cell**, atau **Edit paragraph**.
3. **Enter** membuat baris baru, **Ctrl+Enter** menerapkan perubahan, dan **Esc** membatalkan draft.
4. Nama/status font asli dapat dilihat pada **PDF font / run details**. **Preview PDF** memperlihatkan hasil dengan font PDF sebenarnya tanpa mengubah dokumen.
5. Selesaikan draft dengan **Apply text** atau **Cancel** sebelum pindah tab, menjalankan alat lain, atau menutup dokumen.

Font, ukuran, warna, dan gaya dipertahankan per bagian teks. Bila font/glyph asli tidak dapat dipakai, pilih font pengganti secara eksplisit; aplikasi tidak menggantinya diam-diam. Edit yang meluber, bertabrakan dengan teks tetangga, atau melewati batas tabel ditolak tanpa mengubah dokumen.

## Shortcut

| Tombol | Aksi |
|---|---|
| Ctrl+O / Ctrl+N | Buka / buat PDF baru |
| Ctrl+S / Ctrl+Shift+S | Simpan / Simpan Sebagai |
| Ctrl+Z / Ctrl+Y / Ctrl+Shift+Z | Undo / Redo |
| Ctrl+F | Cari dalam dokumen |
| Ctrl+K | Cari alat dan perintah |
| Ctrl+, | Preferences |
| Ctrl+P | Cetak |
| Ctrl+0 | Fit width |
| Ctrl+scroll | Zoom dokumen |
| PgUp / PgDn, Left / Right, Home / End | Navigasi halaman |
| V / H | Seleksi / geser halaman |
| Ctrl+C | Salin teks terpilih |
| Delete | Hapus kata terpilih, atau anotasi terpilih |
| F1 | Daftar shortcut aktif |
| Enter / Ctrl+Enter | Baris baru / terapkan draft editor |
| Esc | Batalkan gesture / tutup editor teks |

## Tips UI native

- **All tools** menampilkan tugas utama seperti Export a PDF, Fill & Sign, Organize pages, dan Scan & OCR. **View more**, kolom pencarian, serta `Ctrl+K` membuka seluruh alat.
- **Quick tools** dapat dipindahkan. Tambah atau urutkan alat favorit lewat **Preferences → Quick tools**; tema, skala, panel, autosave, dan tampilan dokumen juga diatur di Preferences.
- **Pindah/ubah anotasi**: pakai alat seleksi (`V`), klik anotasi, lalu drag badan atau salah satu dari delapan handle. Panel Comments menyediakan daftar komentar lintas halaman.
- **Seleksi kata**: pakai `V`, drag dari kata awal ke kata akhir, atau `Ctrl+klik` untuk menambah/mengurangi kata terpisah. `Ctrl+C` menyalin sesuai urutan baca; `Delete` menghapus hanya kata yang dipilih dan dapat dibatalkan lewat satu Undo.
- **Scan & paste data** membuka panel Transfer: scan halaman sumber, periksa/koreksi data dan peringatan OCR, pilih halaman tujuan, lalu susun preview manual atau cocokkan template. Tidak ada data ditulis sebelum **Apply**; field kosong/tidak cocok tidak diisi dengan tebakan. Perubahan sumber/tujuan membatalkan preview yang sudah kedaluwarsa.
- **Combine files** dapat dipakai tanpa membuka dokumen dahulu. Pilih PDF sumber, atur urutan pada daftar path, lalu pilih berkas keluaran; sumber tidak diubah.
- **Watermark**, nomor halaman, dan header/footer ditulis sebagai teks asli yang ikut tersimpan. Header/footer mendukung `{page}`, `{total}`, `{title}`, `{date}`.
- **Autosave** menyimpan snapshot semua tab yang berubah. Interval diatur lewat Preferences; pemulihan ditawarkan saat aplikasi dibuka kembali.
- **OCR scan**: pilih **Scan & OCR** untuk menambahkan layer pencarian/salin atau gunakan **Scan & paste data** untuk ekstraksi ke dokumen lain. OCR memakai Tesseract bila tersedia, atau OCR bawaan Windows 10/11. Layer OCR tidak mengubah tulisan pada gambar; gunakan **Redact** untuk menghapus konten gambar.
- **Stabilo yang menempel di halaman**: jika blok kuning tetap ada setelah anotasi dihapus, cari **Remove Highlight Bands** lewat `Ctrl+K`; alat ini membersihkan latar stabilo yang sudah menjadi isi halaman.


## Build dari source

```powershell
# butuh Python 3.12 64-bit, Rust >=1.95, Microsoft C++ Build Tools, dan Inno Setup 6
powershell -ExecutionPolicy Bypass -File build.ps1
```

Hasil:
- `dist\PDFStudio-Setup-2.0.1.exe` (Setup Wizard Windows native via Inno Setup 6)
- `dist\PDFStudio\PDFStudio.exe` (frontend Rust + backend Python yang sudah dibundel)
- `dist\PDFStudio-Setup-2.0.1.zip` (paket zip; tidak membutuhkan Python/Rust pada PC pengguna)

Menjalankan source untuk pengembangan:

```powershell
py -3.12 -m venv .venv
.\.venv\Scripts\python.exe -m pip install -r requirements.txt
.\run-native.ps1 sample\demo.pdf
```

Setelah frontend dibuild, `.\.venv\Scripts\python.exe app.py [file.pdf]` juga membukanya. `build.ps1 -SkipInstaller` membuat paket portable tanpa Inno Setup.

## Struktur project

```
native/src/            frontend Rust: window, panel, kanvas, preferences, dialog
native/src/bridge.rs   koneksi privat ke proses Python (stdin/stdout)
native/src/main.rs     startup Windows, single-instance, self-test
backend.py            entry point proses mesin dokumen
core/native_backend.py session dokumen, operasi, rendering dan kontrak IPC
core/pdfdoc.py        mesin PDF (PyMuPDF): anotasi, teks, halaman, tanda tangan
core/transfer.py      scan, pemetaan header/tabel dan tempel data ke template
core/exporter.py      ekspor Word dan teks
core/recovery.py      autosave dan pemulihan dokumen
tests/                kontrak mesin, IPC, UI native dan regresi fitur
packaging/            bundle backend Python
installer/            skrip install/uninstall Windows
```

## Tes

```powershell
.\.venv\Scripts\python.exe tests\test_core.py
.\.venv\Scripts\python.exe tests\test_ui.py
.\.venv\Scripts\python.exe tests\test_interactions.py
.\.venv\Scripts\python.exe tests\test_desktop_standards.py
.\.venv\Scripts\python.exe tests\test_security.py
.\.venv\Scripts\python.exe tests\test_transfer.py
.\.venv\Scripts\python.exe tests\test_native_backend.py
.\.venv\Scripts\python.exe tests\test_text_editing.py
```

## Batasan yang perlu diketahui

- **Edit teks** bukan typesetting ulang seluruh dokumen. Target dibuat dari karakter terpilih, bukan penghapusan kotak paragraf secara umum. Teks dengan arah/rotasi yang tidak didukung atau geometri ambigu ditolak; font yang tidak tersedia membutuhkan pilihan pengganti eksplisit. Preview PDF dan Apply memakai validasi font, batas, dan konten tetangga yang sama.
- PDF hasil scan (gambar) tidak punya metadata font visual asli. **Scan & OCR** menambah layer teks yang bisa dicari/diseleksi; hasil pengenalan tetap perlu diperiksa. Font layer OCR bukan font visual gambar. Edit/Delete layer tak terlihat ditolak agar tidak memberi kesan piksel gambar sudah berubah; gunakan **Redact** untuk menghapus konten gambar.
- Tanda tangan visual = gambar yang ditempel (bukan kriptografis). Untuk validasi
  kriptografis pakai **TTD Digital** dengan sertifikat.
- Sertifikat self-signed hanya untuk uji coba; tanda tangan tersertifikasi legal butuh
  sertifikat dari PSrE (mis. Peruri, Privy, dsb.).
- PDF dengan DRM/IRM atau password owner yang tidak diketahui tidak bisa dibuka/diubah.

## Lisensi & catatan hukum

- Kode aplikasi ini: bebas kamu pakai dan modifikasi untuk keperluan pribadi.
- **PyMuPDF** berlisensi **AGPL-3.0** (atau lisensi komersial Artifex). Jika kamu
  mendistribusikan aplikasi ini ke publik, kamu wajib merilis source-nya di bawah AGPL
  atau membeli lisensi komersial PyMuPDF.
- **PySide6/Qt** berlisensi LGPL-3.0; **pyHanko** MIT; **cryptography** Apache-2.0/BSD.
- Frontend **egui/eframe** berlisensi MIT atau Apache-2.0. Desain UI diadaptasi dari [PDFCraft](https://github.com/storytold/pdfcraft), tanpa merek/logo ArtCraft. Font Inter/JetBrains Mono berlisensi OFL-1.1 dan ikon Lucide ISC/MIT; teks lisensi disertakan di `native/assets/`.
- Teks lisensi AGPL lengkap ada di `LICENSE`; daftar komponen pihak ketiga ada di
  `THIRD-PARTY.md`.
- Gunakan hanya pada dokumen yang kamu berhak modifikasi. Aplikasi ini tidak membobol
  proteksi lisensi perangkat lunak lain dan bukan salinan Adobe Acrobat.
