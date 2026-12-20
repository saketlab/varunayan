"""Write cases.json with expected values from plain-loop oracles."""

import json
import math
import random
from pathlib import Path
from typing import Any, Dict, List, Optional, Sequence

HERE = Path(__file__).parent
rng = random.Random(20261018)
cases: List[Dict[str, Any]] = []


def nan_to_none(v: Any) -> Any:
    if isinstance(v, float) and math.isnan(v):
        return None
    return v


def add(
    name: str,
    function: str,
    args: Dict[str, Any],
    expected: Any,
    data: Optional[Dict[str, list]] = None,
    tol: float = 1e-9,
) -> None:
    case: Dict[str, Any] = {
        "name": name,
        "function": function,
        "args": args,
        "tol": tol,
    }
    if data is not None:
        case["data"] = {k: [nan_to_none(x) for x in v] for k, v in data.items()}
    if isinstance(expected, dict):
        expected = {k: [nan_to_none(x) for x in v] for k, v in expected.items()}
    else:
        expected = [nan_to_none(x) for x in expected]
    case["expected"] = expected
    cases.append(case)


def mean(xs: Sequence[float]) -> float:
    return sum(xs) / len(xs)


def rows(data: Dict[str, list]) -> List[Dict[str, Any]]:
    keys = list(data)
    return [dict(zip(keys, vals)) for vals in zip(*data.values())]


def group(
    rs: List[Dict[str, Any]], keys: Sequence[str]
) -> Dict[tuple, List[Dict[str, Any]]]:
    out: Dict[tuple, List[Dict[str, Any]]] = {}
    for r in rs:
        out.setdefault(tuple(r[k] for k in keys), []).append(r)
    return dict(sorted(out.items()))


def grid_data(
    n_lat: int,
    n_lon: int,
    years: Sequence[int],
    months: Sequence[int],
    lat0: float = 10.0,
    res: float = 0.25,
    nan_frac: float = 0.0,
) -> Dict[str, list]:
    d: Dict[str, list] = {
        "latitude": [],
        "longitude": [],
        "year": [],
        "month": [],
        "value": [],
    }
    for i in range(n_lat):
        for j in range(n_lon):
            for y in years:
                for m in months:
                    v = round(20 + 5 * math.sin(m / 2) + i - j + rng.uniform(-3, 3), 4)
                    if rng.random() < nan_frac:
                        v = float("nan")
                    d["latitude"].append(lat0 + i * res)
                    d["longitude"].append(70.0 + j * res)
                    d["year"].append(y)
                    d["month"].append(m)
                    d["value"].append(v)
    return d


for k, (nl, nn, yrs, mos, w, by, nanf) in enumerate(
    [
        (3, 4, [2000, 2001], [1, 2, 3], "coslat", ["year", "month"], 0.0),
        (5, 2, [2010], list(range(1, 13)), "coslat", ["year", "month"], 0.1),
        (4, 4, [1990, 1991, 1992], [6, 7], None, ["year", "month"], 0.0),
        (2, 6, [2000, 2001, 2002, 2003], [1], "coslat", ["year"], 0.0),
        (6, 3, [2020], [3, 4], None, [], 0.2),
        (3, 3, [2001, 2002], [1, 12], "coslat", ["month"], 0.05),
    ]
):
    lat0 = [10.0, -30.0, 50.0, 0.0, 65.0, 25.0][k]
    d = grid_data(nl, nn, yrs, mos, lat0=lat0, nan_frac=nanf)
    rs = [r for r in rows(d) if not math.isnan(r["value"])]
    exp: Dict[str, list] = {c: [] for c in by + ["value"]}
    for key, g in group(rs, by).items() if by else [((), rs)]:
        ws = [math.cos(math.radians(r["latitude"])) if w else 1.0 for r in g]
        for c, v in zip(by, key):
            exp[c].append(v)
        exp["value"].append(sum(wi * r["value"] for wi, r in zip(ws, g)) / sum(ws))
    if "year" in by and "month" in by:
        exp["date"] = [f"{y:04d}-{m:02d}-01" for y, m in zip(exp["year"], exp["month"])]
    add(
        f"spatial_mean_{k}",
        "spatial_mean",
        {"value": "value", "by": by, "weight": w},
        exp,
        d,
    )


def compare_oracle(rs: List[Dict[str, Any]], x: str, y: str) -> List[float]:
    rs = [
        r
        for r in rs
        if r[x] is not None
        and r[y] is not None
        and not math.isnan(r[x])
        and not math.isnan(r[y])
    ]
    xs, ys = [r[x] for r in rs], [r[y] for r in rs]
    n = len(xs)
    d = [b - a for a, b in zip(xs, ys)]
    if n > 1:
        mx, my = mean(xs), mean(ys)
        sxy = sum((a - mx) * (b - my) for a, b in zip(xs, ys))
        sxx = sum((a - mx) ** 2 for a in xs)
        syy = sum((b - my) ** 2 for b in ys)
        r = sxy / math.sqrt(sxx * syy) if sxx > 0 and syy > 0 else float("nan")
    else:
        r = float("nan")
    return [n, r, mean(d), math.sqrt(mean([v * v for v in d]))]


