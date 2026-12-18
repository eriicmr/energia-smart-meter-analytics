"""Run all SQL analysis scripts against SQLite and generate static PNG charts.

Executes every .sql file in sql/ against data/energia_smart_meter.db, saves
verified CSV outputs to outputs/sql_results/, and renders four 220-DPI PNG
charts in outputs/charts/ using a unified slate/navy/teal palette.
"""

from __future__ import annotations

import sqlite3
from pathlib import Path

import matplotlib
matplotlib.use("Agg")
import matplotlib.dates as mdates
import matplotlib.pyplot as plt
import matplotlib.patches as mpatches
import numpy as np
import pandas as pd

REPO_ROOT = Path(__file__).resolve().parent.parent
DB_PATH = REPO_ROOT / "data" / "energia_smart_meter.db"
SQL_DIR = REPO_ROOT / "sql"
CSV_OUT = REPO_ROOT / "outputs" / "sql_results"
CHART_OUT = REPO_ROOT / "outputs" / "charts"

# Design palette matching portfolio repositories
NAVY = "#0F2942"
BLUE = "#1D63B8"
TEAL = "#0D9488"
AMBER = "#D97706"
CORAL = "#DC2626"
SLATE_700 = "#334155"
SLATE_500 = "#64748B"
SLATE_200 = "#E2E8F0"
BG_WHITE = "#FFFFFF"

plt.rcParams.update(
    {
        "font.family": "DejaVu Sans",
        "axes.edgecolor": "#CBD5E1",
        "axes.linewidth": 0.8,
        "axes.facecolor": BG_WHITE,
        "figure.facecolor": BG_WHITE,
        "axes.grid": True,
        "grid.color": "#E2E8F0",
        "grid.linestyle": "-",
        "grid.linewidth": 0.6,
        "axes.axisbelow": True,
        "xtick.color": SLATE_700,
        "ytick.color": SLATE_700,
    }
)


def run_all_sql() -> dict[str, pd.DataFrame]:
    CSV_OUT.mkdir(parents=True, exist_ok=True)
    conn = sqlite3.connect(DB_PATH)
    results: dict[str, pd.DataFrame] = {}

    for sql_file in sorted(SQL_DIR.glob("*.sql")):
        query = sql_file.read_text(encoding="utf-8")
        df = pd.read_sql_query(query, conn)
        out_csv = CSV_OUT / f"{sql_file.stem}.csv"
        df.to_csv(out_csv, index=False)
        results[sql_file.stem] = df
        print(f"Executed {sql_file.name} -> {out_csv.name} ({len(df)} rows)")

    conn.close()
    return results


