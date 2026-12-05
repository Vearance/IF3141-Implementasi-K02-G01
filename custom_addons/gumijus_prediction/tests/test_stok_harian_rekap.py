from datetime import date

from odoo.exceptions import AccessError, UserError, ValidationError
from odoo.tests.common import Form, TransactionCase


class TestStokHarianDanRekap(TransactionCase):
    """Pengujian F-05 (Stok Harian & Closing, S-06) dan F-06 (Rekap & Ekspor, S-07)."""

    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        cls.company = cls.env.company
        cls.wh_tbi = cls.env['stock.warehouse'].create({
            'name': 'Tubagus Ismail Uji',
            'code': 'TBU',
            'company_id': cls.company.id,
        })
        cls.wh_skj = cls.env['stock.warehouse'].create({
            'name': 'Sukajadi Uji',
            'code': 'SKU',
            'company_id': cls.company.id,
        })
        categ_raw = cls.env['product.category'].search(
            [('name', '=', 'Bahan Baku')], limit=1)
        if not categ_raw:
            categ_raw = cls.env['product.category'].create({'name': 'Bahan Baku'})
        kg = cls.env.ref('uom.product_uom_kgm')

        mangga_tmpl = cls.env['product.template'].create({
            'name': 'Mangga Harum Manis Uji',
            'default_code': 'BHN-MNG-UJI',
            'categ_id': categ_raw.id,
            'detailed_type': 'product',
            'uom_id': kg.id,
            'uom_po_id': kg.id,
        })
        jeruk_tmpl = cls.env['product.template'].create({
            'name': 'Jeruk Peras Uji',
            'default_code': 'BHN-JRK-UJI',
            'categ_id': categ_raw.id,
            'detailed_type': 'product',
            'uom_id': kg.id,
            'uom_po_id': kg.id,
        })
        cls.mangga = mangga_tmpl.product_variant_id
        cls.jeruk = jeruk_tmpl.product_variant_id

        group_user = cls.env.ref('base.group_user')
        group_staf = cls.env.ref('gumijus_prediction.group_gumijus_staf')
        group_pjo = cls.env.ref('gumijus_prediction.group_gumijus_pjo')

        cls.user_staf_tbi = cls.env['res.users'].create({
            'name': 'Staf TBI Uji',
            'login': 'staf_tbi_uji_f05',
            'company_id': cls.company.id,
            'company_ids': [(6, 0, [cls.company.id])],
            'groups_id': [(6, 0, [group_user.id, group_staf.id])],
            'gumijus_cabang_id': cls.wh_tbi.id,
        })
        cls.user_staf_skj = cls.env['res.users'].create({
            'name': 'Staf SKJ Uji',
            'login': 'staf_skj_uji_f05',
            'company_id': cls.company.id,
            'company_ids': [(6, 0, [cls.company.id])],
            'groups_id': [(6, 0, [group_user.id, group_staf.id])],
            'gumijus_cabang_id': cls.wh_skj.id,
        })
        cls.user_pjo = cls.env['res.users'].create({
            'name': 'PJO Uji',
            'login': 'pjo_uji_f05',
            'company_id': cls.company.id,
            'company_ids': [(6, 0, [cls.company.id])],
            'groups_id': [(6, 0, [group_user.id, group_pjo.id])],
        })

    def test_f04_receipt_memperbarui_stok_harian_dan_rekap(self):
        supplier_location = self.env.ref('stock.stock_location_suppliers')
        picking = self.env['stock.picking'].create({
            'picking_type_id': self.wh_tbi.in_type_id.id,
            'location_id': supplier_location.id,
            'location_dest_id': self.wh_tbi.lot_stock_id.id,
            'move_ids': [(0, 0, {
                'name': self.mangga.name,
                'product_id': self.mangga.id,
                'product_uom': self.mangga.uom_id.id,
                'product_uom_qty': 6.0,
                'location_id': supplier_location.id,
                'location_dest_id': self.wh_tbi.lot_stock_id.id,
            })],
        })
        picking.action_confirm()
        picking.action_assign()
        move = picking.move_ids
        move.quantity = 6.0
        picking.button_validate()

        self.assertEqual(picking.state, 'done')
        self.assertTrue(move.gumijus_receipt_synced)
        catatan = move.gumijus_stok_harian_id
        self.assertTrue(catatan)
        self.assertEqual(catatan.id_cabang, self.wh_tbi)
        self.assertEqual(catatan.id_bahan, self.mangga)
        self.assertAlmostEqual(catatan.jml_masuk, 6.0, places=2)
        self.assertAlmostEqual(catatan.sisa_stok, 6.0, places=2)

        picking._sync_gumijus_receipt_to_daily_stock()
        self.assertAlmostEqual(catatan.jml_masuk, 6.0, places=2)
        rekap = self.env['gumijus.rekap.stok'].search([
            ('id_cabang', '=', self.wh_tbi.id),
            ('id_bahan', '=', self.mangga.id),
        ], limit=1)
        self.assertAlmostEqual(rekap.jml_masuk, 6.0, places=2)

    def test_skenario_normal_fr03_stok_harian_dan_closing(self):
        # Skenario Uji FR-03 Milestone 4: Saldo Awal 18,00 + Masuk 15,00 - Pakai 9,90 = 23,10
        catatan = self.env['gumijus.stok.harian'].with_user(self.user_staf_tbi).create({
            'tanggal': date(2026, 11, 5),
            'id_bahan': self.mangga.id,
            'saldo_awal': 18.00,
            'jml_masuk': 15.00,
            'jml_pakai': 9.90,
        })
        self.assertEqual(catatan.id_cabang, self.wh_tbi)
        self.assertAlmostEqual(catatan.sisa_stok, 23.10, places=2)
        self.assertAlmostEqual(catatan.stok_aktual, 23.10, places=2)
        self.assertEqual(catatan.status_closing, 'draft')

        catatan.with_user(self.user_staf_tbi).action_closing()
        self.assertEqual(catatan.status_closing, 'closing')
        self.assertTrue(catatan.tanggal_closing)
        self.assertEqual(catatan.closed_by_id, self.user_staf_tbi)

    def test_validasi_nilai_negatif_qr01(self):
        model = self.env['gumijus.stok.harian'].with_user(self.user_staf_tbi)
        # Jumlah pakai negatif (-5) ditolak
        with self.assertRaises(ValidationError):
            model.create({
                'tanggal': date(2026, 11, 6),
                'id_cabang': self.wh_tbi.id,
                'id_bahan': self.mangga.id,
                'saldo_awal': 10.0,
                'jml_masuk': 0.0,
                'jml_pakai': -5.0,
            })
        # Jumlah masuk negatif ditolak
        with self.assertRaises(ValidationError):
            model.create({
                'tanggal': date(2026, 11, 6),
                'id_cabang': self.wh_tbi.id,
                'id_bahan': self.mangga.id,
                'saldo_awal': 10.0,
                'jml_masuk': -2.0,
                'jml_pakai': 1.0,
            })
        # Sisa stok menjadi negatif (jml_pakai > saldo_awal + jml_masuk) ditolak
        with self.assertRaises(ValidationError):
            model.create({
                'tanggal': date(2026, 11, 6),
                'id_cabang': self.wh_tbi.id,
                'id_bahan': self.mangga.id,
                'saldo_awal': 5.0,
                'jml_masuk': 2.0,
                'jml_pakai': 10.0,
            })

    def test_cegah_duplikat_catatan_tanggal_cabang_bahan(self):
        model = self.env['gumijus.stok.harian'].with_user(self.user_staf_tbi)
        model.create({
            'tanggal': date(2026, 11, 7),
            'id_cabang': self.wh_tbi.id,
            'id_bahan': self.mangga.id,
            'saldo_awal': 10.0,
        })
        with self.assertRaises(ValidationError):
            model.create({
                'tanggal': date(2026, 11, 7),
                'id_cabang': self.wh_tbi.id,
                'id_bahan': self.mangga.id,
                'saldo_awal': 12.0,
            })

    def test_onchange_saldo_awal_otomatis_dari_hari_sebelumnya(self):
        self.env['gumijus.stok.harian'].with_user(self.user_staf_tbi).create({
            'tanggal': date(2026, 11, 8),
            'id_cabang': self.wh_tbi.id,
            'id_bahan': self.mangga.id,
            'saldo_awal': 20.0,
            'jml_masuk': 5.0,
            'jml_pakai': 7.5,
            'status_closing': 'closing',
        })
        with Form(self.env['gumijus.stok.harian'].with_user(self.user_staf_tbi)) as f:
            f.tanggal = date(2026, 11, 9)
            f.id_bahan = self.mangga
            self.assertAlmostEqual(f.saldo_awal, 17.5, places=2)
            f.jml_masuk = 4.0
            f.jml_pakai = 1.5
        baru = f.save()
        self.assertAlmostEqual(baru.sisa_stok, 20.0, places=2)

    def test_kunci_setelah_closing_dan_buka_kembali_oleh_pjo(self):
        rec = self.env['gumijus.stok.harian'].with_user(self.user_staf_tbi).create({
            'tanggal': date(2026, 11, 10),
            'id_cabang': self.wh_tbi.id,
            'id_bahan': self.mangga.id,
            'saldo_awal': 15.0,
            'jml_masuk': 5.0,
            'jml_pakai': 4.0,
        })
        rec.with_user(self.user_staf_tbi).action_closing()

        # Tidak boleh closing dua kali atau mengubah data setelah closing
        with self.assertRaises(UserError):
            rec.with_user(self.user_staf_tbi).action_closing()
        with self.assertRaises(UserError):
            rec.with_user(self.user_staf_tbi).write({'jml_pakai': 6.0})
        with self.assertRaises(UserError):
            rec.with_user(self.user_pjo).write({'jml_pakai': 6.0})
        with self.assertRaises(UserError):
            rec.with_user(self.user_pjo).unlink()

        # Staf Cabang tidak berwenang membuka kembali closing
        with self.assertRaises(AccessError):
            rec.with_user(self.user_staf_tbi).action_buka_closing()

        # PJ Operasional dapat membuka kembali closing, merevisi, lalu menutup lagi
        rec.with_user(self.user_pjo).action_buka_closing()
        self.assertEqual(rec.status_closing, 'draft')
        self.assertFalse(rec.tanggal_closing)
        rec.with_user(self.user_pjo).write({'jml_pakai': 6.0})
        self.assertAlmostEqual(rec.sisa_stok, 14.0, places=2)
        stok_akhir = self.env['gumijus.service.master.stok'].with_user(
            self.user_pjo).perbarui_stok_aktual(rec.id)
        self.assertAlmostEqual(stok_akhir, 14.0, places=2)
        self.assertEqual(rec.status_closing, 'closing')

    def test_f06_rekapitulasi_stok_akurat_dan_terisolasi_cabang(self):
        # Hari 1 & Hari 2 di TBI (Mangga), serta stok habis (Jeruk)
        self.env['gumijus.stok.harian'].with_user(self.user_staf_tbi).create([
            {
                'tanggal': date(2026, 11, 11),
                'id_cabang': self.wh_tbi.id,
                'id_bahan': self.mangga.id,
                'saldo_awal': 10.0,
                'jml_masuk': 8.0,
                'jml_pakai': 5.0,
                'status_closing': 'closing',
            },
            {
                'tanggal': date(2026, 11, 12),
                'id_cabang': self.wh_tbi.id,
                'id_bahan': self.mangga.id,
                'saldo_awal': 13.0,
                'jml_masuk': 7.0,
                'jml_pakai': 4.0,
                'status_closing': 'draft',
            },
            {
                'tanggal': date(2026, 11, 12),
                'id_cabang': self.wh_tbi.id,
                'id_bahan': self.jeruk.id,
                'saldo_awal': 5.0,
                'jml_masuk': 0.0,
                'jml_pakai': 5.0,
                'status_closing': 'closing',
            },
        ])
        # Data cabang lain (Sukajadi)
        self.env['gumijus.stok.harian'].with_user(self.user_staf_skj).create({
            'tanggal': date(2026, 11, 12),
            'id_cabang': self.wh_skj.id,
            'id_bahan': self.mangga.id,
            'saldo_awal': 30.0,
            'jml_masuk': 10.0,
            'jml_pakai': 6.0,
            'status_closing': 'closing',
        })

        # Staf TBI hanya melihat cabang TBI
        rekap_staf = self.env['gumijus.rekap.stok'].with_user(self.user_staf_tbi).search([
            ('id_bahan', 'in', [self.mangga.id, self.jeruk.id]),
        ])
        self.assertEqual(set(rekap_staf.mapped('id_cabang').ids), {self.wh_tbi.id})

        rekap_mangga_tbi = rekap_staf.filtered(lambda r: r.id_bahan == self.mangga)
        self.assertAlmostEqual(rekap_mangga_tbi.jml_masuk, 15.0, places=2)
        self.assertAlmostEqual(rekap_mangga_tbi.jml_pakai, 9.0, places=2)
        self.assertAlmostEqual(rekap_mangga_tbi.sisa_stok, 16.0, places=2)
        self.assertEqual(rekap_mangga_tbi.tanggal_terakhir, date(2026, 11, 12))
        self.assertEqual(rekap_mangga_tbi.jumlah_catatan, 2)
        self.assertEqual(rekap_mangga_tbi.jumlah_closing, 1)
        self.assertEqual(rekap_mangga_tbi.status_stok, 'aman')

        rekap_jeruk_tbi = rekap_staf.filtered(lambda r: r.id_bahan == self.jeruk)
        self.assertAlmostEqual(rekap_jeruk_tbi.sisa_stok, 0.0, places=2)
        self.assertEqual(rekap_jeruk_tbi.status_stok, 'habis')

        # PJO melihat seluruh cabang
        hasil_pjo = self.env['gumijus.service.master.stok'].with_user(
            self.user_pjo).susun_rekapitulasi(bahan_id=self.mangga.id)
        cabang_terlihat = {row['id_cabang'] for row in hasil_pjo}
        self.assertIn(self.wh_tbi.id, cabang_terlihat)
        self.assertIn(self.wh_skj.id, cabang_terlihat)

        # Aksi ekspor & lihat riwayat menghasilkan action valid
        act_csv = rekap_mangga_tbi.with_user(self.user_staf_tbi).action_export()
        act_xlsx = rekap_mangga_tbi.with_user(self.user_staf_tbi).action_export_xlsx()
        act_riwayat = rekap_mangga_tbi.with_user(self.user_staf_tbi).action_lihat_riwayat()
        self.assertIn('format=csv', act_csv['url'])
        self.assertIn('format=xlsx', act_xlsx['url'])
        self.assertEqual(act_riwayat['res_model'], 'gumijus.stok.harian')