for k, (n, n_groups, noise, nanf) in enumerate(
    [
        (30, 0, 1.0, 0.0),
        (50, 3, 0.5, 0.0),
        (40, 4, 2.0, 0.1),
        (12, 2, 0.1, 0.0),
        (100, 5, 5.0, 0.05),
        (8, 0, 0.0, 0.0),
        (60, 6, 1.0, 0.2),
        (25, 1, 3.0, 0.0),
    ]
):
    d: Dict[str, list] = {"region": [], "x": [], "y": []}
    for i in range(n):
        xv = rng.uniform(0, 100)
        yv = 0.9 * xv + 3 + rng.gauss(0, noise)
        if rng.random() < nanf:
            yv = float("nan")
        d["region"].append(f"r{i % n_groups}" if n_groups else "all")
        d["x"].append(round(xv, 4))
        d["y"].append(round(yv, 4))
    by = ["region"] if n_groups else []
    exp = {c: [] for c in by + ["n", "r", "bias", "rmse"]}
    for key, g in group(rows(d), by).items() if by else [((), rows(d))]:
        for c, v in zip(by, key):
            exp[c].append(v)
        for c, v in zip(["n", "r", "bias", "rmse"], compare_oracle(g, "x", "y")):
            exp[c].append(v)
    if not by:
        d.pop("region")
    add(f"compare_{k}", "compare", {"x": "x", "y": "y", "by": by or None}, exp, d)

# Perfect agreement and a constant series (r undefined).
add(
    "compare_identical",
    "compare",
    {"x": "x", "y": "y", "by": None},
    {"n": [4], "r": [1.0], "bias": [0.0], "rmse": [0.0]},
    {"x": [1.0, 2.0, 3.0, 4.0], "y": [1.0, 2.0, 3.0, 4.0]},
)
add(
    "compare_constant_y",
    "compare",
    {"x": "x", "y": "y", "by": None},
    {"n": [3], "r": [float("nan")], "bias": [3.0], "rmse": [math.sqrt(29 / 3)]},
    {"x": [1.0, 2.0, 3.0], "y": [5.0, 5.0, 5.0]},
)

for k, (n, baseline) in enumerate(
    [(10, None), (30, [1991, 2000]), (5, [1983, 1983]), (20, [1985, 1999])]
):
    years = list(range(1981, 1981 + n))
    vals = [round(25 + 0.02 * (y - 1981) + rng.uniform(-1, 1), 4) for y in years]
    ref = [
        v
        for y, v in zip(years, vals)
        if baseline is None or baseline[0] <= y <= baseline[1]
    ]
    add(
        f"anomaly_{k}",
        "anomaly",
        {"value": "t", "baseline": baseline},
        [v - mean(ref) for v in vals],
        {"year": years, "t": vals},
    )

for k, by in enumerate([[], ["site"], ["site"], []]):
    d = {"site": [], "year": [], "month": [], "v": []}
    for s in ["a", "b", "c"] if by else ["a"]:
        for y in range(2000, 2000 + rng.randint(2, 5)):
            for m in rng.sample(range(1, 13), 12):
                d["site"].append(s)
                d["year"].append(y)
                d["month"].append(m)
                d["v"].append(round(rng.uniform(-10, 40), 4))
    keys = by + ["month"]
    exp = {c: [] for c in keys + ["v"]}
    for key, g in group(rows(d), keys).items():
        for c, v in zip(keys, key):
            exp[c].append(v)
        exp["v"].append(mean([r["v"] for r in g]))
    add(
        f"seasonal_cycle_{k}",
        "seasonal_cycle",
        {"value": "v", "by": by or None},
        exp,
        d,
    )


def peak_oracle(d: Dict[str, list], value: str, by: List[str]) -> Dict[str, list]:
    exp = {c: [] for c in by + ["peak_month", "peak_value", "annual_total"]}
    for key, g in group(rows(d), by).items():
        clim = {
            m: mean([r[value] for r in rs]) for (m,), rs in group(g, ["month"]).items()
        }
        best = max(sorted(clim), key=lambda m: (clim[m], -m))  # first month wins a tie
        for c, v in zip(by, key):
            exp[c].append(v)
        exp["peak_month"].append(best)
        exp["peak_value"].append(clim[best])
        exp["annual_total"].append(sum(clim.values()))
    return exp


