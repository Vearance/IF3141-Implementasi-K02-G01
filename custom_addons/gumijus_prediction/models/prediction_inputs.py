"""Read-only prediction inputs and an append-only forecast feed."""

from base64 import b64decode
from collections import defaultdict
from datetime import date, datetime
from hashlib import sha256
from math import isfinite
from numbers import Real

from odoo import api, fields, models
from odoo.exceptions import AccessError, ValidationError

from .. import regression


def _number(value, label, minimum=None):
    if isinstance(value, Real) and not isinstance(value, bool):
        try:
            number = float(value)
        except OverflowError:
            number = float("inf")
        if isfinite(number) and (minimum is None or number >= minimum):
            return number
    raise ValidationError(f"Nilai {label} tidak valid: {value!r}.")


def _weather(temperature, rainfall):
    return _number(temperature, "suhu"), _number(rainfall, "curah hujan", 0)


def _source(value):
    if not isinstance(value, str) or not value.strip():
        raise ValidationError("Satu sumber prakiraan harus ditentukan secara eksplisit.")
    return value.strip()


def _day(value):
    if type(value) is not date:
        raise ValidationError("Gunakan tanggal kalender (datetime.date).")
    return value


def _utc(value):
    if not isinstance(value, datetime) or value.tzinfo is not None:
        raise ValidationError("Gunakan datetime UTC tanpa zona waktu.")
    return value


def _ids(values):
    values = list(values)
    if not values or any(type(value) is not int or value <= 0 for value in values):
        raise ValidationError("Daftar ID harus berisi integer positif.")
    if len(values) != len(set(values)):
        raise ValidationError("ID duplikat pada daftar input.")
    return sorted(values)


class GumijusCuacaPrakiraan(models.Model):
    _name = "gumijus.cuaca.prakiraan"
    _description = "Revisi Prakiraan Cuaca Gumijus"
    _order = "tanggal, diterbitkan_pada desc, id"
    _check_company_auto = True

    id_cabang = fields.Many2one("stock.warehouse", required=True, ondelete="restrict", check_company=True)
    company_id = fields.Many2one(related="id_cabang.company_id", store=True, index=True)
    tanggal = fields.Date(required=True)
    diterbitkan_pada = fields.Datetime(required=True)
    sumber = fields.Char(required=True)
    suhu = fields.Float(required=True)
    curah_hujan = fields.Float(required=True)

    _sql_constraints = [
        ("forecast_revision_unique", "unique(id_cabang, tanggal, diterbitkan_pada, sumber)",
         "Revisi prakiraan dengan cabang, tanggal, waktu terbit, dan sumber tersebut sudah ada."),
    ]

    @api.model_create_multi
    def create(self, vals_list):
        self.check_access_rights("create")
        if not vals_list:
            return super().create(vals_list)
        branch_ids = [vals.get("id_cabang") for vals in vals_list]
        if any(type(branch) is not int or branch <= 0 for branch in branch_ids):
            raise ValidationError("Cabang prakiraan wajib diberikan sebagai ID.")
        self.env["gumijus.prediction.inputs"]._branches(sorted(set(branch_ids)))
        prepared = []
        for vals in vals_list:
            temperature, rainfall = _weather(vals.get("suhu"), vals.get("curah_hujan"))
            prepared.append({
                **{key: value for key, value in vals.items() if key != "company_id"},
                "sumber": _source(vals.get("sumber")), "suhu": temperature, "curah_hujan": rainfall,
            })
        return super().create(prepared)

    def write(self, vals):
        raise AccessError("Revisi prakiraan tidak dapat diubah. Buat revisi baru.")

    @api.ondelete(at_uninstall=False)
    def _prevent_delete_revision(self):
        raise AccessError("Revisi prakiraan tidak dapat dihapus.")


