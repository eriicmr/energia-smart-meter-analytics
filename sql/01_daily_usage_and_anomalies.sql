-- 01_daily_usage_and_anomalies.sql
-- Reconciles all 33 full meter days (2026-06-24 to 2026-07-26), computes daily
-- bills on Energia's flat plan (€0.28/kWh + €0.83/day + 9% VAT), flags ±1.96σ
-- statistical anomalies (sample SD, N-1 denominator), and tags the two days
-- omitted by the original workbook's Daily_Summary tab.

WITH flat_plan AS (
    SELECT day_rate, standing_charge, vat_rate
    FROM tariff_plans
    WHERE plan_id = 'flat_24h'
),
daily_totals AS (
    SELECT
        m.reading_date,
        m.day_of_week,
        m.day_type,
        COUNT(*) AS half_hour_slots,
        ROUND(SUM(m.kwh), 3) AS total_kwh,
        ROUND(SUM(m.kwh) * f.day_rate, 4) AS usage_cost_excl_vat,
        f.standing_charge AS standing_charge_excl_vat,
        ROUND((SUM(m.kwh) * f.day_rate + f.standing_charge) * f.vat_rate, 4) AS vat_amount_eur,
        ROUND((SUM(m.kwh) * f.day_rate + f.standing_charge) * (1.0 + f.vat_rate), 2) AS total_daily_bill_eur
    FROM meter_readings AS m
    CROSS JOIN flat_plan AS f
    GROUP BY m.reading_date, m.day_of_week, m.day_type, f.day_rate, f.standing_charge, f.vat_rate
),
baseline_stats AS (
    SELECT
        COUNT(*) AS n_days,
        AVG(total_kwh) AS mean_kwh,
        SQRT(
            SUM((total_kwh - (SELECT AVG(total_kwh) FROM daily_totals)) *
                (total_kwh - (SELECT AVG(total_kwh) FROM daily_totals)))
            / (COUNT(*) - 1.0)
        ) AS sample_sd_kwh
    FROM daily_totals
)
SELECT
    d.reading_date,
    d.day_of_week,
    d.day_type,
    d.half_hour_slots,
    d.total_kwh,
    d.total_daily_bill_eur,
    ROUND(b.mean_kwh, 2) AS period_mean_kwh,
    ROUND(b.sample_sd_kwh, 2) AS period_sd_kwh,
    ROUND((d.total_kwh - b.mean_kwh) / b.sample_sd_kwh, 2) AS z_score,
    CASE
        WHEN (d.total_kwh - b.mean_kwh) / b.sample_sd_kwh >= 1.96 THEN 'High Spike'
        WHEN (d.total_kwh - b.mean_kwh) / b.sample_sd_kwh <= -1.96 THEN 'Low Dip'
        ELSE 'Normal'
    END AS anomaly_status,
    CASE
        WHEN d.reading_date > '2026-07-24' THEN 'Missing in Original Daily_Summary'
        ELSE 'Included in Original Daily_Summary'
    END AS audit_coverage_flag
FROM daily_totals AS d
CROSS JOIN baseline_stats AS b
ORDER BY d.reading_date;
