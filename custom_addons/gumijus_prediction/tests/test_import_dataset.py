import base64
import io

from odoo.exceptions import AccessError
from odoo.tests.common import TransactionCase


class TestImportDataset(TransactionCase):
    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        cls.company = cls.env.company
        cls.cabang = cls.env['stock.warehouse'].create({
            'name': 'Tubagus Ismail Test',
            'code': 'TBT',
            'company_id': cls.company.id,
        })
        categ_raw = cls.env['product.category'].create({'name': 'Bahan Baku Test'})
        categ_menu = cls.env['product.category'].create({'name': 'Menu Jus Test'})
        menu_tmpl = cls.env['product.template'].create({
            'name': 'Jus Mangga Test',
            'default_code': 'MNU-TEST',
            'categ_id': categ_menu.id,
            'detailed_type': 'product',
        })
        bahan_tmpl = cls.env['product.template'].create({
            'name': 'Mangga Test',
            'default_code': 'BHN-TEST',
            'categ_id': categ_raw.id,
            'detailed_type': 'product',
        })
        cls.menu = menu_tmpl.product_variant_id
        cls.bahan = bahan_tmpl.product_variant_id
        group_pjo = cls.env.ref('gumijus_prediction.group_gumijus_pjo')
        group_cofounder = cls.env.ref('gumijus_prediction.group_gumijus_cofounder')
        group_staf = cls.env.ref('gumijus_prediction.group_gumijus_staf')
        group_user = cls.env.ref('base.group_user')

        def make_user(name, login, groups):
            return cls.env['res.users'].create({
                'name': name,
                'login': login,
                'groups_id': [(6, 0, [group_user.id] + [group.id for group in groups])],
            })

        cls.user_pjo = make_user('PJO Test', 'pjo_gumijus_test', [group_pjo])
        cls.user_cofounder = make_user(
            'Co-founder Test', 'cofounder_gumijus_test', [group_cofounder])
        cls.user_staf = make_user('Staf Test', 'staf_gumijus_test', [group_staf])

    def _log(self, jenis, content, filename='test.csv', cabang=None):
        cabang = cabang or self.cabang
        return self.env['gumijus.import.log'].create({
            'name': 'Test %s' % jenis,
            'jenis_berkas': jenis,
            'id_cabang': cabang.id,
            'file_name': filename,
            'file_data': base64.b64encode(content.encode('utf-8')).decode('ascii'),
        })

    def _penjualan_csv(self, rows):
        lines = ['tanggal,id_cabang,id_menu,jumlah_terjual']
        lines.extend(rows)
        return '\n'.join(lines) + '\n'

    def _dataset_count(self):
        return self.env['gumijus.dataset'].search_count([])

    def test_validasi_kolom_wajib_hilang(self):
        log = self._log(
            'stok_bom', 'id_bahan,stok\nMangga Test,120\n')
        log.action_validasi()
        self.assertEqual(log.status, 'ditolak')
        self.assertEqual(log.jumlah_baris, 0)
        self.assertEqual(log.jumlah_baris_ditolak, 0)
        self.assertIn('kuantitas_per_porsi', log.pesan_galat)
        self.assertIn('baris 1', log.pesan_galat)
        self.assertIn('Kolom wajib', log.pesan_galat)
        self.assertEqual(self._dataset_count(), 0)

    def test_validasi_nilai_negatif(self):
        log = self._log('penjualan', self._penjualan_csv([
            '2026-11-01,TBT,Jus Mangga Test,40',
            '2026-11-02,TBT,Jus Mangga Test,-12',
        ]))
        log.action_validasi()
        self.assertEqual(log.status, 'ditolak')
        self.assertIn("jumlah_terjual", log.pesan_galat)
        self.assertIn('baris 3', log.pesan_galat)
        self.assertIn('negatif', log.pesan_galat)
        self.assertEqual(self._dataset_count(), 0)

    def test_impor_tidak_valid_tidak_mengubah_dataset(self):
        log = self._log('penjualan', self._penjualan_csv([
            '2026-11-01,TBT,Jus Mangga Test,40',
            '2026-11-02,TBT,Jus Mangga Test,-12',
        ]))
        hasil = log.action_impor()
        self.assertEqual(log.status, 'ditolak')
        self.assertIsInstance(hasil, dict)
        self.assertEqual(self._dataset_count(), 0)

    def test_impor_penjualan_valid(self):
        log = self._log('penjualan', self._penjualan_csv([
            '2026-11-01,TBT,Jus Mangga Test,40',
            '2026-11-02,TBT,Jus Mangga Test,45',
        ]))
        log.action_impor()
        self.assertEqual(log.status, 'valid')
        self.assertEqual(log.jumlah_baris_valid, 2)
        records = self.env['gumijus.dataset'].search([], order='tanggal')
        self.assertEqual(len(records), 2)
        self.assertEqual(records[0].est_porsi_terjual, 40.0)
        self.assertEqual(records[0].sumber, 'Penjualan')
        self.assertFalse(records[0].is_merged)
        self.assertEqual(records[0].status_proses, 'mentah')
        self.assertEqual(records[0].id_bahan, self.menu)
        self.assertEqual(records[0].id_cabang, self.cabang)

    def test_impor_ulang_tidak_duplikat(self):
        content = self._penjualan_csv([
            '2026-11-01,TBT,Jus Mangga Test,40',
            '2026-11-02,TBT,Jus Mangga Test,45',
        ])
        self._log('penjualan', content).action_impor()
        self._log('penjualan', content).action_impor()
        self.assertEqual(self._dataset_count(), 2)

    def test_impor_cuaca_tidak_menimpa_penjualan(self):
        self._log('penjualan', self._penjualan_csv([
            '2026-11-01,TBT,Jus Mangga Test,40',
        ])).action_impor()
        cuaca = self._log(
            'cuaca',
            'tanggal,id_cabang,suhu,curah_hujan\n'
            '2026-11-01,TBT,26.5,3.0\n')
        cuaca.action_impor()
        sales = self.env['gumijus.dataset'].search([('sumber', '=', 'Penjualan')])
        weather = self.env['gumijus.dataset'].search([('sumber', '=', 'Cuaca')])
        self.assertEqual(len(sales), 1)
        self.assertEqual(len(weather), 1)
        self.assertEqual(weather.suhu, 26.5)
        self.assertEqual(weather.curah_hujan, 3.0)
        cuaca.action_impor()
        self.assertEqual(
            self.env['gumijus.dataset'].search_count([('sumber', '=', 'Cuaca')]), 1)

    def test_impor_stok_bom(self):
        log = self._log(
            'stok_bom',
            'id_bahan,kuantitas_per_porsi,stok\nMangga Test,0.20,120\n')
        log.action_impor()
        self.assertEqual(log.status, 'valid')
        self.assertEqual(log.jumlah_baris_valid, 1)
        reference = self.env['gumijus.stok.bom'].search([
            ('id_cabang', '=', self.cabang.id),
            ('id_bahan', '=', self.bahan.id),
        ])
        self.assertEqual(len(reference), 1)
        self.assertEqual(reference.kuantitas_per_porsi, 0.20)
        self.assertEqual(reference.stok, 120.0)
        self.assertEqual(self._dataset_count(), 0)

    def test_alias_kolom(self):
        log = self._log(
            'penjualan',
            'tanggal,id_cabang,menu,jml_penjualan\n'
            '2026-11-01,TBT,Jus Mangga Test,40\n')
        log.action_impor()
        self.assertEqual(log.status, 'valid')
        self.assertEqual(self._dataset_count(), 1)

    def test_csv_semicolon_decimal_comma(self):
        log = self._log(
            'stok_bom',
            'id_bahan;kuantitas_per_porsi;stok\nMangga Test;0,20;120,5\n')
        log.action_impor()
        self.assertEqual(log.status, 'valid')
        reference = self.env['gumijus.stok.bom'].search([
            ('id_bahan', '=', self.bahan.id)], limit=1)
        self.assertEqual(reference.kuantitas_per_porsi, 0.20)
        self.assertEqual(reference.stok, 120.5)

    def test_tanggal_tidak_valid(self):
        log = self._log('penjualan', self._penjualan_csv([
            '01-11-2026,TBT,Jus Mangga Test,40',
            '2026-11-02,TBT,Jus Mangga Test,45',
        ]))
        log.action_validasi()
        self.assertEqual(log.status, 'valid')
        log2 = self._log('penjualan', self._penjualan_csv([
            '31/02/2026,TBT,Jus Mangga Test,40',
        ]))
        log2.action_validasi()
        self.assertEqual(log2.status, 'ditolak')
        self.assertIn('bukan tanggal yang valid', log2.pesan_galat)

    def test_cabang_tidak_ditemukan(self):
        log = self._log('penjualan', self._penjualan_csv([
            '2026-11-01,XXX,Jus Mangga Test,40',
        ]))
        log.action_validasi()
        self.assertEqual(log.status, 'ditolak')
        self.assertIn("Cabang 'XXX'", log.pesan_galat)

    def test_xlsx(self):
        try:
            import xlsxwriter
        except ImportError:
            self.skipTest('xlsxwriter tidak tersedia')
        output = io.BytesIO()
        workbook = xlsxwriter.Workbook(output, {'in_memory': True})
        sheet = workbook.add_worksheet('Data')
        sheet.write_row(0, 0, ['tanggal', 'id_cabang', 'id_menu', 'jumlah_terjual'])
        sheet.write_row(1, 0, ['2026-11-01', 'TBT', 'Jus Mangga Test', 40])
        workbook.close()
        log = self._log('penjualan', '', filename='test.xlsx')
        log.file_data = base64.b64encode(output.getvalue()).decode('ascii')
        log.action_impor()
        self.assertEqual(log.status, 'valid')
        self.assertEqual(self._dataset_count(), 1)

    def test_pjo_dapat_impor(self):
        log = self._log('penjualan', self._penjualan_csv([
            '2026-11-01,TBT,Jus Mangga Test,40',
        ]))
        log.with_user(self.user_pjo).action_impor()
        self.assertEqual(log.status, 'valid')
        self.assertEqual(self._dataset_count(), 1)

    def test_cofounder_tidak_dapat_membuat_impor(self):
        with self.assertRaises(AccessError):
            self.env['gumijus.import.log'].with_user(self.user_cofounder).create({
                'name': 'Akses Ditolak',
                'jenis_berkas': 'penjualan',
            })

    def test_staf_tidak_dapat_membaca_dataset(self):
        with self.assertRaises(AccessError):
            self.env['gumijus.dataset'].with_user(self.user_staf).search([])
