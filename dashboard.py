"""Streamlit dashboard.  Run:  streamlit run dashboard.py"""
import pandas as pd
import streamlit as st

from src import analytics, config, database as db, etl_pipeline, monitor, reporter
from src.api_client import MockWeatherClient, OpenWeatherMapClient, WeatherAPIError

st.set_page_config(page_title="Weather Data Pipeline", page_icon="🌤️", layout="wide")


def query(sql, params=()):
    """Fresh read-only connection per query (SQLite connections are thread-bound)."""
    conn = db.connect()
    try:
        return pd.read_sql_query(sql, conn, params=params)
    finally:
        conn.close()


@st.cache_data(ttl=30)
def cached(sql, params=()):
    return query(sql, params)


conn = db.connect()
db.init_db(conn)

# ---------------------------------------------------------------- sidebar
st.sidebar.title("🌤️ Weather Pipeline")
mock = st.sidebar.toggle("Use mock data", value=not config.API_KEY,
                         help="Synthetic data; no API key needed")
if not mock and not config.API_KEY:
    st.sidebar.warning("OPENWEATHER_API_KEY not set - enable mock data or add it to .env")

if st.sidebar.button("▶ Run pipeline now", width="stretch"):
    try:
        client = MockWeatherClient() if mock else OpenWeatherMapClient()
        with st.spinner("Collecting..."):
            s = etl_pipeline.run_pipeline(conn, client, trigger="manual")
        monitor.write_status_file(conn)
        st.cache_data.clear()
        msg = f"Run {s.run_id}: {s.status} - loaded {s.loaded}, duplicates {s.duplicates}, rejected {s.rejected}"
        (st.sidebar.success if s.status == "success" else st.sidebar.warning)(msg)
    except WeatherAPIError as exc:
        st.sidebar.error(str(exc))

if st.sidebar.button("🔄 Refresh", width="stretch"):
    st.cache_data.clear()

if st.sidebar.button("📝 Generate report", width="stretch"):
    st.sidebar.success(f"Saved {reporter.generate_daily_report(conn)}")

total = conn.execute("SELECT COUNT(*) FROM weather_data").fetchone()[0]
if total == 0:
    st.title("Weather Data Pipeline System")
    st.info("The database is empty. Click **Run pipeline now** (with mock data on), or run "
            "`python -m src.main backfill` for a year of demo history.")
    st.stop()

cities = [r[0] for r in conn.execute("SELECT city_name FROM cities ORDER BY city_name")]
tab_over, tab_trend, tab_analysis, tab_hist, tab_pipe = st.tabs(
    ["📍 Overview", "📈 Trends", "🔍 Analysis", "🏛️ Historical 1990-2022", "🛠️ Pipeline health"])

# ---------------------------------------------------------------- overview
with tab_over:
    checks = monitor.health_checks(conn)
    health = monitor.overall(checks)
    last = conn.execute("SELECT * FROM pipeline_runs WHERE trigger NOT IN ('backfill','import') ORDER BY run_id DESC LIMIT 1").fetchone()
    cov = monitor.validators.coverage(conn, 24, config.COLLECTION_INTERVAL_MINUTES)

    c1, c2, c3, c4 = st.columns(4)
    c1.metric("System health", {"OK": "✅ OK", "WARN": "⚠️ WARN", "FAIL": "❌ FAIL"}[health])
    c2.metric("Last run", last["status"].capitalize() if last else "never",
              last["started_at"].replace("T", " ").rstrip("Z") if last else None, delta_color="off")
    c3.metric("Total records", f"{total:,}", f"{len(cities)} cities", delta_color="off")
    c4.metric("Coverage (24h)", f"{cov['pct']}%")

    st.subheader("Current weather")
    snap = pd.DataFrame([dict(r) for r in reporter.latest_snapshot(conn)])
    snap.columns = ["City", "Temp °C", "Humidity %", "Pressure hPa", "Wind m/s", "Observed (UTC)", "Condition"]
    st.dataframe(snap[["City", "Temp °C", "Humidity %", "Pressure hPa", "Wind m/s", "Condition", "Observed (UTC)"]],
                 hide_index=True, width="stretch")
    st.bar_chart(snap.set_index("City")["Temp °C"])

    st.subheader("Alerts (last 24h)")
    alerts = reporter.recent_alerts(conn, 24)
    if alerts:
        st.dataframe(pd.DataFrame([dict(a) for a in alerts]).rename(columns={"message": "Alert", "observed_at": "Observed (UTC)"}),
                     hide_index=True, width="stretch")
    else:
        st.success("No active alerts")

