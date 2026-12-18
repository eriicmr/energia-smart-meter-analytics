"""Export verified SQLite query outputs to docs/data.js for the live BI dashboard."""

from __future__ import annotations

import json
import sqlite3
from pathlib import Path

import pandas as pd

REPO_ROOT = Path(__file__).resolve().parent.parent
DB_PATH = REPO_ROOT / "data" / "energia_smart_meter.db"
CSV_DIR = REPO_ROOT / "outputs" / "sql_results"
OUT_JS = REPO_ROOT / "docs" / "data.js"


def build_dashboard_payload() -> dict:
    daily = pd.read_csv(CSV_DIR / "01_daily_usage_and_anomalies.csv")
    hourly = pd.read_csv(CSV_DIR / "02_hourly_load_and_tariff_bands.csv")
    backtest_models = pd.read_csv(CSV_DIR / "03_holdout_forecast_backtest.csv")
    tariffs = pd.read_csv(CSV_DIR / "04_tariff_and_load_shift_optimization.csv")
    forecast = pd.read_csv(CSV_DIR / "05_30day_forward_bill_forecast.csv")

    conn = sqlite3.connect(DB_PATH)

    # 24x7 heatmap matrix (Monday..Sunday x 0..23)
    hm_df = pd.read_sql_query(
        """
        SELECT dow_num, day_of_week, hour_number, ROUND(AVG(kwh), 4) AS mean_kwh
        FROM meter_readings
        GROUP BY dow_num, day_of_week, hour_number
        ORDER BY dow_num, hour_number
        """,
        conn,
    )

    # Half-hourly daily profile for date inspector (33 days x 48 slots)
    day_profiles_df = pd.read_sql_query(
        """
        SELECT reading_date, time_slot, hour_number, ROUND(kwh, 3) AS kwh
        FROM meter_readings
        ORDER BY reading_date, time_slot
        """,
        conn,
    )

    # 7-day backtest daily detail
    bt_daily = pd.read_sql_query(
        """
        WITH train_dow AS (
            SELECT day_of_week, SUM(slot_avg) AS pred_kwh
            FROM (
                SELECT day_of_week, time_slot, AVG(kwh) AS slot_avg
                FROM meter_readings
                WHERE reading_date <= '2026-07-19'
                GROUP BY day_of_week, time_slot
            )
            GROUP BY day_of_week
        ),
        test_act AS (
            SELECT reading_date, day_of_week, SUM(kwh) AS actual_kwh
            FROM meter_readings
            WHERE reading_date >= '2026-07-20'
            GROUP BY reading_date, day_of_week
        )
        SELECT
            t.reading_date,
            t.day_of_week,
            ROUND(t.actual_kwh, 3) AS actual_kwh,
            ROUND(d.pred_kwh, 3) AS pred_kwh,
            ROUND((t.actual_kwh * 0.28 + 0.83) * 1.09, 2) AS actual_bill_eur,
            ROUND((d.pred_kwh * 0.28 + 0.83) * 1.09, 2) AS pred_bill_eur
        FROM test_act AS t
        JOIN train_dow AS d ON t.day_of_week = d.day_of_week
        ORDER BY t.reading_date
        """,
        conn,
    )

    # Exact 33-day kWh totals per simulator bucket (reconciles 100% to 546.376 kWh)
    buckets_df = pd.read_sql_query(
        """
        SELECT
            ROUND(SUM(CASE WHEN hour_number IN (17, 18) THEN kwh ELSE 0 END), 6) AS peak_17_18,
            ROUND(SUM(CASE WHEN hour_number IN (19, 20) THEN kwh ELSE 0 END), 6) AS eve_day_19_20,
            ROUND(SUM(CASE WHEN (hour_number BETWEEN 8 AND 16) OR hour_number IN (21, 22) THEN kwh ELSE 0 END), 6) AS other_day,
            ROUND(SUM(CASE WHEN hour_number IN (23, 0, 1) THEN kwh ELSE 0 END), 6) AS late_night_23_01,
            ROUND(SUM(CASE WHEN hour_number IN (6, 7) THEN kwh ELSE 0 END), 6) AS early_night_06_07,
            ROUND(SUM(CASE WHEN hour_number BETWEEN 2 AND 5 THEN kwh ELSE 0 END), 6) AS boost_02_05,
            ROUND(SUM(kwh), 6) AS total_kwh,
            COUNT(DISTINCT reading_date) AS n_days,
            ROUND(MAX(kwh), 3) AS max_30m_kwh
        FROM meter_readings
        """,
        conn,
    )
    peak_slot = pd.read_sql_query(
        "SELECT reading_date, time_slot, kwh FROM meter_readings ORDER BY kwh DESC LIMIT 1",
        conn,
    ).iloc[0]
    conn.close()

    # Build day_profiles map { '2026-07-22': [kwh_00:00, ..., kwh_23:30] }
    day_profiles = {}
    for d_str, grp in day_profiles_df.groupby("reading_date"):
        day_profiles[d_str] = [float(x) for x in grp["kwh"].tolist()]

    # Build week labels cleanly (Week 1..Week 5)
    daily_records = []
    start_d = pd.Timestamp(daily["reading_date"].min())
    for _, r in daily.iterrows():
        dt_val = pd.Timestamp(r["reading_date"])
        week_num = int((dt_val - start_d + pd.Timedelta(days=start_d.weekday())).days // 7) + 1
        rec = r.to_dict()
        rec["week_label"] = f"Week {week_num}"
        daily_records.append(rec)

    # Heatmap rows ordered Monday..Sunday
    days_order = ["Monday", "Tuesday", "Wednesday", "Thursday", "Friday", "Saturday", "Sunday"]
    heatmap_matrix = []
    for d_name in days_order:
        sub = hm_df[hm_df["day_of_week"] == d_name].sort_values("hour_number")
        heatmap_matrix.append(
            {
                "day": d_name,
                "short": d_name[:3],
                "values": [float(v) for v in sub["mean_kwh"].tolist()],
            }
        )

    b = buckets_df.iloc[0].to_dict()
    total_kwh = float(daily["total_kwh"].sum())
    total_bill = float(daily["total_daily_bill_eur"].sum())
    fc_30d_kwh = float(forecast["predicted_kwh"].sum())
    fc_30d_bill = float(forecast["cumulative_30d_bill_eur"].iloc[-1])

    payload = {
        "meta": {
            "start_date": str(daily["reading_date"].min()),
            "end_date": str(daily["reading_date"].max()),
            "n_days": int(b["n_days"]),
            "n_intervals": int(b["n_days"]) * 48,
            "total_kwh": round(total_kwh, 3),
            "total_bill_eur": round(total_bill, 2),
            "mean_daily_kwh": round(float(daily["period_mean_kwh"].iloc[0]), 2),
            "sd_daily_kwh": round(float(daily["period_sd_kwh"].iloc[0]), 2),
            "mean_daily_bill_eur": round(total_bill / int(b["n_days"]), 2),
            "max_30m_kwh": float(peak_slot["kwh"]),
            "max_30m_when": f"{peak_slot['reading_date']} {peak_slot['time_slot']}",
            "forecast_30d_kwh": round(fc_30d_kwh, 2),
            "forecast_30d_bill_eur": round(fc_30d_bill, 2),
            "vat_rate": 0.09,
            "flat_unit_rate": 0.28,
            "flat_standing_charge": 0.83,
            "original_31d_kwh": 509.078,
            "original_31d_bill_eur": 183.42,
            "recovered_2d_kwh": round(total_kwh - 509.078, 3),
            "recovered_2d_bill_eur": round(total_bill - 183.42, 2),
        },
        "buckets_33d": {k: float(v) for k, v in b.items()},
        "daily": daily_records,
        "day_profiles": day_profiles,
        "hourly": hourly.to_dict(orient="records"),
        "heatmap": heatmap_matrix,
        "backtest_models": backtest_models.to_dict(orient="records"),
        "backtest_daily": bt_daily.to_dict(orient="records"),
        "tariffs": tariffs.to_dict(orient="records"),
        "forecast_30d": forecast.to_dict(orient="records"),
    }
    return payload


if __name__ == "__main__":
    data = build_dashboard_payload()
    OUT_JS.parent.mkdir(parents=True, exist_ok=True)
    OUT_JS.write_text(
        "window.ENERGIA_DATA = " + json.dumps(data, indent=2) + ";\n",
        encoding="utf-8",
    )
    print(f"Exported dashboard dataset to {OUT_JS} ({OUT_JS.stat().st_size:,} bytes)")
