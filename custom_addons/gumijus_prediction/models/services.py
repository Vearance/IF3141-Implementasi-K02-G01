import hashlib
import json
from datetime import date, datetime, timedelta, timezone
from zoneinfo import ZoneInfo

from odoo import api, models
from odoo.exceptions import AccessError, ValidationError

from .. import regression
from .prediction_inputs import _number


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
        return self.env["gumijus.prediction.inputs"]._single_menu_quantities(
            menu_id, estimasi_porsi)

    @api.model
    def hitung_rekomendasi_pengadaan(self, kebutuhan_kotor, stok_aktual):
        return max(0.0, kebutuhan_kotor - stok_aktual)

    @api.model
    def _prediction_now(self):
        """Server-side UTC clock. Only the test harness replaces this method."""
        return datetime.now(timezone.utc).replace(tzinfo=None)

    @api.model
    def _prediksi_harian(self, branch_id, model, weather):
        rows = []
        for menu_id, parameters in model["series"].items():
            try:
                outputs = regression.predict_series(parameters, weather)
            except ValueError as exc:
                raise ValidationError(f"Inferensi menu {menu_id} gagal: {exc}") from exc
            rows.extend(
                (day, branch_id, menu_id, _number(portions, "prediksi porsi", 0))
                for day, portions in outputs
            )
        return sorted(rows)

    @api.model
    def _project_stock(self, requirements, opening):
        balance = {ingredient: item["quantity"] for ingredient, item in opening.items()}
        results = []
        for row in sorted(requirements, key=lambda item: (item["date"], item["ingredient_id"])):
            ingredient = row["ingredient_id"]
            demand = row["quantity"]
            start = balance[ingredient]
            order = self.hitung_rekomendasi_pengadaan(demand, start)
            # The shortfall is assumed to be supplied that day, leaving zero carryover.
            ending = 0.0 if order else start - demand
            balance[ingredient] = ending
            results.append({**row, "opening": start, "procurement": order, "ending": ending})
        return results

    @api.model
    def _recipe_factors(self, recipes):
        return [
            {
                "menu": recipe["menu_variant_id"], "bom_id": recipe["bom_id"],
                "batch": recipe["batch_output"], "menu_uom": recipe["menu_uom_id"],
                "output_uom": recipe["output_uom_id"], "menu_to_output": recipe["menu_to_output"],
                "lines": [{key: value for key, value in line.items() if key != "ingredient_name"}
                          for line in recipe["lines"]],
            }
            for recipe in sorted(recipes, key=lambda item: item["menu_variant_id"])
        ]

    @api.model
    def _prepare_prediction_run(self, run):
        as_of = self._prediction_now()
        decision_date = as_of.replace(tzinfo=timezone.utc).astimezone(ZoneInfo("Asia/Jakarta")).date()
        start, end = run.periode_mulai, run.periode_selesai
        branch = run.id_cabang.id
        if not start or not end or end < start:
            raise ValidationError("Periode prediksi tidak valid.")
        if start < decision_date:
            raise ValidationError("Tanggal awal prediksi telah berlalu di Asia/Jakarta.")
        model = self.env["gumijus.model.version"]._load_active_branch(branch)
        if start <= date.fromisoformat(model["training"]["test_end"]):
            raise ValidationError("Target harus setelah tanggal terakhir data pengembangan model.")
        adapter = self.env["gumijus.prediction.inputs"]
        days = [start + timedelta(days=index) for index in range((end - start).days + 1)]
        forecasts = adapter._forecast(branch, days, as_of, run.forecast_source, strict_as_of=True)
        predictions = self._prediksi_harian(branch, model, forecasts)
        converted = adapter._gross_requirements(predictions)
        requirements = converted["requirements"]
        units = {row["ingredient_id"]: row["uom_id"] for row in requirements}
        if set(units) != set(model["roster"]["materials"]):
            raise ValidationError("Cakupan bahan dari BoM berbeda dari roster bahan paket aktif.")
        opening = adapter._opening_stock(branch, units, start, as_of, decision_date=decision_date)
        recipes = list(converted["recipes"].values())
        warnings = []
        changes = self._recipe_factors(recipes) != self._recipe_factors(model["evaluated_recipes"])
        if changes:
            warnings.append("Faktor atau referensi resep berubah sejak evaluasi. WAPE lama belum diverifikasi ulang.")
        oldest = max(item["age_days"] for item in opening.values())
        age_limit = self.env["ir.config_parameter"].sudo().get_param("gumijus.f09.max_stock_age_days")
        if age_limit:
            if not age_limit.isdecimal():
                raise ValidationError("Batas umur closing F-09 harus berupa jumlah hari nonnegatif.")
            if oldest > int(age_limit):
                raise ValidationError("Umur stok pembuka melewati batas yang ditetapkan.")
        if oldest > 1 or start > decision_date:
            warnings.append(f"Closing tertua berjarak {oldest} hari dari awal periode. Proyeksi mengasumsikan saldo tidak berubah selama jeda.")
        if start == decision_date:
            warnings.append("Prediksi hari ini mencakup kebutuhan satu hari penuh berdasarkan closing sebelum hari ini.")

        uom_labels = {unit.id: unit.name for unit in self.env["uom.uom"].browse(sorted(set(units.values())))}
        projection = self._project_stock(requirements, opening)
        computation = {
            "model_sha256": model["sha256"], "branch_id": branch, "roster": model["roster"],
            "period": [start, end], "weather": [
                [row["date"], row["temperature"], row["rainfall"]] for row in forecasts
            ],
            "recipes": self._recipe_factors(recipes),
            "opening": [[key, row["uom_id"], row["quantity"]] for key, row in sorted(opening.items())],
            "projection": "same_day_shortfall_supply",
        }

        def canonical(value):
            return json.dumps(value, sort_keys=True, ensure_ascii=False, allow_nan=False,
                              separators=(",", ":"), default=lambda item: item.isoformat())

        snapshot = json.loads(canonical({
            **computation, "as_of_utc": as_of.isoformat() + "Z",
            "model_version_id": model["model_version_id"], "version": model["version"],
            "development_period": model["training"], "forecast_revisions": forecasts,
            "recipe_snapshots": recipes, "recipe_changed": changes, "opening_snapshots": list(opening.values()),
            "units": [{"id": key, "label": value} for key, value in sorted(uom_labels.items())],
            "warnings": warnings,
        }))
        fingerprint = hashlib.sha256(canonical(computation).encode("utf-8")).hexdigest()
        return {
            "as_of": as_of, "version": model["version"], "model_version_id": model["model_version_id"],
            "predictions": predictions, "projection": projection, "unit_labels": uom_labels,
            "snapshot": snapshot, "fingerprint": fingerprint, "warnings": warnings,
        }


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
    def periksa_hak_akses_evaluasi(self):
        """Laporan evaluasi hanya untuk JB-01, JB-02, dan JB-05 (UC-06, QR-02)."""
        user = self.env.user
        if not self.env.su and not any(user.has_group('gumijus_prediction.' + group) for group in (
                'group_gumijus_pjo', 'group_gumijus_cofounder', 'group_gumijus_pengembang')):
            raise AccessError(
                'Akses ditolak: evaluasi akurasi hanya dapat diakses oleh Co-founder (JB-01), '
                'Penanggung Jawab Operasional (JB-02), dan Pengembang Model Prediksi (JB-05).')

    @api.model
    def evaluasi_akurasi(self, cabang_ids, periode_mulai, periode_selesai):
        """Bandingkan rekomendasi prediksi dengan pemakaian aktual dan simpan hasilnya per cabang (UC-06).

        WAPE = sum|prediksi - aktual| / sum aktual * 100 atas pasangan cabang-bahan-hari
        (bukan dari total, karena selisih positif dan negatif saling meniadakan pada variance).
        Cabang tanpa pasangan data atau tanpa pemakaian aktual tidak menghasilkan baris evaluasi.
        """
        self.periksa_hak_akses_evaluasi()
        if not periode_mulai or not periode_selesai or periode_selesai < periode_mulai:
            raise ValidationError('Periode evaluasi tidak valid.')
        tanggal = [('tanggal', '>=', periode_mulai), ('tanggal', '<=', periode_selesai)]
        cabang = [('id_cabang', 'in', list(cabang_ids))] if cabang_ids else []

        # Prediksi: run terverifikasi terbaru untuk setiap cabang-bahan-hari (sama dengan dashboard).
        prediksi = {}
        for row in self.env['gumijus.rekomendasi'].sudo().search(
                [('terkelola', '=', True)] + tanggal + cabang):
            run = row.prediksi_id
            key = (row.id_cabang.id, row.tanggal, row.id_bahan.id)
            rank = (run.as_of or datetime.min, run.id)
            if run.run_terverifikasi and (key not in prediksi or rank > prediksi[key][0]):
                qty = row.estimasi_kebutuhan
                if row.snapshot_uom_id != row.id_bahan.uom_id:  # stok harian memakai satuan produk
                    qty = row.snapshot_uom_id._compute_quantity(qty, row.id_bahan.uom_id)
                prediksi[key] = (rank, qty)
        aktual = {
            (rec.id_cabang.id, rec.tanggal, rec.id_bahan.id): rec.jml_pakai
            for rec in self.env['gumijus.stok.harian'].sudo().search(tanggal + cabang)
        }

        total = {}  # cabang -> [sum prediksi, sum aktual, sum |selisih|, jumlah pasangan]
        for key, (_rank, qty) in prediksi.items():
            if key in aktual:
                row = total.setdefault(key[0], [0.0, 0.0, 0.0, 0])
                row[0] += qty
                row[1] += aktual[key]
                row[2] += abs(qty - aktual[key])
                row[3] += 1

        evaluasi = self.env['gumijus.evaluasi'].sudo()
        hasil = evaluasi
        for cabang_id, (sum_prediksi, sum_aktual, sum_selisih, pasangan) in total.items():
            if sum_aktual <= 0:
                continue
            wh = self.env['stock.warehouse'].browse(cabang_id)
            vals = {
                'name': 'Evaluasi Akurasi %s s.d. %s - %s' % (periode_mulai, periode_selesai, wh.name),
                'total_aktual': sum_aktual,
                'total_prediksi': sum_prediksi,
                'nilai_wape': sum_selisih / sum_aktual * 100.0,
                'catatan': 'WAPE dihitung dari %d pasangan bahan-hari (prediksi vs pemakaian aktual).' % pasangan,
            }
            rec = evaluasi.search([
                ('id_cabang', '=', cabang_id), ('periode_mulai', '=', periode_mulai),
                ('periode_selesai', '=', periode_selesai)], limit=1)
            if rec:
                rec.write(vals)
            else:
                rec = evaluasi.create({
                    **vals, 'id_cabang': cabang_id,
                    'periode_mulai': periode_mulai, 'periode_selesai': periode_selesai})
            hasil |= rec
        return self.env['gumijus.evaluasi'].browse(hasil.ids)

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
                    'nilai_wape': line.nilai_wape if line.status != 'tidak_terukur' else None,
                    'status': line.status,
                }
                for line in pelatihan.line_ids
            ],
        }

    @api.model
    def perbarui_parameter(self, pelatihan_id, versi_model=False):
        pelatihan = self.env['gumijus.pelatihan'].browse(pelatihan_id)
        pelatihan._lock_training('write')
        pelatihan.ensure_one()
        if versi_model and versi_model != pelatihan.versi_model:
            raise ValidationError('Argumen versi harus sama dengan identitas kandidat.')
        pelatihan.action_simpan_versi()
        return pelatihan.versi_model
