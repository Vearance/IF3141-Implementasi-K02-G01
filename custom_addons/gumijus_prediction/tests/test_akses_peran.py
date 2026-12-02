from datetime import date

from odoo.exceptions import AccessError
from odoo.tests.common import HttpCase, TransactionCase, tagged


class TestPembatasanAksesPeran(TransactionCase):
    """Pengujian F-01: Pembatasan akses per peran & cabang (QR-02, CR-02, UC-02, UC-05)."""

    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        cls.company = cls.env.company
        cls.wh_tbi = cls.env['stock.warehouse'].create({
            'name': 'Tubagus Ismail F01',
            'code': 'TF1',
            'company_id': cls.company.id,
        })
        cls.wh_skj = cls.env['stock.warehouse'].create({
            'name': 'Sukajadi F01',
            'code': 'SF1',
            'company_id': cls.company.id,
        })
        categ_raw = cls.env['product.category'].search(
            [('name', '=', 'Bahan Baku')], limit=1)
        if not categ_raw:
            categ_raw = cls.env['product.category'].create({'name': 'Bahan Baku'})
        categ_menu = cls.env['product.category'].search(
            [('name', '=', 'Menu Jus')], limit=1)
        if not categ_menu:
            categ_menu = cls.env['product.category'].create({'name': 'Menu Jus'})

        bahan_tmpl = cls.env['product.template'].create({
            'name': 'Mangga Harum Manis F01',
            'default_code': 'BHN-F01',
            'categ_id': categ_raw.id,
            'detailed_type': 'product',
        })
        menu_tmpl = cls.env['product.template'].create({
            'name': 'Jus Mangga F01',
            'default_code': 'MNU-F01',
            'categ_id': categ_menu.id,
            'detailed_type': 'product',
        })
        cls.bahan = bahan_tmpl.product_variant_id
        cls.menu = menu_tmpl.product_variant_id

        cls.pemasok = cls.env['res.partner'].create({
            'name': 'Pemasok Buah F01',
            'city': 'Bandung',
            'phone': '081234567890',
            'email': 'kontak.pribadi@pemasok.example',
        })

        group_user = cls.env.ref('base.group_user')
        group_staf = cls.env.ref('gumijus_prediction.group_gumijus_staf')
        group_pjo = cls.env.ref('gumijus_prediction.group_gumijus_pjo')
        group_cofounder = cls.env.ref('gumijus_prediction.group_gumijus_cofounder')
        group_pengembang = cls.env.ref('gumijus_prediction.group_gumijus_pengembang')

        def make_user(name, login, groups, cabang=False):
            return cls.env['res.users'].create({
                'name': name,
                'login': login,
                'password': 'gumijus123',
                'company_id': cls.company.id,
                'company_ids': [(6, 0, [cls.company.id])],
                'groups_id': [(6, 0, [group_user.id] + [g.id for g in groups])],
                'gumijus_cabang_id': cabang.id if cabang else False,
            })

        cls.user_staf_tbi = make_user(
            'Staf TBI F01', 'staf_tbi_f01', [group_staf], cls.wh_tbi)
        cls.user_staf_skj = make_user(
            'Staf SKJ F01', 'staf_skj_f01', [group_staf], cls.wh_skj)
        cls.user_staf_tanpa_cabang = make_user(
            'Staf Tanpa Cabang F01', 'staf_nocab_f01', [group_staf], False)
        cls.user_pjo = make_user('PJO F01', 'pjo_f01', [group_pjo])
        cls.user_cofounder = make_user(
            'Co-founder F01', 'cofounder_f01', [group_cofounder])
        cls.user_pengembang = make_user(
            'Pengembang F01', 'pengembang_f01', [group_pengembang])
        cls.user_biasa = make_user('User Biasa F01', 'biasa_f01', [])

        # Data awal lintas modul untuk pengujian akses
        cls.stok_tbi = cls.env['gumijus.stok.harian'].create({
            'tanggal': date(2026, 11, 1),
            'id_cabang': cls.wh_tbi.id,
            'id_bahan': cls.bahan.id,
            'saldo_awal': 10.0,
            'jml_masuk': 5.0,
            'jml_pakai': 3.0,
        })
        cls.stok_skj = cls.env['gumijus.stok.harian'].create({
            'tanggal': date(2026, 11, 1),
            'id_cabang': cls.wh_skj.id,
            'id_bahan': cls.bahan.id,
            'saldo_awal': 12.0,
            'jml_masuk': 4.0,
            'jml_pakai': 2.0,
            'status_closing': 'closing',
        })
        cls.import_log = cls.env['gumijus.import.log'].create({
            'name': 'Log F01',
            'jenis_berkas': 'penjualan',
            'id_cabang': cls.wh_tbi.id,
        })
        cls.dataset = cls.env['gumijus.dataset'].create({
            'tanggal': date(2026, 11, 1),
            'id_cabang': cls.wh_tbi.id,
            'id_bahan': cls.menu.id,
            'est_porsi_terjual': 30.0,
            'sumber': 'Penjualan',
        })
        cls.prediksi = cls.env['gumijus.prediksi'].create({
            'name': 'Prediksi F01',
            'periode_mulai': date(2026, 11, 1),
            'periode_selesai': date(2026, 11, 30),
            'id_cabang': cls.wh_tbi.id,
        })
        cls.rekomendasi = cls.env['gumijus.rekomendasi'].create({
            'periode': date(2026, 11, 1),
            'id_cabang': cls.wh_tbi.id,
            'id_bahan': cls.bahan.id,
            'prediksi_id': cls.prediksi.id,
            'estimasi_kebutuhan': 25.0,
            'stok_saat_ini': 10.0,
        })
        cls.evaluasi = cls.env['gumijus.evaluasi'].create({
            'name': 'Evaluasi F01',
            'periode_mulai': date(2026, 10, 1),
            'periode_selesai': date(2026, 10, 31),
            'id_cabang': cls.wh_tbi.id,
            'total_aktual': 100.0,
            'total_prediksi': 95.0,
            'nilai_wape': 18.0,
        })
        cls.pelatihan = cls.env['gumijus.pelatihan'].create({
            'name': 'Pelatihan F01',
            'versi_model': 'v1.4.0',
            'split_train': 80,
            'split_test': 20,
        })

    def test_label_peran_gumijus_pada_pengguna(self):
        self.assertIn('JB-04', self.user_staf_tbi.peran_gumijus)
        self.assertIn('Tubagus Ismail F01', self.user_staf_tbi.peran_gumijus)
        self.assertIn('JB-02', self.user_pjo.peran_gumijus)
        self.assertIn('JB-01', self.user_cofounder.peran_gumijus)
        self.assertIn('JB-05', self.user_pengembang.peran_gumijus)
        self.assertEqual(self.user_biasa.peran_gumijus, 'Belum Ditetapkan')

    def test_uc05_verifikasi_akses_dashboard(self):
        data_cf = self.env['gumijus.service.dashboard'].with_user(
            self.user_cofounder).susun_dashboard()
        data_pjo = self.env['gumijus.service.dashboard'].with_user(
            self.user_pjo).susun_dashboard()
        self.assertIn('procurement', data_cf)
        self.assertIn('procurement', data_pjo)

        for tidak_berwenang in (self.user_staf_tbi, self.user_pengembang, self.user_biasa):
            with self.assertRaises(AccessError):
                self.env['gumijus.rekomendasi'].with_user(
                    tidak_berwenang).get_dashboard_data()

    def test_cr02_perlindungan_data_pribadi_pemasok(self):
        layanan = self.env['gumijus.service.master.stok']
        info_pjo = layanan.with_user(self.user_pjo).ambil_kontak_pemasok(self.pemasok.id)
        info_cf = layanan.with_user(self.user_cofounder).ambil_kontak_pemasok(self.pemasok.id)
        self.assertEqual(info_pjo['email'], 'kontak.pribadi@pemasok.example')
        self.assertEqual(info_cf['phone'], '081234567890')

        for tidak_berwenang in (self.user_staf_tbi, self.user_pengembang, self.user_biasa):
            with self.assertRaises(AccessError):
                layanan.with_user(tidak_berwenang).ambil_kontak_pemasok(self.pemasok.id)

    def test_qr02_sepuluh_percobaan_akses_tidak_sah_staf_cabang(self):
        u = self.user_staf_tbi
        percobaan = [
            lambda: self.env['gumijus.dataset'].with_user(u).search([]),
            lambda: self.env['gumijus.import.log'].with_user(u).create({
                'name': 'Ilegal', 'jenis_berkas': 'penjualan'}),
            lambda: self.env['gumijus.prediksi'].with_user(u).search([]),
            lambda: self.env['gumijus.rekomendasi'].with_user(u).search([]),
            lambda: self.env['gumijus.rekomendasi'].with_user(u).get_dashboard_data(),
            lambda: self.env['gumijus.evaluasi'].with_user(u).search([]),
            lambda: self.env['gumijus.pelatihan'].with_user(u).search([]),
            lambda: self.env['gumijus.stok.harian'].with_user(u).create({
                'tanggal': date(2026, 11, 2),
                'id_cabang': self.wh_skj.id,
                'id_bahan': self.bahan.id,
                'saldo_awal': 5.0,
            }),
            lambda: self.stok_skj.with_user(u).read(['sisa_stok']),
            lambda: self.stok_tbi.with_user(u).unlink(),
            lambda: self.stok_skj.with_user(u).action_buka_closing(),
            lambda: self.env['gumijus.service.master.stok'].with_user(
                u).ambil_kontak_pemasok(self.pemasok.id),
        ]
        self.assertGreaterEqual(len(percobaan), 10)
        for idx, aksi in enumerate(percobaan, start=1):
            with self.subTest(percobaan_staf=idx):
                with self.assertRaises(AccessError):
                    aksi()

    def test_qr02_sepuluh_percobaan_akses_tidak_sah_cofounder(self):
        u = self.user_cofounder
        percobaan = [
            lambda: self.env['gumijus.stok.harian'].with_user(u).create({
                'tanggal': date(2026, 11, 2),
                'id_cabang': self.wh_tbi.id,
                'id_bahan': self.bahan.id,
            }),
            lambda: self.stok_tbi.with_user(u).write({'jml_pakai': 1.0}),
            lambda: self.stok_tbi.with_user(u).unlink(),
            lambda: self.env['gumijus.service.master.stok'].with_user(
                u).susun_rekapitulasi(),
            lambda: self.env['gumijus.rekap.stok'].with_user(u).action_export(),
            lambda: self.env['gumijus.import.log'].with_user(u).create({
                'name': 'Ilegal', 'jenis_berkas': 'cuaca'}),
            lambda: self.import_log.with_user(u).action_validasi(),
            lambda: self.env['gumijus.dataset'].with_user(u)._proses_dataset(),
            lambda: self.prediksi.with_user(u).action_jalankan(),
            lambda: self.rekomendasi.with_user(u).write({'stok_saat_ini': 1.0}),
            lambda: self.pelatihan.with_user(u).action_latih(),
            lambda: self.env['gumijus.service.master.stok'].with_user(
                u).kelola_bahan_baku({'name': 'Bahan Ilegal'}),
        ]
        self.assertGreaterEqual(len(percobaan), 10)
        for idx, aksi in enumerate(percobaan, start=1):
            with self.subTest(percobaan_cofounder=idx):
                with self.assertRaises(AccessError):
                    aksi()

    def test_qr02_sepuluh_percobaan_akses_tidak_sah_pengembang(self):
        u = self.user_pengembang
        percobaan = [
            lambda: self.env['gumijus.stok.harian'].with_user(u).create({
                'tanggal': date(2026, 11, 2),
                'id_cabang': self.wh_tbi.id,
                'id_bahan': self.bahan.id,
            }),
            lambda: self.stok_tbi.with_user(u).write({'jml_pakai': 1.0}),
            lambda: self.stok_tbi.with_user(u).unlink(),
            lambda: self.env['gumijus.service.master.stok'].with_user(
                u).susun_rekapitulasi(),
            lambda: self.env['gumijus.rekap.stok'].with_user(u).action_export(),
            lambda: self.env['gumijus.prediksi'].with_user(u).create({
                'name': 'Ilegal',
                'periode_mulai': date(2026, 11, 1),
                'periode_selesai': date(2026, 11, 30),
                'id_cabang': self.wh_tbi.id,
            }),
            lambda: self.prediksi.with_user(u).action_jalankan(),
            lambda: self.rekomendasi.with_user(u).write({'stok_saat_ini': 2.0}),
            lambda: self.rekomendasi.with_user(u).action_export(),
            lambda: self.env['gumijus.rekomendasi'].with_user(u).get_dashboard_data(),
            lambda: self.env['gumijus.service.master.stok'].with_user(
                u).kelola_bahan_baku({'name': 'Bahan Ilegal'}),
            lambda: self.env['gumijus.service.master.stok'].with_user(
                u).ambil_kontak_pemasok(self.pemasok.id),
        ]
        self.assertGreaterEqual(len(percobaan), 10)
        for idx, aksi in enumerate(percobaan, start=1):
            with self.subTest(percobaan_pengembang=idx):
                with self.assertRaises(AccessError):
                    aksi()

    def test_qr02_sepuluh_percobaan_akses_tidak_sah_pjo_dan_akun_tanpa_cabang(self):
        pjo = self.user_pjo
        nocab = self.user_staf_tanpa_cabang
        percobaan = [
            lambda: self.env['gumijus.pelatihan'].with_user(pjo).create({
                'name': 'Ilegal PJO'}),
            lambda: self.pelatihan.with_user(pjo).write({'versi_model': 'v9.9.9'}),
            lambda: self.pelatihan.with_user(pjo).unlink(),
            lambda: self.pelatihan.with_user(pjo).action_latih(),
            lambda: self.pelatihan.with_user(pjo).action_simpan_versi(),
            lambda: self.env['gumijus.pelatihan.line'].with_user(pjo).create({
                'pelatihan_id': self.pelatihan.id,
                'id_cabang': self.wh_tbi.id,
                'nilai_wape': 10.0,
            }),
            lambda: self.env['gumijus.evaluasi'].with_user(pjo).create({
                'name': 'Eval Ilegal',
                'periode_mulai': date(2026, 10, 1),
                'periode_selesai': date(2026, 10, 31),
                'id_cabang': self.wh_tbi.id,
            }),
            lambda: self.evaluasi.with_user(pjo).write({'nilai_wape': 5.0}),
            lambda: self.evaluasi.with_user(pjo).unlink(),
            lambda: self.env['gumijus.stok.harian'].with_user(nocab).create({
                'tanggal': date(2026, 11, 3),
                'id_cabang': self.wh_tbi.id,
                'id_bahan': self.bahan.id,
            }),
            lambda: self.env['gumijus.service.master.stok'].with_user(
                nocab).susun_rekapitulasi(),
        ]
        self.assertGreaterEqual(len(percobaan), 10)
        for idx, aksi in enumerate(percobaan, start=1):
            with self.subTest(percobaan_pjo_nocab=idx):
                with self.assertRaises(AccessError):
                    aksi()
        # Staf tanpa cabang juga tidak boleh melihat baris stok cabang mana pun
        self.assertEqual(
            self.env['gumijus.stok.harian'].with_user(nocab).search_count([]), 0)


