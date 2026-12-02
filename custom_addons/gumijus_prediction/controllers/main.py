import csv
import io

from werkzeug.exceptions import Forbidden
import xlsxwriter
from odoo import http
from odoo.exceptions import AccessError
from odoo.http import request


FORBIDDEN_PII_KEYWORDS = (
    'email', 'phone', 'mobile', 'telepon', 'no_hp', 'nik', 'ktp',
    'alamat_pribadi', 'password', 'kata_sandi',
)


class GumijusExportController(http.Controller):

    def _pastikan_bebas_data_pribadi(self, header):
        """Pastikan berkas ekspor tidak memuat data pribadi sesuai UU PDP (CR-02)."""
        for kolom in header:
            nama = str(kolom or '').strip().lower()
            if any(kata in nama for kata in FORBIDDEN_PII_KEYWORDS):
                raise AccessError(
                    "Ekspor dibatalkan (CR-02): kolom '%s' terindikasi memuat data pribadi."
                    % kolom
                )

    def _csv_response(self, filename, header, rows, delimiter=','):
        self._pastikan_bebas_data_pribadi(header)
        output = io.StringIO()
        writer = csv.writer(output, delimiter=delimiter)
        writer.writerow(header)
        writer.writerows(rows)
        return request.make_response(
            output.getvalue(),
            headers=[
                ('Content-Type', 'text/csv; charset=utf-8'),
                ('Content-Disposition', 'attachment; filename="%s"' % filename),
            ],
        )

    def _xlsx_response(self, filename, header, rows):
        self._pastikan_bebas_data_pribadi(header)
        output = io.BytesIO()
        workbook = xlsxwriter.Workbook(output, {'in_memory': True})
        sheet = workbook.add_worksheet('Data')
        header_fmt = workbook.add_format({'bold': True, 'bg_color': '#E8F5E9'})
        for col, title in enumerate(header):
            sheet.write(0, col, title, header_fmt)
        for row_idx, row in enumerate(rows, start=1):
            for col_idx, value in enumerate(row):
                sheet.write(row_idx, col_idx, value)
        workbook.close()
        return request.make_response(
            output.getvalue(),
            headers=[
                ('Content-Type', 'application/vnd.openxmlformats-officedocument.spreadsheetml.sheet'),
                ('Content-Disposition', 'attachment; filename="%s"' % filename),
            ],
        )

    @http.route('/gumijus/export/rekap', type='http', auth='user', methods=['GET'])
    def export_rekap(self, format='csv', cabang_id=None, bahan_id=None, ids=None, **kwargs):
        try:
            cabang_int = int(cabang_id) if cabang_id else False
            bahan_int = int(bahan_id) if bahan_id else False
            request.env['gumijus.service.master.stok'].periksa_hak_akses(
                cabang_id=cabang_int, operasi='rekap')
        except (AccessError, ValueError) as exc:
            raise Forbidden(str(exc)) from exc

        domain = []
        user = request.env.user
        if (
            not request.env.su
            and user.has_group('gumijus_prediction.group_gumijus_staf')
            and not user.has_group('gumijus_prediction.group_gumijus_pjo')
        ):
            domain.append(('id_cabang', '=', user.gumijus_cabang_id.id))
        elif cabang_int:
            domain.append(('id_cabang', '=', cabang_int))

        if bahan_int:
            domain.append(('id_bahan', '=', bahan_int))
        if ids:
            try:
                id_list = [int(x) for x in str(ids).split(',') if x.strip()]
            except ValueError as exc:
                raise Forbidden('Parameter ids tidak valid.') from exc
            if id_list:
                domain.append(('id', 'in', id_list))

        records = request.env['gumijus.rekap.stok'].search(
            domain, order='id_cabang, id_bahan')
        header = [
            'Cabang', 'Bahan Baku', 'Jumlah Masuk', 'Jumlah Pakai',
            'Sisa Stok', 'Satuan', 'Tanggal Terakhir', 'Status Stok',
        ]
        status_labels = dict(request.env['gumijus.rekap.stok']._fields['status_stok'].selection)
        rows = [[
            rec.id_cabang.name or '',
            rec.id_bahan.name or '',
            rec.jml_masuk,
            rec.jml_pakai,
            rec.sisa_stok,
            rec.satuan.name or '',
            rec.tanggal_terakhir.strftime('%Y-%m-%d') if rec.tanggal_terakhir else '',
            status_labels.get(rec.status_stok, rec.status_stok or ''),
        ] for rec in records]
        if format == 'xlsx':
            return self._xlsx_response('rekap_stok_gumijus.xlsx', header, rows)
        return self._csv_response('rekap_stok_gumijus.csv', header, rows)

    @http.route('/gumijus/export/rekomendasi', type='http', auth='user', methods=['GET'])
    def export_rekomendasi(self, format='csv', **kwargs):
        try:
            request.env['gumijus.service.dashboard'].periksa_hak_akses()
        except AccessError as exc:
            raise Forbidden(str(exc)) from exc

        records = request.env['gumijus.rekomendasi'].search([])
        header = ['Periode', 'Cabang', 'Bahan Baku', 'Estimasi Kebutuhan',
                  'Stok Saat Ini', 'Rekomendasi Pengadaan', 'Satuan', 'Status']
        rows = [[
            rec.periode.strftime('%Y-%m-%d') if rec.periode else '',
            rec.id_cabang.name or '',
            rec.id_bahan.name or '',
            rec.estimasi_kebutuhan,
            rec.stok_saat_ini,
            rec.rek_pengadaan,
            rec.satuan.name or '',
            dict(rec._fields['status'].selection).get(rec.status, rec.status),
        ] for rec in records]
        if format == 'xlsx':
            return self._xlsx_response('rekomendasi_pengadaan_gumijus.xlsx', header, rows)
        return self._csv_response('rekomendasi_pengadaan_gumijus.csv', header, rows)

    @http.route('/gumijus/template/<string:jenis>', type='http', auth='user', methods=['GET'])
    def download_template(self, jenis, **kwargs):
        user = request.env.user
        if not request.env.su and not (
            user.has_group('gumijus_prediction.group_gumijus_pjo')
            or user.has_group('gumijus_prediction.group_gumijus_pengembang')
        ):
            raise Forbidden(
                'Akses ditolak: unduh template hanya diizinkan bagi '
                'Penanggung Jawab Operasional (JB-02) atau Pengembang Model Prediksi (JB-05).'
            )
        templates = {
            'penjualan': ['tanggal', 'id_cabang', 'id_menu', 'jumlah_terjual'],
            'cuaca': ['tanggal', 'id_cabang', 'suhu', 'curah_hujan'],
            'stok_bom': ['id_bahan', 'kuantitas_per_porsi', 'stok'],
        }
        header = templates.get(jenis)
        if not header:
            raise request.not_found()
        return self._csv_response('template_%s.csv' % jenis, header, [])
