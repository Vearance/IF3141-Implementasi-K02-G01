#  Sistem Pengelolaan Persediaan dan Prediksi Kebutuhan Bahan Baku Gumijus — G01-K02

## Identitas Kelompok

| NIM | Nama |
|---|---|
| 13524047 | Muhammad Jordan Ferimeison |
| 13524053 | Muhammad Haris Putra S |
| 13524101 | Philipp Hamara |
| 13524122 | Nathaniel Christian |
| 13524146 | Leonardus Brain Fatolosja |

## Deskripsi Sistem

Sistem Informasi Gumijus dikembangkan untuk membantu pengelolaan persediaan bahan baku pada beberapa cabang. Sistem menggunakan Odoo 17 dengan modul Inventory dan Manufacturing sebagai dasar pengelolaan produk, penerimaan barang, serta *Bill of Materials* (BoM). Modul khusus Gumijus menambahkan pengelolaan data bahan baku dan resep, pencatatan pemakaian serta *closing* stok harian, dan rekapitulasi stok per cabang.

Sistem juga menyediakan alur impor dan validasi data penjualan, cuaca, stok, dan BoM untuk menyiapkan dataset prediksi. Hasil pengolahan dapat digunakan untuk menjalankan prediksi kebutuhan dan menghasilkan rekomendasi pengadaan, yang selanjutnya ditampilkan pada dashboard dan laporan evaluasi akurasi model. Data rekomendasi berfungsi sebagai pendukung keputusan; keputusan pengadaan tetap dilakukan oleh pihak operasional.

## Prasyarat

- Docker Desktop dan Docker Compose
- Git
- Peramban web modern
- Salinan berkas `.env.example` sebagai `.env`

Python lokal tidak diperlukan untuk menjalankan Odoo. Seluruh layanan aplikasi berjalan melalui Docker Compose.

## Cara Menjalankan Sistem

Jalankan langkah-langkah berikut dari direktori utama repository. Tabel mencantumkan hasil yang diharapkan dan nama berkas tangkapan layar untuk dokumentasi. Simpan tangkapan layar aktual ke `docs/screenshots/` dengan nama yang tercantum.

