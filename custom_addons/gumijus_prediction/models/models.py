import base64
import csv
import io
import math
import re
from calendar import monthrange
from datetime import date, datetime

from odoo import api, fields, models, tools
from odoo.exceptions import AccessError, UserError, ValidationError


class GumijusStokHarian(models.Model):
    _name = 'gumijus.stok.harian'
    _description = 'Pemakaian dan Stok Harian'
    _order = 'tanggal desc, id_cabang, id_bahan, id desc'

    @api.model
    def _default_id_cabang(self):
        user = self.env.user
        if user.gumijus_cabang_id and user.has_group('gumijus_prediction.group_gumijus_staf'):
            return user.gumijus_cabang_id.id
        return False

    name = fields.Char(string='Nama Catatan', compute='_compute_name', store=True)
    tanggal = fields.Date(
        string='Tanggal', required=True, default=fields.Date.context_today)
    id_cabang = fields.Many2one(
        'stock.warehouse', string='Cabang', required=True,
        default=_default_id_cabang)
    id_bahan = fields.Many2one(
        'product.product', string='Bahan Baku', required=True,
        domain="[('categ_id.name', '=', 'Bahan Baku')]")
    saldo_awal = fields.Float(string='Saldo Awal', default=0.0)
    jml_masuk = fields.Float(string='Jumlah Masuk', default=0.0)
    jml_pakai = fields.Float(string='Jumlah Pakai', default=0.0)
    sisa_stok = fields.Float(
        string='Sisa Stok', compute='_compute_sisa_stok', store=True)
    stok_aktual = fields.Float(
        string='Stok Aktual', compute='_compute_sisa_stok', store=True)
    satuan = fields.Many2one(
        related='id_bahan.uom_id', string='Satuan', readonly=True)
    status_closing = fields.Selection([
        ('draft', 'Belum Closing'),
        ('closing', 'Closing'),
    ], string='Status Closing', default='draft', required=True)
    tanggal_closing = fields.Datetime(string='Waktu Closing', readonly=True, copy=False)
    closed_by_id = fields.Many2one(
        'res.users', string='Ditutup Oleh', readonly=True, copy=False)
    catatan = fields.Char(string='Catatan')
    is_staf_only = fields.Boolean(
        string='Khusus Staf Cabang', compute='_compute_is_staf_only')

    @api.depends('tanggal', 'id_cabang', 'id_bahan')
    def _compute_name(self):
        for rec in self:
            cabang_kode = rec.id_cabang.code or rec.id_cabang.name or ''
            bagian_cabang = ('[%s] ' % cabang_kode) if cabang_kode else ''
            rec.name = '%sStok Harian - %s - %s' % (
                bagian_cabang,
                rec.id_bahan.name or 'Bahan Baku',
                rec.tanggal.strftime('%d/%m/%Y') if rec.tanggal else '',
            )

    @api.depends_context('uid')
    def _compute_is_staf_only(self):
        user = self.env.user
        staf_only = (
            not self.env.su
            and user.has_group('gumijus_prediction.group_gumijus_staf')
            and not user.has_group('gumijus_prediction.group_gumijus_pjo')
        )
        for rec in self:
            rec.is_staf_only = staf_only

    @api.depends('saldo_awal', 'jml_masuk', 'jml_pakai')
    def _compute_sisa_stok(self):
        for rec in self:
            sisa = round((rec.saldo_awal or 0.0) + (rec.jml_masuk or 0.0) - (rec.jml_pakai or 0.0), 4)
            rec.sisa_stok = sisa
            rec.stok_aktual = sisa

    @api.onchange('id_cabang', 'id_bahan', 'tanggal')
    def _onchange_isi_saldo_awal_sebelumnya(self):
        if self._origin or not (self.id_cabang and self.id_bahan and self.tanggal):
            return
        if self.saldo_awal:
            return
        sebelumnya = self.search([
            ('id_cabang', '=', self.id_cabang.id),
            ('id_bahan', '=', self.id_bahan.id),
            ('tanggal', '<', self.tanggal),
        ], order='tanggal desc, id desc', limit=1)
        if sebelumnya:
            self.saldo_awal = sebelumnya.sisa_stok

    @api.constrains('saldo_awal', 'jml_masuk', 'jml_pakai', 'sisa_stok')
    def _check_kuantitas_non_negatif(self):
        for rec in self:
            if rec.saldo_awal < 0 or rec.jml_masuk < 0 or rec.jml_pakai < 0:
                raise ValidationError(
                    'Nilai kuantitas (saldo awal, jumlah masuk, dan jumlah pakai) '
                    'tidak boleh negatif.')
            if rec.sisa_stok < 0:
                raise ValidationError(
                    'Sisa stok tidak boleh negatif (%.2f). Jumlah pakai (%.2f) '
                    'melebihi ketersediaan stok harian (%.2f).'
                    % (rec.sisa_stok, rec.jml_pakai, rec.saldo_awal + rec.jml_masuk))

    @api.constrains('tanggal', 'id_cabang', 'id_bahan')
    def _check_unik_harian(self):
        for rec in self:
            if not (rec.tanggal and rec.id_cabang and rec.id_bahan):
                continue
            duplikat = self.sudo().search_count([
                ('id', '!=', rec.id),
                ('tanggal', '=', rec.tanggal),
                ('id_cabang', '=', rec.id_cabang.id),
                ('id_bahan', '=', rec.id_bahan.id),
            ])
            if duplikat:
                raise ValidationError(
                    "Catatan stok harian untuk bahan baku '%s' pada cabang '%s' "
                    "tanggal %s sudah tercatat."
                    % (rec.id_bahan.display_name, rec.id_cabang.display_name,
                       rec.tanggal.strftime('%d/%m/%Y'))
                )

    @api.model_create_multi
    def create(self, vals_list):
        layanan = self.env['gumijus.service.master.stok']
        user = self.env.user
        is_staf_only = (
            not self.env.su
            and user.has_group('gumijus_prediction.group_gumijus_staf')
            and not user.has_group('gumijus_prediction.group_gumijus_pjo')
        )
        now = fields.Datetime.now()
        prepared = []
        for vals in vals_list:
            vals = dict(vals)
            if is_staf_only and not vals.get('id_cabang') and user.gumijus_cabang_id:
                vals['id_cabang'] = user.gumijus_cabang_id.id
            layanan.periksa_hak_akses(
                cabang_id=vals.get('id_cabang'), operasi='tulis')
            if vals.get('status_closing') == 'closing':
                vals.setdefault('tanggal_closing', now)
                vals.setdefault('closed_by_id', user.id)
            prepared.append(vals)
        return super().create(prepared)

    def write(self, vals):
        layanan = self.env['gumijus.service.master.stok']
        izinkan_transisi = self.env.context.get('gumijus_allow_closing_transition')
        for rec in self:
            layanan.periksa_hak_akses(
                cabang_id=rec.id_cabang.id, operasi='tulis')
            if 'id_cabang' in vals and vals['id_cabang']:
                layanan.periksa_hak_akses(
                    cabang_id=vals['id_cabang'], operasi='tulis')
            if rec.status_closing == 'closing' and not self.env.su and not izinkan_transisi:
                raise UserError(
                    'Catatan stok harian yang sudah berstatus Closing tidak dapat diubah. '
                    'Hubungi Penanggung Jawab Operasional apabila diperlukan pembukaan kembali.')
        return super().write(vals)

    def unlink(self):
        layanan = self.env['gumijus.service.master.stok']
        for rec in self:
            layanan.periksa_hak_akses(
                cabang_id=rec.id_cabang.id, operasi='hapus')
            if rec.status_closing == 'closing' and not self.env.su:
                raise UserError(
                    'Catatan stok harian yang sudah berstatus Closing tidak dapat dihapus.')
        return super().unlink()

    def action_closing(self):
        if not self:
            raise UserError('Pilih setidaknya satu catatan stok harian untuk ditandai Closing.')
        layanan = self.env['gumijus.service.master.stok']
        for rec in self:
            layanan.periksa_hak_akses(
                cabang_id=rec.id_cabang.id, operasi='tulis')
        belum_closing = self.filtered(lambda r: r.status_closing != 'closing')
        if not belum_closing:
            raise UserError('Catatan stok harian ini sudah berstatus Closing.')
        belum_closing._check_kuantitas_non_negatif()
        belum_closing.with_context(gumijus_allow_closing_transition=True).write({
            'status_closing': 'closing',
            'tanggal_closing': fields.Datetime.now(),
            'closed_by_id': self.env.user.id,
        })
        return True

    def action_buka_closing(self):
        if not self.env.su and not self.env.user.has_group('gumijus_prediction.group_gumijus_pjo'):
            raise AccessError(
                'Akses ditolak: hanya Penanggung Jawab Operasional (JB-02) yang '
                'berwenang membuka kembali catatan stok yang sudah Closing.')
        sudah_closing = self.filtered(lambda r: r.status_closing == 'closing')
        if not sudah_closing:
            raise UserError('Catatan stok harian masih berstatus Belum Closing.')
        sudah_closing.with_context(gumijus_allow_closing_transition=True).write({
            'status_closing': 'draft',
            'tanggal_closing': False,
            'closed_by_id': False,
        })
        return True

    def perbarui_stok_aktual(self):
        self.ensure_one()
        if self.status_closing != 'closing':
            self.action_closing()
        return self.stok_aktual

    @api.model
    def ambil_stok(self, cabang_id=False, bahan_id=False, tanggal_mulai=False, tanggal_selesai=False):
        self.env['gumijus.service.master.stok'].periksa_hak_akses(
            cabang_id=cabang_id, operasi='baca')
        domain = []
        if cabang_id:
            domain.append(('id_cabang', '=', int(cabang_id)))
        if bahan_id:
            domain.append(('id_bahan', '=', int(bahan_id)))
        if tanggal_mulai:
            domain.append(('tanggal', '>=', tanggal_mulai))
        if tanggal_selesai:
            domain.append(('tanggal', '<=', tanggal_selesai))
        records = self.search(domain, order='tanggal desc, id_cabang, id_bahan')
        return [
            {
                'id': rec.id,
                'tanggal': rec.tanggal,
                'id_cabang': rec.id_cabang.id,
                'cabang': rec.id_cabang.name,
                'id_bahan': rec.id_bahan.id,
                'bahan': rec.id_bahan.name,
                'saldo_awal': rec.saldo_awal,
                'jml_masuk': rec.jml_masuk,
                'jml_pakai': rec.jml_pakai,
                'sisa_stok': rec.sisa_stok,
                'stok_aktual': rec.stok_aktual,
                'satuan': rec.satuan.name or '',
                'status_closing': rec.status_closing,
            }
            for rec in records
        ]

    @api.model
    def rekapitulasi(self, cabang_id=False, bahan_id=False):
        return self.env['gumijus.service.master.stok'].susun_rekapitulasi(
            cabang_id=cabang_id, bahan_id=bahan_id)


