"""Bundesliga Match Intelligence dashboard.  Run:  streamlit run app/streamlit_app.py
Reads PostgreSQL only. It never calls the API."""
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

import numpy as np
import pandas as pd
import plotly.express as px
import plotly.graph_objects as go
import streamlit as st
from sqlalchemy import text

from src.db import get_engine
from src.model.probs import goal_means, scoreline_matrix, wdl_probs

st.set_page_config(page_title="Bundesliga Match Intelligence", layout="wide")


@st.cache_data(ttl=600)
def query(sql, params=None):
    with get_engine().connect() as conn:
        return pd.read_sql(text(sql), conn, params=params or {})


def seasons_for(league):
    return query("SELECT DISTINCT season_start_year FROM fact_match "
                 "WHERE league_shortcut = :l ORDER BY 1 DESC", {"l": league}
                 ).season_start_year.tolist()


def pick_league_season(key):
    c1, c2 = st.columns(2)
    league = c1.selectbox("League", ["bl1", "bl2"], key=f"{key}_l")
    seasons = seasons_for(league)
    if not seasons:
        st.warning("No data for this league yet. Run the pipeline first.")
        st.stop()
    return league, c2.selectbox("Season", seasons, key=f"{key}_s")


def page_time_machine():
    st.header("Time Machine Table")
    league, season = pick_league_season("tm")
    max_md = int(query("SELECT MAX(matchday) m FROM fact_team_match WHERE league_shortcut=:l "
                       "AND season_start_year=:s", {"l": league, "s": season}).m[0] or 1)
    md = st.slider("As of matchday", 1, max_md, max_md)
    df = query("""
        SELECT ROW_NUMBER() OVER (ORDER BY SUM(f.points) DESC, SUM(f.goals_for-f.goals_against) DESC,
               SUM(f.goals_for) DESC) AS "#", t.team_name AS team, COUNT(*) AS played,
               SUM(f.points) AS points, SUM(f.goals_for) AS gf, SUM(f.goals_against) AS ga,
               SUM(f.goals_for-f.goals_against) AS gd
        FROM fact_team_match f JOIN dim_team t USING (team_id)
        WHERE f.league_shortcut=:l AND f.season_start_year=:s AND f.matchday<=:md
        GROUP BY t.team_name ORDER BY 1""", {"l": league, "s": season, "md": md})
    st.dataframe(df, hide_index=True, width="stretch")


def page_team_profile():
    st.header("Team Profile")
    teams = query("SELECT team_id, team_name FROM dim_team ORDER BY team_name")
    name = st.selectbox("Team", teams.team_name)
    tid = int(teams.loc[teams.team_name == name, "team_id"].iloc[0])
    elo = query("SELECT kickoff_utc, rating_after FROM elo_rating WHERE team_id=:t "
                "ORDER BY kickoff_utc", {"t": tid})
    if elo.empty:
        st.info("No Elo ratings for this team yet.")
    else:
        st.plotly_chart(px.line(elo, x="kickoff_utc", y="rating_after", title="Elo rating"),
                        width="stretch")
    ha = query("""SELECT CASE WHEN is_home THEN 'Home' ELSE 'Away' END AS venue,
                  ROUND(AVG(points)::numeric,2) AS points_per_match, COUNT(*) AS matches
                  FROM fact_team_match WHERE team_id=:t GROUP BY is_home""", {"t": tid})
    c1, c2 = st.columns(2)
    c1.plotly_chart(px.bar(ha, x="venue", y="points_per_match", title="Points per match"),
                    width="stretch")
    last = query("""SELECT f.kickoff_utc::date AS date, o.team_name AS opponent,
                    CASE WHEN f.is_home THEN 'H' ELSE 'A' END AS ha,
                    f.goals_for || '-' || f.goals_against AS score,
                    CASE f.points WHEN 3 THEN 'W' WHEN 1 THEN 'D' ELSE 'L' END AS result
                    FROM fact_team_match f JOIN dim_team o ON o.team_id=f.opponent_id
                    WHERE f.team_id=:t ORDER BY f.kickoff_utc DESC LIMIT 10""", {"t": tid})
    c2.subheader("Last 10 results")
    c2.dataframe(last, hide_index=True, width="stretch")