for k, (nl, nn, yrs) in enumerate(
    [
        (2, 2, [2000, 2001]),
        (3, 5, [2010, 2011, 2012]),
        (1, 1, [1999]),
        (4, 3, list(range(1990, 2000))),
    ]
):
    d = grid_data(nl, nn, yrs, list(range(1, 13)))
    add(
        f"peak_month_{k}",
        "peak_month",
        {"value": "value"},
        peak_oracle(d, "value", ["latitude", "longitude"]),
        d,
    )

tie = {
    "latitude": [10.0] * 12,
    "longitude": [70.0] * 12,
    "month": list(range(1, 13)),
    "value": [1.0, 5.0, 2.0, 5.0, 0.0, 0.0, 0.0, 0.0, 0.0, 0.0, 0.0, 0.0],
}
add(
    "peak_month_tie_first_wins",
    "peak_month",
    {"value": "value"},
    {
        "latitude": [10.0],
        "longitude": [70.0],
        "peak_month": [2],
        "peak_value": [5.0],
        "annual_total": [13.0],
    },
    tie,
)
add(
    "peak_month_by_region",
    "peak_month",
    {"value": "v", "by": ["region"]},
    peak_oracle(
        {
            "region": ["n"] * 12 + ["s"] * 12,
            "month": list(range(1, 13)) * 2,
            "v": [float(m) for m in range(1, 13)]
            + [float(13 - m) for m in range(1, 13)],
        },
        "v",
        ["region"],
    ),
    {
        "region": ["n"] * 12 + ["s"] * 12,
        "month": list(range(1, 13)) * 2,
        "v": [float(m) for m in range(1, 13)] + [float(13 - m) for m in range(1, 13)],
    },
)

for k, (months, how) in enumerate(
    [
        ([6, 7, 8], "sum"),
        ([6, 7, 8], "mean"),
        ([12, 1, 2], "sum"),
        ([5], "mean"),
        (list(range(1, 13)), "sum"),
    ]
):
    d = grid_data(2, 3, [2001, 2002, 2003], list(range(1, 13)))
    keys = ["latitude", "longitude"]
    exp = {c: [] for c in keys + ["value"]}
    for key, g in group(rows(d), keys).items():
        per_year = []
        for _, gy in group([r for r in g if r["month"] in months], ["year"]).items():
            vs = [r["value"] for r in gy]
            per_year.append(sum(vs) if how == "sum" else mean(vs))
        for c, v in zip(keys, key):
            exp[c].append(v)
        exp["value"].append(mean(per_year))
    add(
        f"seasonal_stat_{k}",
        "seasonal_stat",
        {"value": "value", "months": months, "how": how},
        exp,
        d,
    )

for k, (src_res, dst_res, nl, nn, lat0) in enumerate(
    [
        (0.25, 0.5, 4, 4, 10.0),
        (0.1, 0.5, 10, 7, 20.0),
        (0.25, 1.0, 8, 8, -5.0),
        (0.5, 0.5, 3, 3, 30.25),
    ]
):
    d: Dict[str, list] = {"latitude": [], "longitude": [], "value": []}
    for i in range(nl):
        for j in range(nn):
            d["latitude"].append(round(lat0 + i * src_res, 6))
            d["longitude"].append(round(70.0 + j * src_res, 6))
            d["value"].append(round(rng.uniform(0, 30), 4))
    cell = lambda v: round(math.floor(v / dst_res + 1e-9) * dst_res + dst_res / 2, 6)  # noqa: E731
    acc: Dict[tuple, List[float]] = {}
    for r in rows(d):
        acc.setdefault((cell(r["latitude"]), cell(r["longitude"])), []).append(
            r["value"]
        )
    keys_sorted = sorted(acc)
    add(
        f"regrid_{k}",
        "regrid",
        {"value": "value", "resolution": dst_res},
        {
            "latitude": [a for a, _ in keys_sorted],
            "longitude": [b for _, b in keys_sorted],
            "value": [mean(acc[kk]) for kk in keys_sorted],
        },
        d,
    )

temps = [-20.0, -5.0, 0.0, 10.0, 25.0, 35.0, 45.0]
for k, rh in enumerate([5.0, 30.0, 60.0, 90.0, 100.0]):
    a, b = 17.625, 243.04
    dew = []
    for t in temps:
        g = math.log(rh / 100) + a * t / (b + t)
        dew.append(b * g / (a - g))
    add(
        f"dewpoint_rh{int(rh)}",
        "dewpoint_from_relative_humidity",
        {"temp_c": temps, "rh": [rh] * len(temps)},
        dew,
    )

oracle = json.loads((HERE / "ccf_oracle.json").read_text())
for o in oracle:
    add(
        o["name"],
        "cross_correlation",
        {"x": o["x"], "y": o["y"], "max_lag": o["max_lag"]},
        {
            "lag": o["lag"] if isinstance(o["lag"], list) else [o["lag"]],
            "r": o["r"] if isinstance(o["r"], list) else [o["r"]],
        },
        tol=1e-12,
    )

# era5ify output: per-cell aggregation in time, monthly totals, units.
import calendar  # noqa: E402
import datetime as _dt  # noqa: E402

