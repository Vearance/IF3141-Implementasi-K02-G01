from datetime import date, datetime

from odoo.addons.gumijus_prediction.models.model_version import GumijusModelVersion
from odoo.addons.gumijus_prediction.models.models import GumijusPrediksi, GumijusRekomendasi
from odoo.exceptions import AccessError, ValidationError
from odoo.tests.common import TransactionCase


class TestDashboardEvaluasi(TransactionCase):
    """Pengujian F-10 (dashboard, UC-05) dan F-11 (evaluasi akurasi WAPE, UC-06, QR-06)."""

    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        company = cls.env.company
        cls.wh_a = cls.env['stock.warehouse'].create({'name': 'Cabang A F10', 'code': 'AF1', 'company_id': company.id})
        cls.wh_b = cls.env['stock.warehouse'].create({'name': 'Cabang B F10', 'code': 'BF1', 'company_id': company.id})
        categ = cls.env['product.category'].search([('name', '=', 'Bahan Baku')], limit=1) \
            or cls.env['product.category'].create({'name': 'Bahan Baku'})
        cls.bahan = cls.env['product.template'].create({
            'name': 'Mangga F10', 'categ_id': categ.id, 'detailed_type': 'product',
        }).product_variant_id

        def make_user(login, group):
            return cls.env['res.users'].create({
                'name': login, 'login': login, 'company_id': company.id,
                'company_ids': [(6, 0, [company.id])],
                'groups_id': [(6, 0, [cls.env.ref('base.group_user').id, cls.env.ref(group).id])],
            })

        cls.pjo = make_user('pjo_f10', 'gumijus_prediction.group_gumijus_pjo')
        cls.cofounder = make_user('cofounder_f10', 'gumijus_prediction.group_gumijus_cofounder')
        cls.pengembang = make_user('pengembang_f10', 'gumijus_prediction.group_gumijus_pengembang')
        cls.staf = make_user('staf_f10', 'gumijus_prediction.group_gumijus_staf')

        pelatihan = cls.env['gumijus.pelatihan'].create({'name': 'Pelatihan F10', 'versi_model': 'vF10'})
        cls.versi = super(GumijusModelVersion, cls.env['gumijus.model.version']).create({
            'version': 'vF10', 'pelatihan_id': pelatihan.id, 'company_id': company.id, 'payload': {'k': 1},
            'payload_sha256': 'x', 'roster': {'k': 1}, 'training_metadata': {'k': 1}, 'evaluation_metadata': {'k': 1},
            'state': 'active',
        })

    def _run(self, cabang, prediksi, as_of=datetime(2026, 11, 1), stok=0.0):
        """Run terverifikasi dengan prediksi harian {tanggal: kuantitas}."""
        run = self.env['gumijus.prediksi'].create({
            'name': 'Run F10', 'id_cabang': cabang.id,
            'periode_mulai': min(prediksi), 'periode_selesai': max(prediksi),
        })
        super(GumijusPrediksi, run).write({
            'model_version_id': self.versi.id, 'input_snapshot': {'k': 1}, 'input_fingerprint': 'f',
            'status': 'selesai', 'as_of': as_of,
        })
        super(GumijusRekomendasi, self.env['gumijus.rekomendasi']).create([{
            'prediksi_id': run.id, 'periode': day, 'id_cabang': cabang.id, 'id_bahan': self.bahan.id,
            'estimasi_kebutuhan': qty, 'stok_saat_ini': stok, 'saldo_akhir_proyeksi': 0.0,
            'snapshot_uom_id': self.bahan.uom_id.id, 'snapshot_uom_label': self.bahan.uom_id.name,
            'terkelola': True,
        } for day, qty in prediksi.items()])
        return run

    def _aktual(self, cabang, pakai):
        for day, qty in pakai.items():
            self.env['gumijus.stok.harian'].create({
                'tanggal': day, 'id_cabang': cabang.id, 'id_bahan': self.bahan.id,
                'saldo_awal': qty, 'jml_pakai': qty,
            })

    def _evaluasi(self, user=None, cabang=None, mulai=date(2026, 10, 1), selesai=date(2026, 10, 31)):
        service = self.env['gumijus.service.evaluasi.model'].with_user(user or self.pjo)
        return service.evaluasi_akurasi(cabang.ids if cabang else [], mulai, selesai)

    def test_wape_dihitung_per_pasangan_bukan_dari_total(self):
        d1, d2, d3 = date(2026, 10, 1), date(2026, 10, 2), date(2026, 10, 3)
        self._run(self.wh_a, {d1: 10.0, d2: 20.0, d3: 30.0})
        self._aktual(self.wh_a, {d1: 12.0, d2: 18.0, d3: 30.0})
        evaluasi = self._evaluasi(cabang=self.wh_a)
        self.assertEqual(len(evaluasi), 1)
        # total prediksi = total aktual = 60 -> variance 0, tetapi |2|+|2|+|0| / 60 = 6,67%
        self.assertEqual(evaluasi.variance, 0.0)
        self.assertAlmostEqual(evaluasi.nilai_wape, 4 / 60 * 100, delta=0.01)
        self.assertEqual(evaluasi.status_model, 'ok')

    def test_wape_di_atas_ambang_perlu_pelatihan_ulang(self):
        d1, d2 = date(2026, 10, 1), date(2026, 10, 2)
        self._run(self.wh_b, {d1: 10.0, d2: 10.0})
        self._aktual(self.wh_b, {d1: 20.0, d2: 5.0})
        evaluasi = self._evaluasi(cabang=self.wh_b)
        self.assertAlmostEqual(evaluasi.nilai_wape, 60.0, delta=0.01)
        self.assertEqual(evaluasi.variance, -5.0)
        self.assertEqual(evaluasi.status_model, 'retrain')

    def test_run_terbaru_dipakai_per_hari(self):
        day = date(2026, 10, 1)
        self._run(self.wh_a, {day: 100.0}, as_of=datetime(2026, 9, 1))
        self._run(self.wh_a, {day: 10.0}, as_of=datetime(2026, 9, 2))
        self._aktual(self.wh_a, {day: 10.0})
        self.assertAlmostEqual(self._evaluasi(cabang=self.wh_a).nilai_wape, 0.0, delta=0.01)

    def test_data_belum_tersedia_tidak_membuat_baris(self):
        day = date(2026, 10, 1)
        self._run(self.wh_a, {day: 10.0})  # prediksi saja, tanpa pemakaian aktual
        self.assertFalse(self._evaluasi())
        self._aktual(self.wh_b, {day: 5.0})  # aktual saja, tanpa prediksi
        self.assertFalse(self._evaluasi(cabang=self.wh_b))
        self.assertFalse(self._evaluasi(mulai=date(2027, 1, 1), selesai=date(2027, 1, 31)))

    def test_hitung_ulang_memperbarui_baris_yang_sama(self):
        day = date(2026, 10, 1)
        self._run(self.wh_a, {day: 10.0})
        self._aktual(self.wh_a, {day: 20.0})
        pertama = self._evaluasi(cabang=self.wh_a)
        kedua = self._evaluasi(cabang=self.wh_a)
        self.assertEqual(pertama, kedua)
        self.assertEqual(self.env['gumijus.evaluasi'].search_count([('id_cabang', '=', self.wh_a.id)]), 1)

    def test_periode_terbalik_ditolak(self):
        with self.assertRaises(ValidationError):
            self._evaluasi(mulai=date(2026, 10, 31), selesai=date(2026, 10, 1))

    def test_hak_akses_evaluasi_qr02(self):
        for user in (self.pjo, self.cofounder, self.pengembang):
            self._evaluasi(user=user)  # tidak boleh galat
            self.env['gumijus.evaluasi'].with_user(user).search([])
        with self.assertRaises(AccessError):
            self._evaluasi(user=self.staf)
        with self.assertRaises(AccessError):
            self.env['gumijus.evaluasi'].with_user(self.pengembang).create({
                'name': 'Manual', 'id_cabang': self.wh_a.id,
                'periode_mulai': date(2026, 10, 1), 'periode_selesai': date(2026, 10, 31)})

    def test_wizard_mengembalikan_hasil_evaluasi(self):
        day = date(2026, 10, 1)
        self._run(self.wh_a, {day: 10.0})
        self._aktual(self.wh_a, {day: 20.0})
        wizard = self.env['gumijus.evaluasi.wizard'].with_user(self.cofounder).create({
            'id_cabang': self.wh_a.id, 'periode_mulai': date(2026, 10, 1), 'periode_selesai': date(2026, 10, 31)})
        action = wizard.action_hitung()
        self.assertEqual(len(self.env['gumijus.evaluasi'].search(action['domain'])), 1)

    def test_dashboard_status_model_dari_evaluasi_terbaru_cabang_terpilih(self):
        day = date(2026, 10, 1)
        self._run(self.wh_a, {day: 10.0})
        self._run(self.wh_b, {day: 10.0})
        evaluasi = self.env['gumijus.evaluasi']
        for cabang, wape, selesai in (
                (self.wh_a, 40.0, date(2026, 9, 30)), (self.wh_a, 10.0, date(2026, 10, 31)),
                (self.wh_b, 30.0, date(2026, 10, 31))):
            evaluasi.create({
                'name': 'E', 'id_cabang': cabang.id, 'periode_mulai': date(2026, 10, 1),
                'periode_selesai': selesai, 'nilai_wape': wape})
        rekomendasi = self.env['gumijus.rekomendasi'].with_user(self.cofounder)
        semua = rekomendasi.get_dashboard_data()
        self.assertEqual(semua['branch_count'], 2)
        self.assertEqual(semua['model_status'], 'Perlu Pelatihan Ulang')
        self.assertIn('Cabang B F10', semua['model_note'])
        self.assertEqual(rekomendasi.get_dashboard_data(self.wh_a.id)['model_status'], 'OK')
        self.assertEqual(rekomendasi.get_dashboard_data(self.wh_b.id)['branch_count'], 1)

    def test_dashboard_status_stok_dan_filter_kosong(self):
        day = date(2026, 10, 1)
        self._run(self.wh_a, {day: 50.0}, stok=10.0)
        self.env['stock.quant']._update_available_quantity(self.bahan, self.wh_a.lot_stock_id, 10.0)
        rekomendasi = self.env['gumijus.rekomendasi'].with_user(self.pjo)
        data = rekomendasi.get_dashboard_data(self.wh_a.id, '2026-10', self.bahan.id)
        self.assertEqual(data['stock_summary'][0]['status'], 'Perlu Pengadaan')
        kosong = rekomendasi.get_dashboard_data(self.wh_a.id, '2027-01', self.bahan.id)
        self.assertEqual(kosong['procurement'], [])
        self.assertIsNone(kosong['totals'])
