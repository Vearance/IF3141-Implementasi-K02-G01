# Manifest Screenshot Milestone 5

Tangkapan layar dihasilkan dari sistem berjalan (Odoo 17, modul `gumijus_prediction` 17.0.1.3.0, database `odoo_app` hasil `scripts/seed_demo_data.py`), ukuran kanvas 2048×1280 px agar konsisten dengan screenshot yang sudah ada di dokumen.

## Pemetaan ke slot dokumen `IF3141 - Milestone 5 - K02 - G01.docx`

### I.1 Fitur (BAB I)

| Slot di dokumen | Akun login | Berkas |
|---|---|---|
| F-02 Manajemen Data Bahan Baku — "Gambar 1.2 Halaman Manajemen Data Bahan Baku" | `pjo` | `S-01-daftar-bahan-baku.png` |
| F-03 Manajemen Resep (BoM) — "Gambar 1.3 Halaman Manajemen Resep" | `pjo` | `S-03-daftar-bom.png` |
| F-04 Penerimaan Bahan Baku — "Gambar 1.4 Halaman Pencatatan Penerimaan Bahan Baku" | `pjo` | `S-05-form-receipt.png` (Receipt TBI/IN/00003 status Done) |
| F-07 Impor — "Gambar 1.5 Formulir Impor Berkas Data" | `pjo` | `S-08-form-impor-valid.png` (Impor Penjualan November 2026, status Valid) |
| F-07 Impor — "Gambar 1.6 Hasil Validasi Berkas yang Ditolak beserta Pesan Galat" | `pjo` | `S-08b-impor-ditolak.png` (stok_bom_minggu45.csv, kolom & nomor baris tercantum) |
| F-08 Pengolahan Dataset — "Gambar 1.7 Pratinjau Dataset Terstruktur" | `pjo` | `S-09-pratinjau-dataset.png` |
| F-09 Prediksi — "Gambar 1.9 Formulir Jalankan Prediksi" | `pjo` | `S-10-form-prediksi.png` (Run November 2026 – Tubagus Ismail, status Selesai) |
| F-10 Dashboard — "Gambar 1.10 Halaman Dashboard" | `cofounder` | `S-12-dashboard.png` (filter default) **atau** `S-12b-dashboard-filter-mangga.png` (filter Bahan = Mangga Harum Manis; grafik tren & kartu terisi — disarankan untuk I.1) |
| F-11 Evaluasi — "Gambar 1.11 Halaman Laporan Evaluasi Akurasi" | `pjo` | `S-13-evaluasi.png` (WAPE 18,4–27,6%; Gegerkalong merah Perlu Pelatihan Ulang) |
| F-12 Pelatihan — "Gambar 1.12 Hasil Pelatihan Ulang dan Evaluasi Model" | `pengembang` | `S-14-form-pelatihan.png` (v1.4.0 Selesai; WAPE uji 17,8–24,6% seluruh cabang OK) |

### I.2 Cara Penggunaan

| Slot di dokumen | Berkas |
|---|---|
| F-02 "Gambar 1.5 Langkah Penggunaan Manajemen Data Bahan Baku" | `S-02-form-bahan-baku.png` (form Mangga Harum Manis: kategori, harga pokok, batas harga, masa simpan) |
| F-03 "Gambar 1.5 Langkah Penggunaan Manajemen Resep" | `S-04-form-bom.png` (BoM Jus Mangga, komposisi per porsi) |
| F-04 (slot belum bernomor — perlu gambar) | `S-05-form-receipt.png` |
| F-07 "Gambar 1.11 Langkah Impor dan Validasi" | `S-08-form-impor-valid.png` |
| F-07 "Gambar 1.12 Status Berkas Valid dan Berkas Ditolak" | `S-08b-impor-ditolak.png` |
| F-08 "Gambar 1.13 Langkah Memeriksa Pratinjau Dataset" | `S-09-pratinjau-dataset.png` |
| F-09 "Gambar 1.14 Langkah Penggunaan Prediksi dan Rekomendasi" | `S-11-rekomendasi.png` (tabel rekomendasi per tanggal/cabang/bahan) |
| F-10 "Gambar 1.15 Langkah Penggunaan Dashboard" | `S-12b-dashboard-filter-mangga.png` (menunjukkan hasil filter) |
| F-11 "Gambar 1.16 Langkah Penggunaan Evaluasi Akurasi" | `S-13-evaluasi.png` + `S-13b-evaluasi-grafik.png` (grafik deviasi variance per cabang) |
| F-12 "Gambar 1.17 Langkah Penggunaan Pelatihan Ulang" | `S-14-form-pelatihan.png` |

### Tabel 1.3 Hasil Implementasi (kolom "Hasil Layar" yang kosong)

| Layar | Berkas |
|---|---|
| S-01 | `S-01-daftar-bahan-baku.png` |
| S-02 | `S-02-form-bahan-baku.png` |
| S-03 | `S-03-daftar-bom.png` |
| S-04 | `S-04-form-bom.png` |
| S-05 | `S-05-form-receipt.png` |
| S-08 | `S-08-form-impor-valid.png` atau `S-08b-impor-ditolak.png` |
| S-09 | `S-09-pratinjau-dataset.png` |
| S-10 | `S-10-form-prediksi.png` |
| S-11 | `S-11-rekomendasi.png` |
| S-12 | `S-12b-dashboard-filter-mangga.png` |
| S-13 | `S-13-evaluasi.png` (grafik: `S-13b-evaluasi-grafik.png`) |
| S-14 | `S-14-form-pelatihan.png` |

## Catatan lingkungan / sisa pekerjaan

1. **Run prediksi "legacy":** record prediksi hasil seed menampilkan banner "Riwayat legacy tanpa snapshot…"; tabel *Prediksi Penjualan Harian* hanya muncul pada run terverifikasi yang membutuhkan **paket model aktif**. Paket model belum ada di DB ini karena *Cakupan Wajib* pelatihan "belum dikonfigurasi oleh admin" — perlu konfigurasi roster admin (cabang × menu × bahan) sebelum F-12 bisa dijalankan penuh, lalu F-09 menghasilkan run terverifikasi. Kalau tim ingin screenshot tanpa banner kuning, konfigurasi cakupan lebih dulu lalu jalankan pelatihan & prediksi via UI dan ambil ulang `S-10`/`S-14`.
2. **Dashboard menampilkan "Belum Ada Model Aktif"** — konsekuensi poin 1; konsisten dengan status data, tetapi akan berubah setelah versi model diaktifkan.
3. Screenshot memakai UI berbahasa Inggris (sama dengan screenshot yang sudah ada di dokumen, mis. placeholder "Search..."), resolusi 2048×1280.
4. Di luar screenshot, dokumen masih menyisakan: tanggal cover `«<XX> <Bulan> 2026»`, halaman template "Hapus halaman ini…", nomor Gambar dobel (mis. dua "Gambar 1.4"/"1.5", "Gambar 1.1" logo vs login), Daftar Gambar/Isi/Tabel kedaluwarsa, dan caption F-04 I.2 yang belum ada nomornya. Perbarui penomoran + regenerate TOC di Google Docs setelah gambar dimasukkan.