class GumijusRekapStok(models.Model):
    _name = 'gumijus.rekap.stok'
    _description = 'Rekapitulasi Stok per Cabang'
    _auto = False
    _order = 'id_cabang, id_bahan'

    id_cabang = fields.Many2one('stock.warehouse', string='Cabang', readonly=True)
    id_bahan = fields.Many2one('product.product', string='Bahan Baku', readonly=True)
    satuan = fields.Many2one(related='id_bahan.uom_id', string='Satuan', readonly=True)
    saldo_awal_terakhir = fields.Float(string='Saldo Awal Terakhir', readonly=True)
    jml_masuk = fields.Float(string='Jumlah Masuk', readonly=True)
    jml_pakai = fields.Float(string='Jumlah Pakai', readonly=True)
    sisa_stok = fields.Float(string='Sisa Stok', readonly=True)
    tanggal_terakhir = fields.Date(string='Tanggal Terakhir', readonly=True)
    jumlah_catatan = fields.Integer(string='Jumlah Catatan Harian', readonly=True)
    jumlah_closing = fields.Integer(string='Jumlah Hari Closing', readonly=True)
    status_stok = fields.Selection([
        ('aman', 'Stok Tersedia'),
        ('habis', 'Stok Habis'),
    ], string='Status Stok', readonly=True)

    @api.model
    def _search(self, domain, offset=0, limit=None, order=None, access_rights_uid=None):
        self.env['gumijus.stok.harian'].flush_model()
        return super()._search(
            domain, offset=offset, limit=limit, order=order,
            access_rights_uid=access_rights_uid)

    def read(self, fields=None, load='_classic_read'):
        self.env['gumijus.stok.harian'].flush_model()
        return super().read(fields=fields, load=load)

    def init(self):
        tools.drop_view_if_exists(self.env.cr, self._table)
        self.env.cr.execute("""
            CREATE OR REPLACE VIEW gumijus_rekap_stok AS
            SELECT (id_cabang::bigint * 1000000 + id_bahan::bigint) AS id,
                   id_cabang,
                   id_bahan,
                   (ARRAY_AGG(saldo_awal ORDER BY tanggal DESC, id DESC))[1] AS saldo_awal_terakhir,
                   SUM(jml_masuk) AS jml_masuk,
                   SUM(jml_pakai) AS jml_pakai,
                   (ARRAY_AGG(sisa_stok ORDER BY tanggal DESC, id DESC))[1] AS sisa_stok,
                   MAX(tanggal) AS tanggal_terakhir,
                   COUNT(*)::integer AS jumlah_catatan,
                   COUNT(*) FILTER (WHERE status_closing = 'closing')::integer AS jumlah_closing,
                   CASE
                       WHEN (ARRAY_AGG(sisa_stok ORDER BY tanggal DESC, id DESC))[1] > 0
                       THEN 'aman'
                       ELSE 'habis'
                   END AS status_stok
              FROM gumijus_stok_harian
             GROUP BY id_cabang, id_bahan
        """)

    def _build_export_url(self, fmt='csv'):
        self.env['gumijus.service.master.stok'].periksa_hak_akses(operasi='rekap')
        url = '/gumijus/export/rekap?format=%s' % fmt
        if self:
            ids_param = ','.join(str(rid) for rid in self.ids)
            url += '&ids=%s' % ids_param
        return {
            'type': 'ir.actions.act_url',
            'url': url,
            'target': 'self',
        }

    def action_export(self):
        return self._build_export_url('csv')

    def action_export_xlsx(self):
        return self._build_export_url('xlsx')

    def action_lihat_riwayat(self):
        self.ensure_one()
        self.env['gumijus.service.master.stok'].periksa_hak_akses(
            cabang_id=self.id_cabang.id, operasi='baca')
        return {
            'type': 'ir.actions.act_window',
            'name': 'Riwayat Stok Harian - %s (%s)' % (
                self.id_bahan.name or '', self.id_cabang.name or ''),
            'res_model': 'gumijus.stok.harian',
            'view_mode': 'tree,form',
            'domain': [
                ('id_cabang', '=', self.id_cabang.id),
                ('id_bahan', '=', self.id_bahan.id),
            ],
            'context': {
                'default_id_cabang': self.id_cabang.id,
                'default_id_bahan': self.id_bahan.id,
            },
        }


