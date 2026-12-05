# Sistem Informasi Gumijus — Kelompok G01, Kelas K02

**Sistem Pengelolaan Persediaan dan Prediksi Kebutuhan Bahan Baku**

| Informasi | Keterangan |
|---|---|
| Nama Sistem | Sistem Pengelolaan Persediaan dan Prediksi Kebutuhan Bahan Baku Gumijus |
| Perusahaan | **Gumijus** — usaha minuman jus buah segar dengan empat cabang (Tubagus Ismail, Sukajadi, Buah Batu, Gegerkalong) |
| Nomor Kelas | K02 |
| Nomor Kelompok | G01 |
| Platform | Odoo 17 (Inventory & Manufacturing) + modul custom `gumijus_prediction` |
| Dosen Pengampu | Dr. Lenny Putri Yulianti, S.T., M.T. |

## Anggota Kelompok

| NIM | Nama |
|---|---|
| 13524047 | Muhammad Jordan Ferimeison |
| 13524053 | Muhammad Haris Putra S |
| 13524101 | Philipp Hamara |
| 13524122 | Nathaniel Christian |
| 13524146 | Leonardus Brain Fatolosja |

## Opsi Aturan Pengembangan Odoo

Sesuai tutorial Odoo IF3141, setiap kelompok memilih salah satu dari tiga opsi aturan pengembangan:

| Opsi | Keterangan | Dipakai? |
|---|---|---|
| Pre-Installed Module | Hanya memakai modul bawaan Odoo | Sebagian* |
| Modify Custom Add-Ons | Memodifikasi add-on yang sudah ada | Tidak |
| **Custom Add-Ons from Scratch** | Membangun modul custom sendiri dari nol | **Ya ✅** |

Kelompok G01 K02 mengembangkan **satu modul custom dari nol**, yaitu [`custom_addons/gumijus_prediction`](custom_addons/gumijus_prediction) — mencakup model, view, keamanan peran, wizard impor, layanan prediksi/evaluasi, dashboard, pengujian, dan migrasi. Modul standar Odoo (*Inventory* dan *Manufacturing*) tetap digunakan sebagai fondasi pencatatan persediaan dan BoM sesuai kebutuhan fungsional, dan modul custom ini memperluasnya (penandaan `*` pada tabel di atas merujuk pada pemanfaatan modul standar tersebut sebagai basis, bukan sebagai satu-satunya pendekatan).

## Deskripsi Sistem

Sistem Informasi Gumijus dikembangkan untuk membantu pengelolaan persediaan bahan baku dan perencanaan pengadaan pada empat cabang usaha jus Gumijus. Pada sisi operasional, sistem menggunakan platform Odoo dengan modul *Inventory* dan *Manufacturing* sebagai dasar pencatatan produk bahan baku, penerimaan barang dari pemasok, serta *Bill of Materials* (BoM) tiap menu. Di atas fondasi tersebut, modul custom **Gumijus Prediction and Operations** menambahkan pengelolaan data bahan baku dan resep, pencatatan pemakaian harian dan *closing* stok per cabang, rekapitulasi stok dengan ekspor CSV/XLSX, serta pembatasan akses berdasarkan empat peran: Co-founder (JB-01), Penanggung Jawab Operasional (JB-02), Staf Cabang (JB-04), dan Pengembang Model Prediksi (JB-05). Staf Cabang hanya dapat melihat dan mengelola data stok cabangnya sendiri melalui *record rule*.

Pada sisi analitik, sistem menyediakan alur impor dan validasi berkas data penjualan historis, prakiraan cuaca, stok, dan BoM (format .xlsx/.csv) untuk membentuk dataset terstruktur yang siap diolah. Model regresi memprediksi penjualan harian tiap menu, mengonversinya menjadi estimasi kebutuhan bahan baku berdasarkan BoM, dan membandingkannya dengan stok aktual sehingga menghasilkan rekomendasi pengadaan per cabang yang tidak pernah bernilai negatif. Hasilnya disajikan melalui dashboard visualisasi tren kebutuhan, indikator cuaca, dan status pasokan, dilengkapi laporan evaluasi akurasi (metrik WAPE dengan ambang 25% per cabang) serta prosedur pelatihan ulang model (pembagian kronologis 80/20). Seluruh keluaran prediksi berfungsi sebagai **pendukung keputusan**; keputusan pengadaan akhir tetap berada di tangan Penanggung Jawab Operasional.

## Prasyarat

- Docker Desktop dan Docker Compose
- Git
- Peramban web modern
- Salinan berkas `.env.example` sebagai `.env`

Python lokal tidak diperlukan untuk menjalankan Odoo. Seluruh layanan aplikasi berjalan melalui Docker Compose.

## Cara Menjalankan Sistem

Jalankan langkah-langkah berikut dari direktori utama repository. Setiap langkah disertai tangkapan layar hasil yang diharapkan.

### 1. Siapkan konfigurasi

Salin `.env.example` menjadi `.env`, lalu isi `POSTGRES_PASSWORD` dengan kata sandi lokal yang kuat.