METHOD = {
    "t2m": "mean",
    "tp": "sum",
    "mx2t": "max",
    "mn2t": "min",
    "u10": "mean",
    "t": "mean",
}
TEMP = {"t2m", "mx2t", "mn2t", "t"}


def era5_oracle(
    rows_in: List[Dict[str, Any]],
    frequency: str,
    convert: bool,
    accumulation: str = "total",
) -> Dict[str, list]:
    has_level = "pressure_level" in rows_in[0]
    keys = ["latitude", "longitude"] + (["pressure_level"] if has_level else [])
    groups: Dict[tuple, List[float]] = {}
    # monthly rows are monthly means: each weighs its month's days in a yearly mean
    weights: Dict[tuple, List[int]] = {}
    # daily_mean divisor: month lengths for monthly means, else distinct days
    days: Dict[tuple, Any] = {}
    for r in rows_in:
        t = _dt.datetime.fromisoformat(r["datetime"])
        v = r["value"]
        month_days = calendar.monthrange(t.year, t.month)[1]
        if (
            frequency in ("monthly", "yearly")
            and METHOD[r["variable"]] == "sum"
            and v is not None
        ):
            v = v * month_days
        day = (t.year, t.month, t.day)
        if frequency == "daily":
            t = _dt.datetime(t.year, t.month, t.day)
        elif frequency == "weekly":
            d = _dt.date(t.year, t.month, t.day) - _dt.timedelta(days=t.weekday())
            t = _dt.datetime(d.year, d.month, d.day)
        elif frequency == "monthly":
            t = _dt.datetime(t.year, t.month, 1)
        elif frequency == "yearly":
            t = _dt.datetime(t.year, 1, 1)
        k = (t,) + tuple(r[c] for c in keys) + (r["variable"],)
        groups.setdefault(k, []).append(v)
        weights.setdefault(k, []).append(month_days)
        if frequency in ("monthly", "yearly"):
            days[k] = days.get(k, 0) + (month_days if v is not None else 0)
        else:
            days.setdefault(k, set()).add(day)
    out: Dict[str, list] = {c: [] for c in ["datetime"] + keys + ["variable", "value"]}
    if frequency in ("monthly", "yearly"):
        out["year"] = []
    if frequency == "monthly":
        out["month"] = []
    for k in sorted(groups):
        vals = [v for v in groups[k] if v is not None]
        var = k[-1]
        how = METHOD[var] if frequency != "hourly" else "mean"
        if not vals:
            val = float("nan")
        elif how == "sum":
            val = sum(vals)
            if accumulation == "daily_mean":
                n = days[k]
                val = val / (n if isinstance(n, int) else len(n))
        elif how == "max":
            val = max(vals)
        elif how == "min":
            val = min(vals)
        elif frequency == "yearly":
            pairs = [(v, w) for v, w in zip(groups[k], weights[k]) if v is not None]
            val = sum(v * w for v, w in pairs) / sum(w for _, w in pairs)
        else:
            val = mean(vals)
        if convert and var in TEMP:
            val -= 273.15
        if convert and var == "tp":
            val *= 1000
        out["datetime"].append(k[0].strftime("%Y-%m-%d %H:%M:%S"))
        for c, v in zip(keys, k[1:-1]):
            out[c].append(v)
        out["variable"].append(var)
        out["value"].append(val)
        if "year" in out:
            out["year"].append(k[0].year)
        if "month" in out:
            out["month"].append(k[0].month)
    return out


def era5_input(
    times: List[_dt.datetime],
    variables: List[str],
    cells: List[tuple],
    levels: Optional[List[int]] = None,
    nan_frac: float = 0.0,
) -> List[Dict[str, Any]]:
    base = {
        "t2m": 290.0,
        "tp": 0.004,
        "mx2t": 300.0,
        "mn2t": 280.0,
        "u10": 2.0,
        "t": 270.0,
    }
    rows_in = []
    for t in times:
        for lat, lon in cells:
            for lev in levels or [None]:
                for var in variables:
                    v: Optional[float] = round(base[var] * rng.uniform(0.8, 1.2), 6)
                    if rng.random() < nan_frac:
                        v = None
                    r = {
                        "datetime": t.strftime("%Y-%m-%d %H:%M:%S"),
                        "latitude": lat,
                        "longitude": lon,
                        "variable": var,
                        "value": v,
                    }
                    if lev is not None:
                        r["pressure_level"] = lev
                    rows_in.append(r)
    return rows_in


def add_era5(
    name: str,
    rows_in: List[Dict[str, Any]],
    frequency: str,
    convert: bool = True,
    accumulation: str = "total",
) -> None:
    data = {c: [r[c] for r in rows_in] for c in rows_in[0]}
    add(
        name,
        "era5_grid_output",
        {
            "frequency": frequency,
            "convert_units": convert,
            "accumulation": accumulation,
        },
        era5_oracle(rows_in, frequency, convert, accumulation),
        data,
    )


