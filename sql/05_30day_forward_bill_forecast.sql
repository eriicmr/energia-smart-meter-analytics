-- 05_30day_forward_bill_forecast.sql
-- Projects daily consumption and Flat 24h bills for the next 30 calendar days
-- (2026-07-27 through 2026-08-25) using the full 33-day DOW x 30-Min seasonal
-- profile, with empirical ±1.96σ daily prediction bounds and running cumulative
-- projected spend.

WITH flat_plan AS (
    SELECT day_rate, standing_charge, vat_rate
    FROM tariff_plans
    WHERE plan_id = 'flat_24h'
),
dow_slot_profile AS (
    SELECT day_of_week, time_slot, AVG(kwh) AS avg_slot_kwh
    FROM meter_readings
    GROUP BY day_of_week, time_slot
),
daily_sd_calc AS (
    SELECT
        SQRT(
            SUM((day_kwh - avg_kwh) * (day_kwh - avg_kwh)) / (COUNT(*) - 1.0)
        ) AS daily_sd_kwh
    FROM (
        SELECT
            reading_date,
            SUM(kwh) AS day_kwh,
            AVG(SUM(kwh)) OVER () AS avg_kwh
        FROM meter_readings
        GROUP BY reading_date
    )
),
daily_forecast AS (
    SELECT
        fc.horizon_day,
        fc.forecast_date,
        fc.day_of_week,
        fc.day_type,
        SUM(p.avg_slot_kwh) AS pred_kwh
    FROM forecast_calendar AS fc
    JOIN time_slots AS ts ON 1 = 1
    JOIN dow_slot_profile AS p
      ON p.day_of_week = fc.day_of_week
     AND p.time_slot = ts.time_slot
    GROUP BY fc.horizon_day, fc.forecast_date, fc.day_of_week, fc.day_type
)
SELECT
    f.horizon_day,
    f.forecast_date,
    f.day_of_week,
    f.day_type,
    ROUND(f.pred_kwh, 3) AS predicted_kwh,
    ROUND(MAX(0.0, f.pred_kwh - 1.96 * s.daily_sd_kwh), 2) AS pi95_lower_kwh,
    ROUND(f.pred_kwh + 1.96 * s.daily_sd_kwh, 2) AS pi95_upper_kwh,
    ROUND((f.pred_kwh * fp.day_rate + fp.standing_charge) * (1.0 + fp.vat_rate), 2) AS predicted_bill_eur,
    ROUND(
        SUM((f.pred_kwh * fp.day_rate + fp.standing_charge) * (1.0 + fp.vat_rate))
        OVER (ORDER BY f.horizon_day),
        2
    ) AS cumulative_30d_bill_eur
FROM daily_forecast AS f
CROSS JOIN daily_sd_calc AS s
CROSS JOIN flat_plan AS fp
ORDER BY f.horizon_day;
