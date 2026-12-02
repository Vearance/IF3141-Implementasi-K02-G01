from datetime import date

from odoo import api, models
from odoo.exceptions import AccessError


class GumijusServiceMasterDanStok(models.AbstractModel):
    _name = 'gumijus.service.master.stok'
    _description = 'Layanan Master dan Stok'

    @api.model
    def periksa_hak_akses(self, cabang_id=False, operasi='baca'):
        """Verifikasi kewenangan peran dan isolasi cabang (QR-02, UC-02)."""
        if self.env.su:
            return True
        user = self.env.user
        is_pjo = user.has_group('gumijus_prediction.group_gumijus_pjo')
        is_staf = user.has_group('gumijus_prediction.group_gumijus_staf')
        is_cofounder = user.has_group('gumijus_prediction.group_gumijus_cofounder')
        is_pengembang = user.has_group('gumijus_prediction.group_gumijus_pengembang')

        if operasi == 'master':
            if not is_pjo:
                raise AccessError(
                    'Akses ditolak: pengelolaan master bahan baku dan resep (BoM) '
                    'hanya diizinkan bagi Penanggung Jawab Operasional (JB-02).')
            return True

        if operasi == 'hapus':
            if not is_pjo:
                raise AccessError(
                    'Akses ditolak: penghapusan catatan stok harian hanya diizinkan '
                    'bagi Penanggung Jawab Operasional (JB-02).')
            return True

        if operasi == 'tulis':
            if is_pjo:
                return True
            if not is_staf:
                raise AccessError(
                    'Akses ditolak: pencatatan dan pembaruan stok harian hanya '
                    'diizinkan bagi Staf Cabang (JB-04) atau Penanggung Jawab Operasional (JB-02).')
            if not user.gumijus_cabang_id:
                raise AccessError(
                    'Akses ditolak: akun Staf Cabang belum memiliki penugasan Cabang Gumijus.')
            if cabang_id and int(cabang_id) != user.gumijus_cabang_id.id:
                raise AccessError(
                    'Akses ditolak: Staf Cabang hanya berwenang mengelola stok pada '
                    'cabang penugasannya (%s).' % user.gumijus_cabang_id.name)
            return True

        if operasi == 'rekap':
            if is_pjo:
                return True
            if not is_staf:
                raise AccessError(
                    'Akses ditolak: laporan rekapitulasi dan ekspor stok cabang '
                    'hanya diizinkan bagi Staf Cabang (JB-04) dan Penanggung Jawab Operasional (JB-02).')
            if not user.gumijus_cabang_id:
                raise AccessError(
                    'Akses ditolak: akun Staf Cabang belum memiliki penugasan Cabang Gumijus.')
            if cabang_id and int(cabang_id) != user.gumijus_cabang_id.id:
                raise AccessError(
                    'Akses ditolak: Staf Cabang hanya berwenang mengakses rekapitulasi '
                    'cabangnya sendiri (%s).' % user.gumijus_cabang_id.name)
            return True

        # operasi == 'baca'
        if is_pjo or is_cofounder or is_pengembang:
            return True
        if is_staf:
            if not user.gumijus_cabang_id:
                raise AccessError(
                    'Akses ditolak: akun Staf Cabang belum memiliki penugasan Cabang Gumijus.')
            if cabang_id and int(cabang_id) != user.gumijus_cabang_id.id:
                raise AccessError(
                    'Akses ditolak: Staf Cabang tidak dapat membaca data persediaan cabang lain.')
            return True
        raise AccessError(
            'Akses ditolak: akun tidak memiliki peran yang berwenang pada sistem Gumijus.')

    @api.model
    def periksa_akses_data_pribadi(self):
        """Batasi akses informasi kontak/identitas pribadi pemasok sesuai UU PDP (CR-02)."""
        if self.env.su:
            return True
        user = self.env.user
        if not (
            user.has_group('gumijus_prediction.group_gumijus_pjo')
            or user.has_group('gumijus_prediction.group_gumijus_cofounder')
        ):
            raise AccessError(
                'Akses ditolak (CR-02): informasi identitas dan kontak pribadi pemasok '
                'hanya dapat diakses oleh Co-founder (JB-01) dan Penanggung Jawab Operasional (JB-02).')
        return True

    @api.model
    def ambil_kontak_pemasok(self, partner_id):
        self.periksa_akses_data_pribadi()
        partner = self.env['res.partner'].sudo().browse(int(partner_id))
        return {
            'id': partner.id,
            'name': partner.name or '',
            'phone': partner.phone or '',
            'mobile': partner.mobile or '',
            'email': partner.email or '',
            'city': partner.city or '',
        }

    @api.model
    def kelola_bahan_baku(self, vals):
        self.periksa_hak_akses(operasi='master')
        return self.env['product.template'].create(vals)

    @api.model
    def kelola_bom(self, vals):
        self.periksa_hak_akses(operasi='master')
        return self.env['mrp.bom'].create(vals)

    @api.model
    def catat_mutasi_stok(self, vals):
        cabang_id = vals.get('id_cabang') if isinstance(vals, dict) else False
        self.periksa_hak_akses(cabang_id=cabang_id, operasi='tulis')
        return self.env['gumijus.stok.harian'].create(vals)

    @api.model
    def perbarui_stok_aktual(self, stok_id):
        stok = self.env['gumijus.stok.harian'].browse(stok_id)
        self.periksa_hak_akses(cabang_id=stok.id_cabang.id, operasi='tulis')
        if stok.status_closing != 'closing':
            stok.action_closing()
        return stok.stok_aktual

    @api.model
    def susun_rekapitulasi(self, cabang_id=False, bahan_id=False):
        self.periksa_hak_akses(cabang_id=cabang_id, operasi='rekap')
        user = self.env.user
        domain = []
        if (
            not self.env.su
            and user.has_group('gumijus_prediction.group_gumijus_staf')
            and not user.has_group('gumijus_prediction.group_gumijus_pjo')
        ):
            domain.append(('id_cabang', '=', user.gumijus_cabang_id.id))
        elif cabang_id:
            domain.append(('id_cabang', '=', int(cabang_id)))
        if bahan_id:
            domain.append(('id_bahan', '=', int(bahan_id)))
        records = self.env['gumijus.rekap.stok'].search(
            domain, order='id_cabang, id_bahan')
        return [
            {
                'id': rec.id,
                'id_cabang': rec.id_cabang.id,
                'cabang': rec.id_cabang.name or '',
                'id_bahan': rec.id_bahan.id,
                'bahan': rec.id_bahan.name or '',
                'saldo_awal_terakhir': rec.saldo_awal_terakhir,
                'jml_masuk': rec.jml_masuk,
                'jml_pakai': rec.jml_pakai,
                'sisa_stok': rec.sisa_stok,
                'satuan': rec.satuan.name or '',
                'tanggal_terakhir': rec.tanggal_terakhir,
                'jumlah_catatan': rec.jumlah_catatan,
                'jumlah_closing': rec.jumlah_closing,
                'status_stok': rec.status_stok,
            }
            for rec in records
        ]