class GumijusImportLog(models.Model):
    _name = 'gumijus.import.log'
    _description = 'Log Impor Berkas Data'
    _order = 'tanggal_impor desc, id desc'

    REQUIRED_COLUMNS = {
        'penjualan': ['tanggal', 'id_cabang', 'id_menu', 'jumlah_terjual'],
        'stok_bom': ['id_bahan', 'kuantitas_per_porsi', 'stok'],
        'cuaca': ['tanggal', 'id_cabang', 'suhu', 'curah_hujan'],
    }
    COLUMN_ALIASES = {
        'penjualan': {
            'menu': 'id_menu',
            'jml_penjualan': 'jumlah_terjual',
        },
    }
    QUANTITY_COLUMNS = {'jumlah_terjual', 'stok', 'kuantitas_per_porsi', 'curah_hujan'}

    name = fields.Char(string='Nama Impor', required=True, default='Impor Berkas Data')
    jenis_berkas = fields.Selection([
        ('penjualan', 'Data Penjualan'),
        ('stok_bom', 'Data Stok dan BoM'),
        ('cuaca', 'Data Cuaca'),
    ], string='Jenis Berkas', required=True, default='penjualan')
    id_cabang = fields.Many2one('stock.warehouse', string='Cabang')
    file_name = fields.Char(string='Nama Berkas')
    file_data = fields.Binary(string='Berkas', attachment=True)
    tanggal_impor = fields.Datetime(string='Tanggal Impor', default=fields.Datetime.now)
    status = fields.Selection([
        ('baru', 'Baru'),
        ('valid', 'Valid'),
        ('ditolak', 'Ditolak'),
    ], string='Status', default='baru')
    jumlah_baris = fields.Integer(string='Jumlah Baris', default=0)
    jumlah_baris_valid = fields.Integer(string='Baris Valid', default=0)
    jumlah_baris_ditolak = fields.Integer(string='Baris Ditolak', default=0)
    ringkasan = fields.Text(string='Ringkasan')
    pesan_galat = fields.Text(string='Pesan Galat')

    def _periksa_akses_impor(self):
        if self.env.su:
            return
        user = self.env.user
        if not (
            user.has_group('gumijus_prediction.group_gumijus_pjo')
            or user.has_group('gumijus_prediction.group_gumijus_pengembang')
        ):
            raise AccessError(
                'Akses ditolak: hanya Penanggung Jawab Operasional (JB-02) atau '
                'Pengembang Model Prediksi (JB-05) yang berwenang memvalidasi dan mengimpor berkas.')

    def _text(self, value):
        if value is None:
            return ''
        if isinstance(value, datetime):
            return value.strftime('%Y-%m-%d %H:%M:%S')
        if isinstance(value, date):
            return value.strftime('%Y-%m-%d')
        return str(value).strip()

    def _parse_float(self, value):
        if isinstance(value, (int, float)):
            angka = float(value)
            return angka if math.isfinite(angka) else None
        text = self._text(value).replace(' ', '')
        if not text:
            return None
        if ',' in text and '.' in text:
            if text.rfind(',') > text.rfind('.'):
                text = text.replace('.', '').replace(',', '.')
            else:
                text = text.replace(',', '')
        elif ',' in text:
            text = text.replace(',', '.')
        try:
            angka = float(text)
        except ValueError:
            return None
        return angka if math.isfinite(angka) else None

    def _parse_tanggal(self, value):
        if isinstance(value, datetime):
            return value.date()
        if isinstance(value, date):
            return value
        text = self._text(value)
        if not text:
            return False
        for pola in ('%Y-%m-%d', '%d/%m/%Y', '%d-%m-%Y', '%Y/%m/%d'):
            try:
                return datetime.strptime(text, pola).date()
            except ValueError:
                continue
        return False

    def _baca_csv_rows(self, content):
        text = None
        for encoding in ('utf-8-sig', 'latin-1'):
            try:
                text = content.decode(encoding)
                break
            except UnicodeDecodeError:
                continue
        if text is None:
            raise UserError('Berkas tidak dapat dibaca sebagai teks CSV.')
        sample = text[:4096]
        delimiter = ';' if sample.count(';') > sample.count(',') else ','
        return list(csv.reader(io.StringIO(text), delimiter=delimiter))

    def _baca_xlsx(self, content):
        try:
            import xlrd
        except ImportError:
            xlrd = None
        if xlrd:
            try:
                workbook = xlrd.open_workbook(file_contents=content)
                sheet = workbook.sheet_by_index(0)
                rows = []
                for row_idx in range(sheet.nrows):
                    row = []
                    for col_idx in range(sheet.ncols):
                        cell = sheet.cell(row_idx, col_idx)
                        if cell.ctype == xlrd.XL_CELL_DATE:
                            row.append(xlrd.xldate_as_datetime(
                                cell.value, workbook.datemode))
                        else:
                            row.append(cell.value)
                    rows.append(row)
                return rows
            except Exception as exc:
                raise UserError('Berkas XLSX tidak dapat dibaca: %s' % exc)
        try:
            from openpyxl import load_workbook
        except ImportError as exc:
            raise UserError(
                'Format .xlsx belum didukung pada server ini. '
                'Simpan berkas sebagai .csv lalu unggah kembali.') from exc
        try:
            workbook = load_workbook(
                io.BytesIO(content), read_only=True, data_only=True)
            sheet = workbook.active
            rows = [list(row) for row in sheet.iter_rows(values_only=True)]
            workbook.close()
            return rows
        except Exception as exc:
            raise UserError('Berkas XLSX tidak dapat dibaca: %s' % exc)

    def _baca_tabel(self):
        self.ensure_one()
        if not self.file_data:
            raise UserError('Unggah berkas terlebih dahulu sebelum melakukan validasi.')
        try:
            content = base64.b64decode(self.file_data)
        except Exception as exc:
            raise UserError('Berkas tidak dapat dibaca: %s' % exc)
        filename = (self.file_name or '').lower()
        if filename.endswith('.xlsx') or content[:4] == b'PK\x03\x04':
            rows = self._baca_xlsx(content)
        else:
            rows = self._baca_csv_rows(content)
        if not rows:
            raise UserError('Berkas kosong atau tidak memiliki baris header.')
        header = [self._text(cell).lower().lstrip('\ufeff') for cell in rows[0]]
        return header, rows[1:]

    def _normalisasi_header(self, header):
        aliases = self.COLUMN_ALIASES.get(self.jenis_berkas, {})
        return [aliases.get(kolom.lower(), kolom.lower()) for kolom in header]

    def _siapkan_referensi(self):
        cabang_map = {}
        for cabang in self.env['stock.warehouse'].search([]):
            if cabang.code:
                cabang_map[cabang.code.strip().lower()] = cabang
            if cabang.name:
                cabang_map[cabang.name.strip().lower()] = cabang
        produk_map = {}
        for produk in self.env['product.product'].search([]):
            if produk.name:
                produk_map[produk.name.strip().lower()] = produk
            if produk.default_code:
                produk_map[produk.default_code.strip().lower()] = produk
        return cabang_map, produk_map

    def _cari_cabang(self, nilai, cabang_map):
        nilai = self._text(nilai).lower()
        if not nilai:
            return False
        return cabang_map.get(nilai)

    def _cari_produk(self, nilai, produk_map):
        nilai = self._text(nilai).lower()
        if not nilai:
            return False
        return produk_map.get(nilai)

    def _format_errors(self, errors):
        pesan = list(errors[:12])
        if len(errors) > 12:
            pesan.append('... dan %d galat lainnya.' % (len(errors) - 12))
        return '\n'.join(pesan)

    def _validasi_detail(self):
        self.ensure_one()
        header, rows = self._baca_tabel()
        header = self._normalisasi_header(header)
        wajib = self.REQUIRED_COLUMNS[self.jenis_berkas]
        hilang = [kolom for kolom in wajib if kolom not in header]
        if hilang:
            return {
                'header': header,
                'jumlah': 0,
                'valid_rows': [],
                'errors': [
                    "Kolom %s tidak ditemukan pada baris 1. Kolom wajib: %s."
                    % (', '.join("'%s'" % kolom for kolom in hilang),
                       ', '.join("'%s'" % kolom for kolom in wajib))
                ],
            }
        if self.jenis_berkas == 'stok_bom' and not self.id_cabang:
            return {
                'header': header,
                'jumlah': 0,
                'valid_rows': [],
                'errors': ['Cabang wajib dipilih untuk impor data stok dan BoM.'],
            }

        cabang_map, produk_map = self._siapkan_referensi()
        errors = []
        valid_rows = []
        jumlah = 0
        for nomor, row in enumerate(rows, start=2):
            if not any(self._text(cell) for cell in row):
                continue
            jumlah += 1
            data = {
                kolom: (row[idx] if idx < len(row) else '')
                for idx, kolom in enumerate(header) if kolom
            }
            row_errors = []
            for kolom in wajib:
                if kolom == 'id_cabang' and self.id_cabang:
                    continue
                if not self._text(data.get(kolom)).strip():
                    row_errors.append(
                        "Kolom '%s' pada baris %d kosong." % (kolom, nomor))

            tanggal = self._parse_tanggal(data.get('tanggal'))
            if 'tanggal' in wajib and self._text(data.get('tanggal')) and not tanggal:
                row_errors.append(
                    "Kolom 'tanggal' pada baris %d bukan tanggal yang valid "
                    "(format: YYYY-MM-DD atau DD/MM/YYYY)." % nomor)

            cabang = False
            if 'id_cabang' in wajib:
                nilai_cabang = self._text(data.get('id_cabang'))
                if nilai_cabang:
                    cabang = self._cari_cabang(nilai_cabang, cabang_map)
                    if not cabang:
                        row_errors.append(
                            "Cabang '%s' pada baris %d tidak ditemukan."
                            % (nilai_cabang, nomor))
                else:
                    cabang = self.id_cabang
            else:
                cabang = self.id_cabang

            produk = False
            if 'id_menu' in wajib:
                produk = self._cari_produk(data.get('id_menu'), produk_map)
                if self._text(data.get('id_menu')) and not produk:
                    row_errors.append(
                        "Menu '%s' pada baris %d tidak ditemukan."
                        % (self._text(data.get('id_menu')), nomor))
            if 'id_bahan' in wajib:
                produk = self._cari_produk(data.get('id_bahan'), produk_map)
                if self._text(data.get('id_bahan')) and not produk:
                    row_errors.append(
                        "Bahan '%s' pada baris %d tidak ditemukan."
                        % (self._text(data.get('id_bahan')), nomor))

            nilai = {}
            for kolom in wajib:
                if kolom in ('tanggal', 'id_cabang', 'id_menu', 'id_bahan'):
                    continue
                if not self._text(data.get(kolom)):
                    continue
                angka = self._parse_float(data.get(kolom))
                if angka is None:
                    row_errors.append(
                        "Kolom '%s' pada baris %d bukan angka yang valid."
                        % (kolom, nomor))
                    continue
                if kolom in self.QUANTITY_COLUMNS and angka < 0:
                    row_errors.append(
                        "Kolom '%s' pada baris %d bernilai negatif (%.2f)."
                        % (kolom, nomor, angka))
                    continue
                if kolom == 'suhu' and (angka < -50 or angka > 60):
                    row_errors.append(
                        "Kolom 'suhu' pada baris %d di luar rentang -50 sampai 60 (%.2f)."
                        % (nomor, angka))
                    continue
                nilai[kolom] = angka

            if row_errors:
                errors.extend(row_errors)
                continue
            normalized = {'nomor': nomor}
            if tanggal:
                normalized['tanggal'] = tanggal
            if cabang:
                normalized['id_cabang'] = cabang.id
            if produk:
                normalized['id_bahan'] = produk.id
            normalized.update(nilai)
            valid_rows.append(normalized)

        if not errors and jumlah == 0:
            errors.append('Berkas tidak memiliki baris data.')

        return {
            'header': header,
            'jumlah': jumlah,
            'valid_rows': valid_rows,
            'errors': errors,
        }

    def action_validasi(self):
        self._periksa_akses_impor()
        for rec in self:
            rec.write({
                'pesan_galat': False,
                'ringkasan': False,
                'jumlah_baris': 0,
                'jumlah_baris_valid': 0,
                'jumlah_baris_ditolak': 0,
            })
            try:
                hasil = rec._validasi_detail()
            except UserError as exc:
                rec.write({
                    'status': 'ditolak',
                    'pesan_galat': str(exc),
                    'ringkasan': 'Berkas tidak dapat dibaca.',
                })
                continue
            rec.jumlah_baris = hasil['jumlah']
            if hasil['errors']:
                rec.write({
                    'status': 'ditolak',
                    'jumlah_baris_valid': 0,
                    'jumlah_baris_ditolak': hasil['jumlah'],
                    'pesan_galat': rec._format_errors(hasil['errors']),
                    'ringkasan': 'Berkas ditolak: %d galat ditemukan.' % len(hasil['errors']),
                })
            else:
                rec.write({
                    'status': 'valid',
                    'jumlah_baris_valid': hasil['jumlah'],
                    'jumlah_baris_ditolak': 0,
                    'pesan_galat': False,
                    'ringkasan': '%d baris valid dan siap diimpor.' % hasil['jumlah'],
                })
        return True

    def action_impor(self):
        self._periksa_akses_impor()
        ditolak = 0
        for rec in self:
            hasil = rec._validasi_detail()
            rec.jumlah_baris = hasil['jumlah']
            if hasil['errors']:
                rec.write({
                    'status': 'ditolak',
                    'jumlah_baris_valid': 0,
                    'jumlah_baris_ditolak': hasil['jumlah'],
                    'pesan_galat': rec._format_errors(hasil['errors']),
                    'ringkasan': 'Berkas ditolak: %d galat ditemukan.' % len(hasil['errors']),
                })
                ditolak += 1
                continue
            if rec.jenis_berkas == 'penjualan':
                baru, update = rec._impor_penjualan(hasil['valid_rows'])
            elif rec.jenis_berkas == 'cuaca':
                baru, update = rec._impor_cuaca(hasil['valid_rows'])
            elif rec.jenis_berkas == 'stok_bom':
                baru, update = rec._impor_stok_bom(hasil['valid_rows'])
            else:
                raise UserError('Jenis berkas tidak dikenal.')
            rec.write({
                'status': 'valid',
                'jumlah_baris_valid': len(hasil['valid_rows']),
                'jumlah_baris_ditolak': 0,
                'pesan_galat': False,
                'ringkasan': '%d baris diimpor, %d baris diperbarui.' % (baru, update),
            })
        if ditolak:
            return {
                'type': 'ir.actions.client',
                'tag': 'display_notification',
                'params': {
                    'title': 'Impor Ditolak',
                    'message': (
                        '%d berkas belum valid dan tidak diimpor. '
                        'Periksa Pesan Galat pada formulir.' % ditolak),
                    'type': 'warning',
                    'sticky': False,
                },
            }
        return True

    def _impor_penjualan(self, rows):
        dataset = self.env['gumijus.dataset']
        if not rows:
            return 0, 0
        tanggal_list = [row['tanggal'] for row in rows]
        cabang_ids = list({row['id_cabang'] for row in rows})
        bahan_ids = list({row['id_bahan'] for row in rows if row.get('id_bahan')})
        existing = dataset.search([
            ('tanggal', '>=', min(tanggal_list)),
            ('tanggal', '<=', max(tanggal_list)),
            ('id_cabang', 'in', cabang_ids),
            ('id_bahan', 'in', bahan_ids),
            ('sumber', 'in', ['Penjualan', 'Gabungan']),
        ])
        existing_map = {
            (rec.tanggal, rec.id_cabang.id, rec.id_bahan.id): rec
            for rec in existing if rec.id_bahan
        }
        baru = update = 0
        for row in rows:
            key = (row['tanggal'], row['id_cabang'], row['id_bahan'])
            vals = {
                'tanggal': row['tanggal'],
                'id_cabang': row['id_cabang'],
                'id_bahan': row['id_bahan'],
                'est_porsi_terjual': row.get('jumlah_terjual', 0.0),
                'sumber': 'Penjualan',
                'status_validasi': 'valid',
                'is_merged': False,
                'status_proses': 'mentah',
                'tanggal_proses': False,
                'catatan_proses': False,
            }
            rec = existing_map.get(key)
            if rec:
                rec.write(vals)
                update += 1
            else:
                existing_map[key] = dataset.create(vals)
                baru += 1
        return baru, update

    def _impor_cuaca(self, rows):
        dataset = self.env['gumijus.dataset']
        if not rows:
            return 0, 0
        tanggal_list = [row['tanggal'] for row in rows]
        cabang_ids = list({row['id_cabang'] for row in rows})
        existing = dataset.search([
            ('tanggal', '>=', min(tanggal_list)),
            ('tanggal', '<=', max(tanggal_list)),
            ('id_cabang', 'in', cabang_ids),
            ('sumber', '=', 'Cuaca'),
        ])
        existing_map = {
            (rec.tanggal, rec.id_cabang.id): rec for rec in existing
        }
        baru = update = 0
        for row in rows:
            key = (row['tanggal'], row['id_cabang'])
            vals = {
                'tanggal': row['tanggal'],
                'id_cabang': row['id_cabang'],
                'id_bahan': False,
                'est_porsi_terjual': 0.0,
                'suhu': row.get('suhu', 0.0),
                'curah_hujan': row.get('curah_hujan', 0.0),
                'sumber': 'Cuaca',
                'status_validasi': 'valid',
                'is_merged': False,
                'status_proses': 'mentah',
                'tanggal_proses': False,
                'catatan_proses': False,
            }
            rec = existing_map.get(key)
            if rec:
                rec.write(vals)
                update += 1
            else:
                existing_map[key] = dataset.create(vals)
                baru += 1
        # Cuaca berubah: data gabungan pada tanggal/cabang terkait perlu diproses ulang.
        dataset.search([
            ('tanggal', 'in', tanggal_list),
            ('id_cabang', 'in', cabang_ids),
            ('sumber', '=', 'Gabungan'),
        ]).write({
            'sumber': 'Penjualan',
            'is_merged': False,
            'status_proses': 'mentah',
            'tanggal_proses': False,
            'catatan_proses': False,
        })
        return baru, update

    def _impor_stok_bom(self, rows):
        stok_bom = self.env['gumijus.stok.bom']
        if not rows:
            return 0, 0
        bahan_ids = list({row['id_bahan'] for row in rows})
        existing = stok_bom.search([
            ('id_cabang', '=', self.id_cabang.id),
            ('id_bahan', 'in', bahan_ids),
        ])
        existing_map = {rec.id_bahan.id: rec for rec in existing}
        baru = update = 0
        for row in rows:
            vals = {
                'import_id': self.id,
                'id_cabang': self.id_cabang.id,
                'id_bahan': row['id_bahan'],
                'kuantitas_per_porsi': row.get('kuantitas_per_porsi', 0.0),
                'stok': row.get('stok', 0.0),
                'tanggal_impor': fields.Datetime.now(),
                'status_validasi': 'valid',
            }
            rec = existing_map.get(row['id_bahan'])
            if rec:
                rec.write(vals)
                update += 1
            else:
                existing_map[row['id_bahan']] = stok_bom.create(vals)
                baru += 1
        return baru, update

    def action_unduh_template(self):
        self.ensure_one()
        self._periksa_akses_impor()
        return {
            'type': 'ir.actions.act_url',
            'url': '/gumijus/template/%s' % self.jenis_berkas,
            'target': 'self',
        }


