import os
from datetime import datetime

import pandas as pd
import plotly.express as px
import requests
import streamlit as st
from dotenv import load_dotenv

st.set_page_config(page_title="Sekoia Live Dashboard", page_icon="🛡️", layout="wide")
load_dotenv()

API_KEY = os.getenv("SEKOIA_API_KEY")
BASE_URL = os.getenv("SEKOIA_BASE_URL", "https://api.sekoia.io")
URGENCY_COLOURS = {"Low": "#2e7d32", "Medium": "#f9a825", "High": "#ef6c00", "Critical": "#c62828"}

def fetch_alerts():
    headers = {"Authorization": f"Bearer {API_KEY}"}
    alerts, offset = [], 0
    while offset < 500:
        r = requests.get(f"{BASE_URL}/v1/sic/alerts", headers=headers,
                         params={"limit": 100, "offset": offset}, timeout=30)
        r.raise_for_status()
        items = r.json().get("items", [])
        alerts += items
        if len(items) < 100:
            break
        offset += 100

    df = pd.json_normalize(alerts)
    df["created_at"] = pd.to_datetime(df["created_at"], unit="s")
    df["urgency_level"] = pd.cut(df["urgency.value"], bins=[-1, 39, 59, 79, 100],
                                 labels=["Low", "Medium", "High", "Critical"])
    return df


def top_threats(df):
    names = [t.get("name", "Unknown")
             for ttps in df["ttps"] if isinstance(ttps, list) for t in ttps]
    return pd.Series(names, dtype=str).value_counts().head(8)

st.sidebar.title("🛡️ Sekoia Live")
live = st.sidebar.toggle("Live updates", value=True)
every = st.sidebar.select_slider("Refresh every", options=[10, 30, 60, 120], value=30,
                                 format_func=lambda s: f"{s} sec")
st.sidebar.divider()
st.sidebar.subheader("Filters")
min_urgency = st.sidebar.slider("Minimum urgency", 0, 100, 0, step=10)
hide_closed = st.sidebar.checkbox("Hide closed alerts", value=False)

@st.fragment(run_every=every if live else None)
def dashboard():
    df = fetch_alerts()

    # Pop-up when new alerts arrive
    seen = st.session_state.get("seen_ids")
    current = set(df["uuid"])
    if seen is not None:
        new = df[df["uuid"].isin(current - seen)]
        for _, a in new.iterrows():
            st.toast(f"🚨 New alert: {a['rule.name']} (urgency {a['urgency.value']})")
    st.session_state["seen_ids"] = current

    # Filters
    df = df[df["urgency.value"] >= min_urgency]
    if hide_closed:
        df = df[~df["status.name"].isin(["Closed", "Rejected"])]

    # Header
    left, right = st.columns([3, 1])
    left.title("Security overview")
    status_dot = "🟢 Live" if live else "⏸️ Paused"
    right.markdown(f"**{status_dot}**  \nUpdated {datetime.now():%H:%M:%S}")

    if df.empty:
        st.info("No alerts match the current filters.")
        return

    # Number tiles (with change vs previous 24h)
    latest = df["created_at"].max()
    last_24 = df[df["created_at"] > latest - pd.Timedelta(hours=24)]
    prev_24 = df[(df["created_at"] <= latest - pd.Timedelta(hours=24)) &
                 (df["created_at"] > latest - pd.Timedelta(hours=48))]

    k1, k2, k3, k4 = st.columns(4)
    k1.metric("Alerts (last 24h)", len(last_24), delta=len(last_24) - len(prev_24), delta_color="inverse")
    k2.metric("Ongoing", int((df["status.name"] == "Ongoing").sum()))
    k3.metric("Critical (80+)", int((df["urgency.value"] >= 80).sum()))
    k4.metric("Median time to detect", f"{df['time_to_detect'].median():.0f} sec")
    st.divider()

    c1, c2, c3 = st.columns([1, 1, 2])
    with c1:
        fig = px.pie(df, names="status.name", hole=0.6, title="By status")
        fig.update_layout(height=320, margin=dict(t=40, b=0, l=0, r=0))
        st.plotly_chart(fig, use_container_width=True)
    with c2:
        fig = px.pie(df, names="urgency_level", hole=0.6, title="By urgency",
                     color="urgency_level", color_discrete_map=URGENCY_COLOURS)
        fig.update_layout(height=320, margin=dict(t=40, b=0, l=0, r=0))
        st.plotly_chart(fig, use_container_width=True)
    with c3:
        per_hour = (df.set_index("created_at").resample("h")["urgency_level"]
                    .value_counts().reset_index(name="alerts"))
        fig = px.bar(per_hour, x="created_at", y="alerts", color="urgency_level",
                     color_discrete_map=URGENCY_COLOURS, title="Alerts over time")
        fig.update_layout(height=320, margin=dict(t=40, b=0, l=0, r=0),
                          xaxis_title=None, legend_title=None)
        st.plotly_chart(fig, use_container_width=True)

    c4, c5 = st.columns(2)
    with c4:
        threats = top_threats(df)
        if not threats.empty:
            fig = px.bar(threats.sort_values(), orientation="h", title="Top observed threats")
            fig.update_layout(height=360, showlegend=False, xaxis_title="Alerts", yaxis_title=None)
            st.plotly_chart(fig, use_container_width=True)
    with c5:
        fig = px.sunburst(df, path=["alert_type.category", "rule.name"],
                          title="Alert types (click to zoom)")
        fig.update_layout(height=360, margin=dict(t=40, b=0, l=0, r=0))
        st.plotly_chart(fig, use_container_width=True)

    st.subheader("Latest alerts")
    feed = df.sort_values("created_at", ascending=False)[
        ["created_at", "rule.name", "urgency.value", "status.name", "alert_type.category"]]
    st.dataframe(
        feed, hide_index=True, use_container_width=True, height=360,
        column_config={
            "created_at": st.column_config.DatetimeColumn("Time", format="DD/MM HH:mm:ss"),
            "rule.name": "Alert",
            "urgency.value": st.column_config.ProgressColumn("Urgency", min_value=0, max_value=100, format="%d"),
            "status.name": "Status",
            "alert_type.category": "Type",
        },
    )


if not API_KEY:
    st.error("No API key found. Add SEKOIA_API_KEY to your .env file.")
else:
    dashboard()