class GumijusServiceAgregasiData(models.AbstractModel):
    _name = 'gumijus.service.agregasi.data'
    _description = 'Layanan Agregasi Data'

    @api.model
    def validasi_berkas(self, import_log_id):
        log = self.env['gumijus.import.log'].browse(import_log_id)
        log.action_validasi()
        return {
            'status': log.status,
            'jumlah_baris': log.jumlah_baris,
            'jumlah_baris_valid': log.jumlah_baris_valid,
            'jumlah_baris_ditolak': log.jumlah_baris_ditolak,
            'pesan_galat': log.pesan_galat,
        }

    @api.model
    def impor_berkas(self, import_log_id):
        log = self.env['gumijus.import.log'].browse(import_log_id)
        log.action_impor()
        return {
            'status': log.status,
            'jumlah_baris': log.jumlah_baris,
            'jumlah_baris_valid': log.jumlah_baris_valid,
            'jumlah_baris_ditolak': log.jumlah_baris_ditolak,
            'pesan_galat': log.pesan_galat,
            'ringkasan': log.ringkasan,
        }

    @api.model
    def bersihkan_data(self, dataset_ids=None):
        domain = [('id', 'in', dataset_ids)] if dataset_ids else []
        rows = self.env['gumijus.dataset'].search(domain)
        jumlah = self.env['gumijus.dataset']._bersihkan_rows(rows)
        return {
            'jumlah_diperiksa': len(rows),
            'jumlah_dibersihkan': jumlah,
        }

    @api.model
    def proses_dataset(self, cabang_id=False, tanggal_mulai=False, tanggal_selesai=False):
        return self.env['gumijus.dataset']._proses_dataset(
            cabang_id=cabang_id,
            tanggal_mulai=tanggal_mulai,
            tanggal_selesai=tanggal_selesai,
        )

    @api.model
    def gabungkan_penjualan_dan_cuaca(self, cabang_id=False, tanggal_mulai=False, tanggal_selesai=False):
        domain = []
        if cabang_id:
            domain.append(('id_cabang', '=', cabang_id))
        if tanggal_mulai:
            domain.append(('tanggal', '>=', tanggal_mulai))
        if tanggal_selesai:
            domain.append(('tanggal', '<=', tanggal_selesai))
        merged = self.env['gumijus.dataset'].search(
            domain + [('sumber', '=', 'Gabungan')],
            order='tanggal, id_cabang, id_bahan')
        if merged:
            return [
                {
                    'tanggal': row.tanggal,
                    'id_cabang': row.id_cabang.id,
                    'cabang': row.id_cabang.name,
                    'id_bahan': row.id_bahan.id if row.id_bahan else False,
                    'menu': row.id_bahan.name if row.id_bahan else '',
                    'jumlah_terjual': row.jumlah_terjual,
                    'suhu': row.suhu,
                    'curah_hujan': row.curah_hujan,
                }
                for row in merged
            ]
        rows = self.env['gumijus.dataset'].search(
            domain + [('sumber', 'in', ['Penjualan', 'Cuaca'])],
            order='tanggal, id_cabang')
        hasil = {}
        for row in rows:
            key = (row.tanggal, row.id_cabang.id)
            data = hasil.setdefault(key, {
                'tanggal': row.tanggal,
                'id_cabang': row.id_cabang.id,
                'cabang': row.id_cabang.name,
                'jumlah_terjual': 0,
                'suhu': row.suhu,
                'curah_hujan': row.curah_hujan,
            })
            if row.sumber == 'Penjualan':
                data['jumlah_terjual'] += row.jumlah_terjual
            else:
                data['suhu'] = row.suhu
                data['curah_hujan'] = row.curah_hujan
        return list(hasil.values())