def page_predictor():
    st.header("Match Predictor")
    params = query("SELECT param_name, value FROM model_params").set_index("param_name").value
    if params.empty:
        st.info("Model not fitted yet. Run the pipeline.")
        return
    latest = query("""SELECT DISTINCT ON (e.team_id) e.team_id, t.team_name, e.rating_after AS rating
                      FROM elo_rating e JOIN dim_team t USING (team_id)
                      WHERE e.team_id IN (
                        SELECT home_team_id FROM fact_match
                        WHERE season_start_year = (SELECT MAX(season_start_year) FROM fact_match)
                        UNION SELECT away_team_id FROM fact_match
                        WHERE season_start_year = (SELECT MAX(season_start_year) FROM fact_match))
                      ORDER BY e.team_id, e.kickoff_utc DESC""").sort_values("team_name")
    st.caption("Teams from the latest season of both leagues, with their current Elo.")
    c1, c2 = st.columns(2)
    home = c1.selectbox("Home team", latest.team_name, index=0)
    away = c2.selectbox("Away team", latest.team_name, index=min(1, len(latest) - 1))
    if home == away:
        st.warning("Pick two different teams.")
        return
    rating = latest.set_index("team_name").rating
    raw_diff = float(rating[home] - rating[away])
    p = wdl_probs([raw_diff + params["home_bonus"]], params["theta"])[0]
    m1, m2, m3 = st.columns(3)
    m1.metric(f"{home} win", f"{p[0]:.1%}")
    m2.metric("Draw", f"{p[1]:.1%}")
    m3.metric(f"{away} win", f"{p[2]:.1%}")
    st.caption(f"Latest Elo: {home} {rating[home]:.0f}, {away} {rating[away]:.0f}. "
               "Win/draw/loss use the ordered-logit Elo model; the scoreline grid below uses a "
               "separate Poisson goal model, so their implied result odds differ slightly.")
    lh, la = goal_means(raw_diff, params)
    grid = scoreline_matrix(float(lh), float(la), 6)
    fig = px.imshow(grid, x=list(range(7)), y=list(range(7)), text_auto=".1%", aspect="auto",
                    labels={"x": f"{away} goals", "y": f"{home} goals", "color": "prob"})
    st.plotly_chart(fig, width="stretch")
    top = np.dstack(np.unravel_index(np.argsort(-grid.ravel())[:3], grid.shape))[0]
    st.write("Most likely scorelines: " + ", ".join(f"{h}-{a} ({grid[h, a]:.1%})" for h, a in top))


def page_title_race():
    st.header("Title and Relegation Race")
    league, season = pick_league_season("tr")
    df = query("""SELECT s.as_of_matchday, t.team_name, s.expected_points, s.p_title::float p_title,
                  s.p_top4::float p_top4, s.p_relegation::float p_relegation
                  FROM sim_results s JOIN dim_team t USING (team_id)
                  WHERE s.league_shortcut=:l AND s.season_start_year=:s
                  ORDER BY s.as_of_matchday""", {"l": league, "s": season})
    if df.empty:
        st.info("No simulations for this season. Run: python -m src.model.simulate "
                f"--league {league} --season {season} --all")
        return
    metric = st.radio("Probability", ["p_title", "p_top4", "p_relegation"], horizontal=True)
    last = df[df.as_of_matchday == df.as_of_matchday.max()].sort_values(metric, ascending=False)
    top_teams = df.groupby("team_name")[metric].max().nlargest(5).index.tolist()
    teams = st.multiselect("Teams", sorted(df.team_name.unique()), default=top_teams)
    st.plotly_chart(px.line(df[df.team_name.isin(teams)], x="as_of_matchday", y=metric,
                            color="team_name"), width="stretch")
    st.dataframe(last, hide_index=True, width="stretch")


