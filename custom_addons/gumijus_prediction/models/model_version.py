"""F-12 candidate storage, holdout evaluation and promotion."""

import json
from collections import defaultdict
from datetime import date, datetime, timezone
from math import fsum
from zoneinfo import ZoneInfo

from odoo import api, fields, models
from odoo.exceptions import AccessError, ValidationError

from .. import regression
from .prediction_inputs import _ids


THRESHOLD = 25.0
SCOPE_KEY = "gumijus.f12.scope"


def _json_snapshot(value):
    if isinstance(value, datetime):
        return value.isoformat(timespec="seconds") + "Z"
    if isinstance(value, date):
        return value.isoformat()
    raise TypeError(f"Unsupported snapshot type: {type(value).__name__}")


def _snapshot(value):
    return json.loads(json.dumps(value, default=_json_snapshot, allow_nan=False, sort_keys=True))


def _wape(actual, predicted):
    return regression.calculate_wape(actual, predicted) if any(actual) else None


def _evaluation_status(wape, issues):
    if issues or wape is None:
        return "tidak_terukur"
    return "ok" if wape <= THRESHOLD else "retrain"


class GumijusModelVersion(models.Model):
    _name = "gumijus.model.version"
    _description = "Paket Parameter Model Gumijus"
    _order = "id desc"

    version = fields.Char(required=True)
    pelatihan_id = fields.Many2one("gumijus.pelatihan", required=True, ondelete="restrict")
    company_id = fields.Many2one("res.company", required=True, ondelete="restrict")
    payload = fields.Json(required=True)
    payload_sha256 = fields.Char(required=True)
    roster = fields.Json(required=True)
    training_metadata = fields.Json(required=True)
    evaluation_metadata = fields.Json(required=True)
    activated_at = fields.Datetime()
    activated_by_id = fields.Many2one("res.users", ondelete="restrict")
    state = fields.Selection([
        ("candidate", "Kandidat"), ("rejected", "Ditolak"), ("active", "Aktif"), ("retired", "Riwayat"),
    ], required=True)

    _sql_constraints = [
        ("version_unique", "unique(version)", "Identitas versi model sudah digunakan."),
        ("training_unique", "unique(pelatihan_id)", "Pelatihan ini sudah memiliki satu paket."),
    ]

    def init(self):
        self.env.cr.execute("""
            CREATE UNIQUE INDEX IF NOT EXISTS gumijus_model_version_one_active
            ON gumijus_model_version ((1)) WHERE state = 'active'
        """)

    @api.model_create_multi
    def create(self, vals_list):
        raise AccessError("Paket model hanya dapat dibuat melalui aksi pelatihan.")

    def write(self, vals):
        raise AccessError("Paket model tidak dapat diubah secara langsung.")

    @api.ondelete(at_uninstall=False)
    def _prevent_delete(self):
        raise AccessError("Riwayat versi model tidak dapat dihapus.")

    @api.model
    def _scope(self, company):
        """Read the administrator's required roster and material scope."""
        raw = self.env["ir.config_parameter"].sudo().get_param(SCOPE_KEY)
        try:
            config = json.loads(raw or "null")
            if not isinstance(config, dict) or type(config["company_id"]) is not int or config["company_id"] != company.id:
                raise ValueError
            branches = config["branches"]
            _ids(branch["branch_id"] for branch in branches)
            return {
                branch["branch_id"]: {
                    "menus": _ids(branch["menu_variant_ids"]),
                    "materials": _ids(branch["ingredient_ids"]),
                }
                for branch in sorted(branches, key=lambda item: item["branch_id"])
            }
        except (TypeError, KeyError, ValueError, AttributeError, ValidationError) as exc:
            raise ValidationError("Konfigurasi roster dan bahan wajib F-12 belum valid untuk perusahaan ini.") from exc

    @api.model
    def _active_record(self, company):
        return self.sudo().search([("state", "=", "active"), ("company_id", "=", company.id)])

    def _load_payload(self):
        self.ensure_one()
        try:
            return regression.decode_package(
                regression.encode_package(self.payload), expected_sha256=self.payload_sha256
            )
        except (ValueError, TypeError) as exc:
            raise ValidationError("Paket parameter atau checksum tidak sah.") from exc

    @api.model
    def _load_active_series(self, branch_id, menu_variant_id):
        """Return a verified model's inference parameters and development period to JB-02."""
        if not self.env.su and not self.env.user.has_group("gumijus_prediction.group_gumijus_pjo"):
            raise AccessError("Hanya JB-02 yang dapat memuat model untuk prediksi.")
        adapter = self.env["gumijus.prediction.inputs"]
        branch = adapter._branches([branch_id])[branch_id]
        _ids([menu_variant_id])
        active = self._active_record(branch.company_id)
        if not active:
            raise ValidationError("Belum ada paket model aktif untuk perusahaan cabang.")
        package = active._load_payload()
        for entry in package["series"]:
            if (entry["branch_id"], entry["menu_variant_id"]) == (branch_id, menu_variant_id):
                return {
                    "model_version_id": active.id, "version": active.version,
                    "sha256": active.payload_sha256, "training": package["training"],
                    "parameters": {**entry, "features": package["features"]},
                }
        raise ValidationError("Paket aktif tidak mencakup pasangan cabang dan menu.")

    @api.model
    def _load_active_branch(self, branch_id):
        """Load and verify one package for all required menu series of an authorized branch."""
        if not self.env.su and not self.env.user.has_group("gumijus_prediction.group_gumijus_pjo"):
            raise AccessError("Hanya JB-02 yang dapat memuat model untuk prediksi.")
        branch = self.env["gumijus.prediction.inputs"]._branches([branch_id])[branch_id]
        active = self._active_record(branch.company_id)
        if not active:
            raise ValidationError("Belum ada paket model aktif untuk perusahaan cabang.")
        package = active._load_payload()
        scope = self._scope(branch.company_id)
        roster = [{"branch_id": key, **item} for key, item in scope.items()]
        expected = {(key, menu) for key, item in scope.items() for menu in item["menus"]}
        observed = {(series["branch_id"], series["menu_variant_id"]) for series in package["series"]}
        if (
            branch_id not in scope or package["version"] != active.version
            or active.roster != roster or observed != expected
        ):
            raise ValidationError("Identitas atau cakupan paket aktif tidak sesuai roster saat ini.")
        return {
            "model_version_id": active.id, "version": active.version, "sha256": active.payload_sha256,
            "training": package["training"], "roster": scope[branch_id],
            "series": {
                series["menu_variant_id"]: {**series, "features": package["features"]}
                for series in package["series"] if series["branch_id"] == branch_id
            },
            "evaluated_recipes": next(
                (item["recipes"] for item in active.evaluation_metadata["branches"] if item["branch_id"] == branch_id),
                [],
            ),
        }

    @api.model
    def _train(self, training):
        adapter = self.env["gumijus.prediction.inputs"]
        company = training.company_id
        scope = self._scope(company)
        branches = adapter._branches(scope)
        if any(branch.company_id != company for branch in branches.values()):
            raise AccessError("Roster memuat cabang di luar perusahaan pelatihan.")
        roster = [(branch, menu) for branch, item in scope.items() for menu in item["menus"]]
        version = (training.versi_model or "").strip()
        as_of = datetime.now(timezone.utc).replace(tzinfo=None)
        today = as_of.replace(tzinfo=timezone.utc).astimezone(ZoneInfo("Asia/Jakarta")).date()
        if (not training.tanggal_mulai or not training.tanggal_selesai
                or not training.tanggal_mulai <= training.tanggal_selesai <= today):
            raise ValidationError("Rentang historis wajib terisi dan tidak boleh melewati tanggal saat ini.")
        if not version or self.sudo().search_count([("version", "=", version)], limit=1):
            raise ValidationError("Versi kandidat wajib diisi dan harus unik.")
        try:
            operating_dates = [
                date.fromisoformat(day.strip())
                for day in (training.kalender_operasi or "").replace(",", "\n").splitlines()
                if day.strip()
            ]
        except ValueError as exc:
            raise ValidationError("Gunakan tanggal YYYY-MM-DD pada kalender operasi.") from exc
        source = adapter._history(
            roster, training.tanggal_mulai, training.tanggal_selesai, operating_dates,
            training.weather_import_ids.ids,
        )
        self._check_historical_availability(source, as_of)
        predictions, sales, parameters = [], [], []
        for (branch, menu), rows in source["series"].items():
            fitted = regression.fit_series(rows["train"])
            features = fitted.pop("features")
            parameters.append({**fitted, "branch_id": branch, "menu_variant_id": menu})
            actual = {row["date"]: row["actual_portions"] for row in rows["test"]}
            for day, portions in regression.predict_series({**fitted, "features": features}, rows["test"]):
                predictions.append((day, branch, menu, portions))
                sales.append({
                    "date": day, "branch_id": branch, "menu_variant_id": menu,
                    "actual": actual[day], "predicted": portions,
                })
        payload = {
            "schema_version": 1, "version": version, "algorithm": "ridge",
            "config": {"alpha": 1.0, "dtype": "float64", "ddof": 0, "clip_min": 0},
            "features": list(regression.FEATURES),
            "training": {
                "start": source["train_dates"][0].isoformat(), "cutoff": source["cutoff"].isoformat(),
                "test_start": source["test_dates"][0].isoformat(), "test_end": source["test_dates"][-1].isoformat(),
                "train_dates": len(source["train_dates"]), "test_dates": len(source["test_dates"]),
            },
            "series": parameters,
        }
        checksum = regression.package_sha256(payload)
        payload = regression.decode_package(regression.encode_package(payload), expected_sha256=checksum)
        evaluations = self._evaluate(scope, source["test_dates"], predictions, sales, as_of)
        for branch in evaluations:
            branch["status"] = _evaluation_status(branch["wape"], branch["issues"])
        passed = all(item["status"] == "ok" for item in evaluations)
        registry = self.with_context({
            key: value for key, value in self.env.context.items() if not key.startswith("default_")
        }).sudo()
        record = super(GumijusModelVersion, registry).create({
            "version": version, "pelatihan_id": training.id, "company_id": company.id,
            "payload": payload, "payload_sha256": checksum,
            "roster": [{"branch_id": branch, **item} for branch, item in scope.items()],
            "state": "candidate" if passed else "rejected",
            "training_metadata": _snapshot({
                "as_of": as_of, "weather_basis": "observed_holdout", **source["coverage"],
                "train_dates": source["train_dates"], "test_dates": source["test_dates"],
                "source_sales": [
                    {"date": day, "branch_id": branch, "menu_variant_id": menu, "dataset_id": ident}
                    for (day, branch, menu), ident in source["references"]["sales"].items()
                ],
                "source_weather": [
                    {"date": day, "branch_id": branch, **values}
                    for (day, branch), values in source["references"]["weather"].items()
                ],
            }),
            "evaluation_metadata": _snapshot({
                "weather_basis": "observed_holdout", "threshold": THRESHOLD,
                "recipe_basis": "current_master_unverified_history",
                "aggregation": "maximum_uom_category_wape", "branches": evaluations,
            }),
        })
        record._load_payload()
        return record, source, evaluations

    @api.model
    def _check_historical_availability(self, source, as_of):
        refs = source["references"]
        sales = self.env["gumijus.dataset"].browse(list(refs["sales"].values()))
        weather = self.env["gumijus.dataset"].browse([item["dataset_id"] for item in refs["weather"].values()])
        logs = self.env["gumijus.import.log"].browse(sorted({item["import_id"] for item in refs["weather"].values()}))
        if (any(row.create_date > as_of for row in sales | weather)
                or any(not row.tanggal_proses or row.tanggal_proses > as_of for row in sales)
                or any(log.create_date > as_of or not log.tanggal_impor or log.tanggal_impor > as_of for log in logs)):
            raise ValidationError("Sebagian bukti historis belum tersedia pada waktu pelatihan.")

    @api.model
    def _evaluate(self, scope, test_dates, predictions, sales, as_of):
        adapter = self.env["gumijus.prediction.inputs"]
        evaluations = []
        for branch_id, branch_scope in scope.items():
            branch_sales = [pair for pair in sales if pair["branch_id"] == branch_id]
            diagnostics = _wape(
                [pair["actual"] for pair in branch_sales], [pair["predicted"] for pair in branch_sales]
            )
            result = {
                "branch_id": branch_id, "sales_wape": diagnostics, "sales_pairs": branch_sales,
                "wape": None, "groups": [], "material_pairs": [], "issues": [], "recipes": [],
                "predicted_materials": [],
            }
            evaluations.append(result)
            try:
                demand = adapter._gross_requirements(row for row in predictions if row[1] == branch_id)
                result["recipes"] = list(demand["recipes"].values())
                result["predicted_materials"] = demand["requirements"]
                materials = adapter._products("product.product", branch_scope["materials"])
                expected = {
                    (day, branch_id, ingredient): material.uom_id.id
                    for day in test_dates for ingredient, material in materials.items()
                }
                actual = adapter._actual_consumption(expected)
                predicted = {
                    (item["date"], item["branch_id"], item["ingredient_id"]): item
                    for item in demand["requirements"]
                }
                if predicted.keys() - expected.keys():
                    result["issues"].append("Kebutuhan resep di luar cakupan bahan wajib.")
                if actual.keys() - predicted.keys():
                    result["issues"].append("Ada pemakaian relevan tanpa pasangan kebutuhan.")
                if any(item["closed_at"] > as_of for item in actual.values()):
                    raise ValidationError("Data closing holdout belum tersedia pada waktu pelatihan.")
                result["unpaired_actual"] = [
                    actual[key] for key in sorted(actual.keys() - predicted.keys())
                ]
                self._material_groups(result, predicted, actual, expected)
            except ValidationError as exc:
                result["issues"].append(str(exc))
        return evaluations

    @api.model
    def _material_groups(self, result, predicted, actual, expected):
        adapter = self.env["gumijus.prediction.inputs"]
        units = adapter._products("uom.uom", sorted(set(expected.values())))
        groups = defaultdict(list)
        for key, unit_id in expected.items():
            unit = units[unit_id]
            groups[unit.category_id.id]
            if key not in predicted or key not in actual:
                continue
            estimate = predicted[key]
            measurement = actual[key]
            reference = unit.category_id.uom_ids.filtered(lambda item: item.uom_type == "reference")
            if len(reference) != 1:
                raise ValidationError(f"Satuan referensi tidak unik untuk kategori {unit.category_id.id}.")
            item = {
                "date": key[0], "branch_id": key[1], "ingredient_id": key[2],
                "closing_record_id": measurement["record_id"], "closed_at": measurement["closed_at"],
                "category_id": unit.category_id.id, "reference_uom_id": reference.id,
                "actual": adapter._convert(measurement["quantity"], unit, reference),
                "predicted": adapter._convert(estimate["quantity"], units[estimate["uom_id"]], reference),
                "source_actual": measurement, "source_prediction": estimate,
            }
            result["material_pairs"].append(item)
            groups[unit.category_id.id].append(item)

        for category, pairs in sorted(groups.items()):
            actual_values = [pair["actual"] for pair in pairs]
            estimates = [pair["predicted"] for pair in pairs]
            score = _wape(actual_values, estimates)
            if score is None:
                result["issues"].append(f"WAPE kategori {category} tidak terukur: pasangan atau penyebut nol.")
            result["groups"].append({
                "category_id": category, "pair_count": len(pairs),
                "reference_uom_id": pairs[0]["reference_uom_id"] if pairs else None,
                "actual_total": fsum(actual_values),
                "absolute_error_total": fsum(abs(a - p) for a, p in zip(actual_values, estimates)),
                "wape": score,
            })
        if not result["issues"] and result["groups"]:
            result["wape"] = max(group["wape"] for group in result["groups"])

    def _promote(self, training):
        self.ensure_one()
        registry = self.sudo()
        self.env.cr.execute("SELECT pg_advisory_xact_lock(%s, %s)", (3141, 12))
        registry.invalidate_recordset()
        already_active = registry.state == "active" and training.status == "selesai"
        if not already_active and (registry.state != "candidate" or training.status != "diuji"):
            raise ValidationError("Hanya kandidat yang telah lulus evaluasi yang dapat diaktifkan.")
        if registry.pelatihan_id.id != training.id or registry.company_id.id != training.company_id.id:
            raise AccessError("Paket tidak terkait dengan pelatihan dan perusahaan ini.")
        package = registry._load_payload()
        if already_active:
            return
        scope = self._scope(training.company_id)
        current_roster = [{"branch_id": branch_id, **item} for branch_id, item in scope.items()]
        expected = {(branch, menu) for branch, item in scope.items() for menu in item["menus"]}
        observed = {(entry["branch_id"], entry["menu_variant_id"]) for entry in package["series"]}
        if registry.roster != current_roster or expected != observed or package["version"] != training.versi_model:
            raise ValidationError("Identitas atau cakupan kandidat tidak sesuai roster yang berlaku.")
        evidence = registry.evaluation_metadata.get("branches", [])
        lines = training.line_ids
        if (len(evidence) != len(scope) or {row["branch_id"] for row in evidence} != set(scope)
                or len(lines) != len(scope) or set(lines.id_cabang.ids) != set(scope)):
            raise ValidationError("Bukti evaluasi tidak mencakup semua cabang wajib.")
        for row in evidence:
            score = row["wape"]
            groups = row["groups"]
            line = lines.filtered(lambda item: item.id_cabang.id == row["branch_id"])
            if (_evaluation_status(score, row["issues"]) != "ok" or not groups
                    or any(group["wape"] is None or group["wape"] > THRESHOLD for group in groups)
                    or score != max(group["wape"] for group in groups)
                    or not line.terukur or line.nilai_wape != score or line.status != "ok"):
                raise ValidationError("Salah satu cabang belum memenuhi kriteria aktivasi.")
        old = registry.search([("state", "=", "active")])
        if old and old.company_id.id != training.company_id.id:
            raise AccessError("Paket aktif berada di perusahaan lain.")
        if old:
            super(GumijusModelVersion, old).write({"state": "retired"})
            old.flush_recordset(["state"])
        super(GumijusModelVersion, registry).write({
            "state": "active", "activated_at": fields.Datetime.now(), "activated_by_id": self.env.uid,
        })