class GumijusDataset(models.Model):
    _name = 'gumijus.dataset'
    _description = 'Dataset Penjualan dan Cuaca'
    _order = 'tanggal desc, id_cabang, id_bahan'

    tanggal = fields.Date(string='Tanggal', required=True)
    id_cabang = fields.Many2one('stock.warehouse', string='Cabang', required=True)
    id_bahan = fields.Many2one(
        'product.product', string='Menu/Bahan',
        domain="[('categ_id.name', 'in', ['Bahan Baku', 'Menu Jus'])]")
    est_porsi_terjual = fields.Float(string='Estimasi Porsi Terjual')
    jumlah_terjual = fields.Integer(
        string='Jumlah Terjual', compute='_compute_jumlah_terjual', store=True)
    suhu = fields.Float(string='Suhu (°C)')
    curah_hujan = fields.Float(string='Curah Hujan (mm)')
    sumber = fields.Char(string='Sumber Data')
    status_validasi = fields.Selection([
        ('valid', 'Valid'),
        ('ditolak', 'Ditolak'),
    ], string='Status Validasi', default='valid')
    status_proses = fields.Selection([
        ('mentah', 'Mentah'),
        ('bersih', 'Bersih'),
        ('tergabung', 'Tergabung'),
        ('sebagian', 'Tergabung Sebagian'),
    ], string='Status Proses', default='mentah')
    is_merged = fields.Boolean(string='Sudah Digabung', default=False, index=True)
    tanggal_proses = fields.Datetime(string='Tanggal Diproses')
    catatan_proses = fields.Text(string='Catatan Proses')

    @api.depends('est_porsi_terjual')
    def _compute_jumlah_terjual(self):
        for rec in self:
            rec.jumlah_terjual = int(round(rec.est_porsi_terjual or 0))

    @api.model
    def _bersihkan_rows(self, rows):
        jumlah = 0
        for rec in rows:
            vals = {}
            if rec.est_porsi_terjual < 0:
                vals['est_porsi_terjual'] = 0.0
            if rec.curah_hujan < 0:
                vals['curah_hujan'] = 0.0
            if rec.suhu < -50 or rec.suhu > 60:
                vals['suhu'] = 0.0
            if vals:
                rec.write(vals)
                jumlah += 1
        return jumlah

    @api.model
    def _proses_dataset(self, cabang_id=False, tanggal_mulai=False, tanggal_selesai=False):
        if not self.env.su:
            user = self.env.user
            if not (
                user.has_group('gumijus_prediction.group_gumijus_pjo')
                or user.has_group('gumijus_prediction.group_gumijus_pengembang')
            ):
                raise AccessError(
                    'Akses ditolak: hanya Penanggung Jawab Operasional (JB-02) atau '
                    'Pengembang Model Prediksi (JB-05) yang berwenang mengolah dataset.')
        domain = []
        if cabang_id:
            domain.append(('id_cabang', '=', cabang_id))
        if tanggal_mulai:
            domain.append(('tanggal', '>=', tanggal_mulai))
        if tanggal_selesai:
            domain.append(('tanggal', '<=', tanggal_selesai))
        rows = self.search(domain, order='tanggal, id_cabang, id_bahan, id')
        now = fields.Datetime.now()
        jumlah_negatif = self._bersihkan_rows(rows)
        counts = {
            'diproses': len(rows),
            'duplikat': 0,
            'tergabung': 0,
            'sebagian': 0,
            'tanpa_cuaca': 0,
            'negatif': jumlah_negatif,
        }
        sales = rows.filtered(lambda rec: rec.sumber in ('Penjualan', 'Gabungan'))
        weather = rows.filtered(lambda rec: rec.sumber == 'Cuaca')

        sales_map = {}
        for rec in sales.sorted(key=lambda item: item.id):
            key = (rec.tanggal, rec.id_cabang.id, rec.id_bahan.id if rec.id_bahan else False)
            if key in sales_map:
                sales_map[key].unlink()
                counts['duplikat'] += 1
            sales_map[key] = rec

        weather_map = {}
        for rec in weather.sorted(key=lambda item: item.id):
            key = (rec.tanggal, rec.id_cabang.id)
            if key in weather_map:
                weather_map[key].unlink()
                counts['duplikat'] += 1
            weather_map[key] = rec

        for rec in sales_map.values():
            weather_rec = weather_map.get((rec.tanggal, rec.id_cabang.id))
            if weather_rec:
                rec.write({
                    'suhu': weather_rec.suhu,
                    'curah_hujan': weather_rec.curah_hujan,
                    'sumber': 'Gabungan',
                    'status_validasi': 'valid',
                    'is_merged': True,
                    'status_proses': 'tergabung',
                    'tanggal_proses': now,
                    'catatan_proses': False,
                })
                counts['tergabung'] += 1
            else:
                catatan = (
                    'Cuaca tidak ditemukan untuk %s / %s.'
                    % (rec.tanggal.strftime('%d/%m/%Y') if rec.tanggal else '-',
                       rec.id_cabang.name or '-')
                )
                rec.write({
                    'suhu': 0.0,
                    'curah_hujan': 0.0,
                    'sumber': 'Gabungan',
                    'is_merged': True,
                    'status_proses': 'sebagian',
                    'tanggal_proses': now,
                    'catatan_proses': catatan,
                })
                counts['sebagian'] += 1
                counts['tanpa_cuaca'] += 1

        if weather_map:
            self.browse([rec.id for rec in weather_map.values()]).write({
                'status_proses': 'tergabung',
                'tanggal_proses': now,
                'catatan_proses': False,
            })
        return counts

    @api.model
    def action_buka_pengolahan(self):
        return {
            'type': 'ir.actions.act_window',
            'name': 'Pengolahan & Penggabungan Dataset',
            'res_model': 'gumijus.pengolahan.dataset',
            'view_mode': 'form',
            'target': 'new',
        }

    @api.model
    def action_buka_pratinjau(self):
        return {
            'type': 'ir.actions.act_window',
            'name': 'Pratinjau Dataset Terstruktur',
            'res_model': 'gumijus.dataset',
            'view_mode': 'tree,form',
            'context': {'search_default_filter_tergabung': 1},
        }


class GumijusStokBom(models.Model):
    _name = 'gumijus.stok.bom'
    _description = 'Referensi Stok dan Bill of Materials Hasil Impor'
    _order = 'tanggal_impor desc, id_bahan'

    name = fields.Char(string='Nama Referensi', compute='_compute_name', store=True)
    import_id = fields.Many2one(
        'gumijus.import.log', string='Impor', ondelete='set null')
    id_cabang = fields.Many2one('stock.warehouse', string='Cabang')
    id_bahan = fields.Many2one(
        'product.product', string='Bahan Baku', required=True)
    kuantitas_per_porsi = fields.Float(string='Kuantitas per Porsi')
    stok = fields.Float(string='Stok')
    satuan = fields.Many2one(
        related='id_bahan.uom_id', string='Satuan', readonly=True)
    tanggal_impor = fields.Datetime(
        string='Tanggal Impor', default=fields.Datetime.now)
    status_validasi = fields.Selection([
        ('valid', 'Valid'),
        ('ditolak', 'Ditolak'),
    ], string='Status Validasi', default='valid')

    @api.depends('id_bahan', 'id_cabang')
    def _compute_name(self):
        for rec in self:
            rec.name = '%s - %s' % (
                rec.id_bahan.name or 'Bahan Baku',
                rec.id_cabang.name or 'Semua Cabang',
            )


class GumijusPengolahanDataset(models.TransientModel):
    _name = 'gumijus.pengolahan.dataset'
    _description = 'Pengolahan dan Penggabungan Dataset'

    id_cabang = fields.Many2one('stock.warehouse', string='Cabang')
    tanggal_mulai = fields.Date(string='Tanggal Mulai')
    tanggal_selesai = fields.Date(string='Tanggal Selesai')
    state = fields.Selection([
        ('draft', 'Siap'),
        ('done', 'Selesai'),
    ], string='Status', default='draft')
    jumlah_diproses = fields.Integer(string='Baris Diperiksa', default=0)
    jumlah_duplikat = fields.Integer(string='Duplikat Dihapus', default=0)
    jumlah_tergabung = fields.Integer(string='Baris Tergabung', default=0)
    jumlah_sebagian = fields.Integer(string='Baris Tanpa Cuaca', default=0)
    jumlah_negatif = fields.Integer(string='Nilai Dibersihkan', default=0)
    hasil = fields.Text(string='Hasil Proses')

    def action_proses(self):
        self.ensure_one()
        if self.tanggal_mulai and self.tanggal_selesai and self.tanggal_selesai < self.tanggal_mulai:
            raise UserError('Tanggal selesai tidak boleh lebih awal dari tanggal mulai.')
        hasil = self.env['gumijus.dataset']._proses_dataset(
            cabang_id=self.id_cabang.id if self.id_cabang else False,
            tanggal_mulai=self.tanggal_mulai,
            tanggal_selesai=self.tanggal_selesai,
        )
        self.write({
            'state': 'done',
            'jumlah_diproses': hasil['diproses'],
            'jumlah_duplikat': hasil['duplikat'],
            'jumlah_tergabung': hasil['tergabung'],
            'jumlah_sebagian': hasil['sebagian'],
            'jumlah_negatif': hasil['negatif'],
            'hasil': (
                '%d baris diperiksa; %d duplikat dihapus; %d baris tergabung; '
                '%d baris tanpa cuaca; %d baris dibersihkan.'
                % (hasil['diproses'], hasil['duplikat'], hasil['tergabung'],
                   hasil['sebagian'], hasil['negatif'])
            ),
        })
        return {
            'type': 'ir.actions.act_window',
            'res_model': self._name,
            'res_id': self.id,
            'view_mode': 'form',
            'target': 'new',
        }

    def action_buka_pratinjau(self):
        return self.env['gumijus.dataset'].action_buka_pratinjau()


