# IF3141 Sistem Informasi — Template Odoo

Template tugas besar IF3141: Odoo 17 + PostgreSQL 16 lewat Docker. Yang Anda buat adalah **modul (addon)** Odoo. Contoh modul yang benar ada di `custom_addons/starter_cats`.

## Prasyarat

- Docker (Docker Desktop di Windows/Mac) dan Git
- Python 3.11 — opsional, hanya untuk lint/IDE (bukan untuk menjalankan Odoo)

## Quick Start

```bash
cp .env.example .env        # Windows: copy .env.example .env
# ubah POSTGRES_PASSWORD di .env
docker compose up -d
```

Buka http://localhost:8069. Pada start pertama Odoo membuat database `odoo_app` (nama dari `ODOO_DB_NAME`); tunggu beberapa saat sampai halaman login muncul. Login awal: `admin` / `admin`. **Ganti password admin** setelah login.

## Commands

| Keperluan | Perintah |
|---|---|
| Mulai | `docker compose up -d` |
| Lihat log | `docker compose logs -f web` |
| Berhenti (data tetap) | `docker compose down` |
| Berhenti dan **MENGHAPUS data** | `docker compose down -v` |
| Setelah mengubah Python | `docker compose restart web` |
| Install modul | `docker compose run --rm web odoo -d odoo_app -i gumijus_prediction --stop-after-init` |
| Upgrade modul | `docker compose run --rm web odoo -d odoo_app -u gumijus_prediction --stop-after-init` |
| Test modul | `docker compose run --rm web odoo -d odoo_test -i gumijus_prediction --test-enable --test-tags /gumijus_prediction --stop-after-init --without-demo=all` |
| Backup database | `./scripts/export_db.sh` (Windows: `scripts\export_db.cmd`) |
| Restore database | `./scripts/import_db.sh` (Windows: `scripts\import_db.cmd`) |

Catatan:

- Gunakan `docker compose run --rm web odoo ...`, bukan `exec`: hanya `run` melewati entrypoint yang memasang koneksi database dari `.env`.
- Perubahan file XML dan Python dimuat ulang otomatis (`--dev=reload,xml`); perubahan model (field baru) tetap perlu **Upgrade modul**.
- Menjalankan test untuk kedua kalinya pada `odoo_test` yang sama: ganti `-i` dengan `-u`.
- Backup menyimpan dump database dan filestore ke `dump/` (tidak di-commit). Restore **menimpa** database `ODOO_DB_NAME`; jika restore gagal, skrip berhenti dengan kode error dan `web` dibiarkan mati. Dump harus dipulihkan ke nama database yang sama dengan saat di-export, karena filestore Odoo disimpan per nama database.

## Data: XML untuk tim, dump untuk pribadi

- Data awal atau referensi yang dipakai bersama tim (jenis, kategori, konfigurasi) ditulis sebagai **XML** di modul: `data/` (mis. `noupdate="1"`) dan `demo/` untuk data contoh. XML masuk git, bisa di-review, dan hasilnya sama di setiap mesin. Lihat `custom_addons/starter_cats/data/seed_data.xml`.
- **Dump database** (`scripts/export_db`) hanya untuk backup pribadi atau memindahkan state sementara. Dump tidak di-commit dan tidak bisa di-review.

## Struktur folder

| Path | Isi |
|---|---|
| `custom_addons/` | Modul Anda (di-mount ke `/mnt/extras-addons`) |
| `config/odoo.conf` | Konfigurasi Odoo untuk development |
| `config/odoo.prod.conf.example` | Contoh konfigurasi deployment (tidak dipakai compose) |
| `dump/` | Hasil backup (di-ignore git) |
| `scripts/` | Skrip backup/restore (`.sh` dan `.cmd`) |
| `docs/` | Daftar bab guide |
| `DATA.md` | Pemetaan data pribadi untuk sistem Anda |
| `.env.example` | Contoh variabel lingkungan; salin ke `.env` |

## Modul Gumijus: `gumijus_prediction`

Modul utama Sistem Pengelolaan Persediaan dan Prediksi Kebutuhan Bahan Baku Gumijus berada di `custom_addons/gumijus_prediction`. Modul ini mencakup autentikasi dan pembatasan akses per peran/cabang, master bahan baku dan BoM, stok harian dan rekap per cabang, impor dataset penjualan/cuaca, prediksi dan rekomendasi pengadaan, dashboard, evaluasi akurasi, serta pelatihan ulang model.