class GumijusPredictionInputs(models.AbstractModel):
    _name = "gumijus.prediction.inputs"
    _description = "Input Prediksi dan Pelatihan Gumijus"

    @api.model
    def _check_role(self):
        if not self.env.su and not any(
            self.env.user.has_group(f"gumijus_prediction.group_gumijus_{role}")
            for role in ("pjo", "pengembang")
        ):
            raise AccessError("Input prediksi hanya tersedia bagi JB-02 dan JB-05.")

    @api.model
    def _branches(self, branch_ids):
        self._check_role()
        branch_ids = _ids(branch_ids)
        branches = self.env["stock.warehouse"].search_fetch(
            [("id", "in", branch_ids), ("company_id", "in", self.env.companies.ids)], ["company_id"]
        )
        if set(branches.ids) != set(branch_ids):
            raise AccessError("Cabang tidak tersedia dalam cakupan perusahaan aktif.")
        return {branch.id: branch for branch in branches}

    @api.model
    def _products(self, model_name, ids):
        ids = _ids(ids)
        records = self.env[model_name].search([("id", "in", ids), ("active", "=", True)])
        if set(records.ids) != set(ids):
            raise ValidationError(f"Referensi {model_name} hilang, tidak aktif, atau di luar akses.")
        return {record.id: record for record in records}

    @api.model
    def _history(self, roster, start, end, operating_dates, weather_import_ids, min_complete_dates=30):
        """Return paired train/test rows by (branch_id, menu_variant_id), coverage and source references."""
        roster = list(roster)
        if not roster or len(roster) != len(set(roster)):
            raise ValidationError("Roster cabang-menu kosong atau duplikat.")
        branches = self._branches(sorted({branch for branch, _ in roster}))
        menus = self._products("product.product", sorted({menu for _, menu in roster}))
        for branch, menu in roster:
            if menus[menu].company_id and menus[menu].company_id != branches[branch].company_id:
                raise AccessError(f"Menu {menu} tidak berlaku pada perusahaan cabang {branch}.")
        _day(start)
        _day(end)
        try:
            train_dates, test_dates = regression.split_dates(operating_dates, min_complete_dates)
        except ValueError as exc:
            raise ValidationError(str(exc)) from exc
        calendar = train_dates + test_dates
        if not start <= calendar[0] <= calendar[-1] <= end:
            raise ValidationError("Kalender operasi harus berada dalam rentang historis.")
        expected_weather = {(day, branch) for day in calendar for branch in branches}
        expected_sales = {(day, branch, menu) for day in calendar for branch, menu in roster}
        dates_branches = [("tanggal", "in", calendar), ("id_cabang", "in", list(branches))]
        dataset = self.env["gumijus.dataset"]
        weather = {}
        evidence = self._weather_evidence(weather_import_ids, expected_weather)
        for row in dataset.search_fetch(dates_branches + [("sumber", "=", "Cuaca")], [
            "tanggal", "id_cabang", "id_bahan", "status_validasi", "suhu", "curah_hujan",
        ]):
            key = row.tanggal, row.id_cabang.id
            if key in weather:
                raise ValidationError(f"Observasi cuaca duplikat: {key}.")
            values = _weather(row.suhu, row.curah_hujan)
            if (row.id_bahan or row.status_validasi != "valid" or key not in evidence
                    or values != evidence[key]["weather"]):
                raise ValidationError(f"Provenance cuaca tidak cocok untuk {key}.")
            weather[key] = row.id, values
        if expected_weather - weather.keys():
            raise ValidationError(f"Observasi cuaca hilang: {min(expected_weather - weather.keys())}.")

        sales = {}
        for row in dataset.search_fetch(dates_branches + [
            ("sumber", "=", "Gabungan"), ("id_bahan", "in", list(menus)),
        ], ["tanggal", "id_cabang", "id_bahan", "status_validasi", "status_proses",
            "est_porsi_terjual", "suhu", "curah_hujan"]):
            key = row.tanggal, row.id_cabang.id, row.id_bahan.id
            if key not in expected_sales:
                continue
            if key in sales:
                raise ValidationError(f"Observasi penjualan duplikat: {key}.")
            if row.status_validasi != "valid" or row.status_proses != "tergabung":
                raise ValidationError(f"Dataset parsial atau tidak valid: {key}.")
            values = _weather(row.suhu, row.curah_hujan)
            if values != weather[key[:2]][1]:
                raise ValidationError(f"Cuaca gabungan tidak cocok dengan observasi: {key}.")
            sales[key] = (row.id, {
                "date": row.tanggal, "branch_id": key[1], "menu_variant_id": key[2],
                "actual_portions": _number(row.est_porsi_terjual, "porsi aktual", 0),
                "temperature": values[0], "rainfall": values[1],
            })
        if expected_sales - sales.keys():
            raise ValidationError(f"Observasi penjualan hilang: {min(expected_sales - sales.keys())}.")
        return {
            "train_dates": train_dates, "test_dates": test_dates, "cutoff": train_dates[-1],
            "series": {
                (branch, menu): {
                    "train": [sales[day, branch, menu][1] for day in train_dates],
                    "test": [sales[day, branch, menu][1] for day in test_dates],
                }
                for branch, menu in sorted(roster)
            },
            "coverage": {
                "series": len(roster), "weather_rows": len(weather),
                "train_rows": len(train_dates) * len(roster), "test_rows": len(test_dates) * len(roster),
            },
            "references": {
                "sales": {key: sales[key][0] for key in sorted(sales)},
                "weather": {key: {"dataset_id": weather[key][0], **evidence[key]} for key in sorted(weather)},
            },
        }

    @api.model
    def _weather_evidence(self, import_ids, expected):
        import_ids = _ids(import_ids)
        logs = self.env["gumijus.import.log"].search([
            ("id", "in", import_ids), ("jenis_berkas", "=", "cuaca"), ("status", "=", "valid"),
        ])
        if set(logs.ids) != set(import_ids):
            raise ValidationError("Log sumber cuaca tidak valid atau tidak dapat dibaca.")
        evidence = {}
        for log in logs.with_context(bin_size=False):
            result = log._validasi_detail()
            if result["errors"]:
                raise ValidationError(f"Berkas cuaca {log.id} gagal validasi ulang.")
            digest = sha256(b64decode(log.file_data)).hexdigest()
            for row in result["valid_rows"]:
                key = row["tanggal"], row["id_cabang"]
                if key not in expected:
                    continue
                if key in evidence:
                    raise ValidationError(f"Bukti sumber cuaca ambigu: {key}.")
                evidence[key] = {
                    "weather": _weather(row["suhu"], row["curah_hujan"]),
                    "import_id": log.id, "row_number": row["nomor"], "sha256": digest,
                }
        return evidence

    @api.model
    def _forecast(self, branch_id, target_dates, as_of, source, *, strict_as_of=False):
        """Return sorted WeatherRows with forecast record/revision metadata for a single source."""
        self._branches([branch_id])
        as_of = _utc(as_of)
        source = _source(source)
        days = sorted(_day(day) for day in target_dates)
        if not days or len(days) != len(set(days)):
            raise ValidationError("Tanggal prakiraan kosong atau duplikat.")
        domain = [
            ("id_cabang", "=", branch_id), ("tanggal", "in", days),
            ("diterbitkan_pada", "<=", as_of), ("sumber", "=", source),
        ]
        if strict_as_of:
            domain += [("create_date", "<=", as_of)]
        rows = self.env["gumijus.cuaca.prakiraan"].search_fetch(
            domain, ["tanggal", "diterbitkan_pada", "suhu", "curah_hujan", "create_date"],
            order="tanggal, diterbitkan_pada desc, id")
        selected = {}
        for row in rows:
            previous = selected.get(row.tanggal)
            if previous:
                if previous["issued_at"] == row.diterbitkan_pada:
                    raise ValidationError(f"Revisi prakiraan ambigu: {row.tanggal}.")
                continue
            temperature, rainfall = _weather(row.suhu, row.curah_hujan)
            selected[row.tanggal] = {
                "date": row.tanggal, "temperature": temperature, "rainfall": rainfall,
                "forecast_id": row.id, "issued_at": row.diterbitkan_pada, "source": source,
            }
            if strict_as_of:
                selected[row.tanggal]["available_at"] = row.create_date
        if set(days) - selected.keys():
            raise ValidationError(f"Prakiraan hilang pada cutoff: {min(set(days) - selected.keys())}.")
        return [selected[day] for day in days]

    @api.model
    def _bom_snapshot(self, menu, company, picking_type):
        """Resolve one applicable, single-level recipe with a factor per menu unit."""
        if menu.company_id and menu.company_id != company:
            raise AccessError(f"Menu {menu.id} tidak berlaku pada perusahaan yang dipilih.")
        boms = self.env["mrp.bom"]
        domain = boms._bom_find_domain(menu, picking_type=picking_type, company_id=company.id)
        if not picking_type:
            domain += [("picking_type_id", "=", False)]
        candidates = boms.search(domain)
        if not candidates:
            raise ValidationError(f"BoM tidak ditemukan untuk varian {menu.id}.")

        def priority(bom):
            return bool(bom.product_id), bool(bom.company_id), bool(bom.picking_type_id)

        highest_priority = max(map(priority, candidates))
        matches = candidates.filtered(lambda bom: priority(bom) == highest_priority)
        if len(matches) != 1:
            raise ValidationError(f"BoM ambigu untuk varian {menu.id}: {matches.ids}.")
        bom = matches
        # Inventory users can read recipes but may lack access to the by-product model.
        # Inspect only the presence of by-products on the already authorized recipe.
        if bom.type != "normal" or bom.sudo().byproduct_ids:
            raise ValidationError(f"Konfigurasi BoM {bom.id} tidak didukung.")
        lines = bom.bom_line_ids.filtered(lambda line: not line._skip_bom_line(menu)).sorted("id")
        if not lines:
            raise ValidationError(f"BoM {bom.id} tidak memiliki komponen yang berlaku.")
        components = lines.product_id
        if any(
            not part.active or (part.company_id and part.company_id != company)
            for part in components
        ):
            raise ValidationError(f"Komponen BoM {bom.id} tidak tersedia pada perusahaan.")
        nested_domain = boms._bom_find_domain(
            components, picking_type=picking_type, company_id=company.id
        )
        if not picking_type:
            nested_domain += [("picking_type_id", "=", False)]
        if boms.search_count(nested_domain, limit=1):
            raise ValidationError(f"Sub-resep pada BoM {bom.id} tidak didukung.")
        batch_output = _number(bom.product_qty, "output BoM", 0)
        if batch_output == 0:
            raise ValidationError(f"Output BoM {bom.id} harus positif.")
        menu_to_output = self._convert(1.0, menu.uom_id, bom.product_uom_id)
        factors = []
        for line in lines:
            quantity = _number(line.product_qty, "takaran komponen", 0)
            if not quantity:
                raise ValidationError(f"Takaran baris BoM {line.id} harus positif.")
            ingredient = line.product_id
            per_batch = self._convert(quantity, line.product_uom_id, ingredient.uom_id)
            factors.append({
                "line_id": line.id, "ingredient_id": ingredient.id, "ingredient_name": ingredient.name,
                "line_qty": quantity, "line_uom_id": line.product_uom_id.id,
                "ingredient_uom_id": ingredient.uom_id.id,
                "ingredient_qty_per_batch": per_batch,
                "per_menu_unit": _number(per_batch * menu_to_output / batch_output, "faktor BoM", 0),
            })
        return {
            "bom_id": bom.id, "company_id": company.id, "menu_variant_id": menu.id,
            "menu_uom_id": menu.uom_id.id, "output_uom_id": bom.product_uom_id.id,
            "batch_output": batch_output, "menu_to_output": menu_to_output, "lines": factors,
        }

    @api.model
    def _convert(self, qty, source, target):
        if not source or not target or source.category_id != target.category_id:
            raise ValidationError("Satuan sumber dan tujuan tidak kompatibel.")
        return _number(source._compute_quantity(qty, target, round=False), "kuantitas konversi", 0)

    @api.model
    def _single_menu_quantities(self, menu_id, portions):
        """Compatibility interface for a single menu in the caller's active company."""
        self._check_role()
        menu = self._products("product.product", [menu_id])[menu_id]
        portions = _number(portions, "estimasi porsi", 0)
        recipe = self._bom_snapshot(menu, self.env.company, False)
        return [{
            "id_bahan": line["ingredient_id"], "nama_bahan": line["ingredient_name"],
            "kebutuhan_kotor": _number(line["per_menu_unit"] * portions, "kebutuhan bahan", 0),
        } for line in recipe["lines"]]

    @api.model
    def _gross_requirements(self, predictions):
        """Convert (date, branch_id, menu_variant_id, portions) rows to sorted daily material totals."""
        rows = {}
        for day, branch_id, menu_id, portions in predictions:
            key = _day(day), branch_id, menu_id
            if key in rows:
                raise ValidationError(f"Prediksi menu duplikat: {key}.")
            rows[key] = _number(portions, "estimasi porsi", 0)
        branches = self._branches(sorted({branch for _, branch, _ in rows}))
        menus = self._products("product.product", sorted({menu for _, _, menu in rows}))
        recipes = {}
        totals = defaultdict(float)
        units = {}
        for day, branch_id, menu_id in sorted(rows):
            branch = branches[branch_id]
            pair = branch_id, menu_id
            if pair not in recipes:
                recipes[pair] = self._bom_snapshot(menus[menu_id], branch.company_id, branch.manu_type_id)
            for line in recipes[pair]["lines"]:
                key = day, branch_id, line["ingredient_id"]
                totals[key] += rows[day, branch_id, menu_id] * line["per_menu_unit"]
                units[key] = line["ingredient_uom_id"]
        return {
            "requirements": [
                {"date": day, "branch_id": branch, "ingredient_id": ingredient,
                 "uom_id": units[day, branch, ingredient],
                 "quantity": _number(quantity, "kebutuhan agregat", 0)}
                for (day, branch, ingredient), quantity in sorted(totals.items())
            ],
            "recipes": recipes,
        }

    @api.model
    def _stock_row(self, row, quantity_field, unit, company):
        if row.id_bahan.company_id and row.id_bahan.company_id != company:
            raise AccessError("Bahan stok tidak berlaku untuk perusahaan cabang.")
        quantity = _number(row[quantity_field], quantity_field, 0)
        return {
            "record_id": row.id, "date": row.tanggal, "closed_at": row.tanggal_closing,
            "ingredient_id": row.id_bahan.id, "branch_id": row.id_cabang.id,
            "quantity": self._convert(quantity, row.satuan, unit), "uom_id": unit.id,
            "source_quantity": quantity, "source_uom_id": row.satuan.id,
        }

    @api.model
    def _opening_stock(self, branch_id, ingredient_uoms, start, as_of, *, decision_date=None):
        """Read the latest eligible closed stock for {ingredient_id: target_uom_id}."""
        branch = self._branches([branch_id])[branch_id]
        ingredient_ids = _ids(ingredient_uoms)
        units = self._products("uom.uom", sorted(set(ingredient_uoms.values())))
        _day(start)
        _utc(as_of)
        domain = [
            ("id_cabang", "=", branch_id), ("id_bahan", "in", ingredient_ids),
            ("status_closing", "=", "closing"), ("tanggal", "<", start),
            ("tanggal_closing", "!=", False), ("tanggal_closing", "<=", as_of),
        ]
        if decision_date is not None:
            domain += [("tanggal", "<=", _day(decision_date)), ("create_date", "<=", as_of)]
        records = self.env["gumijus.stok.harian"].search_fetch(
            domain, ["id_cabang", "id_bahan", "tanggal", "tanggal_closing", "stok_aktual"],
            order="id_bahan, tanggal desc, id")
        stocks = {}
        for row in records:
            ingredient = row.id_bahan.id
            if ingredient in stocks:
                if stocks[ingredient]["date"] == row.tanggal:
                    raise ValidationError(f"Closing stok pembuka ambigu: bahan {ingredient}.")
                continue
            stocks[ingredient] = self._stock_row(
                row, "stok_aktual", units[ingredient_uoms[ingredient]], branch.company_id
            )
            stocks[ingredient]["age_days"] = (start - row.tanggal).days
        if set(ingredient_ids) - stocks.keys():
            raise ValidationError(f"Stok pembuka hilang: bahan {min(set(ingredient_ids) - stocks.keys())}.")
        return stocks

    @api.model
    def _actual_consumption(self, expected_uoms):
        """Read jml_pakai for {(date, branch_id, ingredient_id): target_uom_id} holdout keys."""
        dates = sorted({_day(day) for day, _, _ in expected_uoms})
        branches = self._branches(sorted({branch for _, branch, _ in expected_uoms}))
        ingredients = _ids(sorted({ingredient for _, _, ingredient in expected_uoms}))
        units = self._products("uom.uom", sorted(set(expected_uoms.values())))
        records = self.env["gumijus.stok.harian"].search_fetch([
            ("id_cabang", "in", list(branches)), ("id_bahan", "in", ingredients),
            ("tanggal", "in", dates), ("status_closing", "=", "closing"),
            ("tanggal_closing", "!=", False),
        ], ["id_cabang", "id_bahan", "tanggal", "tanggal_closing", "jml_pakai"])
        actual = {}
        for row in records:
            key = row.tanggal, row.id_cabang.id, row.id_bahan.id
            if key not in expected_uoms:
                continue
            if key in actual:
                raise ValidationError(f"Pemakaian aktual duplikat: {key}.")
            actual[key] = self._stock_row(
                row, "jml_pakai", units[expected_uoms[key]], branches[key[1]].company_id
            )
        if expected_uoms.keys() - actual.keys():
            raise ValidationError(f"Pemakaian aktual hilang: {min(expected_uoms.keys() - actual.keys())}.")
        return {key: actual[key] for key in sorted(actual)}