# ---------------------------------------------------------------- trends
with tab_trend:
    col_a, col_b = st.columns([2, 1])
    sel = col_a.multiselect("Cities", cities, default=cities[:3])
    days = col_b.slider("Days", 7, 365, 30)
    if sel:
        ph = ",".join("?" * len(sel))
        df = cached(f"""SELECT c.city_name, w.observed_at, w.temperature_c, w.humidity, w.rain_1h_mm, w.wind_speed_mps
                        FROM weather_data w JOIN cities c USING (city_id)
                        WHERE c.city_name IN ({ph})
                          AND w.observed_at >= strftime('%Y-%m-%dT%H:%M:%SZ','now',?)""", (*sel, f"-{days} days"))
        df["observed_at"] = pd.to_datetime(df["observed_at"])
        daily = df.assign(day=df["observed_at"].dt.date).groupby(["day", "city_name"]).agg(
            temp=("temperature_c", "mean"), humidity=("humidity", "mean"), rain=("rain_1h_mm", "sum")).reset_index()
        st.subheader("Daily average temperature (°C)")
        st.line_chart(daily.pivot(index="day", columns="city_name", values="temp"))
        l, r = st.columns(2)
        l.subheader("Daily average humidity (%)")
        l.line_chart(daily.pivot(index="day", columns="city_name", values="humidity"))
        r.subheader("Daily rainfall (mm)")
        r.bar_chart(daily.pivot(index="day", columns="city_name", values="rain"))
    else:
        st.info("Select at least one city.")

# ---------------------------------------------------------------- analysis
with tab_analysis:
    st.subheader("1. Which city has the highest average temperature?")
    q1 = pd.DataFrame([dict(r) for r in analytics.avg_temperature_by_city(conn)])
    st.success(f"**{q1.iloc[0]['city_name']}** - {q1.iloc[0]['avg_temp_c']} °C average")
    st.bar_chart(q1.set_index("city_name")["avg_temp_c"])

    st.subheader("2. Temperature trend, last 30 days")
    t = pd.DataFrame(analytics.daily_temperature_trend(conn, 30))
    if len(t):
        st.line_chart(t.set_index("day")[["avg_temp_c", "moving_avg_7d"]])
        st.caption(f"Trend slope: {analytics.trend_slope(t.to_dict('records')):+.3f} °C/day")

    st.subheader("3. Humidity vs rainfall correlation")
    corr = analytics.humidity_rainfall_correlation(conn)
    st.metric("Pearson r (all readings)", "n/a" if corr["overall"] is None else f"{corr['overall']:+.3f}")
    st.bar_chart(pd.Series({k: v for k, v in corr["by_city"].items() if v is not None}, name="r"))

    st.subheader("4. Seasonal extremes")
    st.dataframe(pd.DataFrame([dict(r) for r in analytics.seasonal_extremes(conn)]),
                 hide_index=True, width="stretch")

    st.subheader("5. Peak temperature hour (local time)")
    st.dataframe(pd.DataFrame(analytics.peak_temperature_hours(conn)), hide_index=True, width="stretch")