| Langkah | Perintah / tindakan | Hasil yang diharapkan | Berkas tangkapan layar |
|---|---|---|---|
| 1. Siapkan konfigurasi | Salin `.env.example` menjadi `.env`, lalu isi `POSTGRES_PASSWORD` dengan kata sandi lokal yang kuat. Windows PowerShell: `Copy-Item .env.example .env`. | Berkas `.env` tersedia dan berisi konfigurasi database lokal. Jangan unggah `.env` ke repository. | `docs/screenshots/01-env-ready.png` — konfigurasi tersedia; sensor nilai rahasia sebelum mengambil gambar. |
| 2. Jalankan layanan | `docker compose up -d` | Container `db` dan `web` aktif. Periksa dengan `docker compose ps`; database seharusnya berstatus `healthy`. | `docs/screenshots/02-containers-running.png` — keluaran `docker compose ps` dengan layanan aktif. |
| 3. Masuk ke Odoo | Buka <http://localhost:8069>. Pada database baru, gunakan `admin` / `admin`. | Halaman Odoo terbuka dan pengguna dapat masuk. Ganti kata sandi admin untuk penggunaan lokal selain demo. | `docs/screenshots/03-odoo-login.png` — halaman awal Odoo setelah berhasil masuk. |
| 4. Pasang modul Gumijus | Jalankan `docker compose run --rm web odoo -d odoo_app -i gumijus_prediction --stop-after-init`. Setelah proses selesai, jalankan `docker compose restart web`. | Modul **Gumijus Prediction and Operations** terpasang dan menu Gumijus tersedia setelah memuat ulang Odoo. | `docs/screenshots/04-gumijus-installed.png` — menu Gumijus terlihat di Odoo. |
| 5. Muat data dan akun demo | Gunakan salah satu perintah di bawah. | Terminal menampilkan `SEED DONE`. Data contoh, cabang, serta akun demo tersedia untuk dicoba. | `docs/screenshots/05-demo-seeded.png` — keluaran seed yang menunjukkan `SEED DONE`; jangan tampilkan data rahasia. |
| 6. Uji akun peran | Keluar dari akun admin, lalu masuk dengan kredensial pada bagian [Akun Demo](#akun-demo-untuk-pengujian-peran). Ulangi untuk tiap peran yang diuji. | Menu dan operasi Gumijus tersedia sesuai peran; Staf Cabang hanya melihat catatan stok untuk cabang tugasnya. | `docs/screenshots/06-role-access.png` — contoh tampilan setelah login dengan akun demo; ambil gambar terpisah bila mendokumentasikan tiap peran. |

### Memuat akun dan data demo

Seed harus dijalankan **setelah modul Gumijus terpasang**. Seed mengatur ulang kata sandi admin lokal menjadi `admin`, membuat data contoh, dan membuat akun demo dengan kata sandi `gumijus123`. Gunakan hanya pada database development/demo.

Di Git Bash atau WSL:

```bash
docker compose run --rm -T web odoo shell -d odoo_app < scripts/seed_demo_data.py
```

Di Windows PowerShell, perintah berikut menghapus karakter BOM awal bila ada sebelum mengirim isi skrip ke Odoo shell:

```powershell
$seed = [System.IO.File]::ReadAllText((Resolve-Path 'scripts/seed_demo_data.py')).TrimStart([char]0xFEFF)
$seed | docker compose run --rm -T web odoo shell -d odoo_app
```

> **Peringatan:** seed mengisi atau memperbarui data demo pada database `odoo_app`, menetapkan ulang kata sandi admin, dan menggunakan kata sandi bersama untuk akun demo. Jangan jalankan pada database produksi atau database yang berisi data penting tanpa backup.

## Akun Demo untuk Pengujian Peran

Kredensial berikut dibuat oleh `scripts/seed_demo_data.py`. Kata sandi seluruh akun demo Gumijus adalah **`gumijus123`**.

| Peran | Login | Cabang / cakupan |
|---|---|---|
| Co-founder (`JB-01`) | `cofounder` | Pemantauan seluruh cabang |
| Penanggung Jawab Operasional (`JB-02`) | `pjo` | Operasional seluruh cabang |
| Staf Cabang (`JB-04`) | `staf_tubagus` | Tubagus Ismail (`TBI`) |
| Staf Cabang (`JB-04`) | `staf_sukajadi` | Sukajadi (`SKJ`) |
| Staf Cabang (`JB-04`) | `staf_buahbatu` | Buah Batu (`BBT`) |
| Staf Cabang (`JB-04`) | `staf_gegerkalong` | Gegerkalong (`GKL`) |
| Pengembang Model Prediksi (`JB-05`) | `pengembang` | Dataset dan model |

Untuk database baru, akun administrator awal Odoo adalah `admin` / `admin`. Administrator digunakan untuk instalasi dan konfigurasi; untuk menguji pembatasan peran, masuk menggunakan akun demo di atas. Kredensial tersebut hanya untuk demonstrasi lokal dan harus diganti atau dihapus sebelum deployment.

## Fitur dan Cakupan

- **Manajemen Data Bahan Baku (F-02):** pengelolaan master produk bahan baku melalui Odoo.
- **Manajemen Resep (BoM) (F-03):** pengelolaan bahan dan kuantitas resep menu melalui Manufacturing.
- **Pencatatan Penerimaan Bahan Baku (F-04):** Receipt Inventory Odoo yang tervalidasi menyinkronkan jumlah penerimaan ke catatan stok harian Gumijus. Receipt yang sama tidak dihitung dua kali; penerimaan untuk catatan yang sudah *Closing* ditolak.
- **Pemakaian Harian dan Closing (F-05):** menghitung sisa stok, memvalidasi kuantitas, mencegah catatan duplikat, dan mengunci catatan setelah *closing*.
- **Rekapitulasi Stok per Cabang dan Ekspor (F-06):** menampilkan agregat stok per cabang/bahan serta menyediakan ekspor CSV dan XLSX.
- **Impor dan Pengolahan Dataset (F-07/F-08):** memvalidasi berkas penjualan, cuaca, stok, dan BoM, kemudian menyiapkan dataset terstruktur.
- **Prediksi, Rekomendasi, Dashboard, Evaluasi, dan Pelatihan Model (F-09–F-12):** menyediakan alur pendukung estimasi kebutuhan dan pemantauan model sesuai kemampuan modul.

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

Sistem Informasi Gumijus menggabungkan fitur standar Odoo untuk persediaan dan BoM dengan modul khusus untuk pencatatan stok harian, rekapitulasi, pengolahan data, serta prediksi kebutuhan bahan baku. Sistem menyediakan akun demo untuk menguji pembagian akses berdasarkan peran dan cabang.

Pengembangan berikutnya disarankan mencakup pengujian alur operasional dengan pengguna tiap peran, penambahan tangkapan layar aktual pada setiap langkah panduan, serta validasi dan pencadangan data sebelum sistem digunakan di lingkungan produksi. Akun demo dan kata sandi awal harus diganti sebelum deployment.

## Catatan Tangkapan Layar

Folder `docs/screenshots/` dan gambar-gambar pada tabel di atas perlu dibuat/dilengkapi dengan tangkapan layar aktual dari aplikasi yang dijalankan. Jangan menaruh `.env`, kata sandi pribadi, atau informasi sensitif pada gambar yang dibagikan.
