-- 02_hourly_load_and_tariff_bands.sql
-- Profiles average half-hourly consumption (kWh per 30-min interval) by hour
-- of day across weekdays vs weekends, maps each hour to Irish CRU smart-meter
-- tariff bands, and computes each hour's share of total 33-day electricity use.

WITH grand_total AS (
    SELECT SUM(kwh) AS total_33d_kwh
    FROM meter_readings
)
SELECT
    m.hour_number,
    PRINTF('%02d:00-%02d:59', m.hour_number, m.hour_number) AS hour_window,
    m.cru_band,
    ROUND(AVG(CASE WHEN m.day_type = 'Weekday' THEN m.kwh END), 4) AS weekday_avg_kwh_30m,
    ROUND(AVG(CASE WHEN m.day_type = 'Weekend' THEN m.kwh END), 4) AS weekend_avg_kwh_30m,
    ROUND(AVG(m.kwh), 4) AS all_days_avg_kwh_30m,
    ROUND(AVG(m.kwh) * 2.0, 4) AS avg_load_kw,
    ROUND(SUM(m.kwh), 3) AS total_33d_kwh,
    ROUND(100.0 * SUM(m.kwh) / g.total_33d_kwh, 2) AS share_of_total_pct,
    CASE
        WHEN m.hour_number BETWEEN 18 AND 20 THEN 'Evening Peak Block (18:00-20:59)'
        WHEN m.hour_number IN (23, 0, 1) THEN 'Late-Night Shiftable Block (23:00-01:59)'
        WHEN m.hour_number BETWEEN 2 AND 7 THEN 'Overnight Standby / Boost (02:00-07:59)'
        ELSE 'Daytime & Shoulder'
    END AS load_segment
FROM meter_readings AS m
CROSS JOIN grand_total AS g
GROUP BY m.hour_number, m.cru_band, g.total_33d_kwh
ORDER BY m.hour_number;