class GumijusServicePrediksi(models.AbstractModel):
    _name = 'gumijus.service.prediksi'
    _description = 'Layanan Prediksi'

    @api.model
    def prediksi_penjualan(self, cabang_id=False, periode=False):
        domain = [('id_bahan', '!=', False)]
        if cabang_id:
            domain.append(('id_cabang', '=', cabang_id))
        if periode:
            try:
                tahun, bulan = [int(x) for x in str(periode).split('-')]
                awal = date(tahun, bulan, 1)
                akhir = date(tahun + (bulan // 12), (bulan % 12) + 1, 1)
                domain += [('tanggal', '>=', awal), ('tanggal', '<', akhir)]
            except Exception:
                pass
        merged = self.env['gumijus.dataset'].search(
            domain + [('sumber', '=', 'Gabungan')])
        penjualan = self.env['gumijus.dataset'].search(
            domain + [('sumber', '=', 'Penjualan')])
        merged_keys = {
            (row.tanggal, row.id_cabang.id, row.id_bahan.id)
            for row in merged if row.id_bahan
        }
        rows = list(merged) + [
            row for row in penjualan
            if (row.tanggal, row.id_cabang.id, row.id_bahan.id) not in merged_keys
        ]
        per_menu = {}
        for row in rows:
            if not row.id_bahan:
                continue
            per_menu.setdefault(row.id_bahan.id, []).append(row.est_porsi_terjual)
        return [
            {
                'id_menu': menu_id,
                'estimasi_porsi': sum(nilai) / len(nilai),
            }
            for menu_id, nilai in per_menu.items()
        ]

    @api.model
    def hitung_kebutuhan_bahan(self, menu_id, estimasi_porsi):
        bom = self.env['mrp.bom'].search(
            [('product_tmpl_id', '=', menu_id)], limit=1)
        hasil = []
        for line in bom.bom_line_ids:
            hasil.append({
                'id_bahan': line.product_id.id,
                'nama_bahan': line.product_id.name,
                'kebutuhan_kotor': line.product_qty * estimasi_porsi,
            })
        return hasil

    @api.model
    def hitung_rekomendasi_pengadaan(self, kebutuhan_kotor, stok_aktual):
        return max(0.0, kebutuhan_kotor - stok_aktual)


class GumijusServiceDashboard(models.AbstractModel):
    _name = 'gumijus.service.dashboard'
    _description = 'Layanan Dashboard'

    @api.model
    def periksa_hak_akses(self):
        """Verifikasi hak akses dashboard dan hasil rekomendasi (UC-05, QR-02)."""
        if self.env.su:
            return True
        user = self.env.user
        if not (
            user.has_group('gumijus_prediction.group_gumijus_pjo')
            or user.has_group('gumijus_prediction.group_gumijus_cofounder')
        ):
            raise AccessError(
                'Akses ditolak: dashboard estimasi kebutuhan dan rekomendasi pengadaan '
                'hanya dapat diakses oleh Co-founder (JB-01) dan Penanggung Jawab Operasional (JB-02).')
        return True

    @api.model
    def _data(self, cabang_id=False, periode=False, bahan_id=False):
        self.periksa_hak_akses()
        return self.env['gumijus.rekomendasi'].get_dashboard_data(
            cabang_id, periode, bahan_id)

    @api.model
    def susun_dashboard(self, cabang_id=False, periode=False, bahan_id=False):
        return self._data(cabang_id=cabang_id, periode=periode, bahan_id=bahan_id)

    @api.model
    def tampilkan_estimasi(self, cabang_id=False, periode=False, bahan_id=False):
        data = self._data(cabang_id, periode, bahan_id)
        return {
            'trend_labels': data['trend_labels'],
            'trend_series': data['trend_series'],
            'model_status': data['model_status'],
            'model_version': data['model_version'],
        }

    @api.model
    def tampilkan_status_stok(self, cabang_id=False, periode=False, bahan_id=False):
        return self._data(cabang_id, periode, bahan_id)['stock_summary']

    @api.model
    def tampilkan_cuaca_dan_rekomendasi(self, cabang_id=False, periode=False, bahan_id=False):
        data = self._data(cabang_id, periode, bahan_id)
        return {
            'weather': data['weather'],
            'procurement': data['procurement'],
        }


class GumijusServiceEvaluasiDanModel(models.AbstractModel):
    _name = 'gumijus.service.evaluasi.model'
    _description = 'Layanan Evaluasi dan Model'

    @api.model
    def hitung_deviasi_dan_wape(self, evaluasi_id):
        evaluasi = self.env['gumijus.evaluasi'].browse(evaluasi_id)
        return {
            'deviasi_total': evaluasi.deviasi_total,
            'nilai_wape': evaluasi.nilai_wape,
        }

    @api.model
    def validasi_ambang(self, evaluasi_id):
        evaluasi = self.env['gumijus.evaluasi'].browse(evaluasi_id)
        return {
            'nilai_wape': evaluasi.nilai_wape,
            'ambang_batas': evaluasi.ambang_batas,
            'perlu_retrain': evaluasi.perlu_retrain,
            'status_model': evaluasi.status_model,
        }

    @api.model
    def latih_ulang_model(self, pelatihan_id):
        pelatihan = self.env['gumijus.pelatihan'].browse(pelatihan_id)
        pelatihan.action_latih()
        return {
            'status': pelatihan.status,
            'versi_model': pelatihan.versi_model,
            'wape_per_cabang': [
                {
                    'id_cabang': line.id_cabang.id,
                    'nilai_wape': line.nilai_wape,
                    'status': line.status,
                }
                for line in pelatihan.line_ids
            ],
        }

    @api.model
    def perbarui_parameter(self, pelatihan_id, versi_model=False):
        pelatihan = self.env['gumijus.pelatihan'].browse(pelatihan_id)
        if versi_model:
            pelatihan.versi_model = versi_model
        pelatihan.action_simpan_versi()
        return pelatihan.versi_model
