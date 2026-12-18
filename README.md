# Irish smart-meter energy analytics: Excel audit, forecast backtest, and tariff optimization

SQLite SQL, Python, audited Excel modeling, statistical anomaly detection, out-of-sample forecast validation, and Irish smart tariff optimization.

[Open the interactive dashboard (eriicmr.github.io/energia-smart-meter-analytics)](https://eriicmr.github.io/energia-smart-meter-analytics/) | [Download the audited Excel workbook](excel/Energia_Smart_Meter_Analytics_Fixed.xlsx)

This project starts from a real Irish residential Energia smart-meter export covering 33 complete days (June 24 to July 26, 2026; 1,584 half-hourly readings; 546.376 kWh). What began as a personal Excel bill tracker turned out to have four modeling and reconciliation bugs. I audited and rebuilt the workbook in Python and Excel, moved the meter log into SQLite for reproducible SQL analysis, ran a 7-day holdout backtest on the forecasting logic, and modeled Irish smart tariffs to see when switching actually saves money.

---

## Summary of findings

Once I reconciled all 1,584 intervals across Excel and SQL, four concrete issues and opportunities stood out.

| Area | Finding | Impact |
|---|---|---|
| Workbook cutoff bug | The raw tab held 33 days (546.38 kWh), but `Daily_Summary` stopped at July 24 (31 days, 509.08 kWh, €183.42). | Omitted July 25 and 26, hiding 37.30 kWh and €13.19 in actual spend while overlapping the forecast by two days. |
| Load concentration | 37.2% of total electricity use falls between 18:00 and 20:59 (203.1 kWh). Another 22.0% runs between 23:00 and 01:59 (120.1 kWh). | A large share of late-night load runs right before the cheaper 02:00 to 06:00 Boost window opens. |
| 7-day forecast backtest | Tested out-of-sample on July 20 to 26, the day-of-week x 30-min model had 18.54% daily MAPE (2.84 kWh MAE) but -0.01% cumulative 7-day error (€41.59 predicted vs. €41.60 actual). | Too noisy for single-day predictions when random spikes hit, yet accurate enough for weekly and monthly bill budgeting. |
| Irish smart tariff trap | Switching passively to a benchmark Smart Night-Boost plan raises the annualized bill by €24.29/yr (€2,198.91 vs. €2,174.62 Flat 24h). | Using appliance delay timers (60% of 23:00-02:00 plus 30% of 17:00-21:00 shifted into 02:00-06:00) flips that to €250.83/yr in savings (-11.5%). |

### Recommended actions

1. Keep the audited Excel cutoff dynamic. Pointing `Forecast` to `MAX(Daily_Summary!A2:A34) + 1` instead of a hardcoded date prevents silent overlaps whenever new smart-meter rows get pasted into `MAIN`.
2. Delay existing late-night appliances before switching plans. Because 22.0% of household electricity already runs between 23:00 and 01:59, setting a two-to-three-hour delay timer on dishwashers, laundry machines, or immersion heaters captures the 02:00 to 06:00 Boost rate with minimal routine change.
3. Do not sign up for Smart Night-Boost without timer discipline. Higher day rates (€0.31/kWh vs. €0.28 flat) and higher standing charges (€0.92/day vs. €0.83) cost an extra €24/yr if consumption habits stay unchanged. If the household won't use timers, standard Smart Day/Night/Peak still saves €35.30/yr passively.
4. Re-run the model on winter meter data before locking a 12-month contract. This dataset covers 33 Irish summer days, so it doesn't include winter space-heating loads.

---

## 1. Workbook audit, daily anomalies, and 30-day forecast

![Daily electricity usage, statistical anomalies, and 30-day forward forecast](outputs/charts/01_daily_usage_anomalies_and_forecast.png)

[`sql/01_daily_usage_and_anomalies.sql`](sql/01_daily_usage_and_anomalies.sql) reconciles all 33 complete days at Energia's actual flat-plan inputs (€0.28/kWh unit rate, €0.83/day standing charge, 9% Irish electricity VAT). Total usage is 546.376 kWh and the reconciled 33-day bill is €196.61 (€5.96/day average, 16.56 kWh/day mean, 2.18 kWh sample standard deviation).

Using a two-sided ±1.96σ threshold (20.83 kWh upper bound, 12.28 kWh lower bound), two back-to-back days fall outside normal range:

| Date | Day | Usage (kWh) | Daily bill | Z-score | Flag |
|---|---|---:|---:|---:|---|
| 2026-07-22 | Wednesday | 21.083 | €7.34 | +2.08σ | High Spike |
| 2026-07-23 | Thursday | 11.666 | €4.47 | -2.24σ | Low Dip |
| 2026-07-25 | Saturday | 19.495 | €6.85 | +1.35σ | Recovered (omitted in v1) |
| 2026-07-26 | Sunday | 17.803 | €6.34 | +0.57σ | Recovered (omitted in v1) |

In the original tracking file, `Dashboard!A5` summed the raw `MAIN` tab (546.38 kWh) while `Dashboard!C5` summed `Daily_Summary!G2:G32` (€183.42). That left July 25 and 26 out of daily billing and created a 2-day overlap with `Forecast`. On top of that, `Dashboard!L5` summed `Forecast!B1:B1440` (including the row-1 header and dropping the 1,440th interval), `Forecast` contained a typo (`Acutal_Daily_Bill`) plus trailing non-breaking spaces in column headers, and the savings cell only tested shifting 20% of 17:00-19:00.

[`excel/Energia_Smart_Meter_Analytics_Fixed.xlsx`](excel/Energia_Smart_Meter_Analytics_Fixed.xlsx) corrects all four defects across eight tabs (`Dashboard`, `Parameters`, `Daily_Summary`, `Hourly_Profile`, `Forecast`, `Forecast_Backtest`, `Tariff_Optimizer`, and `MAIN`) and verifies cleanly with zero formula errors in LibreOffice Calc. [`sql/05_30day_forward_bill_forecast.sql`](sql/05_30day_forward_bill_forecast.sql) projects the next 30 calendar days (July 27 to August 25) at 493.07 kWh and €177.62 on the flat plan.

---

## 2. 24x7 load profile and Irish CRU tariff bands

![24x7 household electricity load profile and controllable tariff windows](outputs/charts/02_hourly_weekday_heatmap.png)

[`sql/02_hourly_load_and_tariff_bands.sql`](sql/02_hourly_load_and_tariff_bands.sql) aggregates half-hourly consumption by hour of day and day type, mapping every slot to Ireland's Commission for Regulation of Utilities (CRU) smart-meter windows:

| CRU tariff window | Hours per day | 33-day kWh | Share of total | Operational note |
|---|---:|---:|---:|---|
| Day (08:00-17:00 & 19:00-23:00) | 13 h | 299.73 | 54.9% | Includes heavy 19:00-20:59 evening dinner and appliance load |
| Night (23:00-02:00 & 06:00-08:00) | 5 h | 128.32 | 23.5% | 120.05 kWh (22.0% of all usage) falls in 23:00-01:59 alone |
| Peak (17:00-19:00) | 2 h | 90.60 | 16.6% | Twice the hourly average; hour 18 averages 1.073 kWh/30m |
| Deep Night / Boost (02:00-06:00) | 4 h | 27.73 | 5.1% | Flat overnight standby baseload (~0.091 kWh/30m, 0.18 kW) |

Two timing patterns drive the tariff optimization math. First, actual household evening demand doesn't end at 19:00 when CRU's Peak band closes. Usage stays high across 18:00 to 20:59 (37.2% of total electricity, peaking Sunday at 19:00 with 1.392 kWh/30m, and hitting a single-slot max of 2.050 kWh on July 2 at 20:30). Second, the household already runs heavy loads between 23:00 and 01:59 while the 02:00 to 06:00 Boost window stays nearly empty.

---

## 3. Seven-day out-of-sample forecast backtest

![7-day out-of-sample forecast backtest](outputs/charts/03_backtest_actual_vs_predicted.png)

I didn't take the Excel `AVERAGEIFS` forecast at face value. [`sql/03_holdout_forecast_backtest.sql`](sql/03_holdout_forecast_backtest.sql) holds out the final full week (July 20 to July 26; 336 intervals) and trains strictly on the first 26 days (June 24 to July 19; 1,248 intervals) with zero leakage.

| Model | Actual 7d kWh | Predicted 7d kWh | 7d total error | Daily MAE | Daily RMSE | Daily MAPE | Actual 7d bill | Predicted 7d bill |
|---|---:|---:|---:|---:|---:|---:|---:|---:|
| DOW x 30-Min Seasonal Average (Excel model) | 115.54 | 115.53 | -0.01% | 2.84 kWh | 3.31 kWh | 18.54% | €41.60 | €41.59 |
| Flat 26-Day Mean Baseline | 115.54 | 115.99 | +0.39% | 2.84 kWh | 3.20 kWh | 18.65% | €41.60 | €41.73 |
| Seasonal Naive (Prior Week Lag-7) | 115.54 | 118.83 | +2.85% | 3.19 kWh | 3.74 kWh | 21.38% | €41.60 | €42.60 |

The backtest explains why daily accuracy and billing accuracy diverge. Both statistical anomalies (July 22 at 21.08 kWh and July 23 at 11.67 kWh) happened inside the holdout week, so daily MAPE stayed near 18.5% across all models. Over a full 7-day cycle, those opposite-sign spikes offset each other. The day-of-week model landed within €0.01 of the actual weekly bill (€41.59 vs. €41.60) and beat the prior-week lag-7 naive baseline (+2.85% error, 21.38% MAPE).

---

## 4. Irish smart tariff and timer-shift optimization

![Irish smart tariff optimization comparing passive switching against timer shifting](outputs/charts/04_irish_tariff_optimization.png)

[`sql/04_tariff_and_load_shift_optimization.sql`](sql/04_tariff_and_load_shift_optimization.sql) scores all 1,584 half-hourly intervals directly against the household's actual flat plan and two benchmark Irish residential smart tariffs (all rates excl. 9% VAT):

- Flat 24h (actual household rates): €0.28/kWh flat, €0.83/day standing charge.
- Smart Day/Night/Peak (benchmark): €0.30 Day, €0.37 Peak (17:00-19:00), €0.16 Night (23:00-08:00), €0.88/day standing.
- Smart Night-Boost (benchmark): €0.31 Day, €0.37 Peak (17:00-19:00), €0.18 Night, €0.09 Boost (02:00-06:00), €0.92/day standing.

| Tariff scenario | 33-day bill (incl. VAT) | 30-day bill | Annualized bill | Savings vs. Flat 24h | Savings % |
|---|---:|---:|---:|---:|---:|
| Smart Night-Boost (No Behavior Change) | €198.81 | €180.73 | €2,198.91 | -€24.29 | -1.1% |
| Flat 24h (Current Plan) | €196.61 | €178.74 | €2,174.62 | €0.00 | 0.0% |
| Smart Day/Night/Peak (No Behavior Change) | €193.42 | €175.83 | €2,139.32 | +€35.30 | +1.6% |
| Smart Day/Night/Peak (30% Evening Shift) | €181.14 | €164.68 | €2,003.55 | +€171.06 | +7.9% |
| Smart Night-Boost (Timer Shift: 60% Late + 30% Eve) | €173.93 | €158.12 | €1,923.79 | +€250.83 | +11.5% |

Passive smart-tariff switching isn't an automatic win. On Smart Night-Boost, the 5.1% share currently sitting in 02:00-06:00 is too small to offset the higher Day rate (€0.31) and higher standing fee (€0.92), so the household loses €24.29/yr if habits don't change. Once 60% of the existing 23:00-01:59 load and 30% of the 17:00-20:59 load shift into the 02:00-06:00 Boost window via appliance timers, the Boost share rises from 5.1% to 30.5% and annual spend drops by €250.83/yr. You can test custom shift percentages and unit rates in Tab 3 of the [interactive dashboard](https://eriicmr.github.io/energia-smart-meter-analytics/).

---

## Methodology, assumptions, and limitations

1. Seasonality scope. The underlying meter export spans 33 Irish summer days (June 24 to July 26). Annualized bills scale the 33-day summer baseline by `365 / 33` for cross-plan comparison and don't reflect higher winter lighting or electric heating demand.
2. Benchmark smart-tariff rates. Flat 24h inputs (€0.28/kWh, €0.83/day, 9% VAT) come straight from the household's billing parameters. Smart Day/Night/Peak and Smart Night-Boost use representative Irish residential smart-tariff rates instead of a locked supplier quote; all inputs are editable in both `Parameters` (Excel) and Tab 3 of the web dashboard.
3. Sample standard deviation. Daily anomaly thresholds use the sample standard deviation (`N - 1 = 32` denominator) in both SQLite SQL and Excel `STDEV` so z-scores match across tools.

---

## Repository structure

```text
energia-smart-meter-analytics/
├── data/
│   ├── smart_meter_half_hourly.csv           # 1,584 clean half-hourly readings (33 days)
│   └── energia_smart_meter.db                # Normalized SQLite database
├── excel/
│   └── Energia_Smart_Meter_Analytics_Fixed.xlsx  # Audited 8-sheet Excel workbook
├── sql/
│   ├── 01_daily_usage_and_anomalies.sql
│   ├── 02_hourly_load_and_tariff_bands.sql
│   ├── 03_holdout_forecast_backtest.sql
│   ├── 04_tariff_and_load_shift_optimization.sql
│   └── 05_30day_forward_bill_forecast.sql
├── scripts/
│   ├── 01_build_db_and_fix_excel.py
│   ├── 02_run_sql_and_charts.py
│   └── 03_export_dashboard_data.py
├── outputs/
│   ├── sql_results/                          # 5 verified CSV outputs from SQLite
│   └── charts/                               # 4 static 220-DPI PNG charts
└── docs/                                     # Live 3-tab GitHub Pages dashboard
```

---

## Reproducing the pipeline

```bash
pip install -r requirements.txt
python3 scripts/01_build_db_and_fix_excel.py
python3 scripts/02_run_sql_and_charts.py
python3 scripts/03_export_dashboard_data.py
```

Running the three scripts rebuilds `data/energia_smart_meter.db`, regenerates the audited Excel workbook, executes all five SQL scripts into `outputs/sql_results/`, renders all four charts, and refreshes `docs/data.js`.

---

## Contact

Eric Moraes | [LinkedIn](https://www.linkedin.com/in/eric--moraes/) | ericmoraes66@gmail.com