def chart_01_daily_anomalies_and_forecast(daily_df: pd.DataFrame, forecast_df: pd.DataFrame) -> None:
    d_act = daily_df.copy()
    d_act["dt"] = pd.to_datetime(d_act["reading_date"])
    d_fc = forecast_df.copy()
    d_fc["dt"] = pd.to_datetime(d_fc["forecast_date"])

    mean_kwh = float(d_act["period_mean_kwh"].iloc[0])
    sd_kwh = float(d_act["period_sd_kwh"].iloc[0])
    upper_ctrl = mean_kwh + 1.96 * sd_kwh
    lower_ctrl = mean_kwh - 1.96 * sd_kwh

    fig, ax = plt.subplots(figsize=(13.2, 5.6), dpi=220)

    # Shaded ±1.96σ control band across actual period
    ax.axhspan(lower_ctrl, upper_ctrl, color="#F1F5F9", alpha=0.85, zorder=1)
    ax.axhline(mean_kwh, color=SLATE_500, linestyle="--", linewidth=1.1, zorder=2)
    ax.axhline(upper_ctrl, color=CORAL, linestyle=":", linewidth=1.0, alpha=0.75, zorder=2)
    ax.axhline(lower_ctrl, color=BLUE, linestyle=":", linewidth=1.0, alpha=0.75, zorder=2)

    # Highlight Days 32-33 recovered from original workbook cutoff bug
    ax.axvspan(
        pd.Timestamp("2026-07-24 12:00"),
        pd.Timestamp("2026-07-26 12:00"),
        color="#FEF3C7",
        alpha=0.55,
        zorder=1,
    )

    # Actual series
    ax.plot(
        d_act["dt"],
        d_act["total_kwh"],
        color=NAVY,
        linewidth=2.3,
        marker="o",
        markersize=4.5,
        label="Actual Daily Usage (33 Days: 546.4 kWh | €196.61)",
        zorder=4,
    )

    # Connect last actual day to first forecast day cleanly
    fc_total_kwh = float(d_fc["predicted_kwh"].sum())
    fc_total_bill = float(d_fc["cumulative_30d_bill_eur"].iloc[-1])
    bridge_x = [d_act["dt"].iloc[-1]] + list(d_fc["dt"])
    bridge_y = [d_act["total_kwh"].iloc[-1]] + list(d_fc["predicted_kwh"])
    ax.plot(
        bridge_x,
        bridge_y,
        color=TEAL,
        linewidth=2.1,
        linestyle="--",
        label=f"30-Day DOW Forecast ({fc_total_kwh:.1f} kWh | €{fc_total_bill:.2f})",
        zorder=4,
    )
    ax.fill_between(
        d_fc["dt"],
        d_fc["pi95_lower_kwh"],
        d_fc["pi95_upper_kwh"],
        color=TEAL,
        alpha=0.14,
        label="95% Daily Prediction Interval (±1.96σ)",
        zorder=2,
    )

    # Cutoff divider
    cutoff_dt = d_act["dt"].iloc[-1]
    ax.axvline(cutoff_dt, color=SLATE_700, linestyle="-.", linewidth=1.1, alpha=0.7, zorder=3)

    # Highlight anomaly markers
    high_row = d_act[d_act["anomaly_status"] == "High Spike"].iloc[0]
    low_row = d_act[d_act["anomaly_status"] == "Low Dip"].iloc[0]
    ax.scatter([high_row["dt"]], [high_row["total_kwh"]], color=CORAL, s=85, zorder=6, edgecolor="white", linewidth=1.2)
    ax.scatter([low_row["dt"]], [low_row["total_kwh"]], color=BLUE, s=85, zorder=6, edgecolor="white", linewidth=1.2)

    # Clean, non-overlapping annotations
    ax.annotate(
        f"High Spike (Jul 22)\n{high_row['total_kwh']:.2f} kWh | €{high_row['total_daily_bill_eur']:.2f} (+{high_row['z_score']:.2f}σ)",
        xy=(high_row["dt"], high_row["total_kwh"]),
        xytext=(pd.Timestamp("2026-07-08"), 23.2),
        fontsize=8.8,
        fontweight="bold",
        color=CORAL,
        bbox=dict(boxstyle="round,pad=0.35", facecolor="#FEF2F2", edgecolor=CORAL, linewidth=0.9),
        arrowprops=dict(arrowstyle="->", color=CORAL, lw=1.2, connectionstyle="arc3,rad=-0.12"),
        zorder=7,
    )
    ax.annotate(
        f"Low Dip (Jul 23)\n{low_row['total_kwh']:.2f} kWh | €{low_row['total_daily_bill_eur']:.2f} ({low_row['z_score']:.2f}σ)",
        xy=(low_row["dt"], low_row["total_kwh"]),
        xytext=(pd.Timestamp("2026-07-04"), 8.6),
        fontsize=8.8,
        fontweight="bold",
        color=BLUE,
        bbox=dict(boxstyle="round,pad=0.35", facecolor="#EFF6FF", edgecolor=BLUE, linewidth=0.9),
        arrowprops=dict(arrowstyle="->", color=BLUE, lw=1.2, connectionstyle="arc3,rad=0.14"),
        zorder=7,
    )
    ax.annotate(
        "Recovered Days 32-33\n(+37.3 kWh / €13.19)",
        xy=(pd.Timestamp("2026-07-25 12:00"), 19.5),
        xytext=(pd.Timestamp("2026-07-28"), 23.0),
        fontsize=8.5,
        fontweight="bold",
        color="#92400E",
        bbox=dict(boxstyle="round,pad=0.35", facecolor="#FFFBEB", edgecolor=AMBER, linewidth=0.9),
        arrowprops=dict(arrowstyle="->", color=AMBER, lw=1.1, connectionstyle="arc3,rad=0.15"),
        zorder=7,
    )

    # Right-edge reference labels
    right_x = d_fc["dt"].iloc[-1] + pd.Timedelta(days=0.6)
    ax.text(right_x, upper_ctrl, f"+1.96σ\n{upper_ctrl:.1f}", fontsize=7.8, color=CORAL, va="center")
    ax.text(right_x, mean_kwh, f"Mean\n{mean_kwh:.2f}", fontsize=7.8, color=SLATE_700, va="center", fontweight="bold")
    ax.text(right_x, lower_ctrl, f"-1.96σ\n{lower_ctrl:.1f}", fontsize=7.8, color=BLUE, va="center")

    ax.set_ylim(7.2, 25.8)
    ax.set_xlim(d_act["dt"].iloc[0] - pd.Timedelta(days=1), d_fc["dt"].iloc[-1] + pd.Timedelta(days=4.5))
    ax.xaxis.set_major_locator(mdates.DayLocator(interval=7))
    ax.xaxis.set_major_formatter(mdates.DateFormatter("%d %b"))
    ax.set_ylabel("Daily Electricity Consumption (kWh)", fontsize=10.5, fontweight="bold", color=NAVY)
    ax.set_title(
        "Daily Electricity Usage, Statistical Anomalies (±1.96σ), and 30-Day Forward Forecast",
        fontsize=13,
        fontweight="bold",
        color=NAVY,
        loc="left",
        pad=24,
    )
    ax.text(
        0.0,
        1.025,
        "Energia smart meter (Jun 24 – Jul 26 actuals reconciled to 546.4 kWh / €196.61) + dynamic 30-day DOW forecast (Jul 27 – Aug 25)",
        transform=ax.transAxes,
        fontsize=9.2,
        color=SLATE_500,
    )
    ax.spines["top"].set_visible(False)
    ax.spines["right"].set_visible(False)
    ax.legend(loc="lower right", frameon=True, facecolor="white", edgecolor=SLATE_200, fontsize=8.8)

    fig.tight_layout()
    fig.savefig(CHART_OUT / "01_daily_usage_anomalies_and_forecast.png", dpi=220)
    plt.close(fig)