Alur akses peran, pemakaian stok harian, dan rekapitulasi stok (F-01/F-05/F-06):

1. **Login dan Pembatasan Akses per Peran (F-01)** menyajikan halaman login Sistem Informasi Gumijus serta membatasi akses menu, layar, aksi, dan endpoint berdasarkan empat peran (`JB-01` Co-founder, `JB-02` Penanggung Jawab Operasional, `JB-04` Staf Cabang, dan `JB-05` Pengembang Model Prediksi). Staf Cabang diisolasi ke cabang penugasannya (`gumijus_cabang_id`), dashboard dan rekomendasi pengadaan hanya dapat diakses oleh `JB-01` serta `JB-02`, dan data kontak pribadi pemasok maupun berkas ekspor dilindungi sesuai ketentuan privasi data (`CR-02`).
2. **Pencatatan Pemakaian Harian dan Closing (F-05 / S-06)** menghitung sisa stok otomatis (`saldo_awal + jml_masuk - jml_pakai`), mengisi saldo awal dari sisa stok hari sebelumnya, menolak kuantitas negatif maupun duplikasi catatan pada kombinasi tanggal-cabang-bahan yang sama, serta mengunci catatan setelah tombol **Tandai Closing** ditekan (pembukaan kembali hanya diizinkan bagi `JB-02`).
3. **Rekapitulasi Stok per Cabang dan Ekspor (F-06 / S-07)** mengagregasi total jumlah masuk, jumlah pakai, sisa stok terkini, tanggal pembaruan terakhir, serta status ketersediaan bahan per cabang dan bahan baku, lengkap dengan ekspor ke berkas `.csv` maupun `.xlsx` sesuai hak akses cabang pengguna.

Kredensial akun demo (setelah menjalankan `scripts/seed_demo_data.py`, kata sandi seluruh akun peran: `gumijus123`):

| Peran | Login | Cabang |
|---|---|---|
| Co-founder (`JB-01`) | `cofounder` | Semua Cabang (Monitoring) |
| Penanggung Jawab Operasional (`JB-02`) | `pjo` | Semua Cabang |
| Staf Cabang (`JB-04`) | `staf_tubagus`, `staf_sukajadi`, `staf_buahbatu`, `staf_gegerkalong` | Masing-masing cabang (`TBI`, `SKJ`, `BBT`, `GKL`) |
| Pengembang Model Prediksi (`JB-05`) | `pengembang` | Semua Cabang (Dataset & Model) |

Alur impor dan pengolahan dataset (F-07/F-08):

1. **Impor Berkas Data** menerima berkas `.csv` atau `.xlsx` untuk data penjualan, cuaca, serta stok dan BoM. Validasi menolak berkas dengan kolom wajib yang hilang, tanggal tidak valid, referensi cabang/menu yang tidak ditemukan, atau kuantitas negatif. Berkas yang ditolak tidak masuk ke dataset.
2. **Pengolahan dan Penggabungan Dataset** membersihkan nilai tidak valid, menghapus duplikat, lalu menggabungkan penjualan dengan cuaca berdasarkan tanggal dan cabang.
3. **Pratinjau Dataset** menampilkan dataset terstruktur yang siap dipakai proses prediksi. Data stok dan BoM tetap tersimpan sebagai referensi terpisah di menu **Referensi Stok dan BoM**.

Kolom wajib:

| Jenis berkas | Kolom |
|---|---|
| Penjualan | `tanggal`, `id_cabang`, `id_menu`, `jumlah_terjual` |
| Cuaca | `tanggal`, `id_cabang`, `suhu`, `curah_hujan` |
| Stok dan BoM | `id_bahan`, `kuantitas_per_porsi`, `stok` |

Template CSV dapat diunduh dari tombol **Unduh Template** pada formulir impor.

Alur dashboard dan evaluasi akurasi (F-10/F-11):

