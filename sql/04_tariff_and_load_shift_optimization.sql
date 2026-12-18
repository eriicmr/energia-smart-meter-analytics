-- 04_tariff_and_load_shift_optimization.sql
-- Evaluates 5 Irish electricity tariff and appliance timer-shift scenarios
-- directly on the 1,584 half-hourly readings (33 days), comparing actual Flat
-- 24h billing against benchmark Smart Day/Night/Peak and Smart Night-Boost
-- plans before and after load shifting. All totals include 9% Irish VAT.

WITH period_meta AS (
    SELECT
        COUNT(DISTINCT reading_date) AS n_days,
        SUM(kwh) AS total_kwh
    FROM meter_readings
),
scenario_config AS (
    SELECT 1 AS sort_order, 'flat_24h' AS plan_id,
           'Flat 24h (Current Plan)' AS scenario_name,
           0.00 AS evening_shift_pct, 0.00 AS latenight_shift_pct
    UNION ALL
    SELECT 2, 'smart_tou',
           'Smart Day/Night/Peak (No Behavior Change)',
           0.00, 0.00
    UNION ALL
    SELECT 3, 'smart_tou',
           'Smart Day/Night/Peak (30% Evening Shift)',
           0.30, 0.00
    UNION ALL
    SELECT 4, 'smart_night_boost',
           'Smart Night-Boost (No Behavior Change)',
           0.00, 0.00
    UNION ALL
    SELECT 5, 'smart_night_boost',
           'Smart Night-Boost (Timer Shift: 60% Late-Night + 30% Evening)',
           0.30, 0.60
),
scored_intervals AS (
    SELECT
        sc.sort_order,
        sc.scenario_name,
        sc.plan_id,
        tp.standing_charge,
        tp.vat_rate,
        m.kwh,
        CASE
            WHEN m.hour_number IN (17, 18) THEN
                m.kwh * (1.0 - sc.evening_shift_pct) * tp.peak_rate
                + m.kwh * sc.evening_shift_pct * tp.boost_rate
            WHEN m.hour_number IN (19, 20) THEN
                m.kwh * (1.0 - sc.evening_shift_pct) * tp.day_rate
                + m.kwh * sc.evening_shift_pct * tp.boost_rate
            WHEN m.hour_number IN (23, 0, 1) THEN
                m.kwh * (1.0 - sc.latenight_shift_pct) * tp.night_rate
                + m.kwh * sc.latenight_shift_pct * tp.boost_rate
            WHEN m.hour_number BETWEEN 2 AND 5 THEN
                m.kwh * tp.boost_rate
            WHEN m.hour_number IN (6, 7) THEN
                m.kwh * tp.night_rate
            ELSE
                m.kwh * tp.day_rate
        END AS interval_energy_cost_excl_vat
    FROM scenario_config AS sc
    JOIN tariff_plans AS tp ON sc.plan_id = tp.plan_id
    CROSS JOIN meter_readings AS m
),
scenario_totals AS (
    SELECT
        s.sort_order,
        s.scenario_name,
        s.plan_id,
        ROUND(SUM(s.interval_energy_cost_excl_vat), 2) AS energy_33d_excl_vat,
        ROUND(pm.n_days * s.standing_charge, 2) AS standing_33d_excl_vat,
        ROUND((SUM(s.interval_energy_cost_excl_vat) + pm.n_days * s.standing_charge) * (1.0 + s.vat_rate), 2) AS total_33d_incl_vat,
        ((SUM(s.interval_energy_cost_excl_vat) + pm.n_days * s.standing_charge) * (1.0 + s.vat_rate)) / pm.n_days * 30.0 AS bill_30d_raw,
        ((SUM(s.interval_energy_cost_excl_vat) + pm.n_days * s.standing_charge) * (1.0 + s.vat_rate)) / pm.n_days * 365.0 AS bill_annual_raw
    FROM scored_intervals AS s
    CROSS JOIN period_meta AS pm
    GROUP BY s.sort_order, s.scenario_name, s.plan_id, pm.n_days, s.standing_charge, s.vat_rate
),
flat_baseline AS (
    SELECT bill_annual_raw AS flat_annual_eur
    FROM scenario_totals
    WHERE plan_id = 'flat_24h'
)
SELECT
    t.scenario_name,
    t.energy_33d_excl_vat,
    t.standing_33d_excl_vat,
    t.total_33d_incl_vat,
    ROUND(t.bill_30d_raw, 2) AS normalized_30d_bill_eur,
    ROUND(t.bill_annual_raw, 2) AS annualized_bill_eur,
    ROUND(b.flat_annual_eur - t.bill_annual_raw, 2) AS annual_savings_vs_flat_eur,
    ROUND(100.0 * (b.flat_annual_eur - t.bill_annual_raw) / b.flat_annual_eur, 2) AS annual_savings_pct
FROM scenario_totals AS t
CROSS JOIN flat_baseline AS b
ORDER BY t.sort_order;