class GumijusPrediksi(models.Model):
    _name = 'gumijus.prediksi'
    _description = 'Proses Prediksi Kebutuhan Bahan Baku'
    _order = 'tanggal_jalan desc, id desc'

    name = fields.Char(string='Nama Proses', required=True,
                       default='Prediksi Kebutuhan Bahan Baku')
    periode_mulai = fields.Date(string='Periode Mulai', required=True)
    periode_selesai = fields.Date(string='Periode Selesai', required=True)
    id_cabang = fields.Many2one('stock.warehouse', string='Cabang', required=True)
    versi_model = fields.Char(string='Versi Model', default='v1.4.0')
    status = fields.Selection([
        ('draft', 'Draft'),
        ('proses', 'Diproses'),
        ('selesai', 'Selesai'),
    ], string='Status', default='draft')
    tanggal_jalan = fields.Datetime(string='Tanggal Dijalankan')
    tanggal = fields.Date(
        string='Tanggal', compute='_compute_tanggal', store=True)
    catatan = fields.Text(string='Catatan')
    rekomendasi_ids = fields.One2many(
        'gumijus.rekomendasi', 'prediksi_id', string='Rekomendasi')

    @api.depends('tanggal_jalan')
    def _compute_tanggal(self):
        for rec in self:
            rec.tanggal = rec.tanggal_jalan.date() if rec.tanggal_jalan else False

    _managed_fields = frozenset({
        'model_version_id', 'as_of', 'input_snapshot', 'input_fingerprint', 'detail_menu_ids',
        'peringatan_data', 'run_terverifikasi',
    })
    _result_fields = _managed_fields | {'status', 'versi_model', 'tanggal_jalan', 'tanggal', 'rekomendasi_ids'}

    model_version_id = fields.Many2one('gumijus.model.version', ondelete='restrict', copy=False)
    as_of = fields.Datetime(string='Waktu Keputusan (UTC)', copy=False)
    forecast_source = fields.Char(string='Sumber Prakiraan')
    input_snapshot = fields.Json(copy=False)
    input_fingerprint = fields.Char(copy=False)
    peringatan_data = fields.Text(string='Peringatan Data', copy=False)
    detail_menu_ids = fields.One2many('gumijus.prediksi.menu', 'prediksi_id', string='Prediksi Menu', copy=False)
    versi_aktif = fields.Char(string='Versi Aktif', compute='_compute_versi_aktif')
    run_terverifikasi = fields.Boolean(compute='_compute_run_terverifikasi')

    @api.depends('id_cabang')
    def _compute_versi_aktif(self):
        for rec in self:
            company = rec.id_cabang.company_id
            if company and company in self.env.companies:
                rec.versi_aktif = self.env['gumijus.model.version']._active_record(company).version
            else:
                rec.versi_aktif = False

    @api.depends('model_version_id', 'input_snapshot', 'input_fingerprint', 'status')
    def _compute_run_terverifikasi(self):
        for rec in self:
            rec.run_terverifikasi = bool(
                rec.model_version_id and rec.input_snapshot and rec.input_fingerprint and rec.status == 'selesai'
            )

    @api.constrains('periode_mulai', 'periode_selesai')
    def _check_period(self):
        for rec in self:
            if rec.periode_mulai and rec.periode_selesai and rec.periode_selesai < rec.periode_mulai:
                raise ValidationError('Periode selesai tidak boleh lebih awal dari periode mulai.')

    def _check_prediction_role(self):
        if not self.env.su and not self.env.user.has_group('gumijus_prediction.group_gumijus_pjo'):
            raise AccessError('Hanya Penanggung Jawab Operasional (JB-02) yang dapat menjalankan prediksi.')

    @api.model_create_multi
    def create(self, vals_list):
        self._check_prediction_role()
        protected = self._managed_fields if self.env.su else self._result_fields
        if any(protected.intersection(vals) for vals in vals_list):
            raise AccessError('Field hasil prediksi hanya diisi oleh sistem.')
        context = {key: value for key, value in self.env.context.items()
                   if not (key.startswith('default_') and key[8:] in protected)}
        records = super(GumijusPrediksi, self.with_context(context)).create(vals_list)
        self.env['gumijus.prediction.inputs']._branches(records.id_cabang.ids)
        return records

    def _lock_prediction(self, operation):
        self._check_prediction_role()
        self.check_access_rights(operation)
        self.check_access_rule(operation)
        if not self or self.exists() != self:
            raise ValidationError('Record prediksi tidak tersedia.')
        self.env.cr.execute(
            'SELECT id FROM gumijus_prediksi WHERE id IN %s ORDER BY id FOR UPDATE', (tuple(self.ids),)
        )
        self.invalidate_recordset()

    def write(self, vals):
        if not self:
            return super().write(vals)
        self._lock_prediction('write')
        protected = self._managed_fields if self.env.su else self._result_fields
        if protected.intersection(vals) or any(rec.model_version_id or rec.input_snapshot for rec in self):
            raise AccessError('Run terkelola dan hasil prediksi tidak dapat diedit langsung.')
        if not self.env.su and any(rec.status != 'draft' for rec in self):
            raise AccessError('Hanya draft prediksi yang dapat diubah.')
        if 'id_cabang' in vals:
            self.env['gumijus.prediction.inputs']._branches([vals['id_cabang']])
        return super().write(vals)

    @api.ondelete(at_uninstall=False)
    def _prevent_delete_prediction(self):
        self._lock_prediction('unlink')
        if any(rec.model_version_id or rec.input_snapshot or (not self.env.su and rec.status != 'draft') for rec in self):
            raise AccessError('Riwayat prediksi tidak dapat dihapus.')

    def copy(self, default=None):
        raise AccessError('Buat draft baru untuk prediksi baru.')

    def action_jalankan(self):
        self._lock_prediction('write')
        service = self.env['gumijus.service.prediksi']
        with self.env.cr.savepoint():
            for rec in self:
                if rec.run_terverifikasi:
                    continue
                if rec.status != 'draft' or rec.rekomendasi_ids or rec.detail_menu_ids:
                    raise ValidationError('Prediksi membutuhkan draft baru tanpa hasil legacy.')
                result = service._prepare_prediction_run(rec)
                super(GumijusPrediksi, rec).write({'status': 'proses'})
                details = self.env['gumijus.prediksi.menu'].with_context({}).sudo()
                super(GumijusPrediksiMenu, details).create([
                    {'prediksi_id': rec.id, 'tanggal': day, 'id_cabang': branch,
                     'id_menu': menu, 'estimasi_porsi': portions}
                    for day, branch, menu, portions in result['predictions']
                ])
                rec._create_managed_recommendations(result)
                super(GumijusPrediksi, rec).write({
                    'model_version_id': result['model_version_id'], 'versi_model': result['version'],
                    'as_of': result['as_of'], 'tanggal_jalan': fields.Datetime.now(),
                    'input_snapshot': result['snapshot'], 'input_fingerprint': result['fingerprint'],
                    'peringatan_data': '\n'.join(result['warnings']), 'status': 'selesai',
                })
        return True

    def _create_managed_recommendations(self, result):
        self.ensure_one()
        model = self.env['gumijus.rekomendasi'].with_context({}).sudo()
        return super(GumijusRekomendasi, model).create([
            {
                'prediksi_id': self.id, 'periode': row['date'], 'id_cabang': row['branch_id'],
                'id_bahan': row['ingredient_id'], 'estimasi_kebutuhan': row['quantity'],
                'stok_saat_ini': row['opening'], 'saldo_akhir_proyeksi': row['ending'],
                'snapshot_uom_id': row['uom_id'], 'snapshot_uom_label': result['unit_labels'][row['uom_id']],
                'terkelola': True,
            }
            for row in result['projection']
        ])

    def action_export_run(self):
        return self.env['gumijus.rekomendasi']._action_result_download('csv', run=self)

    def action_export_run_xlsx(self):
        return self.env['gumijus.rekomendasi']._action_result_download('xlsx', run=self)

    def action_lihat_rekomendasi(self):
        self.ensure_one()
        self.check_access_rights('read')
        self.check_access_rule('read')
        self.env['gumijus.service.dashboard'].periksa_hak_akses()
        return {
            'type': 'ir.actions.act_window',
            'name': 'Rekomendasi Pengadaan',
            'res_model': 'gumijus.rekomendasi',
            'view_mode': 'tree,form',
            'domain': [('prediksi_id', '=', self.id)],
            'context': {'default_prediksi_id': self.id},
        }


class GumijusPrediksiMenu(models.Model):
    _name = 'gumijus.prediksi.menu'
    _description = 'Prediksi Penjualan Menu Harian'
    _order = 'tanggal, id_cabang, id_menu'

    prediksi_id = fields.Many2one('gumijus.prediksi', required=True, ondelete='restrict')
    tanggal = fields.Date(required=True)
    id_cabang = fields.Many2one('stock.warehouse', string='Cabang', required=True)
    id_menu = fields.Many2one('product.product', string='Menu', required=True)
    estimasi_porsi = fields.Float(required=True, string='Estimasi Porsi')

    _sql_constraints = [
        ('run_date_menu', 'unique(prediksi_id, tanggal, id_menu)', 'Prediksi menu harian sudah tersimpan.'),
    ]

    @api.constrains('prediksi_id', 'tanggal', 'id_cabang', 'estimasi_porsi')
    def _check_detail(self):
        for row in self:
            run = row.prediksi_id
            if run.id_cabang != row.id_cabang or not run.periode_mulai <= row.tanggal <= run.periode_selesai:
                raise ValidationError('Tanggal atau cabang detail menu tidak cocok dengan run.')
            if not math.isfinite(row.estimasi_porsi) or row.estimasi_porsi < 0:
                raise ValidationError('Prediksi porsi harus finite dan nonnegatif.')

    @api.model_create_multi
    def create(self, vals_list):
        raise AccessError('Detail menu hanya dibuat oleh proses prediksi.')

    def write(self, vals):
        raise AccessError('Detail menu tidak dapat diedit.')

    @api.ondelete(at_uninstall=False)
    def _prevent_delete(self):
        raise AccessError('Detail menu tidak dapat dihapus.')