1. **Dashboard Estimasi dan Status Pasokan (F-10 / S-12)** hanya dapat dibuka `JB-01` dan `JB-02`. Dashboard memuat kartu ringkasan, tren estimasi per cabang, indikator cuaca, ringkasan stok (`Aman`, `Perlu Pengadaan`, `Kritis`), status model, dan tabel rekomendasi, dengan filter cabang, periode, dan bahan baku. Status model mengikuti evaluasi terbaru setiap cabang yang dipilih; filter tanpa data menampilkan keadaan kosong tanpa galat.
2. **Evaluasi Akurasi Model (F-11 / S-13)** dihitung lewat menu **Monitoring Model > Hitung Evaluasi** (`JB-01`, `JB-02`, `JB-05`; Staf Cabang ditolak). Sistem membandingkan rekomendasi prediksi terverifikasi (run terbaru per cabang-bahan-hari) dengan pemakaian aktual dari stok harian, lalu menyimpan total aktual, total prediksi, variance, dan WAPE per cabang terhadap ambang 25%. WAPE = Σ|prediksi − aktual| ÷ Σ aktual × 100% atas pasangan bahan-hari, bukan dari total. Cabang tanpa pasangan data tidak menghasilkan baris. Laporan memiliki grafik deviasi (variance) per cabang, dengan ukuran Total Aktual, Total Prediksi, atau WAPE yang dapat dipilih, serta ekspor `.csv`/`.xlsx`; baris evaluasi tidak dapat dibuat atau diubah manual (`scripts/seed_demo_data.py` hanya mengisi contoh demo).

Pasang modul:

```bash
docker compose run --rm web odoo -d odoo_app -i gumijus_prediction --stop-after-init
```

Data demo untuk screenshot dapat dimuat melalui script Odoo shell:

```bash
docker compose run --rm -T web odoo shell -d odoo_app < scripts/seed_demo_data.py
```

Script tersebut membuat data contoh dan mengatur password user demo; gunakan hanya pada database development.

## Modul starter: `starter_cats`

Contoh modul (domain kucing) berisi model dengan chatter, state machine dengan guard, constraint, group + ACL + record rule, view `<tree>`/form/search, data awal (`noupdate`), data demo, dan test. Modul ini hanya contoh; untuk tugas besar, gunakan `gumijus_prediction`. Bila modul belum muncul di **Apps**, pilih **Update Apps List**.

## IDE dan lint

Salin source Odoo agar editor bisa autocomplete (hanya file yang dibutuhkan, ±70 MB; folder di-ignore git):

```bash
mkdir .odoo-src
docker compose run --rm -T --no-deps --entrypoint tar web cf - -C /usr/lib/python3/dist-packages --exclude=static --exclude=i18n --exclude=i18n_extra --exclude='l10n_*' --exclude='*.po' --exclude='*.pot' --exclude=demo --exclude=__pycache__ odoo | tar xf - -C .odoo-src
```

Karena `.vscode/` di-ignore, tambahkan sendiri di settings editor, mis. VS Code:

```json
{ "python.analysis.extraPaths": ["./.odoo-src"] }
```

Lint (opsional, perlu Python 3.11):

```bash
python3.11 -m venv .venv && source .venv/bin/activate   # Windows: .venv\Scripts\activate
pip install -r requirements.txt
pylint --rcfile=.pylintrc custom_addons/starter_cats
```

## Troubleshooting

- **Port 8069 terpakai**: ubah `ODOO_PORT` di `.env`, lalu `docker compose up -d`.
- **Docker belum menyala**: jalankan Docker Desktop / daemon dulu.
- **`variable is missing a value`**: `.env` belum dibuat atau belum diisi.
- **Skrip `.sh` error `Permission denied` atau `\r`**: jalankan `chmod +x scripts/*.sh`; pastikan file memakai LF (`.gitattributes` sudah mengaturnya, clone ulang bila perlu).
- **Windows**: gunakan skrip `.cmd` dari Command Prompt, atau jalankan `.sh` di WSL.
- **Modul tidak muncul di Apps**: aktifkan Developer Mode, lalu **Apps → Update Apps List**.

## Keamanan: development vs deployment

Konfigurasi di repository ini untuk development lokal: kredensial dari `.env`, database tidak membuka port ke host, dan `admin_passwd` (master password database manager) sengaja tidak diset. Untuk deployment, mulai dari `config/odoo.prod.conf.example` (set `admin_passwd`, `list_db = False`, `proxy_mode`, worker, batas memori) dan jangan memakai `--dev`.