@tagged('post_install', '-at_install')
class TestHalamanLoginDanEndpointHttp(HttpCase):
    """Pengujian HTTP layar login Gumijus (F-01) dan pembatasan endpoint ekspor (F-06)."""

    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        company = cls.env.company
        cls.wh_tbi = cls.env['stock.warehouse'].create({
            'name': 'Tubagus Ismail HTTP',
            'code': 'TH1',
            'company_id': company.id,
        })
        cls.wh_skj = cls.env['stock.warehouse'].create({
            'name': 'Sukajadi HTTP',
            'code': 'SH1',
            'company_id': company.id,
        })
        categ_raw = cls.env['product.category'].search(
            [('name', '=', 'Bahan Baku')], limit=1)
        if not categ_raw:
            categ_raw = cls.env['product.category'].create({'name': 'Bahan Baku'})
        bahan_tmpl = cls.env['product.template'].create({
            'name': 'Apel Fuji HTTP',
            'default_code': 'BHN-HTTP',
            'categ_id': categ_raw.id,
            'detailed_type': 'product',
        })
        cls.bahan = bahan_tmpl.product_variant_id

        cls.env['gumijus.stok.harian'].create([
            {
                'tanggal': date(2026, 11, 5),
                'id_cabang': cls.wh_tbi.id,
                'id_bahan': cls.bahan.id,
                'saldo_awal': 18.0,
                'jml_masuk': 15.0,
                'jml_pakai': 9.9,
                'status_closing': 'closing',
            },
            {
                'tanggal': date(2026, 11, 5),
                'id_cabang': cls.wh_skj.id,
                'id_bahan': cls.bahan.id,
                'saldo_awal': 20.0,
                'jml_masuk': 10.0,
                'jml_pakai': 5.0,
                'status_closing': 'closing',
            },
        ])

        group_user = cls.env.ref('base.group_user')
        group_staf = cls.env.ref('gumijus_prediction.group_gumijus_staf')
        group_pjo = cls.env.ref('gumijus_prediction.group_gumijus_pjo')
        group_cofounder = cls.env.ref('gumijus_prediction.group_gumijus_cofounder')
        group_pengembang = cls.env.ref('gumijus_prediction.group_gumijus_pengembang')

        def make_http_user(name, login, groups, cabang=False):
            return cls.env['res.users'].create({
                'name': name,
                'login': login,
                'password': 'gumijus123',
                'company_id': company.id,
                'company_ids': [(6, 0, [company.id])],
                'groups_id': [(6, 0, [group_user.id] + [g.id for g in groups])],
                'gumijus_cabang_id': cabang.id if cabang else False,
            })

        cls.http_staf_tbi = make_http_user(
            'Staf HTTP TBI', 'http_staf_tbi', [group_staf], cls.wh_tbi)
        cls.http_pjo = make_http_user('PJO HTTP', 'http_pjo', [group_pjo])
        cls.http_cofounder = make_http_user(
            'Cofounder HTTP', 'http_cofounder', [group_cofounder])
        cls.http_pengembang = make_http_user(
            'Pengembang HTTP', 'http_pengembang', [group_pengembang])

    def test_layar_login_gumijus_tampil(self):
        resp = self.url_open('/web/login')
        self.assertEqual(resp.status_code, 200)
        html = resp.text
        self.assertIn('Sistem Informasi Gumijus', html)
        self.assertIn('Pengelolaan Persediaan dan Prediksi Kebutuhan Bahan Baku', html)
        self.assertIn('Kata Sandi', html)
        self.assertIn('gjs-login-form', html)

    def test_ekspor_rekap_csv_dan_xlsx_sesuai_peran_dan_cabang(self):
        # Staf Cabang TBI hanya menerima data cabangnya sendiri & bebas PII
        self.authenticate('http_staf_tbi', 'gumijus123')
        resp_csv = self.url_open('/gumijus/export/rekap?format=csv')
        self.assertEqual(resp_csv.status_code, 200)
        isi_csv = resp_csv.text
        self.assertIn('Tubagus Ismail HTTP', isi_csv)
        self.assertNotIn('Sukajadi HTTP', isi_csv)
        self.assertNotIn('email', isi_csv.lower())
        self.assertNotIn('telepon', isi_csv.lower())

        # Staf Cabang TBI ditolak (403) bila meminta ekspor cabang lain atau template prediksi
        resp_cabang_lain = self.url_open(
            '/gumijus/export/rekap?format=csv&cabang_id=%d' % self.wh_skj.id)
        self.assertEqual(resp_cabang_lain.status_code, 403)
        resp_tpl = self.url_open('/gumijus/template/penjualan')
        self.assertEqual(resp_tpl.status_code, 403)

        # PJ Operasional menerima rekap seluruh cabang dalam format CSV maupun XLSX
        self.authenticate('http_pjo', 'gumijus123')
        resp_pjo_csv = self.url_open('/gumijus/export/rekap?format=csv')
        self.assertEqual(resp_pjo_csv.status_code, 200)
        self.assertIn('Tubagus Ismail HTTP', resp_pjo_csv.text)
        self.assertIn('Sukajadi HTTP', resp_pjo_csv.text)

        resp_pjo_xlsx = self.url_open('/gumijus/export/rekap?format=xlsx')
        self.assertEqual(resp_pjo_xlsx.status_code, 200)
        self.assertEqual(resp_pjo_xlsx.content[:4], b'PK\x03\x04')

        # Co-founder ditolak pada ekspor rekap operasional cabang
        self.authenticate('http_cofounder', 'gumijus123')
        self.assertEqual(
            self.url_open('/gumijus/export/rekap?format=csv').status_code, 403)

        # Pengembang ditolak pada ekspor rekomendasi pengadaan (QR-02)
        self.authenticate('http_pengembang', 'gumijus123')
        self.assertEqual(
            self.url_open('/gumijus/export/rekomendasi?format=csv').status_code, 403)