class GumijusRekomendasi(models.Model):
    _name = 'gumijus.rekomendasi'
    _description = 'Rekomendasi Pengadaan Bahan Baku'
    _order = 'periode desc, id_cabang, id_bahan'

    periode = fields.Date(string='Periode', required=True)
    tanggal = fields.Date(
        string='Tanggal', related='periode', store=True)
    id_cabang = fields.Many2one('stock.warehouse', string='Cabang', required=True)
    id_bahan = fields.Many2one('product.product', string='Bahan Baku', required=True,
                               domain="[('categ_id.name', '=', 'Bahan Baku')]")
    prediksi_id = fields.Many2one('gumijus.prediksi', string='Proses Prediksi')
    est_porsi_terjual = fields.Float(string='Estimasi Porsi Terjual')
    estimasi_kebutuhan = fields.Float(string='Estimasi Kebutuhan')
    kebutuhan_kotor = fields.Float(
        string='Kebutuhan Kotor', related='estimasi_kebutuhan', store=True)
    stok_saat_ini = fields.Float(string='Stok Saat Ini')
    rek_pengadaan = fields.Float(
        string='Rekomendasi Pengadaan', compute='_compute_rek_pengadaan', store=True)
    nama_bahan = fields.Char(related='id_bahan.name', string='Bahan Baku')
    satuan = fields.Many2one('uom.uom', string='Satuan', compute='_compute_satuan_hasil')
    status = fields.Selection([
        ('kurang', 'Perlu Pengadaan'),
        ('cukup', 'Stok Cukup'),
    ], string='Status Pasokan', compute='_compute_status', store=True)

    terkelola = fields.Boolean(default=False, copy=False)
    saldo_akhir_proyeksi = fields.Float(string='Saldo Akhir Proyeksi', copy=False)
    snapshot_uom_id = fields.Many2one('uom.uom', ondelete='restrict', copy=False)
    snapshot_uom_label = fields.Char(copy=False)
    satuan_hasil = fields.Char(string='Satuan Hasil', compute='_compute_satuan_hasil')

    def init(self):
        self.env.cr.execute("""
            CREATE UNIQUE INDEX IF NOT EXISTS gumijus_rekomendasi_managed_daily_unique
            ON gumijus_rekomendasi (prediksi_id, periode, id_bahan) WHERE terkelola IS TRUE
        """)

    @api.depends('terkelola', 'snapshot_uom_id', 'snapshot_uom_label', 'id_bahan.uom_id.name')
    def _compute_satuan_hasil(self):
        for row in self:
            row.satuan = row.snapshot_uom_id if row.terkelola else row.id_bahan.uom_id
            row.satuan_hasil = row.snapshot_uom_label if row.terkelola else row.satuan.name

    @api.model
    def _guard_legacy_mutation(self, vals):
        if not self.env.su or vals.get('terkelola') or any(
            rec.terkelola or rec.prediksi_id.model_version_id for rec in self
        ):
            raise AccessError('Hasil rekomendasi dikelola oleh proses prediksi.')
        target = self.env['gumijus.prediksi'].browse(vals.get('prediksi_id'))
        if target.model_version_id or target.input_snapshot:
            raise AccessError('Run terkelola tidak menerima rekomendasi manual.')

    @api.model_create_multi
    def create(self, vals_list):
        defaults = self.default_get(['prediksi_id', 'terkelola'])
        for vals in vals_list:
            self._guard_legacy_mutation({**defaults, **vals})
        return super().create(vals_list)

    def write(self, vals):
        self._guard_legacy_mutation(vals)
        return super().write(vals)

    @api.ondelete(at_uninstall=False)
    def _prevent_delete_recommendations(self):
        self._guard_legacy_mutation({})

    def copy(self, default=None):
        self._guard_legacy_mutation(default or {})
        return super().copy(default)

    @api.constrains('terkelola', 'prediksi_id', 'id_cabang', 'periode', 'snapshot_uom_id',
                    'snapshot_uom_label', 'saldo_akhir_proyeksi', 'estimasi_kebutuhan', 'stok_saat_ini')
    def _check_managed_recommendation(self):
        for row in self.filtered('terkelola'):
            run = row.prediksi_id
            if (not run or run.id_cabang != row.id_cabang
                    or not run.periode_mulai <= row.periode <= run.periode_selesai
                    or not row.snapshot_uom_id or not row.snapshot_uom_label):
                raise ValidationError('Tanggal, cabang atau satuan hasil tidak sesuai run prediksi.')
            if any(not math.isfinite(value) or value < 0 for value in
                   (row.saldo_akhir_proyeksi, row.estimasi_kebutuhan, row.stok_saat_ini)):
                raise ValidationError('Kebutuhan dan saldo proyeksi harus finite dan nonnegatif.')

    @api.depends('estimasi_kebutuhan', 'stok_saat_ini')
    def _compute_rek_pengadaan(self):
        for rec in self:
            rec.rek_pengadaan = self.env['gumijus.service.prediksi'].hitung_rekomendasi_pengadaan(
                rec.estimasi_kebutuhan, rec.stok_saat_ini)

    @api.depends('rek_pengadaan')
    def _compute_status(self):
        for rec in self:
            rec.status = 'kurang' if rec.rek_pengadaan > 0 else 'cukup'

    @api.constrains('estimasi_kebutuhan', 'stok_saat_ini', 'rek_pengadaan')
    def _check_nilai_non_negatif(self):
        for rec in self:
            if min(rec.estimasi_kebutuhan, rec.stok_saat_ini, rec.rek_pengadaan) < 0:
                raise ValidationError('Estimasi kebutuhan, stok, dan rekomendasi pengadaan tidak boleh negatif.')

    versi_run = fields.Char(related='prediksi_id.versi_model', string='Versi Run')

    def _action_result_download(self, fmt, run=None):
        self.env['gumijus.service.dashboard'].periksa_hak_akses()
        if run:
            run.ensure_one()
            run.check_access_rights('read')
            run.check_access_rule('read')
            scope = 'prediksi_id=%d' % run.id
        else:
            if not self or self.exists() != self:
                raise ValidationError('Pilih setidaknya satu baris rekomendasi yang tersedia.')
            self.check_access_rights('read')
            self.check_access_rule('read')
            scope = 'ids=' + ','.join(map(str, sorted(self.ids)))
        return {
            'type': 'ir.actions.act_url', 'target': 'self',
            'url': '/gumijus/export/rekomendasi?format=%s&%s' % (fmt, scope),
        }

    def action_export(self):
        return self._action_result_download('csv')

    def action_export_xlsx(self):
        return self._action_result_download('xlsx')

    @api.model
    def _dashboard_id(self, value, accessible_ids):
        if value is False or value is None:
            return None
        if type(value) is int and value in accessible_ids:
            return value
        if isinstance(value, str) and re.fullmatch(r'[1-9][0-9]{0,9}', value):
            if int(value) in accessible_ids:
                return int(value)
        raise ValidationError('Filter cabang atau bahan tidak tersedia.')

    @api.model
    def _publication_rows(self, records, branches, start, end):
        managed = records.filtered(lambda row: row.terkelola and row.prediksi_id.run_terverifikasi)
        managed_months = {(row.id_cabang.id, row.periode.strftime('%Y-%m')) for row in managed}
        legacy = {}
        for row in records:
            key = (row.id_cabang.id, row.periode.strftime('%Y-%m'))
            if not row.terkelola and key not in managed_months:
                legacy[key + (row.id_bahan.id,)] = row

        def rank(row):
            return row.prediksi_id.as_of, row.prediksi_id.id

        day_ranks = {}
        report_ranks = {}
        coverage = {}
        for row in managed:
            branch = row.id_cabang.id
            day_key = (branch, row.periode)
            day_ranks[day_key] = max(rank(row), day_ranks.get(day_key, rank(row)))
            if branch in branches and (not start or start <= row.periode <= end):
                report_ranks[branch] = max(rank(row), report_ranks.get(branch, rank(row)))

        trend = [row for row in managed if rank(row) == day_ranks[row.id_cabang.id, row.periode]]
        trend.extend(legacy.values())
        procurement = []
        for row in managed:
            branch = row.id_cabang.id
            if report_ranks.get(branch) != rank(row) or (start and not start <= row.periode <= end):
                continue
            procurement.append(row)
            data = coverage.setdefault(branch, {
                'branch': row.id_cabang.name, 'run_id': row.prediksi_id.id, 'run': row.prediksi_id.name,
                'version': row.prediksi_id.versi_model, 'dates': set(),
            })
            data['dates'].add(row.periode)
        for row in legacy.values():
            if (row.id_cabang.id in branches and row.id_cabang.id not in report_ranks
                    and (not start or start <= row.periode <= end)):
                procurement.append(row)
        for item in coverage.values():
            days = sorted(item.pop('dates'))
            item.update(date_from=days[0].isoformat(), date_to=days[-1].isoformat(), days=len(days))
        return trend, procurement, list(coverage.values())

    @api.model
    def get_dashboard_data(self, cabang_id=False, periode=False, bahan_id=False):
        self.env['gumijus.service.dashboard'].periksa_hak_akses()
        records = self.search([], order='periode, id')
        warehouses = self.env['stock.warehouse'].search([
            '|', ('code', 'in', ['TBI', 'SKJ', 'BBT', 'GKL']),
            ('id', 'in', records.id_cabang.ids),
        ], order='id')
        branches = warehouses
        selected_branch = self._dashboard_id(cabang_id, warehouses.ids)
        if selected_branch is not None:
            branches = warehouses.filtered(lambda w: w.id == selected_branch)
        materials = self.env['product.product'].search([
            '|', ('categ_id.name', '=', 'Bahan Baku'), ('id', 'in', records.id_bahan.ids),
        ], order='name, id')
        selected_material = self._dashboard_id(bahan_id, materials.ids)
        bahan = materials.filtered(lambda item: item.id == selected_material) if selected_material else materials

        start = end = None
        if periode is not False and periode is not None and periode != '':
            try:
                if not isinstance(periode, str) or not re.fullmatch(r'[0-9]{4}-[0-9]{2}(?:-[0-9]{2})?', periode):
                    raise ValueError
                if len(periode) == 7:
                    start = date.fromisoformat(periode + '-01')
                    end = start.replace(day=monthrange(start.year, start.month)[1])
                else:
                    start = end = date.fromisoformat(periode)
            except ValueError as exc:
                raise ValidationError('Periode harus berupa YYYY-MM atau YYYY-MM-DD.') from exc

        effective, procurement_rows, coverage = self._publication_rows(records, set(branches.ids), start, end)
        branch_ids = set(branches.ids)
        if selected_material:
            procurement_rows = [row for row in procurement_rows if row.id_bahan.id == selected_material]
        procurement_rows.sort(key=lambda row: (row.periode, row.id_cabang.id, row.id_bahan.id, row.id))
        trend_rows = [row for row in effective if row.id_cabang.id in branch_ids
                      and row.id_bahan.id == selected_material]
        label_periode = sorted({row.periode.strftime('%Y-%m') for row in trend_rows})[-4:]
        trend = []
        if trend_rows and len({row.satuan.id for row in trend_rows}) == 1 and trend_rows[0].satuan:
            warna = ['#2e7d32', '#ef6c00', '#1565c0', '#6a1b9a']
            for idx, cabang in enumerate(branches):
                trend.append({
                    'cabang': cabang.name, 'color': warna[idx % len(warna)],
                    'values': [round(sum(row.estimasi_kebutuhan for row in trend_rows
                                         if row.id_cabang == cabang and row.periode.strftime('%Y-%m') == period), 2)
                               for period in label_periode],
                })

        stok = {}
        for produk in bahan:
            stok[produk.id] = {
                'bahan': produk.name,
                'satuan': produk.uom_id.name or '',
                'stok': 0.0,
            }
        for cabang in branches:
            quants = self.env['stock.quant'].search([
                ('location_id', 'child_of', cabang.lot_stock_id.id),
                ('product_id', 'in', bahan.ids),
            ])
            for quant in quants:
                if quant.product_id.id in stok:
                    stok[quant.product_id.id]['stok'] += quant.quantity
        kurang = {row.id_bahan.id for row in procurement_rows if row.status == 'kurang'}
        stok_ringkas = []
        for bahan_key, nilai in stok.items():
            nilai['stok'] = round(nilai['stok'], 2)
            nilai['status'] = (
                'Kritis' if nilai['stok'] <= 0
                else 'Perlu Pengadaan' if bahan_key in kurang else 'Aman')
            stok_ringkas.append(nilai)
        stok_ringkas.sort(key=lambda x: x['bahan'])

        cuaca = []
        for cabang in branches:
            data = self.env['gumijus.dataset'].search([
                ('id_cabang', '=', cabang.id),
                ('sumber', '=', 'Cuaca'),
            ], order='tanggal desc', limit=1)
            if data:
                if data.curah_hujan <= 0:
                    kondisi = 'Cerah'
                elif data.curah_hujan < 5:
                    kondisi = 'Berawan'
                else:
                    kondisi = 'Hujan'
                cuaca.append({
                    'cabang': cabang.name,
                    'tanggal': data.tanggal.strftime('%d/%m/%Y'),
                    'kondisi': kondisi,
                    'suhu': data.suhu,
                    'curah_hujan': data.curah_hujan,
                })

        # Status model mengikuti evaluasi terbaru tiap cabang terpilih (konsisten dengan S-13).
        evaluasi_terbaru = {}
        for rec in self.env['gumijus.evaluasi'].search(
                [('id_cabang', 'in', branches.ids)], order='periode_selesai desc, id desc'):
            evaluasi_terbaru.setdefault(rec.id_cabang.id, rec)
        perlu_retrain = any(rec.perlu_retrain for rec in evaluasi_terbaru.values())
        evaluasi_tertinggi = max(evaluasi_terbaru.values(), key=lambda rec: rec.nilai_wape, default=None)
        company = branches.company_id if selected_branch else self.env.company
        active = self.env['gumijus.model.version']._active_record(company)
        model_status = 'Perlu Pelatihan Ulang' if perlu_retrain else 'OK'
        if not active:
            model_status = 'Belum Ada Model Aktif'
        procurement = [{
            'periode': rec.periode.isoformat(),
            'cabang': rec.id_cabang.name,
            'bahan': rec.id_bahan.name,
            'estimasi': round(rec.estimasi_kebutuhan, 2),
            'rekomendasi': round(rec.rek_pengadaan, 2),
            'satuan': rec.satuan_hasil or '',
            'status': 'Perlu Pengadaan' if rec.status == 'kurang' else 'Stok Cukup',
            'status_code': rec.status,
            'prediction_run_id': rec.prediksi_id.id if rec.terkelola else False,
            'source': 'Run harian' if rec.terkelola else 'Legacy',
        } for rec in procurement_rows[:20]]
        totals = None
        if (selected_material and procurement_rows and procurement_rows[0].satuan
                and len({row.satuan.id for row in procurement_rows}) == 1):
            totals = {
                'estimasi': sum(row.estimasi_kebutuhan for row in procurement_rows),
                'rekomendasi': sum(row.rek_pengadaan for row in procurement_rows),
                'satuan': procurement_rows[0].satuan_hasil,
            }

        periode_options = []
        for kunci in sorted({rec.periode.strftime('%Y-%m') for rec in effective}, reverse=True):
            tahun, bulan = [int(x) for x in kunci.split('-')]
            nama_bulan = [
                'Januari', 'Februari', 'Maret', 'April', 'Mei', 'Juni',
                'Juli', 'Agustus', 'September', 'Oktober', 'November', 'Desember',
            ][bulan - 1]
            periode_options.append({
                'value': kunci,
                'label': '%s %d' % (nama_bulan, tahun),
            })

        return {
            'cabang_options': [{'id': w.id, 'name': w.name} for w in warehouses],
            'bahan_options': [{'id': b.id, 'name': b.name} for b in materials],
            'publication_coverage': coverage,
            'procurement_count': len(procurement_rows),
            'totals': totals,
            'periode_options': periode_options,
            'trend_labels': label_periode if trend else [],
            'trend_series': trend,
            'stock_summary': stok_ringkas,
            'weather': cuaca,
            'branch_count': len(branches),
            'procurement': procurement,
            'model_status': model_status,
            'model_note': (
                'WAPE tertinggi %.1f%% pada %s (ambang batas 25%%).'
                % (evaluasi_tertinggi.nilai_wape, evaluasi_tertinggi.id_cabang.name)
                if evaluasi_tertinggi else 'Belum ada data evaluasi.'
            ),
            'model_version': active.version if active else 'Belum ada model aktif',
        }


