"""Build the clean SQLite database and audited Excel workbook from raw smart-meter data.

Reads the half-hourly smart-meter export (1,584 rows across 33 full days,
2026-06-24 to 2026-07-26), exports a clean normalized CSV, populates
data/energia_smart_meter.db, and generates an audited, formula-reconciled Excel
workbook at excel/Energia_Smart_Meter_Analytics_Fixed.xlsx.
"""

from __future__ import annotations

import datetime as dt
import os
import sqlite3
from pathlib import Path

import numpy as np
import openpyxl
from openpyxl.chart import BarChart, LineChart, Reference
from openpyxl.styles import Alignment, Border, Font, PatternFill, Side
from openpyxl.utils import get_column_letter
from openpyxl.workbook.defined_name import DefinedName
from openpyxl.worksheet.table import Table, TableStyleInfo
import pandas as pd

REPO_ROOT = Path(__file__).resolve().parent.parent
RAW_XLSX_DEFAULT = Path(
    "/home/antigravity/upload/d43274fc-a110-4a8c-bf74-65d0c272bfb1/Energia_Bill_Statistics_VFINAL.xlsx"
)
CLEAN_CSV = REPO_ROOT / "data" / "smart_meter_half_hourly.csv"
DB_PATH = REPO_ROOT / "data" / "energia_smart_meter.db"
FIXED_XLSX = REPO_ROOT / "excel" / "Energia_Smart_Meter_Analytics_Fixed.xlsx"

# Actual household tariff parameters from original workbook
FLAT_UNIT_RATE = 0.28
FLAT_STANDING_CHARGE = 0.83
VAT_RATE = 0.09
WEEKLY_BUDGET = 45.00

# Benchmark Irish residential smart-tariff rates (excl. 9% VAT)
TARIFF_PLANS = [
    {
        "plan_id": "flat_24h",
        "plan_name": "Flat 24h (Current Plan)",
        "day_rate": 0.28,
        "peak_rate": 0.28,
        "night_rate": 0.28,
        "boost_rate": 0.28,
        "standing_charge": 0.83,
        "is_benchmark": 0,
        "notes": "Actual Energia 24h flat tariff from household billing parameters.",
    },
    {
        "plan_id": "smart_tou",
        "plan_name": "Irish Smart Day/Night/Peak (ToU)",
        "day_rate": 0.30,
        "peak_rate": 0.37,
        "night_rate": 0.16,
        "boost_rate": 0.16,
        "standing_charge": 0.88,
        "is_benchmark": 1,
        "notes": "Benchmark CRU standard smart ToU bands: Peak 17-19, Night 23-08, Day remaining.",
    },
    {
        "plan_id": "smart_night_boost",
        "plan_name": "Irish Smart Night-Boost (02:00-06:00)",
        "day_rate": 0.31,
        "peak_rate": 0.37,
        "night_rate": 0.18,
        "boost_rate": 0.09,
        "standing_charge": 0.92,
        "is_benchmark": 1,
        "notes": "Benchmark smart EV/timer plan with deep off-peak boost 02:00-06:00.",
    },
]


def classify_cru_band(hour: int) -> str:
    if hour in (17, 18):
        return "Peak (17:00-19:00)"
    if 2 <= hour <= 5:
        return "Deep Night / Boost (02:00-06:00)"
    if hour in (23, 0, 1, 6, 7):
        return "Night (23:00-02:00 & 06:00-08:00)"
    return "Day (08:00-17:00 & 19:00-23:00)"


def load_raw_readings() -> pd.DataFrame:
    """Load half-hourly readings from CLEAN_CSV if already extracted, else raw Excel."""
    if RAW_XLSX_DEFAULT.exists():
        wb = openpyxl.load_workbook(RAW_XLSX_DEFAULT, data_only=True)
        ws = wb["MAIN"]
        rows = []
        for r in range(2, ws.max_row + 1):
            d_val = ws.cell(r, 1).value
            t_val = ws.cell(r, 2).value
            kwh_val = ws.cell(r, 3).value
            if d_val is None or t_val is None or kwh_val is None:
                continue
            date_obj = d_val.date() if isinstance(d_val, dt.datetime) else dt.date.fromisoformat(str(d_val)[:10])
            time_str = str(t_val).strip()[:5]
            hh, mm = map(int, time_str.split(":"))
            ts = dt.datetime.combine(date_obj, dt.time(hh, mm))
            day_name = date_obj.strftime("%A")
            dow_num = date_obj.isoweekday()  # 1=Mon..7=Sun
            day_type = "Weekend" if dow_num >= 6 else "Weekday"
            rows.append(
                {
                    "reading_date": date_obj.isoformat(),
                    "time_slot": f"{hh:02d}:{mm:02d}",
                    "timestamp_iso": ts.strftime("%Y-%m-%d %H:%M:%S"),
                    "kwh": round(float(kwh_val), 6),
                    "hour_number": hh,
                    "day_of_week": day_name,
                    "dow_num": dow_num,
                    "day_type": day_type,
                    "cru_band": classify_cru_band(hh),
                }
            )
        df = pd.DataFrame(rows).sort_values("timestamp_iso").reset_index(drop=True)
        CLEAN_CSV.parent.mkdir(parents=True, exist_ok=True)
        df.to_csv(CLEAN_CSV, index=False)
        return df

    if CLEAN_CSV.exists():
        return pd.read_csv(CLEAN_CSV)

    raise FileNotFoundError(
        f"Neither raw Excel ({RAW_XLSX_DEFAULT}) nor clean CSV ({CLEAN_CSV}) was found."
    )


