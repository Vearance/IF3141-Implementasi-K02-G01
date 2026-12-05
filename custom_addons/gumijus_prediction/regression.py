"""Deterministic daily Ridge regression over validated, in-memory data."""

import hashlib
import json
from collections.abc import Iterable, Mapping, Sequence
from datetime import date as Date
from numbers import Integral, Real
from typing import TypedDict, TypeVar

import numpy as np
from numpy.typing import NDArray

FEATURES = ("temperature", "rainfall", "is_weekend", "time_index")
SCHEMA_VERSION = 1


class WeatherRow(TypedDict):
    date: Date
    temperature: float
    rainfall: float


class TrainingRow(WeatherRow):
    actual_portions: float


Row = TypeVar("Row", bound=WeatherRow)


class SeriesParameters(TypedDict):
    features: list[str]
    origin_date: str
    mean: list[float]
    scale: list[float]
    constant: list[bool]
    coef: list[float]
    intercept: float


def _date(value: object) -> Date:
    if type(value) is not Date:
        raise ValueError("Expected a calendar date without time")
    return value


def _iso_date(value: object) -> Date:
    if isinstance(value, str):
        parsed = Date.fromisoformat(value)
        if parsed.isoformat() == value:
            return parsed
    raise ValueError("Expected an ISO date (YYYY-MM-DD)")


def _number(value: object, name: str) -> float:
    if isinstance(value, Real) and not isinstance(value, bool):
        try:
            number = float(value)
        except OverflowError:
            raise ValueError(f"{name} must be a finite number") from None
        if np.isfinite(number):
            return number
    raise ValueError(f"{name} must be a finite number")


def _nonnegative(value: object, name: str) -> float:
    number = _number(value, name)
    if number < 0:
        raise ValueError(f"{name} must be nonnegative")
    return number


def _positive_int(value: object, name: str) -> int:
    if isinstance(value, Integral) and not isinstance(value, bool) and value > 0:
        return int(value)
    raise ValueError(f"{name} must be a positive integer")


def _features(features: Sequence[str]) -> list[str]:
    if not isinstance(features, (list, tuple)) or list(features) != list(FEATURES):
        raise ValueError("Unsupported feature names or order")
    return list(FEATURES)


def split_dates(
    expected_dates: Iterable[Date], min_complete_dates: int = 30
) -> tuple[list[Date], list[Date]]:
    """Return sorted train/test calendars using floor(80%); reject duplicates or short calendars.

    Pass calendar dates only. Call once per package. Coverage of individual series
    is the caller's responsibility. Invalid dates or split configuration raise ValueError.
    """
    minimum = _positive_int(min_complete_dates, "min_complete_dates")
    dates = sorted(_date(day) for day in expected_dates)
    if len(set(dates)) != len(dates):
        raise ValueError("Duplicate dates in expected calendar")
    if len(dates) < max(2, minimum):
        raise ValueError("Insufficient calendar dates for nonempty train and test sets")
    cutoff = 4 * len(dates) // 5
    return dates[:cutoff], dates[cutoff:]


def feature_vector(
    date: Date, temperature: float, rainfall: float, origin_date: Date
) -> NDArray[np.float64]:
    """Return four float64 features in FEATURES order; invalid dates or weather raise ValueError."""
    day = _date(date)
    origin = _date(origin_date)
    return np.array(
        [_number(temperature, "temperature"), _nonnegative(rainfall, "rainfall"),
         day.weekday() >= 5, (day - origin).days],
        dtype=np.float64,
    )


def _ordered_rows(rows: Iterable[Row]) -> list[Row]:
    pairs = []
    for row in rows:
        if not isinstance(row, Mapping):
            raise ValueError("Expected a weather row mapping")
        pairs.append((_date(row.get("date")), row))
    pairs.sort(key=lambda pair: pair[0])
    dates = [day for day, _ in pairs]
    if len(set(dates)) != len(dates):
        raise ValueError("Duplicate observation dates in series")
    return [row for _, row in pairs]


def _matrix(rows: Sequence[WeatherRow], origin: Date) -> NDArray[np.float64]:
    return np.array(
        [feature_vector(row["date"], row.get("temperature"), row.get("rainfall"), origin)
         for row in rows],
        dtype=np.float64,
    )


def _vector(value: object, name: str) -> list[float]:
    if not isinstance(value, (list, tuple)) or len(value) != len(FEATURES):
        raise ValueError(f"{name} must have exactly {len(FEATURES)} entries")
    return [_number(item, name) for item in value]