class GumijusEvaluasi(models.Model):
    _name = 'gumijus.evaluasi'
    _description = 'Evaluasi Akurasi Model Prediksi'
    _order = 'periode_mulai desc, id_cabang'

    name = fields.Char(string='Nama Evaluasi', required=True,
                       default='Evaluasi Akurasi Model')
    periode_mulai = fields.Date(string='Periode Mulai', required=True)
    periode_selesai = fields.Date(string='Periode Selesai', required=True)
    id_cabang = fields.Many2one('stock.warehouse', string='Cabang', required=True)
    total_aktual = fields.Float(string='Total Aktual')
    total_prediksi = fields.Float(string='Total Prediksi')
    variance = fields.Float(
        string='Variance (Prediksi - Aktual)',
        compute='_compute_variance', store=True)
    deviasi_total = fields.Float(
        string='Deviasi Total', related='variance', store=True)
    periode = fields.Char(
        string='Periode', compute='_compute_periode', store=True)
    nilai_wape = fields.Float(string='Nilai WAPE (%)')
    ambang_batas = fields.Float(string='Ambang Batas (%)', default=25.0)
    perlu_retrain = fields.Boolean(
        string='Perlu Retrain', compute='_compute_status_model', store=True)
    status_model = fields.Selection([
        ('ok', 'OK'),
        ('retrain', 'Perlu Pelatihan Ulang'),
    ], string='Status Model', compute='_compute_status_model', store=True)
    catatan = fields.Text(string='Catatan')

    @api.depends('total_aktual', 'total_prediksi')
    def _compute_variance(self):
        for rec in self:
            rec.variance = rec.total_prediksi - rec.total_aktual

    @api.depends('periode_mulai', 'periode_selesai')
    def _compute_periode(self):
        for rec in self:
            if rec.periode_mulai and rec.periode_selesai:
                rec.periode = '%s s.d. %s' % (
                    rec.periode_mulai.strftime('%d/%m/%Y'),
                    rec.periode_selesai.strftime('%d/%m/%Y'),
                )
            else:
                rec.periode = False

    @api.depends('nilai_wape', 'ambang_batas')
    def _compute_status_model(self):
        for rec in self:
            rec.perlu_retrain = rec.nilai_wape > rec.ambang_batas
            rec.status_model = 'retrain' if rec.perlu_retrain else 'ok'

    def _action_download(self, fmt):
        self.env['gumijus.service.evaluasi.model'].periksa_hak_akses_evaluasi()
        if not self or self.exists() != self:
            raise ValidationError('Pilih setidaknya satu baris evaluasi yang tersedia.')
        self.check_access_rights('read')
        self.check_access_rule('read')
        return {
            'type': 'ir.actions.act_url', 'target': 'self',
            'url': '/gumijus/export/evaluasi?format=%s&ids=%s' % (fmt, ','.join(map(str, sorted(self.ids)))),
        }

    def action_export(self):
        return self._action_download('csv')

    def action_export_xlsx(self):
        return self._action_download('xlsx')


class GumijusEvaluasiWizard(models.TransientModel):
    _name = 'gumijus.evaluasi.wizard'
    _description = 'Hitung Evaluasi Akurasi Model'

    id_cabang = fields.Many2one(
        'stock.warehouse', string='Cabang', help='Kosongkan untuk mengevaluasi semua cabang.')
    periode_mulai = fields.Date(string='Periode Mulai', required=True)
    periode_selesai = fields.Date(string='Periode Selesai', required=True)

    def action_hitung(self):
        self.ensure_one()
        hasil = self.env['gumijus.service.evaluasi.model'].evaluasi_akurasi(
            self.id_cabang.ids, self.periode_mulai, self.periode_selesai)
        action = self.env['ir.actions.act_window']._for_xml_id('gumijus_prediction.action_evaluasi')
        action['domain'] = [('id', 'in', hasil.ids)]  # kosong bila data prediksi/aktual belum ada
        return action


class GumijusPelatihan(models.Model):
    _name = 'gumijus.pelatihan'
    _description = 'Pelatihan Ulang Model Prediksi'
    _order = 'tanggal desc, id desc'

    _result_fields = frozenset({
        'status', 'tanggal', 'periode_data', 'total_data', 'line_ids', 'jumlah_latih', 'jumlah_uji',
        'tanggal_cutoff', 'model_version_id', 'alasan_penolakan', 'company_id',
    })
    name = fields.Char(string='Nama Pelatihan', required=True, default='Pelatihan Ulang Model')
    tanggal = fields.Datetime(string='Tanggal Pelatihan', default=fields.Datetime.now)
    periode_data = fields.Char(string='Periode Data', default='Agustus - Oktober 2026')
    versi_model = fields.Char(string='Versi Model', default='v1.4.0')
    split_train = fields.Integer(string='Proporsi Data Latih (%)', default=80)
    split_test = fields.Integer(string='Proporsi Data Uji (%)', default=20)
    total_data = fields.Integer(string='Total Baris Data', default=0)
    status = fields.Selection([
        ('draft', 'Draft'), ('diuji', 'Lulus Pengujian'),
        ('ditolak', 'Ditolak'), ('selesai', 'Selesai'),
    ], string='Status', default='draft')
    line_ids = fields.One2many('gumijus.pelatihan.line', 'pelatihan_id', string='WAPE per Cabang')
    company_id = fields.Many2one('res.company', required=True, default=lambda self: self.env.company)
    tanggal_mulai = fields.Date(string='Awal Dataset')
    tanggal_selesai = fields.Date(string='Akhir Dataset')
    kalender_operasi = fields.Text(string='Tanggal Operasi')
    weather_import_ids = fields.Many2many('gumijus.import.log', string='Log Impor Cuaca')
    jumlah_latih = fields.Integer(string='Baris Latih', copy=False)
    jumlah_uji = fields.Integer(string='Baris Uji', copy=False)
    tanggal_cutoff = fields.Date(string='Cutoff Latih', copy=False)
    model_version_id = fields.Many2one('gumijus.model.version', copy=False)
    alasan_penolakan = fields.Text(string='Alasan Penolakan', copy=False)
    roster_preview = fields.Text(string='Cakupan Wajib', compute='_compute_version_summary')
    versi_aktif = fields.Char(string='Versi Aktif', compute='_compute_version_summary')

    @api.depends('company_id', 'status')
    def _compute_version_summary(self):
        registry = self.env['gumijus.model.version']
        for rec in self:
            active = registry._active_record(rec.company_id)
            rec.versi_aktif = active.version if active else False
            try:
                scope = registry._scope(rec.company_id)
            except ValidationError:
                rec.roster_preview = 'Cakupan belum dikonfigurasi oleh admin.'
            else:
                rec.roster_preview = '\n'.join(
                    'Cabang %s · menu %s · bahan %s' % (branch, item['menus'], item['materials'])
                    for branch, item in scope.items()
                )

    def _periksa_akses_pengembang(self):
        if not self.env.su and not self.env.user.has_group('gumijus_prediction.group_gumijus_pengembang'):
            raise AccessError('Hanya Pengembang Model Prediksi (JB-05) yang dapat melatih atau mengaktifkan model.')

    @api.constrains('split_train', 'split_test')
    def _check_split(self):
        for rec in self:
            if (rec.split_train, rec.split_test) != (80, 20):
                raise ValidationError('Proporsi data latih dan data uji harus 80:20.')

    @api.model_create_multi
    def create(self, vals_list):
        self._periksa_akses_pengembang()
        if self.env.su:
            return super().create(vals_list)
        if any(self._result_fields.intersection(vals) for vals in vals_list):
            raise AccessError('Field hasil pelatihan hanya diisi oleh sistem.')
        context = {key: value for key, value in self.env.context.items()
                   if not (key.startswith('default_') and key[8:] in self._result_fields)}
        return super(GumijusPelatihan, self.with_context(context)).create(vals_list)

    def _lock_training(self, operation):
        self._periksa_akses_pengembang()
        self.check_access_rights(operation)
        self.check_access_rule(operation)
        if not self or self.exists() != self:
            raise ValidationError('Record pelatihan tidak tersedia.')
        self.env.cr.execute(
            'SELECT id FROM gumijus_pelatihan WHERE id IN %s ORDER BY id FOR UPDATE',
            (tuple(self.ids),),
        )
        self.invalidate_recordset()

    def write(self, vals):
        if not self.env.su or any(self.mapped('model_version_id')):
            self._lock_training('write')
            if self._result_fields.intersection(vals) or any(rec.status != 'draft' for rec in self):
                raise AccessError('Hasil dan konfigurasi pelatihan yang telah diuji tidak dapat diedit.')
        return super().write(vals)

    @api.ondelete(at_uninstall=False)
    def _prevent_delete_training(self):
        self._lock_training('unlink')
        if any(rec.status != 'draft' or rec.model_version_id for rec in self):
            raise AccessError('Riwayat pelatihan tidak dapat dihapus.')

    def copy(self, default=None):
        raise AccessError('Buat draft baru untuk pelatihan baru.')

    def action_latih(self):
        self._lock_training('write')
        self.ensure_one()
        if self.model_version_id:
            return True
        if self.status != 'draft':
            raise ValidationError('Hanya draft yang dapat dilatih.')
        self._check_split()
        with self.env.cr.savepoint():
            version, source, evaluations = self.env['gumijus.model.version']._train(self)
            lines = [{
                'pelatihan_id': self.id, 'id_cabang': result['branch_id'], 'nilai_wape': result['wape'],
                'ambang_batas': 25.0,
                'terukur': result['wape'] is not None, 'dihitung': True,
                'sales_wape': result['sales_wape'], 'sales_terukur': result['sales_wape'] is not None,
                'alasan': '\n'.join(result['issues']) or (
                    'WAPE di atas 25%.' if result['status'] == 'retrain' else False
                ),
            } for result in evaluations]
            line_model = self.env['gumijus.pelatihan.line'].with_context({}).sudo()
            super(GumijusPelatihanLine, line_model).create(lines)
            super(GumijusPelatihan, self.sudo()).write({
                'model_version_id': version.id, 'versi_model': version.version,
                'status': 'diuji' if version.state == 'candidate' else 'ditolak', 'tanggal': fields.Datetime.now(),
                'periode_data': '%s — %s' % (self.tanggal_mulai, self.tanggal_selesai),
                'total_data': source['coverage']['train_rows'] + source['coverage']['test_rows'],
                'jumlah_latih': source['coverage']['train_rows'], 'jumlah_uji': source['coverage']['test_rows'],
                'tanggal_cutoff': source['cutoff'],
                'alasan_penolakan': '\n'.join(
                    'Cabang %s: %s' % (result['branch_id'], '; '.join(result['issues']) or 'WAPE di atas 25%')
                    for result in evaluations if result['status'] != 'ok'
                ),
            })
        return True

    def action_export_model(self):
        self.ensure_one()
        self._periksa_akses_pengembang()
        self.check_access_rights('read')
        self.check_access_rule('read')
        if not self.model_version_id:
            raise ValidationError('Pelatihan tidak memiliki artefak model.')
        return {'type': 'ir.actions.act_url', 'target': 'self',
                'url': '/gumijus/export/model/%d' % self.id}

    def action_simpan_versi(self):
        self._lock_training('write')
        self.ensure_one()
        if not self.model_version_id:
            raise ValidationError('Pelatihan belum memiliki paket model yang telah diuji.')
        with self.env.cr.savepoint():
            self.model_version_id._promote(self)
            if self.status != 'selesai':
                super(GumijusPelatihan, self).write({'status': 'selesai'})
        return True