cells2 = [(20.0, 72.0), (20.25, 72.0)]
allv = ["t2m", "tp", "mx2t", "mn2t", "u10"]
hours = lambda start, n, step=1: [
    start + _dt.timedelta(hours=step * i) for i in range(n)
]  # noqa: E731
add_era5(
    "era5_hourly",
    era5_input(hours(_dt.datetime(2024, 5, 1), 6), allv, cells2),
    "hourly",
)
add_era5(
    "era5_hourly_no_units",
    era5_input(hours(_dt.datetime(2024, 5, 1), 4), allv, cells2),
    "hourly",
    False,
)
add_era5(
    "era5_daily",
    era5_input(hours(_dt.datetime(2024, 5, 1), 12, 6), allv, cells2),
    "daily",
)
daily_missing = era5_input(
    hours(_dt.datetime(2024, 5, 1), 8, 6), allv, cells2, nan_frac=0.4
)
add_era5("era5_daily_missing", daily_missing, "daily")
# reuse inputs so the rng stream, and every later case, is unchanged
add_era5("era5_daily_mean_daily_missing", daily_missing, "daily", True, "daily_mean")
add_era5(
    "era5_daily_all_missing",
    [
        dict(r, value=None) if r["variable"] == "tp" and r["latitude"] == 20.0 else r
        for r in era5_input(
            hours(_dt.datetime(2024, 5, 1), 4, 6), ["tp", "t2m"], cells2
        )
    ],
    "daily",
)
weekly = era5_input(hours(_dt.datetime(2025, 12, 27), 18, 24), allv, cells2[:1])
add_era5("era5_weekly", weekly, "weekly")
add_era5("era5_daily_mean_weekly", weekly, "weekly", True, "daily_mean")
months = lambda y0, m0, n: [
    _dt.datetime(y0 + (m0 - 1 + i) // 12, (m0 - 1 + i) % 12 + 1, 1) for i in range(n)
]  # noqa: E731
leap_feb = era5_input(months(2024, 1, 3), ["t2m", "tp"], cells2)
add_era5("era5_monthly_leap_feb", leap_feb, "monthly")
add_era5("era5_daily_mean_monthly_leap_feb", leap_feb, "monthly", True, "daily_mean")
add_era5(
    "era5_monthly_no_units",
    era5_input(months(2023, 11, 4), ["t2m", "tp"], cells2),
    "monthly",
    False,
)
yearly = era5_input(months(2023, 1, 24), ["t2m", "tp"], cells2)
add_era5("era5_yearly", yearly, "yearly")
add_era5("era5_daily_mean_yearly", yearly, "yearly", True, "daily_mean")
add_era5(
    "era5_pressure_daily",
    era5_input(
        hours(_dt.datetime(2024, 7, 1), 8, 6), ["t"], cells2, levels=[500, 850, 1000]
    ),
    "daily",
)

# max and min temperature have no monthly means, so their monthly rows are hourly
mixed = era5_input(months(2023, 12, 3), ["t2m", "tp"], cells2) + era5_input(
    hours(_dt.datetime(2023, 12, 31), 10, 6), ["mx2t", "mn2t"], cells2
)
add_era5("era5_monthly_mixed_hourly_max", mixed, "monthly")
add_era5("era5_yearly_mixed_hourly_max", mixed, "yearly", True, "daily_mean")

# Heat stress: the R package (checked against published references) is the
# oracle; see make_heat_oracle.R.
for o in json.loads((HERE / "heat_oracle.json").read_text()):
    add(o["name"], o["function"], o["args"], o["expected"], tol=o["tol"])

spec_nir = [0.45, 0.30, 0.05, 0.0, 0.60, 0.25]
spec_red = [0.08, 0.25, 0.12, 0.0, 0.05, 0.25]
spec_blue = [0.04, 0.10, 0.06, 0.0, 0.03, 0.08]
spec_swir = [0.18, 0.30, 0.02, 0.0, 0.22, 0.40]

add(
    "ndvi_standard",
    "ndvi",
    {"nir": spec_nir, "red": spec_red},
    [
        float("nan") if (n + r) == 0.0 else (n - r) / (n + r)
        for n, r in zip(spec_nir, spec_red)
    ],
)
add(
    "ndbi_standard",
    "ndbi",
    {"swir": spec_swir, "nir": spec_nir},
    [
        float("nan") if (s + n) == 0.0 else (s - n) / (s + n)
        for s, n in zip(spec_swir, spec_nir)
    ],
)
add(
    "evi_default",
    "evi",
    {"nir": spec_nir, "red": spec_red, "blue": spec_blue},
    [
        (
            float("nan")
            if (n + 6.0 * r - 7.5 * b + 1.0) == 0.0
            else 2.5 * (n - r) / (n + 6.0 * r - 7.5 * b + 1.0)
        )
        for n, r, b in zip(spec_nir, spec_red, spec_blue)
    ],
)
add(
    "evi_custom_and_zero_denom",
    "evi",
    {
        "nir": [0.45, 0.0, 0.5],
        "red": [0.08, 0.0, 0.1],
        "blue": [0.04, 0.0, 0.28],
        "g": 2.5,
        "c1": 6.0,
        "c2": 7.5,
        "l": 0.0,
    },
    [
        2.5 * (0.45 - 0.08) / (0.45 + 6.0 * 0.08 - 7.5 * 0.04 + 0.0),
        float("nan"),
        2.5 * (0.5 - 0.1) / (0.5 + 6.0 * 0.1 - 7.5 * 0.28 + 0.0),
    ],
)


# a day of period-ending values runs 01:00 to 00:00; harnesses shift before aggregating
def period_start(rows_in: List[Dict[str, Any]], first: str, last: str) -> list:
    out = []
    for r in rows_in:
        t = _dt.datetime.fromisoformat(r["datetime"])
        if r["variable"] in ("tp", "mx2t", "mn2t"):
            t -= _dt.timedelta(hours=1)
        if first <= t.strftime("%Y-%m-%d") <= last:
            out.append(dict(r, datetime=t.strftime("%Y-%m-%d %H:%M:%S")))
    return out


shift_in = era5_input(hours(_dt.datetime(2024, 5, 1), 49), allv, cells2[:1])
for name, frequency in (
    ("era5_daily_shifted", "daily"),
    ("era5_weekly_shifted", "weekly"),
):
    period = (
        ["2024-05-01", "2024-05-01"]
        if frequency == "daily"
        else ["2024-05-01", "2024-05-02"]
    )
    add(
        name,
        "era5_grid_output",
        {
            "frequency": frequency,
            "convert_units": True,
            "accumulation": "total",
            "period": period,
        },
        era5_oracle(period_start(shift_in, *period), frequency, True),
        {c: [r[c] for r in shift_in] for c in shift_in[0]},
    )

(HERE / "cases.json").write_text(json.dumps(cases, indent=1) + "\n")
print(f"wrote {len(cases)} cases")

# Plot cases: both packages must draw the same number of panels with the
# same title and vertical axis label.
plots: List[Dict[str, Any]] = []


def add_plot(
    name: str,
    function: str,
    data: Dict[str, list],
    args: Dict[str, Any],
    n_panels: int,
    title: Optional[str],
    ylabel: Optional[str] = None,
) -> None:
    plots.append(
        {
            "name": name,
            "function": function,
            "data": data,
            "args": args,
            "expected": {"n_panels": n_panels, "title": title, "ylabel": ylabel},
        }
    )


g = grid_data(4, 5, [2001], [1])
g["t_min"] = [v - 5 for v in g["value"]]
g["period"] = ["a", "b"] * (len(g["value"]) // 2)
add_plot(
    "map_one_column", "plot_map", g, {"column": "value", "title": "Grid"}, 1, "Grid"
)
add_plot("map_two_columns", "plot_map", g, {"column": ["value", "t_min"]}, 2, None)
add_plot(
    "map_facet",
    "plot_map",
    g,
    {"column": "value", "facet": "period", "title": "By period"},
    2,
    "By period",
)
add_plot("map_log", "plot_map", g, {"column": "value", "log": True}, 1, None)
g_bias = dict(g)
g_bias["bias"] = [v - 22 for v in g["value"]]
add_plot(
    "map_center",
    "plot_map",
    g_bias,
    {"column": "bias", "cmap": "RdBu", "center": 0, "title": "Bias"},
    1,
    "Bias",
)
pm = dict(g)
pm["peak_month"] = [1 + i % 12 for i in range(len(g["value"]))]
add_plot(
    "map_months", "plot_map", pm, {"column": "peak_month", "months": True}, 1, None
)

s = {"year": [], "region": [], "country": [], "t": [], "lo": [], "hi": []}
for c, r in [("A", "north"), ("B", "north"), ("C", "south")]:
    for y in range(2001, 2021):
        v = round(20 + 0.05 * (y - 2001) + rng.uniform(-1, 1), 4)
        for k2, v2 in zip(
            ["year", "region", "country", "t", "lo", "hi"], [y, r, c, v, v - 2, v + 2]
        ):
            s[k2].append(v2)
add_plot(
    "series_by_lowess",
    "plot_series",
    s,
    {
        "x": "year",
        "y": "t",
        "by": "country",
        "smooth": "lowess",
        "ylabel": "Temperature",
    },
    1,
    None,
    "Temperature",
)
add_plot(
    "series_facet",
    "plot_series",
    s,
    {"x": "year", "y": "t", "by": "country", "facet": "region", "title": "Trend"},
    2,
    "Trend",
    "t",
)
one = {k2: v2[:20] for k2, v2 in s.items()}
add_plot(
    "series_linear",
    "plot_series",
    one,
    {"x": "year", "y": "t", "smooth": "linear"},
    1,
    None,
    "t",
)
mo = {
    "month": list(range(1, 13)),
    "t": [float(10 + m) for m in range(1, 13)],
    "lo": [float(5 + m) for m in range(1, 13)],
    "hi": [float(15 + m) for m in range(1, 13)],
}
add_plot(
    "series_month_ribbon",
    "plot_series",
    mo,
    {"x": "month", "y": "t", "ribbon": ["lo", "hi"]},
    1,
    None,
    "t",
)

dual = {
    "m": list(range(1, 25)),
    "rain": [abs(math.sin(i / 2)) * 300 for i in range(24)],
    "searches": [abs(math.sin(i / 2)) * 80 + 1 for i in range(24)],
}
add_plot(
    "dual_axis",
    "plot_dual_axis",
    dual,
    {"x": "m", "left": "rain", "right": "searches", "log_right": True, "title": "Rain"},
    1,
    "Rain",
    "rain",
)
cc = {"lag": list(range(-3, 4)), "r": [0.1, 0.3, 0.8, 0.5, 0.2, 0.0, -0.1]}
add_plot("ccf", "plot_ccf", cc, {}, 1, None, "Cross-correlation")
sc = {
    "cru": [float(i) for i in range(20)],
    "era5": [i + rng.uniform(-1, 1) for i in range(20)],
}
add_plot(
    "scatter",
    "plot_scatter",
    sc,
    {"x": "cru", "y": "era5", "title": "ERA5 vs CRU"},
    1,
    "ERA5 vs CRU",
    "era5",
)
bars = {
    "state": [f"s{i}" for i in range(10)],
    "r": [rng.uniform(0.5, 1) for _ in range(10)],
}
add_plot("bars_vertical", "plot_bars", bars, {"x": "state", "y": "r"}, 1, None, "r")
dev = {"year": list(range(2001, 2011)), "dev": [i / 5 - 1 for i in range(10)]}
add_plot(
    "bars_diverging",
    "plot_bars",
    dev,
    {"x": "year", "y": "dev", "title": "Anomaly"},
    1,
    "Anomaly",
    "dev",
)
hm = {
    "country": [c for c in ["A", "B"] for _ in range(12)],
    "month": list(range(1, 13)) * 2,
    "t": [float(m) for m in range(24)],
}
add_plot(
    "heatmap_long",
    "plot_heatmap",
    hm,
    {"x": "month", "y": "country", "value": "t", "title": "Heat"},
    1,
    "Heat",
)

radial = {
    "date": ["2023-01-01", "2023-06-01", "2024-01-01", "2024-06-01"],
    "hour": [0, 6, 12, 18],
    "city": ["A", "B", "A", "B"],
    "t": [20.0, 30.0, 21.0, 31.0],
}
add_plot(
    "radial_daily",
    "plot_radial",
    radial,
    {"value": "t", "by": "city", "title": "Radial"},
    2,
    "Radial",
)
add_plot(
    "radial_hourly",
    "plot_radial_hourly",
    radial,
    {"value": "t", "tz": "Asia/Kolkata", "title": "Clock"},
    1,
    "Clock",
)

(HERE / "plot_cases.json").write_text(json.dumps(plots, indent=1) + "\n")
print(f"wrote {len(plots)} plot cases")


def magnus_rh(temp: float, dewpoint: float) -> float:
    a, b = 17.625, 243.04
    return 100 * math.exp(a * dewpoint / (b + dewpoint) - a * temp / (b + temp))


def haversine_km(lat1: float, lon1: float, lat2: float, lon2: float) -> float:
    p1, p2 = math.radians(lat1), math.radians(lat2)
    dp, dl = p2 - p1, math.radians(lon2 - lon1)
    a = math.sin(dp / 2) ** 2 + math.cos(p1) * math.cos(p2) * math.sin(dl / 2) ** 2
    return 6371.0 * 2 * math.asin(math.sqrt(a))


KNOTS_TO_MS = 0.514444
live_cases = {
    "metar_file": {
        "text": (
            "raw_text,station_id,observation_time,latitude,longitude,temp_c,"
            "dewpoint_c,wind_dir_degrees,wind_speed_kt\n"
            "VABB 1,VABB,2026-11-09T09:00:00.000Z,19.1,72.8,30,20,VRB,10\n"
            "VIDP 1,VIDP,2026-11-09T09:30:00Z,28.6,77.1,25,5,270,4\n"
            "KJFK 1,KJFK,2026-11-09T09:00:00Z,40.6,-73.8,10,5,100,5\n"
        ),
        "prefixes": ["VA", "VI"],
        "expected": {
            "station_id": ["VABB", "VIDP"],
            "observed_at": ["2026-11-09 09:00:00", "2026-11-09 09:30:00"],
            "temperature": [30.0, 25.0],
            "dewpoint": [20.0, 5.0],
            "humidity": [magnus_rh(30, 20), magnus_rh(25, 5)],
            "wind_speed": [10 * KNOTS_TO_MS, 4 * KNOTS_TO_MS],
            "wind_direction": [None, 270.0],
        },
    },
    "open_meteo": {
        "block": {
            "time": ["2024-01-01T00:00", "2024-01-01T01:00"],
            "temperature_2m": [10.0, None],
            "relative_humidity_2m": [60, 61],
        },
        "expected": {
            "temperature": [10.0, None],
            "humidity": [60.0, 61.0],
            "wind_speed": [None, None],
        },
    },
    "open_meteo_current": {
        "block": {
            "time": ["2024-01-01T00:00"],
            "interval": [900],
            "precipitation": [0.5],
        },
        "expected": {"rainfall": [2.0]},
    },
    "metar_rain": [
        {"raw": "METAR VABB 091130Z 09006KT 5000 FU NSC 35/10 Q1012", "rain": False},
        {"raw": "METAR VABB 091130Z 09006KT 3000 -RA BR 25/24 Q1008", "rain": True},
        {"raw": "VIDP 091130Z 09006KT 2000 +TSRA 25/24 Q1008 NOSIG", "rain": True},
        {"raw": "VIDP 091130Z 09006KT 8000 VCSH 25/24 Q1008 TEMPO -RA", "rain": False},
    ],
    "nearest_airport": {
        "place": {"latitude": 19.09, "longitude": 72.87, "label": "Mumbai"},
        "reports": [
            {
                "age_minutes": 200,
                "temp": 40,
                "dewp": 10,
                "lat": 19.09,
                "lon": 72.87,
                "name": "Stale",
            },
            {
                "age_minutes": 10,
                "temp": 30,
                "dewp": 20,
                "wspd": 10,
                "wdir": "VRB",
                "rawOb": "METAR VABB 091130Z VRB10KT 3000 -RA 30/20 Q1008",
                "lat": 19.2,
                "lon": 72.9,
                "name": "Near",
            },
            {
                "age_minutes": 5,
                "temp": 20,
                "dewp": 10,
                "lat": 19.4,
                "lon": 72.9,
                "name": "Far",
            },
        ],
        "expected": {
            "site": "Near",
            "distance_km": haversine_km(19.09, 72.87, 19.2, 72.9),
            "temperature": 30.0,
            "humidity": magnus_rh(30, 20),
            "wind_speed": 10 * KNOTS_TO_MS,
            "wind_direction": None,
            "rain_reported": True,
        },
    },
    "openweathermap_rain": [
        {
            "payload": {
                "dt": 1794223800,
                "name": "Here",
                "main": {"temp": 30, "humidity": 50},
                "wind": {"speed": 1, "deg": 10},
                **extra,
            },
            "expected": expected,
        }
        for extra, expected in (({"rain": {"1h": 2.5}}, 2.5), ({}, 0.0))
    ],
    "weatherunion_rain": [
        {"rain_intensity": 0.1, "expected": 6.0},
        {"rain_intensity": None, "expected": None},
    ],
    "current_weather": {
        "row": {
            "temperature": 30.0,
            "humidity": 50.0,
            "wind_speed": 1.0,
            "wind_direction": 10.0,
            "rainfall": 2.0,
        },
        "columns": [
            "place",
            "latitude",
            "longitude",
            "source",
            "kind",
            "site",
            "distance_km",
            "temperature",
            "humidity",
            "heat_index",
            "wind_speed",
            "wind_direction",
            "observed_at",
            "rainfall",
            "rain_reported",
        ],
    },
    "limits": {
        "station_km": 25.0,
        "station_tries": 3,
        "airport_km": 50.0,
        "airport_minutes": 90.0,
        "heat_index_min_c": 27.0,
    },
    "metar_bbox": [
        {
            "latitude": lat,
            "longitude": lon,
            "expected": (
                f"{lat - 50 / 110:.2f},"
                f"{lon - (50 / 110) / math.cos(math.radians(lat)):.2f},"
                f"{lat + 50 / 110:.2f},"
                f"{lon + (50 / 110) / math.cos(math.radians(lat)):.2f}"
            ),
        }
        for lat, lon in ((19.09, 72.87), (47.37, 8.55), (-33.9, 151.2))
    ],
    "place_names": {
        "results": [
            {"name": "Le Havre", "latitude": 49.5, "longitude": 0.1},
            {"name": "Leh", "latitude": 34.2, "longitude": 77.6, "country": "India"},
        ],
        "query": " leh ",
        "expected": "Leh",
    },
}
(HERE / "live_cases.json").write_text(json.dumps(live_cases, indent=1) + "\n")
print("wrote live cases")
