from datetime import date

from odoo.exceptions import AccessError
from odoo.tests.common import TransactionCase


class TestPengolahanDataset(TransactionCase):
    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        cls.company = cls.env.company
        cls.cabang = cls.env['stock.warehouse'].create({
            'name': 'Tubagus Ismail Proses Test',
            'code': 'TB2',
            'company_id': cls.company.id,
        })
        categ_menu = cls.env['product.category'].create({'name': 'Menu Jus Test'})
        menu_tmpl = cls.env['product.template'].create({
            'name': 'Jus Mangga Proses Test',
            'default_code': 'MNU-PROC',
            'categ_id': categ_menu.id,
            'detailed_type': 'product',
        })
        cls.menu = menu_tmpl.product_variant_id
        group_pjo = cls.env.ref('gumijus_prediction.group_gumijus_pjo')
        group_cofounder = cls.env.ref('gumijus_prediction.group_gumijus_cofounder')
        group_user = cls.env.ref('base.group_user')

        def make_user(name, login, groups):
            return cls.env['res.users'].create({
                'name': name,
                'login': login,
                'groups_id': [(6, 0, [group_user.id] + [group.id for group in groups])],
            })

        cls.user_pjo = make_user('PJO Test', 'pjo_gumijus_process_test', [group_pjo])
        cls.user_cofounder = make_user(
            'Co-founder Test', 'cofounder_gumijus_process_test', [group_cofounder])

    def _dataset(self, tanggal, porsi=10.0, sumber='Penjualan', suhu=0.0,
                 hujan=0.0, bahan=None, **kwargs):
        if bahan is False:
            id_bahan = False
        elif bahan is None:
            id_bahan = self.menu.id
        else:
            id_bahan = bahan.id
        vals = {
            'tanggal': tanggal,
            'id_cabang': self.cabang.id,
            'id_bahan': id_bahan,
            'est_porsi_terjual': porsi,
            'suhu': suhu,
            'curah_hujan': hujan,
            'sumber': sumber,
            'status_validasi': 'valid',
        }
        vals.update(kwargs)
        return self.env['gumijus.dataset'].create(vals)

    def test_proses_menggabungkan_cuaca(self):
        sales = self._dataset(date(2026, 11, 1), porsi=40.0)
        weather = self._dataset(
            date(2026, 11, 1), porsi=0.0, sumber='Cuaca', bahan=False,
            suhu=26.5, hujan=3.0)
        hasil = self.env['gumijus.dataset']._proses_dataset()
        self.assertEqual(hasil['diproses'], 2)
        self.assertEqual(hasil['tergabung'], 1)
        self.assertEqual(hasil['duplikat'], 0)
        sales.invalidate_recordset()
        weather.invalidate_recordset()
        self.assertTrue(sales.is_merged)
        self.assertEqual(sales.sumber, 'Gabungan')
        self.assertEqual(sales.status_proses, 'tergabung')
        self.assertEqual(sales.suhu, 26.5)
        self.assertEqual(sales.curah_hujan, 3.0)
        self.assertFalse(weather.is_merged)
        self.assertEqual(weather.sumber, 'Cuaca')
        self.assertEqual(weather.status_proses, 'tergabung')

    def test_proses_tanpa_cuaca(self):
        sales = self._dataset(date(2026, 11, 1), porsi=40.0)
        hasil = self.env['gumijus.dataset']._proses_dataset()
        self.assertEqual(hasil['sebagian'], 1)
        self.assertEqual(hasil['tanpa_cuaca'], 1)
        sales.invalidate_recordset()
        self.assertTrue(sales.is_merged)
        self.assertEqual(sales.status_proses, 'sebagian')
        self.assertIn('Cuaca tidak ditemukan', sales.catatan_proses)

    def test_proses_membersihkan_nilai(self):
        sales = self._dataset(date(2026, 11, 1), porsi=-5.0)
        weather = self._dataset(
            date(2026, 11, 1), porsi=0.0, sumber='Cuaca', bahan=False,
            suhu=80.0, hujan=-1.0)
        hasil = self.env['gumijus.dataset']._proses_dataset()
        self.assertEqual(hasil['negatif'], 2)
        sales.invalidate_recordset()
        weather.invalidate_recordset()
        self.assertEqual(sales.est_porsi_terjual, 0.0)
        self.assertEqual(weather.suhu, 0.0)
        self.assertEqual(weather.curah_hujan, 0.0)

    def test_proses_menghapus_duplikat(self):
        first = self._dataset(date(2026, 11, 1), porsi=10.0)
        second = self._dataset(date(2026, 11, 1), porsi=20.0)
        hasil = self.env['gumijus.dataset']._proses_dataset()
        self.assertEqual(hasil['duplikat'], 1)
        self.assertFalse(first.exists())
        self.assertTrue(second.exists())
        self.assertEqual(
            self.env['gumijus.dataset'].search_count([
                ('sumber', 'in', ['Penjualan', 'Gabungan'])]), 1)

    def test_proses_idempoten(self):
        self._dataset(date(2026, 11, 1), porsi=40.0)
        self._dataset(
            date(2026, 11, 1), porsi=0.0, sumber='Cuaca', bahan=False,
            suhu=26.5, hujan=3.0)
        self.env['gumijus.dataset']._proses_dataset()
        jumlah_awal = self.env['gumijus.dataset'].search_count([])
        hasil = self.env['gumijus.dataset']._proses_dataset()
        self.assertEqual(hasil['duplikat'], 0)
        self.assertEqual(self.env['gumijus.dataset'].search_count([]), jumlah_awal)

    def test_service_gabungkan_penjualan_dan_cuaca(self):
        self._dataset(date(2026, 11, 1), porsi=40.0)
        self._dataset(
            date(2026, 11, 1), porsi=0.0, sumber='Cuaca', bahan=False,
            suhu=26.5, hujan=3.0)
        self.env['gumijus.dataset']._proses_dataset()
        rows = self.env['gumijus.service.agregasi.data'].gabungkan_penjualan_dan_cuaca()
        self.assertEqual(len(rows), 1)
        self.assertEqual(rows[0]['jumlah_terjual'], 40)
        self.assertEqual(rows[0]['suhu'], 26.5)
        self.assertEqual(rows[0]['curah_hujan'], 3.0)

    def test_prediksi_tidak_double_count(self):
        self._dataset(
            date(2026, 11, 1), porsi=10.0, sumber='Gabungan', is_merged=True,
            status_proses='tergabung')
        self._dataset(date(2026, 11, 1), porsi=99.0, sumber='Penjualan')
        result = self.env['gumijus.service.prediksi'].prediksi_penjualan(
            cabang_id=self.cabang.id)
        self.assertEqual(len(result), 1)
        self.assertEqual(result[0]['estimasi_porsi'], 10.0)

    def test_wizard_pengolahan(self):
        self._dataset(date(2026, 11, 1), porsi=40.0)
        self._dataset(
            date(2026, 11, 1), porsi=0.0, sumber='Cuaca', bahan=False,
            suhu=26.5, hujan=3.0)
        wizard = self.env['gumijus.pengolahan.dataset'].create({
            'id_cabang': self.cabang.id,
        })
        wizard.action_proses()
        self.assertEqual(wizard.state, 'done')
        self.assertEqual(wizard.jumlah_diproses, 2)
        self.assertEqual(wizard.jumlah_tergabung, 1)
        self.assertIn('baris diperiksa', wizard.hasil)

    def test_pjo_dapat_memproses(self):
        self._dataset(date(2026, 11, 1), porsi=40.0)
        hasil = self.env['gumijus.dataset'].with_user(
            self.user_pjo)._proses_dataset()
        self.assertEqual(hasil['diproses'], 1)

    def test_cofounder_tidak_dapat_memproses(self):
        self._dataset(date(2026, 11, 1), porsi=40.0)
        with self.assertRaises(AccessError):
            self.env['gumijus.dataset'].with_user(
                self.user_cofounder)._proses_dataset()