class GumijusPelatihanLine(models.Model):
    _name = 'gumijus.pelatihan.line'
    _description = 'WAPE per Cabang pada Pelatihan Model'
    _order = 'id_cabang'

    pelatihan_id = fields.Many2one('gumijus.pelatihan', required=True, ondelete='cascade')
    id_cabang = fields.Many2one('stock.warehouse', string='Cabang', required=True)
    nilai_wape = fields.Float(string='Nilai WAPE (%)')
    ambang_batas = fields.Float(string='Ambang Batas (%)', default=25.0)
    dihitung = fields.Boolean(string='Hasil Holdout')
    terukur = fields.Boolean(string='WAPE Terukur')
    sales_wape = fields.Float(string='Sales WAPE (%)')
    sales_terukur = fields.Boolean(string='Sales WAPE Terukur')
    alasan = fields.Text(string='Alasan')
    status = fields.Selection([
        ('ok', 'OK'), ('retrain', 'Perlu Pelatihan Ulang'), ('tidak_terukur', 'Tidak Terukur'),
    ], string='Status', compute='_compute_status', store=True)

    @api.model_create_multi
    def create(self, vals_list):
        if not self.env.su or any(self.env['gumijus.pelatihan'].browse(
            vals.get('pelatihan_id') or self.env.context.get('default_pelatihan_id')
        ).model_version_id for vals in vals_list):
            raise AccessError('Baris hasil hanya diisi melalui aksi pelatihan.')
        return super().create(vals_list)

    def write(self, vals):
        if not self.env.su or any(self.mapped('pelatihan_id.model_version_id')):
            raise AccessError('Baris hasil tidak dapat diedit.')
        return super().write(vals)

    @api.ondelete(at_uninstall=False)
    def _prevent_delete_result(self):
        if not self.env.su or any(self.mapped('pelatihan_id.model_version_id')):
            raise AccessError('Baris hasil tidak dapat dihapus.')

    @api.depends('nilai_wape', 'ambang_batas', 'dihitung', 'terukur')
    def _compute_status(self):
        for rec in self:
            if rec.dihitung and not rec.terukur:
                rec.status = 'tidak_terukur'
            else:
                rec.status = 'retrain' if rec.nilai_wape > rec.ambang_batas else 'ok'


class ProductTemplate(models.Model):
    _inherit = 'product.template'

    masa_simpan_hari = fields.Integer(string='Masa Simpan (hari)')
    catatan_penyimpanan = fields.Text(string='Catatan Penyimpanan')
    batas_harga = fields.Float(string='Batas Harga', default=0.0)

    @api.model
    def default_get(self, fields_list):
        values = super().default_get(fields_list)
        if self.env.context.get('gumijus_bahan_baku') and 'categ_id' in fields_list:
            if not values.get('categ_id'):
                category = self.env['product.category'].search(
                    [('name', '=', 'Bahan Baku')], limit=1)
                if not category:
                    raise UserError(
                        "Kategori produk 'Bahan Baku' belum tersedia. "
                        'Buat kategorinya terlebih dahulu.')
                values['categ_id'] = category.id
        return values

    @api.model_create_multi
    def create(self, vals_list):
        category = False
        if self.env.context.get('gumijus_bahan_baku'):
            category = self.env['product.category'].search(
                [('name', '=', 'Bahan Baku')], limit=1)
            if not category:
                raise UserError(
                    "Kategori produk 'Bahan Baku' belum tersedia. "
                    'Buat kategorinya terlebih dahulu.')
        prepared = []
        for values in vals_list:
            values = dict(values)
            if category and not values.get('categ_id'):
                values['categ_id'] = category.id
            prepared.append(values)
        return super().create(prepared)

    @api.constrains('standard_price', 'list_price', 'batas_harga')
    def _check_harga_non_negatif(self):
        for rec in self:
            if min(rec.standard_price, rec.list_price, rec.batas_harga) < 0:
                raise ValidationError(
                    'Harga pokok, harga jual, dan batas harga tidak boleh negatif.')

    @api.constrains('masa_simpan_hari')
    def _check_masa_simpan_non_negatif(self):
        for rec in self:
            if rec.masa_simpan_hari < 0:
                raise ValidationError('Masa simpan tidak boleh bernilai negatif.')


class MrpBom(models.Model):
    _inherit = 'mrp.bom'

    @api.constrains('product_qty')
    def _check_kuantitas_per_porsi(self):
        for rec in self:
            if rec.product_qty < 0:
                raise ValidationError('Kuantitas per porsi tidak boleh negatif.')


class MrpBomLine(models.Model):
    _inherit = 'mrp.bom.line'

    @api.constrains('product_qty')
    def _check_kuantitas_bahan(self):
        for rec in self:
            if rec.product_qty < 0:
                raise ValidationError('Kuantitas bahan pada BoM tidak boleh negatif.')


class StockMove(models.Model):
    _inherit = 'stock.move'

    gumijus_stok_harian_id = fields.Many2one(
        'gumijus.stok.harian', string='Catatan Stok Gumijus',
        readonly=True, copy=False, index=True, ondelete='restrict')
    gumijus_receipt_synced = fields.Boolean(
        string='Receipt Gumijus Tersinkron', default=False,
        readonly=True, copy=False, index=True)


class StockPicking(models.Model):
    _inherit = 'stock.picking'

    def _sync_gumijus_receipt_to_daily_stock(self):
        stock_model = self.env['gumijus.stok.harian']
        for picking in self.filtered(
            lambda rec: rec.state == 'done'
            and rec.picking_type_id.code == 'incoming'
        ):
            moves = picking.move_ids.filtered(
                lambda rec: rec.state == 'done'
                and not rec.gumijus_receipt_synced
                and rec.product_id.product_tmpl_id.categ_id.name == 'Bahan Baku'
            )
            if not moves:
                continue
            warehouse = picking.picking_type_id.warehouse_id
            if not warehouse:
                raise UserError(
                    'Receipt tidak dapat disinkronkan: tipe operasi belum terhubung '
                    'ke gudang cabang.')
            tanggal = fields.Datetime.context_timestamp(
                picking, picking.date_done or fields.Datetime.now()).date()
            for move in moves:
                jumlah = move.product_uom._compute_quantity(
                    move.quantity, move.product_id.uom_id)
                if jumlah <= 0:
                    continue

                lock_key = '%s:%s:%s' % (warehouse.id, move.product_id.id, tanggal)
                self.env.cr.execute(
                    'SELECT pg_advisory_xact_lock(hashtextextended(%s, 0))',
                    (lock_key,),
                )
                domain = [
                    ('tanggal', '=', tanggal),
                    ('id_cabang', '=', warehouse.id),
                    ('id_bahan', '=', move.product_id.id),
                ]
                catatan = stock_model.search(domain, limit=1)
                if catatan:
                    if catatan.status_closing == 'closing':
                        raise UserError(
                            'Receipt tidak dapat disinkronkan karena catatan stok '
                            'hari ini sudah Closing. Minta PJO membuka Closing terlebih dahulu.')
                    catatan.write({'jml_masuk': catatan.jml_masuk + jumlah})
                else:
                    sebelumnya = stock_model.search([
                        ('id_cabang', '=', warehouse.id),
                        ('id_bahan', '=', move.product_id.id),
                        ('tanggal', '<', tanggal),
                    ], order='tanggal desc, id desc', limit=1)
                    catatan = stock_model.create({
                        'tanggal': tanggal,
                        'id_cabang': warehouse.id,
                        'id_bahan': move.product_id.id,
                        'saldo_awal': sebelumnya.sisa_stok if sebelumnya else 0.0,
                        'jml_masuk': jumlah,
                    })
                move.write({
                    'gumijus_stok_harian_id': catatan.id,
                    'gumijus_receipt_synced': True,
                })
        return True

    def button_validate(self):
        result = super().button_validate()
        self._sync_gumijus_receipt_to_daily_stock()
        return result


class ResUsers(models.Model):
    _inherit = 'res.users'

    gumijus_cabang_id = fields.Many2one(
        'stock.warehouse', string='Cabang Gumijus',
        help='Cabang operasional yang boleh diakses oleh Staf Cabang (JB-04).')
    peran_gumijus = fields.Char(
        string='Peran Gumijus', compute='_compute_peran_gumijus')

    @api.depends('groups_id', 'gumijus_cabang_id')
    def _compute_peran_gumijus(self):
        daftar_peran = [
            ('gumijus_prediction.group_gumijus_cofounder', 'Co-founder (JB-01)'),
            ('gumijus_prediction.group_gumijus_pjo', 'Penanggung Jawab Operasional (JB-02)'),
            ('gumijus_prediction.group_gumijus_staf', 'Staf Cabang (JB-04)'),
            ('gumijus_prediction.group_gumijus_pengembang', 'Pengembang Model Prediksi (JB-05)'),
        ]
        for user in self:
            aktif = [
                label for xmlid, label in daftar_peran
                if user.has_group(xmlid)
            ]
            if user.gumijus_cabang_id and user.has_group('gumijus_prediction.group_gumijus_staf'):
                aktif = [
                    ('%s [%s]' % (lbl, user.gumijus_cabang_id.name))
                    if 'JB-04' in lbl else lbl
                    for lbl in aktif
                ]
            user.peran_gumijus = ', '.join(aktif) if aktif else 'Belum Ditetapkan'