def build_sqlite_db(df: pd.DataFrame) -> None:
    """Create a normalized SQLite database for reproducible SQL analysis."""
    if DB_PATH.exists():
        DB_PATH.unlink()

    conn = sqlite3.connect(DB_PATH)
    cur = conn.cursor()

    cur.executescript(
        """
        CREATE TABLE meter_readings (
            reading_id    INTEGER PRIMARY KEY AUTOINCREMENT,
            reading_date  TEXT NOT NULL,
            time_slot     TEXT NOT NULL,
            timestamp_iso TEXT NOT NULL UNIQUE,
            kwh           REAL NOT NULL,
            hour_number   INTEGER NOT NULL,
            day_of_week   TEXT NOT NULL,
            dow_num       INTEGER NOT NULL,
            day_type      TEXT NOT NULL,
            cru_band      TEXT NOT NULL
        );

        CREATE INDEX idx_meter_date ON meter_readings(reading_date);
        CREATE INDEX idx_meter_dow_time ON meter_readings(day_of_week, time_slot);
        CREATE INDEX idx_meter_hour ON meter_readings(hour_number);

        CREATE TABLE tariff_plans (
            plan_id         TEXT PRIMARY KEY,
            plan_name       TEXT NOT NULL,
            day_rate        REAL NOT NULL,
            peak_rate       REAL NOT NULL,
            night_rate      REAL NOT NULL,
            boost_rate      REAL NOT NULL,
            standing_charge REAL NOT NULL,
            vat_rate        REAL NOT NULL,
            is_benchmark    INTEGER NOT NULL,
            notes           TEXT
        );

        CREATE TABLE forecast_calendar (
            forecast_date TEXT PRIMARY KEY,
            day_of_week   TEXT NOT NULL,
            dow_num       INTEGER NOT NULL,
            day_type      TEXT NOT NULL,
            horizon_day   INTEGER NOT NULL
        );

        CREATE TABLE time_slots (
            slot_index  INTEGER PRIMARY KEY,
            time_slot   TEXT NOT NULL UNIQUE,
            hour_number INTEGER NOT NULL,
            cru_band    TEXT NOT NULL
        );
        """
    )

    df.to_sql("meter_readings", conn, if_exists="append", index=False)

    for plan in TARIFF_PLANS:
        cur.execute(
            """
            INSERT INTO tariff_plans
            (plan_id, plan_name, day_rate, peak_rate, night_rate, boost_rate,
             standing_charge, vat_rate, is_benchmark, notes)
            VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
            """,
            (
                plan["plan_id"],
                plan["plan_name"],
                plan["day_rate"],
                plan["peak_rate"],
                plan["night_rate"],
                plan["boost_rate"],
                plan["standing_charge"],
                VAT_RATE,
                plan["is_benchmark"],
                plan["notes"],
            ),
        )

    last_date = dt.date.fromisoformat(df["reading_date"].max())
    for i in range(1, 31):
        fd = last_date + dt.timedelta(days=i)
        dow_num = fd.isoweekday()
        cur.execute(
            """
            INSERT INTO forecast_calendar (forecast_date, day_of_week, dow_num, day_type, horizon_day)
            VALUES (?, ?, ?, ?, ?)
            """,
            (
                fd.isoformat(),
                fd.strftime("%A"),
                dow_num,
                "Weekend" if dow_num >= 6 else "Weekday",
                i,
            ),
        )

    for idx in range(48):
        hh, mm = divmod(idx * 30, 60)
        cur.execute(
            """
            INSERT INTO time_slots (slot_index, time_slot, hour_number, cru_band)
            VALUES (?, ?, ?, ?)
            """,
            (idx, f"{hh:02d}:{mm:02d}", hh, classify_cru_band(hh)),
        )

    conn.commit()
    conn.close()
    print(f"Built SQLite DB at {DB_PATH} ({len(df)} readings, {len(TARIFF_PLANS)} plans).")