def _parameters(values: Mapping[str, object]) -> SeriesParameters:
    if not isinstance(values, Mapping):
        raise ValueError("Expected a parameter mapping")
    constant = values.get("constant")
    if not isinstance(constant, (list, tuple)) or len(constant) != len(FEATURES) or any(
        type(flag) is not bool for flag in constant
    ):
        raise ValueError("constant must contain four booleans")
    scale = _vector(values.get("scale"), "scale")
    if any(s <= 0 or (flag and s != 1) for s, flag in zip(scale, constant)):
        raise ValueError("Scale must be positive and equal to 1 for constant features")
    return SeriesParameters(
        features=_features(values.get("features")),
        origin_date=_iso_date(values.get("origin_date")).isoformat(),
        mean=_vector(values.get("mean"), "mean"),
        scale=scale,
        constant=list(constant),
        coef=_vector(values.get("coef"), "coef"),
        intercept=_number(values.get("intercept"), "intercept"),
    )


def _alpha(value: object) -> float:
    alpha = _number(value, "alpha")
    if alpha <= 0:
        raise ValueError("alpha must be positive")
    return alpha


def fit_series(
    training_rows: Iterable[TrainingRow],
    alpha: float = 1.0,
    feature_schema: Sequence[str] = FEATURES,
) -> SeriesParameters:
    """Fit one series on supplied training rows; return JSON-compatible parameters.

    Rows require date, temperature, rainfall and actual_portions. The caller
    excludes holdout rows. Bad, empty, duplicate or numerically unstable input raises ValueError.
    """
    features = _features(feature_schema)
    penalty = _alpha(alpha)
    rows = _ordered_rows(training_rows)
    if not rows:
        raise ValueError("Training rows are empty")
    origin = rows[0]["date"]
    x = _matrix(rows, origin)
    y = np.array(
        [_nonnegative(row.get("actual_portions"), "actual_portions") for row in rows],
        dtype=np.float64,
    )

    try:
        with np.errstate(over="raise", invalid="raise", divide="raise"):
            constant = np.all(x == x[0], axis=0)
            mean = x[0].copy()
            varying = x[:, ~constant]
            mean[~constant] = varying.mean(axis=0)
            scale = np.ones(len(FEATURES), dtype=np.float64)
            scale[~constant] = varying.std(axis=0, ddof=0)
            z = (x - mean) / scale
            intercept = y.mean()
            coef = np.linalg.solve(
                z.T @ z + penalty * np.eye(len(FEATURES), dtype=np.float64),
                z.T @ (y - intercept),
            )
    except (FloatingPointError, np.linalg.LinAlgError) as exc:
        raise ValueError("Ridge computation failed") from exc

    return _parameters(SeriesParameters(
        features=features,
        origin_date=origin.isoformat(),
        mean=mean.tolist(),
        scale=scale.tolist(),
        constant=constant.tolist(),
        coef=coef.tolist(),
        intercept=float(intercept),
    ))


def predict_series(
    parameters: Mapping[str, object], dated_weather_rows: Iterable[WeatherRow]
) -> list[tuple[Date, float]]:
    """Return sorted dated forecasts (empty input gives []); reject invalid model or weather.

    Use stored feature order, statistics and origin; ignore any target field on input.
    Invalid input or a non-finite computation raises ValueError.
    """
    params = _parameters(parameters)
    rows = _ordered_rows(dated_weather_rows)
    if not rows:
        return []
    x = _matrix(rows, _iso_date(params["origin_date"]))
    try:
        with np.errstate(over="raise", invalid="raise", divide="raise"):
            z = (x - params["mean"]) / params["scale"]
            raw = params["intercept"] + z @ params["coef"]
    except FloatingPointError as exc:
        raise ValueError("Prediction computation failed") from exc
    if not np.isfinite(raw).all():
        raise ValueError("Prediction must be finite")
    return list(zip((row["date"] for row in rows), np.maximum(raw, 0).tolist()))


def calculate_wape(
    actual: Iterable[float], predicted: Iterable[float]
) -> float:
    """Compute percentage absolute error over paired nonnegative quantities in one unit.

    Raise ValueError on invalid vectors, empty/mismatched pairs, zero denominator
    (undefined WAPE), or numerical overflow.
    """
    a = np.array([_nonnegative(value, "actual") for value in actual], dtype=np.float64)
    p = np.array([_nonnegative(value, "predicted") for value in predicted], dtype=np.float64)
    if not a.size or a.shape != p.shape:
        raise ValueError("WAPE needs equally sized nonempty pairs")
    try:
        with np.errstate(over="raise", invalid="raise", divide="raise"):
            denominator = a.sum()
            if denominator == 0:
                raise ValueError("WAPE is undefined when all actual values are zero")
            return float(100 * (np.abs(a - p).sum() / denominator))
    except FloatingPointError as exc:
        raise ValueError("WAPE computation failed") from exc


def _fields(value: object, required: str) -> Mapping[str, object]:
    if not isinstance(value, Mapping) or set(value) != set(required.split()):
        raise ValueError(f"Expected exactly these fields: {required}")
    return value