- Windows PowerShell: `Copy-Item .env.example .env`
- Linux/macOS: `cp .env.example .env`

**Hasil yang diharapkan:** berkas `.env` tersedia dan berisi konfigurasi database lokal. Jangan unggah `.env` ke repository.

![Berkas .env tersedia (sensor nilai rahasia)](docs/screenshots/01-env-ready.png)

### 2. Jalankan layanan

```bash
docker compose up -d
docker compose ps
```

**Hasil yang diharapkan:** container `db` dan `web` aktif; database berstatus `healthy`.

![docker compose ps dengan layanan aktif](docs/screenshots/02-containers-running.png)

### 3. Masuk ke Odoo

Buka <http://localhost:8069>. Pada database baru, gunakan `admin` / `admin`.

**Hasil yang diharapkan:** halaman Odoo terbuka dan pengguna dapat masuk. Ganti kata sandi admin untuk penggunaan lokal selain demo.

![Halaman awal Odoo setelah berhasil masuk](docs/screenshots/03-odoo-login.png)

### 4. Pasang modul Gumijus

```bash
docker compose run --rm web odoo -d odoo_app -i gumijus_prediction --stop-after-init
docker compose restart web
```

**Hasil yang diharapkan:** modul **Gumijus Prediction and Operations** terpasang dan menu Gumijus tersedia setelah memuat ulang Odoo.

![Menu Gumijus terlihat di Odoo](docs/screenshots/04-gumijus-installed.png)

### 5. Muat data dan akun demo

Seed harus dijalankan **setelah modul Gumijus terpasang**. Seed mengatur ulang kata sandi admin lokal menjadi `admin`, membuat data contoh (empat cabang, produk, BoM, dataset uji, dan impor yang ditolak), serta akun demo dengan kata sandi `gumijus123`. Gunakan hanya pada database development/demo.

Di Git Bash atau WSL:

```bash
docker compose run --rm -T web odoo shell -d odoo_app < scripts/seed_demo_data.py
```

Di Windows PowerShell, perintah berikut menghapus karakter BOM awal bila ada sebelum mengirim isi skrip ke Odoo shell:

```powershell
$seed = [System.IO.File]::ReadAllText((Resolve-Path 'scripts/seed_demo_data.py')).TrimStart([char]0xFEFF)
$seed | docker compose run --rm -T web odoo shell -d odoo_app
```

**Hasil yang diharapkan:** terminal menampilkan `SEED DONE`. Data contoh, cabang, serta akun demo tersedia untuk dicoba.

![Keluaran seed yang menunjukkan SEED DONE](docs/screenshots/05-demo-seeded.png)

> **Peringatan:** seed mengisi atau memperbarui data demo pada database `odoo_app`, menetapkan ulang kata sandi admin, dan menggunakan kata sandi bersama untuk akun demo. Jangan jalankan pada database produksi atau database yang berisi data penting tanpa backup.

### 6. Uji akun peran

