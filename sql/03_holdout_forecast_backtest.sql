-- 03_holdout_forecast_backtest.sql
-- Strict 7-day out-of-sample holdout backtest.
-- Train window: 2026-06-24 to 2026-07-19 (26 complete days, 1,248 intervals)
-- Test window:  2026-07-20 to 2026-07-26 (7 complete days, 336 intervals)
-- Compares three distinct baseline models on daily MAE, RMSE, MAPE, and 7-day bill error.

WITH flat_plan AS (
    SELECT day_rate, standing_charge, vat_rate
    FROM tariff_plans
    WHERE plan_id = 'flat_24h'
),
train_dow_slot AS (
    SELECT day_of_week, time_slot, AVG(kwh) AS pred_kwh
    FROM meter_readings
    WHERE reading_date <= '2026-07-19'
    GROUP BY day_of_week, time_slot
),
train_lag7 AS (
    SELECT DATE(reading_date, '+7 days') AS target_date, SUM(kwh) AS pred_kwh
    FROM meter_readings
    WHERE reading_date BETWEEN '2026-07-13' AND '2026-07-19'
    GROUP BY reading_date
),
train_flat_daily AS (
    SELECT AVG(daily_kwh) AS pred_daily_kwh
    FROM (
        SELECT reading_date, SUM(kwh) AS daily_kwh
        FROM meter_readings
        WHERE reading_date <= '2026-07-19'
        GROUP BY reading_date
    )
),
test_actuals AS (
    SELECT reading_date, day_of_week, SUM(kwh) AS actual_kwh
    FROM meter_readings
    WHERE reading_date >= '2026-07-20'
    GROUP BY reading_date, day_of_week
),
dow_daily_preds AS (
    SELECT day_of_week, SUM(pred_kwh) AS pred_kwh
    FROM train_dow_slot
    GROUP BY day_of_week
),
model_daily_errors AS (
    SELECT
        'DOW x 30-Min Seasonal Average (Excel Model)' AS model_name,
        a.reading_date,
        a.actual_kwh,
        d.pred_kwh AS predicted_kwh
    FROM test_actuals AS a
    JOIN dow_daily_preds AS d ON a.day_of_week = d.day_of_week

    UNION ALL

    SELECT
        'Flat 26-Day Mean Baseline' AS model_name,
        a.reading_date,
        a.actual_kwh,
        f.pred_daily_kwh AS predicted_kwh
    FROM test_actuals AS a
    CROSS JOIN train_flat_daily AS f

    UNION ALL

    SELECT
        'Seasonal Naive (Prior Week Lag-7)' AS model_name,
        a.reading_date,
        a.actual_kwh,
        l.pred_kwh AS predicted_kwh
    FROM test_actuals AS a
    JOIN train_lag7 AS l ON a.reading_date = l.target_date
)
SELECT
    e.model_name,
    COUNT(*) AS holdout_days,
    ROUND(SUM(e.actual_kwh), 2) AS actual_7d_kwh,
    ROUND(SUM(e.predicted_kwh), 2) AS predicted_7d_kwh,
    ROUND(100.0 * (SUM(e.predicted_kwh) - SUM(e.actual_kwh)) / SUM(e.actual_kwh), 2) AS total_7d_error_pct,
    ROUND(AVG(ABS(e.predicted_kwh - e.actual_kwh)), 2) AS daily_mae_kwh,
    ROUND(SQRT(AVG((e.predicted_kwh - e.actual_kwh) * (e.predicted_kwh - e.actual_kwh))), 2) AS daily_rmse_kwh,
    ROUND(100.0 * AVG(ABS(e.predicted_kwh - e.actual_kwh) / e.actual_kwh), 2) AS daily_mape_pct,
    ROUND((SUM(e.actual_kwh) * p.day_rate + COUNT(*) * p.standing_charge) * (1.0 + p.vat_rate), 2) AS actual_7d_bill_eur,
    ROUND((SUM(e.predicted_kwh) * p.day_rate + COUNT(*) * p.standing_charge) * (1.0 + p.vat_rate), 2) AS predicted_7d_bill_eur,
    ROUND(
        ((SUM(e.predicted_kwh) - SUM(e.actual_kwh)) * p.day_rate) * (1.0 + p.vat_rate),
        2
    ) AS bill_7d_error_eur
FROM model_daily_errors AS e
CROSS JOIN flat_plan AS p
GROUP BY e.model_name, p.day_rate, p.standing_charge, p.vat_rate
ORDER BY ABS(total_7d_error_pct) ASC;