def _training(value: object) -> dict[str, object]:
    training = _fields(value, "start cutoff test_start test_end train_dates test_dates")
    start = _iso_date(training["start"])
    cutoff = _iso_date(training["cutoff"])
    test_start = _iso_date(training["test_start"])
    test_end = _iso_date(training["test_end"])
    train_count = _positive_int(training["train_dates"], "train_dates")
    test_count = _positive_int(training["test_dates"], "test_dates")
    if not (
        start <= cutoff < test_start <= test_end
        and train_count <= (cutoff - start).days + 1
        and test_count <= (test_end - test_start).days + 1
        and train_count == 4 * (train_count + test_count) // 5
    ):
        raise ValueError("Inconsistent training/test metadata")
    return {**training, "train_dates": train_count, "test_dates": test_count}


def _package(value: object) -> dict[str, object]:
    package = _fields(value, "schema_version version algorithm config features training series")
    if type(package["schema_version"]) is not int or package["schema_version"] != SCHEMA_VERSION:
        raise ValueError("Unsupported package schema version")
    version = package["version"]
    if not isinstance(version, str) or not version.strip() or package["algorithm"] != "ridge":
        raise ValueError("Expected a nonempty version and the ridge algorithm")
    version.encode("utf-8")
    config = _fields(package["config"], "alpha dtype ddof clip_min")
    if (
        config["dtype"] != "float64"
        or type(config["ddof"]) is not int or config["ddof"] != 0
        or _number(config["clip_min"], "clip_min") != 0
    ):
        raise ValueError("Unsupported Ridge configuration")
    features = _features(package["features"])
    training = _training(package["training"])
    start, cutoff = (_iso_date(training[key]) for key in ("start", "cutoff"))
    entries = package["series"]
    if not isinstance(entries, (list, tuple)) or not entries:
        raise ValueError("Expected a nonempty list of model series")

    series = {}
    for entry in entries:
        entry = _fields(
            entry, "branch_id menu_variant_id origin_date mean scale constant coef intercept"
        )
        key = (
            _positive_int(entry["branch_id"], "branch_id"),
            _positive_int(entry["menu_variant_id"], "menu_variant_id"),
        )
        if key in series:
            raise ValueError("Duplicate branch/menu series")
        params = _parameters({**entry, "features": features})
        if not start <= _iso_date(params["origin_date"]) <= cutoff:
            raise ValueError("Series origin must lie in the training date range")
        del params["features"]
        series[key] = {**params, "branch_id": key[0], "menu_variant_id": key[1]}

    return {
        "schema_version": SCHEMA_VERSION,
        "version": version,
        "algorithm": "ridge",
        "config": {"alpha": _alpha(config["alpha"]), "dtype": "float64", "ddof": 0, "clip_min": 0},
        "features": features,
        "training": training,
        "series": [series[key] for key in sorted(series)],
    }


def encode_package(package: Mapping[str, object]) -> bytes:
    """Validate schema 1 and return UTF-8 JSON sorted by key and by branch/menu IDs.

    Package keys are schema_version, version, algorithm, config, features,
    training and series. Invalid/incomplete packages raise ValueError.
    """
    return json.dumps(
        _package(package), sort_keys=True, separators=(",", ":"), ensure_ascii=False, allow_nan=False
    ).encode("utf-8")


def package_sha256(package: Mapping[str, object]) -> str:
    """Return a lowercase SHA-256 hex digest of canonical bytes; invalid packages raise ValueError."""
    return hashlib.sha256(encode_package(package)).hexdigest()


def _unique_keys(pairs: list[tuple[str, object]]) -> dict[str, object]:
    result = {}
    for key, value in pairs:
        if key in result:
            raise ValueError(f"Duplicate JSON key: {key}")
        result[key] = value
    return result


def _invalid_json_constant(value: str) -> None:
    raise ValueError(f"Non-finite JSON number: {value}")


def decode_package(
    json_value: str | bytes,
    expected_schema: int = SCHEMA_VERSION,
    *,
    expected_sha256: str | None = None,
) -> dict[str, object]:
    """Load schema 1 from UTF-8 JSON text/bytes and optionally verify its canonical digest.

    Return a validated package normalized like encode_package. Duplicate JSON
    keys, unsupported schema, malformed payload or checksum mismatch raise ValueError.
    """
    if type(expected_schema) is not int or expected_schema != SCHEMA_VERSION:
        raise ValueError("Unsupported expected schema version")
    if isinstance(json_value, bytes):
        json_value = json_value.decode("utf-8")
    if not isinstance(json_value, str):
        raise ValueError("Expected JSON text or UTF-8 bytes")
    value = json.loads(
        json_value, object_pairs_hook=_unique_keys, parse_constant=_invalid_json_constant
    )
    package = _package(value)
    if expected_sha256 is not None and package_sha256(package) != expected_sha256:
        raise ValueError("Package checksum does not match")
    return package