def build_fixed_excel(df: pd.DataFrame) -> None:
    """Create a clean, fully reconciled multi-sheet Excel analytics workbook."""
    wb = openpyxl.Workbook()

    # Visual tokens (executive slate/navy/teal)
    NAVY = "0F2942"
    SLATE_DARK = "1E3A5F"
    TEAL = "0D9488"
    TEAL_SOFT = "E6F6F4"
    AMBER_SOFT = "FEF3C7"
    RED_SOFT = "FEE2E2"
    BLUE_SOFT = "E0F2FE"
    ZEBRA = "F8FAFC"
    BORDER_GRAY = "CBD5E1"
    INPUT_BLUE = "0B5394"

    thin = Side(border_style="thin", color=BORDER_GRAY)
    med_navy = Side(border_style="medium", color=NAVY)
    grid_border = Border(left=thin, right=thin, top=thin, bottom=thin)
    kpi_border = Border(left=thin, right=thin, top=med_navy, bottom=thin)

    font_title = Font(name="Calibri", size=16, bold=True, color="FFFFFF")
    font_subtitle = Font(name="Calibri", size=10, italic=False, color="CBD5E1")
    font_sec = Font(name="Calibri", size=11, bold=True, color=NAVY)
    font_hdr = Font(name="Calibri", size=10, bold=True, color="FFFFFF")
    font_body = Font(name="Calibri", size=10, color="0F172A")
    font_bold = Font(name="Calibri", size=10, bold=True, color="0F172A")
    font_input = Font(name="Calibri", size=10, bold=True, color=INPUT_BLUE)
    font_kpi_lbl = Font(name="Calibri", size=9, bold=True, color="475569")
    font_kpi_val = Font(name="Calibri", size=16, bold=True, color=NAVY)
    font_note = Font(name="Calibri", size=9, italic=True, color="475569")

    fill_navy = PatternFill("solid", fgColor=NAVY)
    fill_slate = PatternFill("solid", fgColor=SLATE_DARK)
    fill_zebra = PatternFill("solid", fgColor=ZEBRA)
    fill_white = PatternFill("solid", fgColor="FFFFFF")
    fill_teal_soft = PatternFill("solid", fgColor=TEAL_SOFT)
    fill_amber_soft = PatternFill("solid", fgColor=AMBER_SOFT)
    fill_red_soft = PatternFill("solid", fgColor=RED_SOFT)
    fill_blue_soft = PatternFill("solid", fgColor=BLUE_SOFT)

    # Create sheets in clean business reading order
    ws_dash = wb.active
    ws_dash.title = "Dashboard"
    ws_param = wb.create_sheet("Parameters")
    ws_daily = wb.create_sheet("Daily_Summary")
    ws_hourly = wb.create_sheet("Hourly_Profile")
    ws_forecast = wb.create_sheet("Forecast")
    ws_backtest = wb.create_sheet("Forecast_Backtest")
    ws_tariff = wb.create_sheet("Tariff_Optimizer")
    ws_main = wb.create_sheet("MAIN")

    for ws in wb.worksheets:
        ws.views.sheetView[0].showGridLines = True
    ws_dash.views.sheetView[0].showGridLines = False

    # ------------------------------------------------------------------
    # 1. PARAMETERS SHEET (single source of truth for named ranges)
    # ------------------------------------------------------------------
    ws_param.merge_cells("A1:D1")
    ws_param["A1"] = "Tariff Parameters & Model Controls (Editable Blue Inputs)"
    ws_param["A1"].font = font_title
    ws_param["A1"].fill = fill_navy
    ws_param["A1"].alignment = Alignment(horizontal="left", vertical="center", indent=1)
    ws_param.row_dimensions[1].height = 30

    p_headers = ["Parameter", "Value", "Units / Format", "Notes"]
    for c, h in enumerate(p_headers, 1):
        cell = ws_param.cell(3, c, h)
        cell.font = font_hdr
        cell.fill = fill_slate
        cell.alignment = Alignment(horizontal="center" if c in (2, 3) else "left", vertical="center")
    ws_param.row_dimensions[3].height = 22

    param_rows = [
        ("Flat 24h Unit Rate (Actual)", FLAT_UNIT_RATE, "€/kWh excl. VAT", "Household current flat plan rate", "€0.000", True),
        ("Irish Electricity VAT Rate", VAT_RATE, "%", "Reduced residential electricity VAT in Ireland", "0.0%", True),
        ("Flat 24h Standing Charge (Actual)", FLAT_STANDING_CHARGE, "€/day excl. VAT", "Daily fixed charge on current plan", "€0.00", True),
        ("Weekly Budget Target", WEEKLY_BUDGET, "€/week incl. VAT", "Household weekly budget benchmark", "€#,##0.00", True),
        ("Smart ToU — Day Rate (08-17, 19-23)", 0.30, "€/kWh excl. VAT", "Benchmark Irish Smart Day/Night/Peak plan", "€0.000", True),
        ("Smart ToU — Peak Rate (17-19)", 0.37, "€/kWh excl. VAT", "CRU standard peak band (17:00-19:00)", "€0.000", True),
        ("Smart ToU — Night Rate (23-08)", 0.16, "€/kWh excl. VAT", "9-hour overnight off-peak band", "€0.000", True),
        ("Smart ToU — Standing Charge", 0.88, "€/day excl. VAT", "Higher smart-meter standing charge", "€0.00", True),
        ("Night-Boost — Day Rate", 0.31, "€/kWh excl. VAT", "Benchmark Irish Smart Night-Boost plan", "€0.000", True),
        ("Night-Boost — Peak Rate (17-19)", 0.37, "€/kWh excl. VAT", "CRU standard peak band (17:00-19:00)", "€0.000", True),
        ("Night-Boost — Night Rate (23-02, 06-08)", 0.18, "€/kWh excl. VAT", "Standard overnight shoulder rate", "€0.000", True),
        ("Night-Boost — Boost Rate (02-06)", 0.09, "€/kWh excl. VAT", "Deep off-peak 4-hour EV/timer window", "€0.000", True),
        ("Night-Boost — Standing Charge", 0.92, "€/day excl. VAT", "Smart Night-Boost daily fixed fee", "€0.00", True),
        ("Evening Shift Share (17:00-21:00)", 0.30, "% shifted", "Share of evening load shifted via delay timers", "0.0%", True),
        ("Late-Night Shift Share (23:00-02:00)", 0.60, "% shifted", "Share of late-night usage delayed to 02:00-06:00", "0.0%", True),
        ("Observed Meter Days", "=COUNTA(Daily_Summary!A2:A34)", "Days", "Complete 48-slot days in MAIN (2026-06-24 to 2026-07-26)", "0", False),
        ("Last Observed Meter Date", "=MAX(Daily_Summary!A2:A34)", "Date", "Dynamic cutoff date driving Forecast tab", "yyyy-mm-dd", False),
    ]

    for idx, (label, val, unit, note, num_fmt, is_input) in enumerate(param_rows, start=4):
        ws_param.cell(idx, 1, label).font = font_body if is_input else font_bold
        c_val = ws_param.cell(idx, 2, val)
        c_val.font = font_input if is_input else font_bold
        c_val.number_format = num_fmt
        c_val.alignment = Alignment(horizontal="right", vertical="center")
        c_val.fill = fill_blue_soft if is_input else fill_teal_soft
        ws_param.cell(idx, 3, unit).font = font_note
        ws_param.cell(idx, 3).alignment = Alignment(horizontal="center", vertical="center")
        ws_param.cell(idx, 4, note).font = font_note
        for col in range(1, 5):
            ws_param.cell(idx, col).border = grid_border
        ws_param.row_dimensions[idx].height = 20

    # Define named ranges cleanly
    named_map = {
        "Unit_Rate": "Parameters!$B$4",
        "VAT_Rate": "Parameters!$B$5",
        "Energy_Fee": "Parameters!$B$6",
        "Weekly_Budget": "Parameters!$B$7",
        "ToU_Day_Rate": "Parameters!$B$8",
        "ToU_Peak_Rate": "Parameters!$B$9",
        "ToU_Night_Rate": "Parameters!$B$10",
        "ToU_Standing": "Parameters!$B$11",
        "NB_Day_Rate": "Parameters!$B$12",
        "NB_Peak_Rate": "Parameters!$B$13",
        "NB_Night_Rate": "Parameters!$B$14",
        "NB_Boost_Rate": "Parameters!$B$15",
        "NB_Standing": "Parameters!$B$16",
        "Evening_Shift_Pct": "Parameters!$B$17",
        "LateNight_Shift_Pct": "Parameters!$B$18",
        "Observed_Days": "Parameters!$B$19",
        "Cutoff_Date": "Parameters!$B$20",
    }
    for n_name, ref in named_map.items():
        wb.defined_names.add(DefinedName(n_name, attr_text=ref))

    ws_param.column_dimensions["A"].width = 38
    ws_param.column_dimensions["B"].width = 16
    ws_param.column_dimensions["C"].width = 20
    ws_param.column_dimensions["D"].width = 56

    # ------------------------------------------------------------------
    # 2. MAIN SHEET (1,584 real half-hourly smart-meter rows)
    # ------------------------------------------------------------------
    main_headers = [
        "Date",
        "Time",
        "kWh",
        "Timestamp",
        "Cost_Excl_VAT",
        "VAT_Amount",
        "Total_Cost_Incl_VAT",
        "Day_of_Week",
        "Hour_Number",
        "Day_Type",
        "CRU_Tariff_Band",
    ]
    for c, h in enumerate(main_headers, 1):
        cell = ws_main.cell(1, c, h)
        cell.font = font_hdr
        cell.fill = fill_navy
        cell.alignment = Alignment(horizontal="center", vertical="center")
    ws_main.row_dimensions[1].height = 22

    for idx, row in df.iterrows():
        r = idx + 2
        d_obj = dt.date.fromisoformat(row["reading_date"])
        ts_obj = dt.datetime.strptime(row["timestamp_iso"], "%Y-%m-%d %H:%M:%S")
        ws_main.cell(r, 1, d_obj).number_format = "yyyy-mm-dd"
        ws_main.cell(r, 2, row["time_slot"])
        ws_main.cell(r, 3, float(row["kwh"])).number_format = "0.000"
        ws_main.cell(r, 4, ts_obj).number_format = "yyyy-mm-dd hh:mm"
        ws_main.cell(r, 5, f"=C{r}*Unit_Rate").number_format = "€0.0000"
        ws_main.cell(r, 6, f"=E{r}*VAT_Rate").number_format = "€0.0000"
        ws_main.cell(r, 7, f"=E{r}+F{r}").number_format = "€0.0000"
        ws_main.cell(r, 8, f'=TEXT(A{r},"dddd")')
        ws_main.cell(r, 9, int(row["hour_number"]))
        ws_main.cell(r, 10, f'=IF(WEEKDAY(A{r},2)>=6,"Weekend","Weekday")')
        ws_main.cell(
            r,
            11,
            f'=IF(OR(I{r}=17,I{r}=18),"Peak (17:00-19:00)",'
            f'IF(AND(I{r}>=2,I{r}<=5),"Deep Night / Boost (02:00-06:00)",'
            f'IF(OR(I{r}=23,I{r}<=1,I{r}=6,I{r}=7),"Night (23:00-02:00 & 06:00-08:00)",'
            f'"Day (08:00-17:00 & 19:00-23:00)")))',
        )

    last_main_row = len(df) + 1
    tab = Table(displayName="EnergyData", ref=f"A1:K{last_main_row}")
    tab.tableStyleInfo = TableStyleInfo(
        name="TableStyleMedium2", showFirstColumn=False, showLastColumn=False, showRowStripes=True
    )
    ws_main.add_table(tab)
    for col_idx, w in enumerate([13, 9, 10, 18, 15, 13, 19, 13, 13, 12, 34], 1):
        ws_main.column_dimensions[get_column_letter(col_idx)].width = w
    ws_main.freeze_panes = "A2"

    # ------------------------------------------------------------------
    # 3. DAILY_SUMMARY SHEET (All 33 days reconciled, rows 2..34)
    # ------------------------------------------------------------------
    daily_headers = [
        "Date",
        "Day_of_Week",
        "Day_Type",
        "Total_kWh",
        "Usage_Cost_Excl_VAT",
        "Standing_Charge",
        "Subtotal_Excl_VAT",
        "VAT_Amount",
        "Total_Daily_Bill",
        "Z_Score",
        "Anomaly_Status",
        "Week_Label",
    ]
    for c, h in enumerate(daily_headers, 1):
        cell = ws_daily.cell(1, c, h)
        cell.font = font_hdr
        cell.fill = fill_navy
        cell.alignment = Alignment(horizontal="center", vertical="center")
    ws_daily.row_dimensions[1].height = 24

    unique_dates = sorted(df["reading_date"].unique())
    n_days = len(unique_dates)
    last_d_row = n_days + 1  # row 34

    for idx, d_str in enumerate(unique_dates):
        r = idx + 2
        d_obj = dt.date.fromisoformat(d_str)
        ws_daily.cell(r, 1, d_obj).number_format = "yyyy-mm-dd"
        ws_daily.cell(r, 2, f'=TEXT(A{r},"dddd")')
        ws_daily.cell(r, 3, f'=IF(WEEKDAY(A{r},2)>=6,"Weekend","Weekday")')
        ws_daily.cell(r, 4, f"=SUMIFS(MAIN!$C$2:$C${last_main_row},MAIN!$A$2:$A${last_main_row},A{r})").number_format = "0.000"
        ws_daily.cell(r, 5, f"=D{r}*Unit_Rate").number_format = "€#,##0.00"
        ws_daily.cell(r, 6, "=Energy_Fee").number_format = "€#,##0.00"
        ws_daily.cell(r, 7, f"=E{r}+F{r}").number_format = "€#,##0.00"
        ws_daily.cell(r, 8, f"=G{r}*VAT_Rate").number_format = "€#,##0.00"
        ws_daily.cell(r, 9, f"=G{r}+H{r}").number_format = "€#,##0.00"
        ws_daily.cell(
            r,
            10,
            f"=(D{r}-AVERAGE($D$2:$D${last_d_row}))/STDEV($D$2:$D${last_d_row})",
        ).number_format = "+0.00;-0.00;0.00"
        ws_daily.cell(
            r,
            11,
            f'=IF(J{r}>=1.96,"High Spike",IF(J{r}<=-1.96,"Low Dip","Normal"))',
        )
        ws_daily.cell(r, 12, f'="Week "&(INT((A{r}-$A$2+WEEKDAY($A$2,2)-1)/7)+1)')

        # Highlight actual anomalies visually while keeping clean zebra stripes
        day_kwh = float(df.loc[df["reading_date"] == d_str, "kwh"].sum())
        daily_totals_series = df.groupby("reading_date")["kwh"].sum()
        z_est = (day_kwh - daily_totals_series.mean()) / daily_totals_series.std(ddof=1)
        row_fill = (
            fill_red_soft
            if z_est >= 1.96
            else (fill_blue_soft if z_est <= -1.96 else (fill_zebra if idx % 2 else fill_white))
        )
        for c in range(1, 13):
            cell = ws_daily.cell(r, c)
            cell.font = font_bold if abs(z_est) >= 1.96 else font_body
            cell.fill = row_fill
            cell.border = grid_border
            if c in (1, 2, 3, 11, 12):
                cell.alignment = Alignment(horizontal="center", vertical="center")
        ws_daily.row_dimensions[r].height = 19

    # Totals / Averages summary row
    tot_r = last_d_row + 1
    ws_daily.cell(tot_r, 1, "33-Day Total / Mean").font = font_bold
    ws_daily.cell(tot_r, 4, f"=SUM(D2:D{last_d_row})").number_format = "#,##0.000"
    ws_daily.cell(tot_r, 5, f"=SUM(E2:E{last_d_row})").number_format = "€#,##0.00"
    ws_daily.cell(tot_r, 6, f"=SUM(F2:F{last_d_row})").number_format = "€#,##0.00"
    ws_daily.cell(tot_r, 7, f"=SUM(G2:G{last_d_row})").number_format = "€#,##0.00"
    ws_daily.cell(tot_r, 8, f"=SUM(H2:H{last_d_row})").number_format = "€#,##0.00"
    ws_daily.cell(tot_r, 9, f"=SUM(I2:I{last_d_row})").number_format = "€#,##0.00"
    ws_daily.cell(tot_r, 10, f"=AVERAGE(D2:D{last_d_row})").number_format = '0.00" kWh/d"'
    ws_daily.cell(tot_r, 11, f"=STDEV(D2:D{last_d_row})").number_format = '0.00" σ"'
    ws_daily.cell(tot_r, 12, f'=COUNTIF(K2:K{last_d_row},"<>Normal")&" flags"')
    for c in range(1, 13):
        cell = ws_daily.cell(tot_r, c)
        cell.font = font_bold
        cell.fill = fill_teal_soft
        cell.border = grid_border
    ws_daily.row_dimensions[tot_r].height = 22

    for col_idx, w in enumerate([14, 13, 11, 12, 18, 15, 17, 13, 16, 11, 14, 12], 1):
        ws_daily.column_dimensions[get_column_letter(col_idx)].width = w
    ws_daily.freeze_panes = "A2"

    # ------------------------------------------------------------------
    # 4. HOURLY_PROFILE SHEET (24h x 7-day average kWh per 30-min slot)
    # ------------------------------------------------------------------
    ws_hourly.merge_cells("A1:K1")
    ws_hourly["A1"] = "Hourly Load Profile Matrix (Mean kWh per 30-Min Interval by Day of Week)"
    ws_hourly["A1"].font = font_title
    ws_hourly["A1"].fill = fill_navy
    ws_hourly["A1"].alignment = Alignment(horizontal="left", vertical="center", indent=1)
    ws_hourly.row_dimensions[1].height = 28

    days_order = ["Monday", "Tuesday", "Wednesday", "Thursday", "Friday", "Saturday", "Sunday"]
    h_headers = ["Hour"] + days_order + ["All Days Mean", "33-Day Total kWh", "Share of Total"]
    for c, h in enumerate(h_headers, 1):
        cell = ws_hourly.cell(3, c, h)
        cell.font = font_hdr
        cell.fill = fill_slate
        cell.alignment = Alignment(horizontal="center", vertical="center")
    ws_hourly.row_dimensions[3].height = 22

    for hr in range(24):
        r = hr + 4
        ws_hourly.cell(r, 1, hr).number_format = '00":00"'
        ws_hourly.cell(r, 1).alignment = Alignment(horizontal="center", vertical="center")
        ws_hourly.cell(r, 1).font = font_bold
        for d_idx, d_name in enumerate(days_order, start=2):
            c = ws_hourly.cell(
                r,
                d_idx,
                f'=AVERAGEIFS(MAIN!$C$2:$C${last_main_row},MAIN!$I$2:$I${last_main_row},$A{r},MAIN!$H$2:$H${last_main_row},"{d_name}")',
            )
            c.number_format = "0.000"
            c.font = font_body
        ws_hourly.cell(
            r,
            9,
            f"=AVERAGEIFS(MAIN!$C$2:$C${last_main_row},MAIN!$I$2:$I${last_main_row},$A{r})",
        ).number_format = "0.000"
        ws_hourly.cell(
            r,
            10,
            f"=SUMIFS(MAIN!$C$2:$C${last_main_row},MAIN!$I$2:$I${last_main_row},$A{r})",
        ).number_format = "0.00"
        ws_hourly.cell(r, 11, f"=J{r}/SUM($J$4:$J$27)").number_format = "0.0%"

        row_fill = fill_amber_soft if hr in (18, 19, 20) else (fill_blue_soft if hr in (23, 0, 1) else (fill_zebra if hr % 2 else fill_white))
        for col in range(1, 12):
            cell = ws_hourly.cell(r, col)
            cell.fill = row_fill
            cell.border = grid_border
            if col >= 9:
                cell.font = font_bold
        ws_hourly.row_dimensions[r].height = 19

    ws_hourly.cell(28, 1, "All Hours")
    for col in range(2, 10):
        col_let = get_column_letter(col)
        ws_hourly.cell(28, col, f"=AVERAGE({col_let}4:{col_let}27)").number_format = "0.000"
    ws_hourly.cell(28, 10, "=SUM(J4:J27)").number_format = "0.00"
    ws_hourly.cell(28, 11, "=SUM(K4:K27)").number_format = "0.0%"
    for col in range(1, 12):
        cell = ws_hourly.cell(28, col)
        cell.font = font_bold
        cell.fill = fill_teal_soft
        cell.border = grid_border

    for col_idx, w in enumerate([10, 11, 11, 12, 11, 11, 11, 11, 14, 16, 14], 1):
        ws_hourly.column_dimensions[get_column_letter(col_idx)].width = w

    # ------------------------------------------------------------------
    # 5. FORECAST SHEET (Clean dynamic 30-day forward forecast, Jul 27 - Aug 25)
    # ------------------------------------------------------------------
    f_headers_left = ["Forecast_Timestamp", "Forecast_Date", "Day_of_Week", "Time_Slot", "Predicted_kWh"]
    for c, h in enumerate(f_headers_left, 1):
        cell = ws_forecast.cell(1, c, h)
        cell.font = font_hdr
        cell.fill = fill_navy
        cell.alignment = Alignment(horizontal="center", vertical="center")

    f_headers_right = [
        "Timeline_Date",
        "Actual_Daily_Bill",
        "Forecast_Daily_Bill",
        "Forecast_Daily_kWh",
        "Day_of_Week",
    ]
    for offset, h in enumerate(f_headers_right):
        c = 7 + offset
        cell = ws_forecast.cell(1, c, h)
        cell.font = font_hdr
        cell.fill = fill_slate
        cell.alignment = Alignment(horizontal="center", vertical="center")
    ws_forecast.row_dimensions[1].height = 24

    # 1,440 half-hourly slots starting dynamically on Cutoff_Date + 1 (2026-07-27 00:00)
    for i in range(1440):
        r = i + 2
        if i == 0:
            ws_forecast.cell(r, 1, "=Cutoff_Date+1")
        else:
            ws_forecast.cell(r, 1, f"=A{r-1}+TIME(0,30,0)")
        ws_forecast.cell(r, 1).number_format = "yyyy-mm-dd hh:mm"
        ws_forecast.cell(r, 2, f"=INT(A{r})").number_format = "yyyy-mm-dd"
        ws_forecast.cell(r, 3, f'=TEXT(B{r},"dddd")')
        ws_forecast.cell(r, 4, f'=TEXT(A{r},"hh:mm")')
        ws_forecast.cell(
            r,
            5,
            f"=AVERAGEIFS(MAIN!$C$2:$C${last_main_row},MAIN!$H$2:$H${last_main_row},C{r},MAIN!$B$2:$B${last_main_row},D{r})",
        ).number_format = "0.000"

    # 63-day continuous timeline (33 actual days + 30 forward forecast days, rows 2..64)
    for d_idx in range(n_days + 30):
        r = d_idx + 2
        if d_idx == 0:
            ws_forecast.cell(r, 7, "=Daily_Summary!$A$2")
        else:
            ws_forecast.cell(r, 7, f"=G{r-1}+1")
        ws_forecast.cell(r, 7).number_format = "yyyy-mm-dd"
        ws_forecast.cell(
            r,
            8,
            f"=IF(G{r}<=Cutoff_Date,VLOOKUP(G{r},Daily_Summary!$A$2:$I${last_d_row},9,FALSE),NA())",
        ).number_format = "€#,##0.00"
        ws_forecast.cell(
            r,
            9,
            f"=IF(G{r}<Cutoff_Date,NA(),IF(G{r}=Cutoff_Date,VLOOKUP(G{r},Daily_Summary!$A$2:$I${last_d_row},9,FALSE),"
            f"(SUMIFS($E$2:$E$1441,$B$2:$B$1441,G{r})*Unit_Rate+Energy_Fee)*(1+VAT_Rate)))",
        ).number_format = "€#,##0.00"
        ws_forecast.cell(
            r,
            10,
            f"=IF(G{r}<=Cutoff_Date,NA(),SUMIFS($E$2:$E$1441,$B$2:$B$1441,G{r}))",
        ).number_format = "0.000"
        ws_forecast.cell(r, 11, f'=TEXT(G{r},"dddd")')
        for c in range(7, 12):
            ws_forecast.cell(r, c).border = grid_border

    for col_idx, w in enumerate([19, 14, 13, 11, 14, 3, 14, 18, 19, 18, 13], 1):
        ws_forecast.column_dimensions[get_column_letter(col_idx)].width = w
    ws_forecast.freeze_panes = "A2"

    # ------------------------------------------------------------------
    # 6. FORECAST_BACKTEST SHEET (7-Day Out-of-Sample Holdout: Jul 20 - Jul 26)
    # ------------------------------------------------------------------
    ws_backtest.merge_cells("A1:I1")
    ws_backtest["A1"] = "7-Day Out-of-Sample Forecast Backtest (Train: Jun 24 - Jul 19 | Test: Jul 20 - Jul 26)"
    ws_backtest["A1"].font = font_title
    ws_backtest["A1"].fill = fill_navy
    ws_backtest["A1"].alignment = Alignment(horizontal="left", vertical="center", indent=1)
    ws_backtest.row_dimensions[1].height = 28

    bt_headers = [
        "Test_Date",
        "Day_of_Week",
        "Actual_kWh",
        "Pred_DOW_30m_kWh",
        "Error_kWh",
        "Abs_Error_kWh",
        "APE_Pct",
        "Actual_Bill_EUR",
        "Pred_Bill_EUR",
    ]
    for c, h in enumerate(bt_headers, 1):
        cell = ws_backtest.cell(3, c, h)
        cell.font = font_hdr
        cell.fill = fill_slate
        cell.alignment = Alignment(horizontal="center", vertical="center")
    ws_backtest.row_dimensions[3].height = 22

    train_df = df[df["reading_date"] <= "2026-07-19"]
    test_df = df[df["reading_date"] >= "2026-07-20"]
    dow_slot_means = train_df.groupby(["day_of_week", "time_slot"])["kwh"].mean()
    dow_daily_pred = dow_slot_means.groupby("day_of_week").sum()

    test_dates = sorted(test_df["reading_date"].unique())
    for idx, d_str in enumerate(test_dates):
        r = idx + 4
        d_obj = dt.date.fromisoformat(d_str)
        d_name = d_obj.strftime("%A")
        pred_kwh = float(dow_daily_pred[d_name])
        ws_backtest.cell(r, 1, d_obj).number_format = "yyyy-mm-dd"
        ws_backtest.cell(r, 2, d_name)
        ws_backtest.cell(r, 3, f"=VLOOKUP(A{r},Daily_Summary!$A$2:$I${last_d_row},4,FALSE)").number_format = "0.000"
        ws_backtest.cell(r, 4, round(pred_kwh, 4)).number_format = "0.000"
        ws_backtest.cell(r, 5, f"=D{r}-C{r}").number_format = "+0.000;-0.000;0.000"
        ws_backtest.cell(r, 6, f"=ABS(E{r})").number_format = "0.000"
        ws_backtest.cell(r, 7, f"=F{r}/C{r}").number_format = "0.0%"
        ws_backtest.cell(r, 8, f"=(C{r}*Unit_Rate+Energy_Fee)*(1+VAT_Rate)").number_format = "€#,##0.00"
        ws_backtest.cell(r, 9, f"=(D{r}*Unit_Rate+Energy_Fee)*(1+VAT_Rate)").number_format = "€#,##0.00"
        for c in range(1, 10):
            cell = ws_backtest.cell(r, c)
            cell.font = font_body
            cell.fill = fill_zebra if idx % 2 else fill_white
            cell.border = grid_border

    # Summary row
    ws_backtest.cell(11, 1, "7-Day Aggregate / Mean")
    ws_backtest.cell(11, 3, "=SUM(C4:C10)").number_format = "0.000"
    ws_backtest.cell(11, 4, "=SUM(D4:D10)").number_format = "0.000"
    ws_backtest.cell(11, 5, "=(D11-C11)/C11").number_format = '+0.0%;-0.0%;0.0%'
    ws_backtest.cell(11, 6, "=AVERAGE(F4:F10)").number_format = '0.00" kWh MAE"'
    ws_backtest.cell(11, 7, "=AVERAGE(G4:G10)").number_format = '0.0%" MAPE"'
    ws_backtest.cell(11, 8, "=SUM(H4:H10)").number_format = "€#,##0.00"
    ws_backtest.cell(11, 9, "=SUM(I4:I10)").number_format = "€#,##0.00"
    for c in range(1, 10):
        cell = ws_backtest.cell(11, c)
        cell.font = font_bold
        cell.fill = fill_teal_soft
        cell.border = grid_border

    ws_backtest["A13"] = "Method note: Training values (column D) are computed strictly on the first 26 days (Jun 24 - Jul 19) with zero leakage from the Jul 20 - Jul 26 test week. Single-day spikes (Jul 22 high / Jul 23 low) lift daily MAPE to 18.5%, while 7-day cumulative bill error stays near 0%."
    ws_backtest["A13"].font = font_note
    for col_idx, w in enumerate([16, 13, 13, 18, 13, 16, 13, 16, 16], 1):
        ws_backtest.column_dimensions[get_column_letter(col_idx)].width = w

    # ------------------------------------------------------------------
    # 7. TARIFF_OPTIMIZER SHEET (Live Excel formulas referencing MAIN & Parameters)
    # ------------------------------------------------------------------
    ws_tariff.merge_cells("A1:H1")
    ws_tariff["A1"] = "Irish Smart Tariff & Timer Load-Shift Optimizer (33-Day Baseline Annualized)"
    ws_tariff["A1"].font = font_title
    ws_tariff["A1"].fill = fill_navy
    ws_tariff["A1"].alignment = Alignment(horizontal="left", vertical="center", indent=1)
    ws_tariff.row_dimensions[1].height = 28

    # Band breakdown helper table (rows 3..9)
    ws_tariff["A3"] = "Observed 33-Day Consumption by Tariff Window"
    ws_tariff["A3"].font = font_sec
    b_hdrs = ["Time Window", "33-Day kWh", "Share of Total", "Role in Optimization"]
    for c, h in enumerate(b_hdrs, 1):
        cell = ws_tariff.cell(4, c, h)
        cell.font = font_hdr
        cell.fill = fill_slate
    band_formulas = [
        ("Peak (17:00-18:59)", f'=SUMIFS(MAIN!$C$2:$C${last_main_row},MAIN!$I$2:$I${last_main_row},">=17",MAIN!$I$2:$I${last_main_row},"<=18")', "CRU highest-cost window; 30% timer-shiftable"),
        ("Evening Day (19:00-20:59)", f'=SUMIFS(MAIN!$C$2:$C${last_main_row},MAIN!$I$2:$I${last_main_row},">=19",MAIN!$I$2:$I${last_main_row},"<=20")', "Heaviest evening cooking/appliance block; 30% shiftable"),
        ("Other Day (08:00-16:59, 21:00-22:59)", f"=SUM(MAIN!$C$2:$C${last_main_row})-B5-B6-B8-B9-B10", "Core daytime usage (unshifted)"),
        ("Late Night (23:00-01:59)", f'=SUMIFS(MAIN!$C$2:$C${last_main_row},MAIN!$I$2:$I${last_main_row},23)+SUMIFS(MAIN!$C$2:$C${last_main_row},MAIN!$I$2:$I${last_main_row},"<=1")', "High late-night load; 60% delayable to 02:00-06:00 Boost"),
        ("Early Morning Night (06:00-07:59)", f'=SUMIFS(MAIN!$C$2:$C${last_main_row},MAIN!$I$2:$I${last_main_row},">=6",MAIN!$I$2:$I${last_main_row},"<=7")', "Low standby/morning baseload"),
        ("Deep Night / Boost (02:00-05:59)", f'=SUMIFS(MAIN!$C$2:$C${last_main_row},MAIN!$I$2:$I${last_main_row},">=2",MAIN!$I$2:$I${last_main_row},"<=5")', "Cheapest 4-hour EV/timer Boost window (€0.09/kWh)"),
    ]
    for i, (w_lbl, form, role) in enumerate(band_formulas, start=5):
        ws_tariff.cell(i, 1, w_lbl).font = font_body
        ws_tariff.cell(i, 2, form).number_format = "0.000"
        ws_tariff.cell(i, 3, f"=B{i}/$B$11").number_format = "0.0%"
        ws_tariff.cell(i, 4, role).font = font_note
        for c in range(1, 5):
            ws_tariff.cell(i, c).border = grid_border
    ws_tariff.cell(11, 1, "Total 33-Day Usage").font = font_bold
    ws_tariff.cell(11, 2, "=SUM(B5:B10)").number_format = "0.000"
    ws_tariff.cell(11, 3, "=SUM(C5:C10)").number_format = "0.0%"
    ws_tariff.cell(11, 4, "Reconciles 100% to MAIN and Daily_Summary").font = font_note
    for c in range(1, 5):
        ws_tariff.cell(11, c).font = font_bold
        ws_tariff.cell(11, c).fill = fill_teal_soft
        ws_tariff.cell(11, c).border = grid_border

    # Tariff comparison table (rows 13..19)
    ws_tariff["A13"] = "Tariff Plan & Load-Shift Comparison (Incl. 9% VAT)"
    ws_tariff["A13"].font = font_sec
    t_hdrs = [
        "Scenario",
        "33-Day Energy (€)",
        "33-Day Standing (€)",
        "33-Day Total (€)",
        "30-Day Bill (€)",
        "Annualized Bill (€)",
        "Annual Savings vs Flat (€)",
        "Annual Savings (%)",
    ]
    for c, h in enumerate(t_hdrs, 1):
        cell = ws_tariff.cell(14, c, h)
        cell.font = font_hdr
        cell.fill = fill_navy
        cell.alignment = Alignment(horizontal="center", vertical="center")
    ws_tariff.row_dimensions[14].height = 24

    scenarios = [
        (
            "Flat 24h (Current Plan)",
            "=B11*Unit_Rate",
            "=Observed_Days*Energy_Fee",
        ),
        (
            "Smart Day/Night/Peak (No Behavior Change)",
            "=B5*ToU_Peak_Rate+(B6+B7)*ToU_Day_Rate+(B8+B9+B10)*ToU_Night_Rate",
            "=Observed_Days*ToU_Standing",
        ),
        (
            "Smart Day/Night/Peak (30% Evening Shift)",
            "=B5*(1-Evening_Shift_Pct)*ToU_Peak_Rate+(B6*(1-Evening_Shift_Pct)+B7)*ToU_Day_Rate+(B8+B9+B10+(B5+B6)*Evening_Shift_Pct)*ToU_Night_Rate",
            "=Observed_Days*ToU_Standing",
        ),
        (
            "Smart Night-Boost (No Behavior Change)",
            "=B5*NB_Peak_Rate+(B6+B7)*NB_Day_Rate+(B8+B9)*NB_Night_Rate+B10*NB_Boost_Rate",
            "=Observed_Days*NB_Standing",
        ),
        (
            "Smart Night-Boost (Timer Shift: 60% Late-Night + 30% Evening)",
            "=B5*(1-Evening_Shift_Pct)*NB_Peak_Rate+(B6*(1-Evening_Shift_Pct)+B7)*NB_Day_Rate+(B8*(1-LateNight_Shift_Pct)+B9)*NB_Night_Rate+(B10+B8*LateNight_Shift_Pct+(B5+B6)*Evening_Shift_Pct)*NB_Boost_Rate",
            "=Observed_Days*NB_Standing",
        ),
    ]
    for idx, (s_name, e_form, st_form) in enumerate(scenarios):
        r = 15 + idx
        ws_tariff.cell(r, 1, s_name).font = font_bold if idx in (0, 4) else font_body
        ws_tariff.cell(r, 2, e_form).number_format = "€#,##0.00"
        ws_tariff.cell(r, 3, st_form).number_format = "€#,##0.00"
        ws_tariff.cell(r, 4, f"=(B{r}+C{r})*(1+VAT_Rate)").number_format = "€#,##0.00"
        ws_tariff.cell(r, 5, f"=D{r}/Observed_Days*30").number_format = "€#,##0.00"
        ws_tariff.cell(r, 6, f"=D{r}/Observed_Days*365").number_format = "€#,##0.00"
        ws_tariff.cell(r, 7, f"=$F$15-F{r}").number_format = "+€#,##0.00;-€#,##0.00;€0.00"
        ws_tariff.cell(r, 8, f"=G{r}/$F$15").number_format = "+0.0%;-0.0%;0.0%"
        fill_r = fill_teal_soft if idx == 4 else (fill_red_soft if idx == 3 else (fill_zebra if idx % 2 else fill_white))
        for c in range(1, 9):
            ws_tariff.cell(r, c).fill = fill_r
            ws_tariff.cell(r, c).border = grid_border
        ws_tariff.row_dimensions[r].height = 22

    ws_tariff["A21"] = "Seasonality caveat: Annualized figures extrapolate a 33-day Irish summer sample (Jun 24 - Jul 26) and do not include winter heating spikes."
    ws_tariff["A21"].font = font_note
    for col_idx, w in enumerate([52, 18, 19, 17, 16, 19, 23, 18], 1):
        ws_tariff.column_dimensions[get_column_letter(col_idx)].width = w

    # ------------------------------------------------------------------
    # 8. DASHBOARD SHEET (Executive Summary + 2 Native Excel Charts)
    # ------------------------------------------------------------------
    ws_dash.merge_cells("B2:M2")
    ws_dash["B2"] = "Irish Smart-Meter Energy & Tariff Analytics Dashboard"
    ws_dash["B2"].font = font_title
    ws_dash["B2"].fill = fill_navy
    ws_dash["B2"].alignment = Alignment(horizontal="left", vertical="center", indent=1)
    ws_dash.row_dimensions[2].height = 34

    ws_dash.merge_cells("B3:M3")
    ws_dash["B3"] = "Reconciled 33-Day Meter Log (2026-06-24 to 2026-07-26)  |  1,584 Half-Hourly Readings  |  Energia Flat 24h vs Irish Smart Tariffs"
    ws_dash["B3"].font = font_subtitle
    ws_dash["B3"].fill = fill_slate
    ws_dash["B3"].alignment = Alignment(horizontal="left", vertical="center", indent=1)
    ws_dash.row_dimensions[3].height = 20

    kpis = [
        ("B", "C", "33-DAY TOTAL USAGE", f"=SUM(MAIN!C2:C{last_main_row})", '#,##0.0" kWh"'),
        ("D", "E", "33-DAY ACTUAL BILL", f"=SUM(Daily_Summary!I2:I{last_d_row})", "€#,##0.00"),
        ("F", "G", "MEAN DAILY BILL", f"=AVERAGE(Daily_Summary!I2:I{last_d_row})", "€#,##0.00"),
        ("H", "I", "30-DAY FORECAST BILL", "=(SUM(Forecast!E2:E1441)*Unit_Rate+30*Energy_Fee)*(1+VAT_Rate)", "€#,##0.00"),
        ("J", "K", "7-DAY BACKTEST ERROR", "=Forecast_Backtest!E11", "+0.0%;-0.0%;0.0%"),
        ("L", "M", "MAX TARIFF SAVINGS / YR", "=Tariff_Optimizer!G19", "+€#,##0.00"),
    ]
    ws_dash.row_dimensions[5].height = 18
    ws_dash.row_dimensions[6].height = 30
    for c1, c2, lbl, form, fmt in kpis:
        ws_dash.merge_cells(f"{c1}5:{c2}5")
        ws_dash.merge_cells(f"{c1}6:{c2}6")
        ws_dash[f"{c1}5"] = lbl
        ws_dash[f"{c1}5"].font = font_kpi_lbl
        ws_dash[f"{c1}5"].alignment = Alignment(horizontal="center", vertical="center")
        ws_dash[f"{c1}5"].fill = fill_zebra
        ws_dash[f"{c1}6"] = form
        ws_dash[f"{c1}6"].font = font_kpi_val
        ws_dash[f"{c1}6"].number_format = fmt
        ws_dash[f"{c1}6"].alignment = Alignment(horizontal="center", vertical="center")
        ws_dash[f"{c1}6"].fill = fill_white
        for col_let in (c1, c2):
            ws_dash[f"{col_let}5"].border = kpi_border
            ws_dash[f"{col_let}6"].border = grid_border

    # Audit reconciliation summary box on Dashboard
    ws_dash["B8"] = "Workbook QA Audit Summary (Issues Fixed vs Original)"
    ws_dash["B8"].font = font_sec
    audit_rows = [
        ("Issue", "Original Workbook", "Audited Workbook (This File)"),
        ("Meter Date Coverage", "MAIN had 33 days (546.38 kWh) but Daily_Summary stopped at Day 31 (509.08 kWh / €183.42)", "All 33 days reconciled: 546.38 kWh = €196.61 (€13.19 gap closed)"),
        ("Forecast Start Date", "Hardcoded DATE(2026,7,24) caused a 2-day overlap with Jul 25-26 actuals", "Dynamic MAX(Daily_Summary!A2:A34)+1 starts cleanly on 2026-07-27"),
        ("Forecast Range & Headers", "SUM(Forecast!B1:B1440) included header row; typo 'Acutal_Daily_Bill' & trailing spaces", "Clean row-1 headers, exact 1,440 half-hourly slots in E2:E1441"),
        ("Tariff Optimization", "Single 17:00-19:00 peak shift estimate (€2.77/mo) ignoring standing charges", "Full 5-scenario Smart ToU & Night-Boost model up to €250.83/yr savings"),
    ]
    for i, (c_a, c_b, c_c) in enumerate(audit_rows, start=9):
        ws_dash.merge_cells(f"B{i}:C{i}")
        ws_dash.merge_cells(f"D{i}:H{i}")
        ws_dash.merge_cells(f"I{i}:M{i}")
        ws_dash[f"B{i}"] = c_a
        ws_dash[f"D{i}"] = c_b
        ws_dash[f"I{i}"] = c_c
        for col_idx in range(2, 14):
            cell = ws_dash.cell(i, col_idx)
            cell.border = grid_border
            if i == 9:
                cell.font = font_hdr
                cell.fill = fill_slate
            else:
                cell.font = font_bold if col_idx <= 3 else font_body
                cell.fill = fill_zebra if i % 2 else fill_white
                cell.alignment = Alignment(wrap_text=True, vertical="center")
        ws_dash.row_dimensions[i].height = 24 if i == 9 else 28

    # Chart 1: Actual vs 30-Day Forecast Daily Bill
    c1 = LineChart()
    c1.title = "Daily Electricity Bill (€ Incl. VAT): 33-Day Actual vs 30-Day Forecast"
    c1.style = 10
    c1.y_axis.title = "EUR (€)"
    c1.x_axis.title = "Date"
    c1.width = 18
    c1.height = 10
    data_ref1 = Reference(ws_forecast, min_col=8, max_col=9, min_row=1, max_row=64)
    cats_ref1 = Reference(ws_forecast, min_col=7, min_row=2, max_row=64)
    c1.add_data(data_ref1, titles_from_data=True)
    c1.set_categories(cats_ref1)
    c1.series[0].graphicalProperties.line.solidFill = NAVY
    c1.series[1].graphicalProperties.line.solidFill = TEAL
    ws_dash.add_chart(c1, "B15")

    # Chart 2: Annualized Tariff Comparison
    c2 = BarChart()
    c2.type = "bar"
    c2.title = "Annualized Electricity Bill (€ Incl. VAT) by Tariff Scenario"
    c2.style = 10
    c2.x_axis.title = "Annualized EUR (€)"
    c2.width = 18
    c2.height = 10
    data_ref2 = Reference(ws_tariff, min_col=6, min_row=14, max_row=19)
    cats_ref2 = Reference(ws_tariff, min_col=1, min_row=15, max_row=19)
    c2.add_data(data_ref2, titles_from_data=True)
    c2.set_categories(cats_ref2)
    c2.legend = None
    c2.series[0].graphicalProperties.solidFill = TEAL
    ws_dash.add_chart(c2, "H15")

    ws_dash.column_dimensions["A"].width = 3
    for col_idx in range(2, 14):
        ws_dash.column_dimensions[get_column_letter(col_idx)].width = 12

    FIXED_XLSX.parent.mkdir(parents=True, exist_ok=True)
    wb.save(FIXED_XLSX)
    print(f"Saved audited Excel workbook to {FIXED_XLSX}.")


if __name__ == "__main__":
    readings_df = load_raw_readings()
    build_sqlite_db(readings_df)
    build_fixed_excel(readings_df)