def chart_02_hourly_weekday_heatmap(hourly_df: pd.DataFrame) -> None:
    conn = sqlite3.connect(DB_PATH)
    raw = pd.read_sql_query(
        """
        SELECT dow_num, day_of_week, hour_number, AVG(kwh) AS mean_kwh
        FROM meter_readings
        GROUP BY dow_num, day_of_week, hour_number
        """,
        conn,
    )
    conn.close()

    days = ["Monday", "Tuesday", "Wednesday", "Thursday", "Friday", "Saturday", "Sunday"]
    pivot = raw.pivot(index="day_of_week", columns="hour_number", values="mean_kwh").reindex(days)

    fig, (ax_hm, ax_line) = plt.subplots(
        2, 1, figsize=(13.2, 7.8), dpi=220, gridspec_kw={"height_ratios": [1.35, 1.0], "hspace": 0.32}
    )

    im = ax_hm.imshow(pivot.values, aspect="auto", cmap="YlGnBu", vmin=0.04, vmax=1.40)
    ax_hm.set_yticks(range(7))
    ax_hm.set_yticklabels([d[:3] for d in days], fontsize=9.5, fontweight="bold", color=NAVY)
    ax_hm.set_xticks(range(24))
    ax_hm.set_xticklabels([f"{h:02d}" for h in range(24)], fontsize=8.8)
    ax_hm.grid(False)

    # Annotate key cells cleanly (values >= 0.70 or boost hours)
    for r_i in range(7):
        for c_i in range(24):
            val = pivot.values[r_i, c_i]
            if val >= 0.85:
                ax_hm.text(c_i, r_i, f"{val:.2f}", ha="center", va="center", color="white", fontsize=7.2, fontweight="bold")

    # Highlight tariff/shift blocks on heatmap
    rect_boost = mpatches.Rectangle((1.5, -0.5), 4, 7, fill=False, edgecolor=TEAL, linewidth=2.2, linestyle="--")
    rect_eve = mpatches.Rectangle((17.5, -0.5), 3, 7, fill=False, edgecolor=CORAL, linewidth=2.2)
    rect_late = mpatches.Rectangle((22.5, -0.5), 1, 7, fill=False, edgecolor=AMBER, linewidth=2.0)
    rect_late2 = mpatches.Rectangle((-0.5, -0.5), 2, 7, fill=False, edgecolor=AMBER, linewidth=2.0)
    for rect in (rect_boost, rect_eve, rect_late, rect_late2):
        ax_hm.add_patch(rect)

    cbar = fig.colorbar(im, ax=ax_hm, fraction=0.024, pad=0.015)
    cbar.set_label("Mean kWh / 30-Min Slot", fontsize=8.8, color=NAVY)
    cbar.ax.tick_params(labelsize=8)

    ax_hm.set_title(
        "24x7 Household Electricity Load Profile and Controllable Tariff Windows",
        fontsize=13,
        fontweight="bold",
        color=NAVY,
        loc="left",
        pad=26,
    )
    ax_hm.text(
        0.0,
        1.055,
        "37.2% of all usage concentrates in 18:00-20:59 (red box), while 22.0% runs at 23:00-01:59 (amber) right before the 02:00-06:00 Boost window (teal)",
        transform=ax_hm.transAxes,
        fontsize=9.1,
        color=SLATE_500,
    )

    # Bottom panel: Weekday vs Weekend hourly load curve with tariff band shading
    hours = hourly_df["hour_number"].values
    ax_line.axvspan(1.5, 5.5, color="#CCFBF1", alpha=0.65, label="Deep Night Boost 02-06 (5.1% share)")
    ax_line.axvspan(16.5, 18.5, color="#FEE2E2", alpha=0.65, label="CRU Peak 17-19 (16.6% share)")
    ax_line.axvspan(22.5, 23.5, color="#FEF3C7", alpha=0.65, label="Late-Night Shiftable 23-02 (22.0% share)")
    ax_line.axvspan(-0.5, 1.5, color="#FEF3C7", alpha=0.65)

    ax_line.plot(
        hours,
        hourly_df["weekday_avg_kwh_30m"],
        color=NAVY,
        linewidth=2.3,
        marker="o",
        markersize=4,
        label="Weekday Mean (kWh / 30m)",
    )
    ax_line.plot(
        hours,
        hourly_df["weekend_avg_kwh_30m"],
        color=TEAL,
        linewidth=2.2,
        linestyle="--",
        marker="s",
        markersize=4,
        label="Weekend Mean (kWh / 30m)",
    )
    ax_line.annotate(
        "Evening peak: 1.07 kWh/30m\n(Sun 19:00 peaks at 1.39)",
        xy=(18, float(hourly_df.loc[hourly_df["hour_number"] == 18, "all_days_avg_kwh_30m"].iloc[0])),
        xytext=(10.2, 1.08),
        fontsize=8.5,
        fontweight="bold",
        color=CORAL,
        bbox=dict(boxstyle="round,pad=0.3", facecolor="white", edgecolor=CORAL, lw=0.8),
        arrowprops=dict(arrowstyle="->", color=CORAL, lw=1.1),
    )
    ax_line.annotate(
        "Standby baseload:\n0.091 kWh/30m (0.18 kW)",
        xy=(4, 0.08),
        xytext=(5.5, 0.52),
        fontsize=8.4,
        fontweight="bold",
        color="#0F766E",
        bbox=dict(boxstyle="round,pad=0.3", facecolor="white", edgecolor=TEAL, lw=0.8),
        arrowprops=dict(arrowstyle="->", color=TEAL, lw=1.1),
    )

    ax_line.set_xlim(-0.5, 23.5)
    ax_line.set_ylim(0, 1.32)
    ax_line.set_xticks(range(24))
    ax_line.set_xticklabels([f"{h:02d}:00" for h in range(24)], rotation=45, ha="right", fontsize=8.2)
    ax_line.set_ylabel("Mean kWh / 30-Min", fontsize=9.8, fontweight="bold", color=NAVY)
    ax_line.spines["top"].set_visible(False)
    ax_line.spines["right"].set_visible(False)
    ax_line.legend(loc="upper left", ncol=2, frameon=True, facecolor="white", edgecolor=SLATE_200, fontsize=8.0)

    fig.subplots_adjust(left=0.06, right=0.96, top=0.91, bottom=0.09)
    fig.savefig(CHART_OUT / "02_hourly_weekday_heatmap.png", dpi=220)
    plt.close(fig)