Keluar dari akun admin, lalu masuk dengan kredensial pada bagian [Kredensial Tiap Peran](#kredensial-tiap-peran). Ulangi untuk tiap peran yang diuji.

**Hasil yang diharapkan:** menu dan operasi Gumijus tersedia sesuai peran; Staf Cabang hanya melihat catatan stok untuk cabang tugasnya.

![Contoh tampilan setelah login dengan akun demo](docs/screenshots/06-role-access.png)

## Kredensial Tiap Peran

Seluruh langkah di atas juga merangkum cara menjalankan sistem untuk keperluan pengujian oleh Asisten Praktikum. Kredensial berikut dibuat oleh `scripts/seed_demo_data.py`. Kata sandi **seluruh akun demo Gumijus adalah `gumijus123`**.

| Peran | Login | Kata Sandi | Cabang / Cakupan |
|---|---|---|---|
| Administrator (instalasi) | `admin` | `admin` | Seluruh sistem (reset oleh seed) |
| Co-founder (`JB-01`) | `cofounder` | `gumijus123` | Pemantauan seluruh cabang; dashboard & evaluasi |
| Penanggung Jawab Operasional (`JB-02`) | `pjo` | `gumijus123` | Operasional seluruh cabang; bahan baku, BoM, prediksi, rekomendasi, dashboard |
| Staf Cabang (`JB-04`) | `staf_tubagus` | `gumijus123` | Hanya cabang Tubagus Ismail (`TBI`) |
| Staf Cabang (`JB-04`) | `staf_sukajadi` | `gumijus123` | Hanya cabang Sukajadi (`SKJ`) |
| Staf Cabang (`JB-04`) | `staf_buahbatu` | `gumijus123` | Hanya cabang Buah Batu (`BBT`) |
| Staf Cabang (`JB-04`) | `staf_gegerkalong` | `gumijus123` | Hanya cabang Gegerkalong (`GKL`) |
| Pengembang Model Prediksi (`JB-05`) | `pengembang` | `gumijus123` | Dataset, impor, evaluasi, dan pelatihan ulang model |

Kredensial tersebut hanya untuk demonstrasi lokal dan harus diganti atau dihapus sebelum deployment.

## Fitur dan Cakupan

- **Autentikasi & Pembatasan Akses Peran/Cabang (F-01, F-05, F-06):** empat peran dengan *group*, ACL, dan *record rule*; Staf Cabang terisolasi pada cabangnya.
- **Manajemen Data Bahan Baku (F-02):** pengelolaan master produk bahan baku (termasuk masa simpan dan batas harga) melalui Odoo, dengan validasi nilai non-negatif.
- **Manajemen Resep/BoM (F-03):** pengelolaan komposisi bahan dan kuantitas per porsi menu melalui *Manufacturing*, dengan validasi nilai non-negatif.
- **Pencatatan Penerimaan Bahan Baku (F-04):** Receipt Odoo yang tervalidasi menyinkronkan jumlah penerimaan ke catatan stok harian Gumijus; receipt yang sama tidak dihitung dua kali, dan penerimaan untuk catatan yang sudah *Closing* ditolak.
- **Pemakaian Harian dan Closing (F-05):** penghitungan otomatis sisa stok, validasi kuantitas, pencegahan catatan duplikat, dan penguncian catatan setelah *closing*.
- **Rekapitulasi Stok per Cabang dan Ekspor (F-06):** agregat masuk/pakai/sisa per cabang dan bahan baku, ekspor CSV/XLSX sesuai hak akses cabang.
- **Impor dan Pengolahan Dataset (F-07, F-08):** validasi kolom wajib dan penolakan nilai negatif dengan pesan galat per kolom/baris, pembersihan, dan penggabungan data penjualan–cuaca–stok–BoM menjadi dataset terstruktur.
- **Prediksi & Rekomendasi Pengadaan (F-09):** eksekusi model regresi per periode/cabang, konversi BoM ke kebutuhan bahan baku, dan rekomendasi pengadaan dengan batas bawah nol yang dapat diekspor.
- **Dashboard & Evaluasi Akurasi (F-10, F-11):** visualisasi tren kebutuhan, indikator cuaca, status stok dan kesiapan model; laporan *variance* dan WAPE per cabang terhadap ambang 25% dengan indikator status model.
- **Pelatihan Ulang & Versi Model (F-12):** retrain dengan pembagian kronologis tetap 80/20, penilaian WAPE data uji per cabang, dan penyimpanan versi model tanpa perubahan kode.

## Perintah Pengembangan

| Keperluan | Perintah |
|---|---|
| Menjalankan layanan | `docker compose up -d` |
| Melihat log Odoo | `docker compose logs -f web` |
| Menghentikan layanan tanpa menghapus data | `docker compose down` |
| Menghapus layanan beserta seluruh volume/data | `docker compose down -v` |
| Memuat ulang layanan setelah perubahan Python | `docker compose restart web` |
| Upgrade modul | `docker compose run --rm web odoo -d odoo_app -u gumijus_prediction --stop-after-init` |
| Menjalankan test modul pada database test | `docker compose run --rm web odoo -d odoo_test -i gumijus_prediction --test-enable --test-tags /gumijus_prediction --stop-after-init --without-demo=all` |

Perubahan model/field membutuhkan **upgrade modul**. Perintah `docker compose down -v` menghapus database dan seluruh data lokal.

## Kesimpulan dan Saran

Sistem Informasi Gumijus berhasil mengimplementasikan kebutuhan fungsional FR-01 sampai FR-05 pada dokumen SRS melalui satu modul custom Odoo (*Custom Add-Ons from Scratch*) yang dilengkapi pemanfaatan modul standar *Inventory* dan *Manufacturing*. Pembagian peran dan isolasi data antar cabang telah diterapkan melalui *security group*, ACL, dan *record rule*, disertai 51 pengujian otomatis pada modul serta skrip seed untuk memudahkan demonstrasi dan pengujian.

Saran pengembangan berikutnya mencakup pengujian alur operasional bersama pengguna tiap peran sesuai jadwal *closing* harian, kalibrasi parameter model dengan data produksi (bukan data sintetis) setelah akurasi WAPE per cabang stabil di bawah 25%, penambahan dokumentasi *user manual* singkat, serta penggantian kredensial demo dan pencadangan berkala sebelum sistem digunakan pada lingkungan produksi.

## Catatan Tangkapan Layar

Gambar pada bagian ini tersimpan di `docs/screenshots/` dan diambil dari sistem yang dijalankan secara aktual (Odoo 17 + modul `gumijus_prediction`, database `odoo_app` hasil seed) pada lingkungan pengembangan Linux. Gambar langkah 1, 2, dan 5 dirender dari keluaran terminal asli (`cat .env` dengan kata sandi disensor, `docker compose ps`, dan keluaran seed `SEED DONE`); jika dijalankan di mesin lain, tangkapan ulang dari terminal masing-masing tetap dianjurkan. Tangkapan layar dokumentasi fitur per layar (S-01–S-14 untuk dokumen Milestone 5) tersedia terpisah di [`docs/screenshots-m5/`](docs/screenshots-m5/MANIFEST.md). Jangan menaruh `.env`, kata sandi pribadi, atau informasi sensitif pada gambar yang dibagikan.