def page_home_advantage():
    st.header("Home Advantage Lab")
    df = query("""SELECT league_shortcut, season_start_year,
                  ROUND(100.0*AVG((home_goals_ft>away_goals_ft)::int),1)::float AS home_win_pct
                  FROM fact_match WHERE is_finished AND home_goals_ft IS NOT NULL
                  GROUP BY 1,2 ORDER BY 1,2""")
    league = st.radio("League", ["bl1", "bl2"], horizontal=True)
    d = df[df.league_shortcut == league].copy()
    d["period"] = np.where(d.season_start_year == 2020, "2020/21 (mostly empty stadiums)", "other")
    st.plotly_chart(px.bar(d, x="season_start_year", y="home_win_pct", color="period",
                           color_discrete_map={"other": "#4c78a8",
                                               "2020/21 (mostly empty stadiums)": "#e45756"}),
                    width="stretch")
    st.caption("Highlighted: 2020/21, played mostly without spectators. Compare it with the seasons around it; see query Q3.")


def page_report_card():
    st.header("Model Report Card")
    m = query("SELECT * FROM model_metrics")
    if m.empty:
        st.info("No metrics yet. Run the pipeline.")
        return
    wide = m[m.scope.isin(["train", "test"])].pivot_table(
        index=["scope", "metric"], columns="model_name", values="value").reset_index()
    st.subheader("Train vs test (lower Brier is better)")
    st.dataframe(wide, hide_index=True, width="stretch")
    by_season = m[(m.metric == "brier") & m.scope.str.startswith("season_")]
    if not by_season.empty:
        st.plotly_chart(px.bar(by_season, x="scope", y="value", color="model_name",
                               barmode="group", title="Brier score by test season"),
                        width="stretch")
    cal = query("SELECT * FROM model_calibration WHERE n > 0")
    if not cal.empty:
        fig = px.scatter(cal, x="mean_predicted", y="actual_freq", color="outcome", size="n",
                         title="Calibration on test seasons")
        fig.add_trace(go.Scatter(x=[0, 1], y=[0, 1], mode="lines", name="perfect",
                                 line=dict(dash="dash", color="grey")))
        st.plotly_chart(fig, width="stretch")
        st.dataframe(cal, hide_index=True, width="stretch")


def page_data_health():
    st.header("Data Health")
    st.subheader("Pipeline runs")
    st.dataframe(query("SELECT * FROM etl_run_log ORDER BY run_id DESC LIMIT 30"),
                 hide_index=True, width="stretch")
    st.subheader("Latest data-quality results")
    st.dataframe(query("""SELECT * FROM dq_results WHERE run_id IN
                          (SELECT run_id FROM etl_run_log WHERE pipeline_step IN ('dq_core','dq_mart')
                           ORDER BY run_id DESC LIMIT 2) ORDER BY check_id"""),
                 hide_index=True, width="stretch")
    st.subheader("Season completeness")
    st.dataframe(query("SELECT * FROM v_season_completeness ORDER BY 1,2"),
                 hide_index=True, width="stretch")
    st.subheader("Points exceptions (official vs rebuilt table)")
    st.dataframe(query("""SELECT v.league_shortcut, v.season_start_year, t.team_name,
                          v.official_points, v.computed_points, v.points_diff, d.reason
                          FROM table_validation v JOIN dim_team t USING (team_id)
                          LEFT JOIN documented_exception d USING (league_shortcut, season_start_year, team_id)
                          WHERE v.points_diff <> 0 ORDER BY 1,2"""),
                 hide_index=True, width="stretch")


PAGES = {"Time Machine Table": page_time_machine, "Team Profile": page_team_profile,
         "Match Predictor": page_predictor, "Title Race": page_title_race,
         "Home Advantage Lab": page_home_advantage, "Model Report Card": page_report_card,
         "Data Health": page_data_health}
choice = st.sidebar.radio("Page", list(PAGES))
try:
    PAGES[choice]()
except Exception as error:  # noqa: BLE001 - show DB problems instead of a stack trace
    st.error(f"Could not load this page: {error}")