def chart_03_backtest_validation(backtest_summary: pd.DataFrame) -> None:
    conn = sqlite3.connect(DB_PATH)
    daily_bt = pd.read_sql_query(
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
            SUBSTR(t.day_of_week, 1, 3) || '\n' || SUBSTR(t.reading_date, 6) AS lbl,
            ROUND(t.actual_kwh, 2) AS actual_kwh,
            ROUND(d.pred_kwh, 2) AS pred_kwh,
            ROUND((t.actual_kwh * 0.28 + 0.83) * 1.09, 2) AS actual_bill,
            ROUND((d.pred_kwh * 0.28 + 0.83) * 1.09, 2) AS pred_bill
        FROM test_act AS t
        JOIN train_dow AS d ON t.day_of_week = d.day_of_week
        ORDER BY t.reading_date
        """,
        conn,
    )
    conn.close()

    daily_bt["cum_actual"] = daily_bt["actual_bill"].cumsum()
    daily_bt["cum_pred"] = daily_bt["pred_bill"].cumsum()
    dow_row = backtest_summary[backtest_summary["model_name"].str.startswith("DOW")].iloc[0]

    fig, (ax1, ax2) = plt.subplots(1, 2, figsize=(13.2, 5.2), dpi=220, gridspec_kw={"width_ratios": [1.25, 1.0]})

    x = np.arange(len(daily_bt))
    w = 0.36
    b1 = ax1.bar(x - w / 2, daily_bt["actual_kwh"], width=w, color=NAVY, label="Actual Holdout kWh")
    b2 = ax1.bar(x + w / 2, daily_bt["pred_kwh"], width=w, color=TEAL, alpha=0.88, label="DOW x 30m Predicted kWh")

    for rect in b1:
        h = rect.get_height()
        ax1.text(rect.get_x() + rect.get_width() / 2, h + 0.35, f"{h:.1f}", ha="center", va="bottom", fontsize=7.8, color=NAVY, fontweight="bold")
    for rect in b2:
        h = rect.get_height()
        ax1.text(rect.get_x() + rect.get_width() / 2, h + 0.35, f"{h:.1f}", ha="center", va="bottom", fontsize=7.8, color=TEAL)

    ax1.annotate(
        "Anomalies drive daily error\n(Jul 22 +2.08σ, Jul 23 -2.24σ)",
        xy=(1.82, 22.15),
        xytext=(0.1, 24.4),
        fontsize=8.3,
        fontweight="bold",
        color=CORAL,
        bbox=dict(boxstyle="round,pad=0.3", facecolor="#FEF2F2", edgecolor=CORAL, lw=0.8),
        arrowprops=dict(arrowstyle="->", color=CORAL, lw=1.0),
    )

    ax1.set_xticks(x)
    ax1.set_xticklabels(daily_bt["lbl"], fontsize=8.6)
    ax1.set_ylim(0, 27.6)
    ax1.set_ylabel("Daily Consumption (kWh)", fontsize=10, fontweight="bold", color=NAVY)
    ax1.set_title("Daily Holdout Accuracy (MAE 2.84 kWh | MAPE 18.5%)", fontsize=11, fontweight="bold", color=NAVY, loc="left", pad=10)
    ax1.spines["top"].set_visible(False)
    ax1.spines["right"].set_visible(False)
    ax1.legend(loc="upper right", frameon=True, facecolor="white", edgecolor=SLATE_200, fontsize=8.3)

    # Right panel: Cumulative 7-day bill convergence
    ax2.plot(x, daily_bt["cum_actual"], color=NAVY, linewidth=2.5, marker="o", markersize=5.5, label=f"Actual 7-Day Bill (€{dow_row['actual_7d_bill_eur']:.2f})")
    ax2.plot(x, daily_bt["cum_pred"], color=TEAL, linewidth=2.3, linestyle="--", marker="s", markersize=5, label=f"Predicted 7-Day Bill (€{dow_row['predicted_7d_bill_eur']:.2f})")
    ax2.fill_between(x, daily_bt["cum_actual"], daily_bt["cum_pred"], color=TEAL, alpha=0.14)

    end_act = float(daily_bt["cum_actual"].iloc[-1])
    bill_diff = abs(float(dow_row["bill_7d_error_eur"]))
    ax2.annotate(
        f"7-Day Cumulative Error:\n{dow_row['total_7d_error_pct']:+.2f}% (€{bill_diff:.2f} diff)",
        xy=(6, end_act),
        xytext=(1.55, 36.2),
        fontsize=9.0,
        fontweight="bold",
        color="#0F766E",
        bbox=dict(boxstyle="round,pad=0.4", facecolor="#F0FDFA", edgecolor=TEAL, lw=1.0),
        arrowprops=dict(arrowstyle="->", color=TEAL, lw=1.2, connectionstyle="arc3,rad=-0.12"),
    )

    ax2.set_xticks(x)
    ax2.set_xticklabels(daily_bt["lbl"], fontsize=8.6)
    ax2.set_ylim(0, 48.5)
    ax2.set_ylabel("Cumulative 7-Day Bill (€ Incl. VAT)", fontsize=10, fontweight="bold", color=NAVY)
    ax2.set_title("Cumulative Billing Accuracy Over Full Week", fontsize=11, fontweight="bold", color=NAVY, loc="left", pad=10)
    ax2.spines["top"].set_visible(False)
    ax2.spines["right"].set_visible(False)
    ax2.legend(loc="upper left", frameon=True, facecolor="white", edgecolor=SLATE_200, fontsize=8.4)

    fig.suptitle(
        "7-Day Out-of-Sample Forecast Backtest (Trained on Jun 24 – Jul 19 | Tested on Jul 20 – Jul 26)",
        fontsize=12.8,
        fontweight="bold",
        color=NAVY,
        x=0.045,
        ha="left",
        y=0.98,
    )
    fig.tight_layout(rect=[0, 0, 1, 0.93])
    fig.savefig(CHART_OUT / "03_backtest_actual_vs_predicted.png", dpi=220)
    plt.close(fig)


def chart_04_tariff_optimization(tariff_df: pd.DataFrame) -> None:
    df_plot = tariff_df.sort_values("annualized_bill_eur", ascending=True).reset_index(drop=True)
    flat_annual = float(tariff_df.loc[tariff_df["scenario_name"].str.startswith("Flat"), "annualized_bill_eur"].iloc[0])

    short_labels = {
        "Smart Night-Boost (Timer Shift: 60% Late-Night + 30% Evening)": "Smart Night-Boost\n(Timer Shift: 60% Late + 30% Eve)",
        "Smart Day/Night/Peak (30% Evening Shift)": "Smart Day/Night/Peak\n(30% Evening Shift)",
        "Smart Day/Night/Peak (No Behavior Change)": "Smart Day/Night/Peak\n(No Behavior Change)",
        "Flat 24h (Current Plan)": "Flat 24h\n(Current Household Plan)",
        "Smart Night-Boost (No Behavior Change)": "Smart Night-Boost\n(No Behavior Change)",
    }
    colors = []
    for name in df_plot["scenario_name"]:
        if "Timer Shift" in name:
            colors.append(TEAL)
        elif "30% Evening" in name:
            colors.append(BLUE)
        elif "Night-Boost (No" in name:
            colors.append(CORAL)
        elif name.startswith("Flat"):
            colors.append(NAVY)
        else:
            colors.append("#64748B")

    fig, ax = plt.subplots(figsize=(12.6, 5.4), dpi=220)
    y = np.arange(len(df_plot))
    bars = ax.barh(y, df_plot["annualized_bill_eur"], height=0.58, color=colors, edgecolor="none", zorder=3)

    ax.axvline(flat_annual, color=NAVY, linestyle="--", linewidth=1.3, alpha=0.75, zorder=2)
    ax.text(flat_annual + 10, 4.44, f"Current Flat Baseline: €{flat_annual:,.0f}/yr", fontsize=8.6, fontweight="bold", color=NAVY, zorder=5)

    for idx, bar in enumerate(bars):
        row = df_plot.iloc[idx]
        ann = float(row["annualized_bill_eur"])
        sav = float(row["annual_savings_vs_flat_eur"])
        pct = float(row["annual_savings_pct"])
        if abs(sav) < 0.01:
            tag = f"€{ann:,.2f}/yr  (Baseline)"
            txt_color = NAVY
        elif sav > 0:
            tag = f"€{ann:,.2f}/yr  (Saves €{sav:,.0f}/yr | -{pct:.1f}%)"
            txt_color = "#0F766E" if sav > 200 else BLUE
        else:
            tag = f"€{ann:,.2f}/yr  (+€{abs(sav):,.0f}/yr higher)"
            txt_color = CORAL
        ax.text(
            ann + 16,
            bar.get_y() + bar.get_height() / 2,
            tag,
            va="center",
            ha="left",
            fontsize=9.1,
            fontweight="bold",
            color=txt_color,
            bbox=dict(boxstyle="round,pad=0.18", facecolor="white", edgecolor="none", alpha=0.92),
            zorder=6,
        )

    ax.set_yticks(y)
    ax.set_yticklabels([short_labels[n] for n in df_plot["scenario_name"]], fontsize=9.3, fontweight="bold", color=NAVY)
    ax.set_xlim(1500, 2720)
    ax.set_ylim(-0.6, 4.75)
    ax.set_xlabel("Annualized Electricity Bill (€ Incl. 9% VAT, Extrapolated from 33-Day Summer Sample)", fontsize=9.8, fontweight="bold", color=NAVY)
    ax.set_title(
        "Irish Smart Tariff Optimization: Passive Switching vs Appliance Timer Shifting",
        fontsize=13,
        fontweight="bold",
        color=NAVY,
        loc="left",
        pad=24,
    )
    ax.text(
        0.0,
        1.03,
        "Switching to Night-Boost passively costs €24/yr MORE due to higher Day & Standing rates; delaying existing late-night loads saves €251/yr",
        transform=ax.transAxes,
        fontsize=9.1,
        color=SLATE_500,
    )
    ax.spines["top"].set_visible(False)
    ax.spines["right"].set_visible(False)
    ax.grid(axis="x", color=SLATE_200)
    ax.grid(axis="y", visible=False)

    fig.tight_layout()
    fig.savefig(CHART_OUT / "04_irish_tariff_optimization.png", dpi=220)
    plt.close(fig)


if __name__ == "__main__":
    CHART_OUT.mkdir(parents=True, exist_ok=True)
    sql_outputs = run_all_sql()
    chart_01_daily_anomalies_and_forecast(
        sql_outputs["01_daily_usage_and_anomalies"],
        sql_outputs["05_30day_forward_bill_forecast"],
    )
    chart_02_hourly_weekday_heatmap(sql_outputs["02_hourly_load_and_tariff_bands"])
    chart_03_backtest_validation(sql_outputs["03_holdout_forecast_backtest"])
    chart_04_tariff_optimization(sql_outputs["04_tariff_and_load_shift_optimization"])
    print(f"Generated 4 charts in {CHART_OUT}")