# ---------------------------------------------------------------- historical (real station data)
with tab_hist:
    cov_rows = analytics.hist_coverage(conn)
    if not cov_rows:
        st.info("No historical data yet. Run `python -m src.main import-history`.")
    else:
        st.caption("Real daily station data (dataset/Temperature_And_Precipitation_Cities_IN). Unlike the "
                   "other tabs, this is not synthetic. Precipitation is blank on 40-50% of days in the source, "
                   "so rainfall figures count only days with a reading.")
        st.dataframe(pd.DataFrame([dict(r) for r in cov_rows]).rename(columns={
            "city_name": "City", "first_day": "From", "last_day": "To", "days": "Days",
            "precip_recorded_pct": "Precip recorded %"}), hide_index=True, width="stretch")

        hcities = [r["city_name"] for r in cov_rows]
        hc = st.selectbox("City", hcities, key="hist_city")

        st.subheader("Highest average temperature, all years")
        q = pd.DataFrame([dict(r) for r in analytics.hist_avg_temp_by_city(conn)])
        st.success(f"**{q.iloc[0]['city_name']}** - {q.iloc[0]['avg_temp_c']} °C average")
        st.bar_chart(q.set_index("city_name")[["avg_tmin", "avg_temp_c", "avg_tmax"]])

        yearly = pd.DataFrame([dict(r) for r in analytics.hist_yearly(conn, hc)])
        l, r = st.columns(2)
        l.subheader(f"{hc}: yearly average temperature (°C)")
        l.line_chart(yearly[yearly["days"] >= 330].set_index("year")["avg_temp_c"])
        r.subheader(f"{hc}: average climate by month")
        mon = pd.DataFrame([dict(x) for x in analytics.hist_monthly(conn, hc)]).set_index("month")
        r.line_chart(mon[["avg_tmin", "avg_temp_c", "avg_tmax"]])
        st.subheader(f"{hc}: average daily rainfall by month (mm, days with a reading)")
        st.bar_chart(mon["avg_daily_precip_mm"])

        st.subheader(f"{hc}: last 30 days of data")
        trend = pd.DataFrame(analytics.hist_recent_trend(conn, hc, 30))
        if len(trend):
            st.line_chart(trend.set_index("day")[["avg_temp_c", "moving_avg_7d"]])
            st.caption(f"Latest data: {trend['day'].iloc[-1]} (source files end in 2022)")

        l, r = st.columns(2)
        l.subheader("Warming trend (°C per decade)")
        warm = pd.DataFrame(analytics.hist_warming_trend(conn))
        l.bar_chart(warm.set_index("city")["slope_c_per_decade"])
        r.subheader("Seasonal extremes")
        r.dataframe(pd.DataFrame([dict(x) for x in analytics.hist_seasonal_extremes(conn) if x["city_name"] == hc]),
                    hide_index=True, width="stretch")
        st.subheader("Record days")
        st.dataframe(pd.DataFrame([dict(x) for x in analytics.hist_records(conn)]), hide_index=True,
                     width="stretch")
        st.caption("Extreme values come from the source as-is (daily rainfall of 300 mm+ is flagged in "
                   "data_quality_issues). Impossible tmin/tmax readings were blanked on import.")

# ---------------------------------------------------------------- pipeline health
with tab_pipe:
    st.subheader("Health checks")
    icon = {"OK": "✅", "WARN": "⚠️", "FAIL": "❌"}
    for name, status, detail in monitor.health_checks(conn):
        st.write(f"{icon[status]} **{name}** - {detail}")

    st.subheader("Recent runs")
    st.dataframe(query("""SELECT run_id, trigger, started_at, status, cities_requested AS cities,
                          records_extracted AS extracted, records_loaded AS loaded,
                          records_rejected AS rejected, error_message
                          FROM pipeline_runs ORDER BY run_id DESC LIMIT 20"""),
                 hide_index=True, width="stretch")

    st.subheader("Data quality issues")
    q = query("""SELECT check_name, severity, COUNT(*) AS count FROM data_quality_issues
                 GROUP BY 1, 2 ORDER BY count DESC""")
    if len(q):
        l, r = st.columns([1, 2])
        l.dataframe(q, hide_index=True, width="stretch")
        r.bar_chart(q.set_index("check_name")["count"])
        with st.expander("Latest 50 issues"):
            st.dataframe(query("""SELECT created_at, city_name, check_name, severity, details
                                  FROM data_quality_issues ORDER BY issue_id DESC LIMIT 50"""),
                         hide_index=True, width="stretch")
    else:
        st.success("No issues recorded")

conn.close()
