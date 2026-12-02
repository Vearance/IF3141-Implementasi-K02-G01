import base64
import csv
import io
import math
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

    def action_jalankan(self):
        if not self.env.su and not self.env.user.has_group('gumijus_prediction.group_gumijus_pjo'):
            raise AccessError(
                'Akses ditolak: hanya Penanggung Jawab Operasional (JB-02) yang '
                'berwenang menjalankan perhitungan prediksi pasokan bahan baku.')
        for rec in self:
            if rec.periode_selesai < rec.periode_mulai:
                raise UserError('Periode selesai tidak boleh lebih awal dari periode mulai.')
            rec.write({
                'status': 'selesai',
                'tanggal_jalan': fields.Datetime.now(),
            })

    def action_lihat_rekomendasi(self):
        self.ensure_one()
        self.env['gumijus.service.dashboard'].periksa_hak_akses()
        return {
            'type': 'ir.actions.act_window',
            'name': 'Rekomendasi Pengadaan',
            'res_model': 'gumijus.rekomendasi',
            'view_mode': 'tree,form',
            'domain': [('prediksi_id', '=', self.id)],
            'context': {'default_prediksi_id': self.id},
        }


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
    satuan = fields.Many2one(related='id_bahan.uom_id', string='Satuan', readonly=True)
    status = fields.Selection([
        ('kurang', 'Perlu Pengadaan'),
        ('cukup', 'Stok Cukup'),
    ], string='Status Pasokan', compute='_compute_status', store=True)

    @api.depends('estimasi_kebutuhan', 'stok_saat_ini')
    def _compute_rek_pengadaan(self):
        for rec in self:
            rec.rek_pengadaan = max(0.0, rec.estimasi_kebutuhan - rec.stok_saat_ini)

    @api.depends('rek_pengadaan')
    def _compute_status(self):
        for rec in self:
            rec.status = 'kurang' if rec.rek_pengadaan > 0 else 'cukup'

    @api.constrains('estimasi_kebutuhan', 'stok_saat_ini', 'rek_pengadaan')
    def _check_nilai_non_negatif(self):
        for rec in self:
            if min(rec.estimasi_kebutuhan, rec.stok_saat_ini, rec.rek_pengadaan) < 0:
                raise ValidationError('Estimasi kebutuhan, stok, dan rekomendasi pengadaan tidak boleh negatif.')

    def action_export(self):
        self.env['gumijus.service.dashboard'].periksa_hak_akses()
        return {
            'type': 'ir.actions.act_url',
            'url': '/gumijus/export/rekomendasi?format=csv',
            'target': 'self',
        }

    @api.model
    def get_dashboard_data(self, cabang_id=False, periode=False, bahan_id=False):
        self.env['gumijus.service.dashboard'].periksa_hak_akses()
        warehouses = self.env['stock.warehouse'].search(
            [('code', 'in', ['TBI', 'SKJ', 'BBT', 'GKL'])], order='id')
        branches = warehouses
        if cabang_id:
            branches = branches.filtered(lambda w: w.id == int(cabang_id))

        domain = []
        if branches:
            domain.append(('id_cabang', 'in', branches.ids))
        if bahan_id:
            domain.append(('id_bahan', '=', int(bahan_id)))
        if periode:
            try:
                tahun, bulan = [int(x) for x in str(periode).split('-')]
                awal = date(tahun, bulan, 1)
                akhir = date(tahun + (bulan // 12), (bulan % 12) + 1, 1)
                domain += [('periode', '>=', awal), ('periode', '<', akhir)]
            except Exception:
                pass

        rekomendasi = self.search(domain, order='periode, id_cabang, id_bahan')
        semua_rekomendasi = self.search(
            [('id_cabang', 'in', warehouses.ids)] +
            ([('id_bahan', '=', int(bahan_id))] if bahan_id else []),
            order='periode')

        label_periode = []
        for rec in semua_rekomendasi:
            kunci = rec.periode.strftime('%Y-%m')
            if kunci not in label_periode:
                label_periode.append(kunci)
        label_periode = sorted(label_periode)[-4:]
        if not label_periode:
            label_periode = ['2026-08', '2026-09', '2026-10', '2026-11']

        warna = ['#2e7d32', '#ef6c00', '#1565c0', '#6a1b9a']
        trend = []
        for idx, cabang in enumerate(branches):
            nilai = []
            for kunci in label_periode:
                total = sum(
                    rec.estimasi_kebutuhan
                    for rec in semua_rekomendasi
                    if rec.id_cabang == cabang and rec.periode.strftime('%Y-%m') == kunci
                )
                nilai.append(round(total, 2))
            trend.append({
                'cabang': cabang.name,
                'color': warna[idx % len(warna)],
                'values': nilai,
            })

        bahan_domain = [('categ_id.name', '=', 'Bahan Baku')]
        if bahan_id:
            bahan_domain.append(('id', '=', int(bahan_id)))
        bahan = self.env['product.product'].search(bahan_domain, order='name')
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
                ('product_id.categ_id.name', '=', 'Bahan Baku'),
            ])
            for quant in quants:
                if quant.product_id.id in stok:
                    stok[quant.product_id.id]['stok'] += quant.quantity
        stok_ringkas = []
        for nilai in stok.values():
            nilai['stok'] = round(nilai['stok'], 2)
            nilai['status'] = 'Aman' if nilai['stok'] > 0 else 'Kritis'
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

        evaluasi = self.env['gumijus.evaluasi'].search(
            [('id_cabang', 'in', warehouses.ids)], order='nilai_wape desc')
        perlu_retrain = any(rec.nilai_wape > rec.ambang_batas for rec in evaluasi)
        evaluasi_tertinggi = evaluasi[:1]
        pelatihan = self.env['gumijus.pelatihan'].search(
            [('status', '=', 'selesai')], order='tanggal desc', limit=1)

        nama_bulan_singkat = [
            'Jan', 'Feb', 'Mar', 'Apr', 'Mei', 'Jun',
            'Jul', 'Agu', 'Sep', 'Okt', 'Nov', 'Des',
        ]
        procurement = []
        for rec in rekomendasi[:20]:
            procurement.append({
                'periode': '%s %d' % (nama_bulan_singkat[rec.periode.month - 1], rec.periode.year),
                'cabang': rec.id_cabang.name,
                'bahan': rec.id_bahan.name,
                'estimasi': round(rec.estimasi_kebutuhan, 2),
                'rekomendasi': round(rec.rek_pengadaan, 2),
                'satuan': rec.satuan.name or '',
                'status': 'Perlu Pengadaan' if rec.status == 'kurang' else 'Stok Cukup',
                'status_code': rec.status,
            })

        periode_options = []
        for kunci in sorted({rec.periode.strftime('%Y-%m') for rec in semua_rekomendasi}, reverse=True):
            tahun, bulan = [int(x) for x in kunci.split('-')]
            nama_bulan = [
                'Januari', 'Februari', 'Maret', 'April', 'Mei', 'Juni',
                'Juli', 'Agustus', 'September', 'Oktober', 'November', 'Desember',
            ][bulan - 1]
            periode_options.append({
                'value': kunci,
                'label': '%s %d' % (nama_bulan, tahun),
            })
        if not periode_options:
            periode_options = [{'value': '2026-11', 'label': 'November 2026'}]

        return {
            'cabang_options': [{'id': w.id, 'name': w.name} for w in warehouses],
            'bahan_options': [{'id': b.id, 'name': b.name} for b in bahan],
            'periode_options': periode_options,
            'trend_labels': [
                ['Agustus', 'September', 'Oktober', 'November'][i]
                if len(label_periode) == 4 else item
                for i, item in enumerate(label_periode)
            ],
            'trend_series': trend,
            'stock_summary': stok_ringkas,
            'weather': cuaca,
            'procurement': procurement,
            'model_status': 'Perlu Pelatihan Ulang' if perlu_retrain else 'OK',
            'model_note': (
                'WAPE tertinggi %.1f%% pada %s (ambang batas 25%%).'
                % (evaluasi_tertinggi.nilai_wape, evaluasi_tertinggi.id_cabang.name)
                if evaluasi_tertinggi else 'Belum ada data evaluasi.'
            ),
            'model_version': pelatihan.versi_model if pelatihan else 'v1.4.0',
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


class GumijusPelatihan(models.Model):
    _name = 'gumijus.pelatihan'
    _description = 'Pelatihan Ulang Model Prediksi'
    _order = 'tanggal desc, id desc'

    name = fields.Char(string='Nama Pelatihan', required=True,
                       default='Pelatihan Ulang Model')
    tanggal = fields.Datetime(string='Tanggal Pelatihan', default=fields.Datetime.now)
    periode_data = fields.Char(string='Periode Data', default='Agustus - Oktober 2026')
    versi_model = fields.Char(string='Versi Model', default='v1.4.0')
    split_train = fields.Integer(string='Proporsi Data Latih (%)', default=80)
    split_test = fields.Integer(string='Proporsi Data Uji (%)', default=20)
    total_data = fields.Integer(string='Total Baris Data', default=0)
    status = fields.Selection([
        ('draft', 'Draft'),
        ('selesai', 'Selesai'),
    ], string='Status', default='draft')
    line_ids = fields.One2many(
        'gumijus.pelatihan.line', 'pelatihan_id', string='WAPE per Cabang')

    def _periksa_akses_pengembang(self):
        if not self.env.su and not self.env.user.has_group('gumijus_prediction.group_gumijus_pengembang'):
            raise AccessError(
                'Akses ditolak: hanya Pengembang Model Prediksi (JB-05) yang '
                'berwenang melatih ulang dan memperbarui parameter model.')

    @api.constrains('split_train', 'split_test')
    def _check_split(self):
        for rec in self:
            if rec.split_train < 0 or rec.split_test < 0:
                raise ValidationError('Proporsi data latih dan data uji tidak boleh negatif.')
            if rec.split_train + rec.split_test != 100:
                raise ValidationError('Total proporsi data latih dan data uji harus 100%.')

    def action_latih(self):
        self._periksa_akses_pengembang()
        for rec in self:
            rec.status = 'selesai'
            rec.tanggal = fields.Datetime.now()
            rec.line_ids.unlink()
            evaluasi = self.env['gumijus.evaluasi'].search([
                ('periode_mulai', '>=', date(2026, 8, 1)),
                ('periode_selesai', '<=', date(2026, 10, 31)),
            ])
            for data in evaluasi:
                self.env['gumijus.pelatihan.line'].create({
                    'pelatihan_id': rec.id,
                    'id_cabang': data.id_cabang.id,
                    'nilai_wape': data.nilai_wape,
                })

    def action_simpan_versi(self):
        self._periksa_akses_pengembang()
        for rec in self:
            if not rec.versi_model:
                raise UserError('Versi model wajib diisi sebelum disimpan.')
            rec.status = 'selesai'
        return True


class GumijusPelatihanLine(models.Model):
    _name = 'gumijus.pelatihan.line'
    _description = 'WAPE per Cabang pada Pelatihan Model'
    _order = 'id_cabang'

    pelatihan_id = fields.Many2one(
        'gumijus.pelatihan', string='Pelatihan', required=True, ondelete='cascade')
    id_cabang = fields.Many2one('stock.warehouse', string='Cabang', required=True)
    nilai_wape = fields.Float(string='Nilai WAPE (%)')
    ambang_batas = fields.Float(string='Ambang Batas (%)', default=25.0)
    status = fields.Selection([
        ('ok', 'OK'),
        ('retrain', 'Perlu Pelatihan Ulang'),
    ], string='Status', compute='_compute_status', store=True)

    @api.depends('nilai_wape', 'ambang_batas')
    def _compute_status(self):
        for rec in self:
            rec.status = 'retrain' if rec.nilai_wape > rec.ambang_batas else 'ok'


class ProductTemplate(models.Model):
    _inherit = 'product.template'

    masa_simpan_hari = fields.Integer(string='Masa Simpan (hari)')
    catatan_penyimpanan = fields.Text(string='Catatan Penyimpanan')
    batas_harga = fields.Float(string='Batas Harga', default=0.0)

    @api.constrains('standard_price', 'list_price', 'batas_harga')
    def _check_harga_non_negatif(self):
        for rec in self:
            if min(rec.standard_price, rec.list_price, rec.batas_harga) < 0:
                raise ValidationError(
                    'Harga pokok, harga jual, dan batas harga tidak boleh negatif.')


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
