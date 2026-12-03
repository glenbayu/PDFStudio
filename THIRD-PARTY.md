# Komponen pihak ketiga

PDF Studio menggunakan frontend Rust dan proses mesin dokumen Python. Komponen utamanya:

| Komponen | Versi | Lisensi | Situs |
|---|---|---|---|
| Python | 3.12 | PSF License | https://www.python.org |
| PySide6 (Qt for Python) | 6.12 | LGPL-3.0 | https://www.qt.io/qt-for-python |
| PyMuPDF | 1.28 | AGPL-3.0 | https://pymupdf.readthedocs.io |
| pyHanko | 0.38 | MIT | https://pyhanko.readthedocs.io |
| cryptography | 50.x | Apache-2.0 / BSD-3-Clause | https://cryptography.io |
| fontTools | 4.69.1 | MIT | https://github.com/fonttools/fonttools |
| Tesseract OCR (opsional) | 5.x | Apache-2.0 | https://github.com/tesseract-ocr/tesseract |
| egui / eframe | 0.37 | MIT / Apache-2.0 | https://github.com/emilk/egui |
| Inter | berkas dari clone PDFCraft | OFL-1.1 | https://rsms.me/inter/ |
| JetBrains Mono | berkas dari clone PDFCraft | OFL-1.1 | https://www.jetbrains.com/lp/mono/ |
| Lucide Icons | berkas dari PDFCraft dan Lucide | ISC / MIT | https://lucide.dev/ |

## Referensi frontend dan aset

Tata letak serta pola interaksi frontend diadaptasi dari https://github.com/storytold/pdfcraft (MIT atau Apache-2.0), dengan identitas PDF Studio. Tidak ada logo atau aset merek ArtCraft yang disertakan. Teks lisensi referensi berada di `native/assets/licenses/`.

Font Inter dan JetBrains Mono disalin dari `assets/fonts/` pada clone tersebut; teks OFL masing-masing disertakan di `native/assets/fonts/`. Ikon SVG berasal dari `assets/icons/` PDFCraft dan [repositori resmi Lucide](https://github.com/lucide-icons/lucide); copyright Lucide Contributors dan Cole Bemis serta teks ISC/MIT berada di `native/assets/icons/LICENSE-lucide.txt`. Aset ini mempertahankan lisensi asalnya.

## Catatan AGPL

PyMuPDF dilisensikan di bawah GNU Affero General Public License v3.0
(AGPL-3.0). Karena PDF Studio memakai PyMuPDF, distribusi aplikasi ini juga
tunduk pada AGPL-3.0. Konsekuensinya:

- Kode sumber PDF Studio harus tersedia bagi siapa pun yang menerima binary.
- Jika PDF Studio dijalankan sebagai layanan jaringan, pengguna layanan juga
  berhak mendapatkan kode sumbernya.
- Salinan lisensi lengkap ada di berkas `LICENSE`.

Paket hasil `build.ps1` menyertakan arsip source aplikasi yang sesuai di samping executable.
