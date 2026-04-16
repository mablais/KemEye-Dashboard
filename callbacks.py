# callbacks.py
# Dash callbacks — données stockées côté serveur, seul un UUID circule dans dcc.Store

from dash import Input, Output, State, callback_context, no_update, html
from dash.exceptions import PreventUpdate
import pandas as pd
from datetime import datetime, timedelta, timezone
from zoneinfo import ZoneInfo

TZ_LOCAL = ZoneInfo("America/Montreal")   # GMT-5 (EST) / GMT-4 (EDT)

def to_local(ts) -> datetime:
    """Convertit un timestamp UTC en heure locale (America/Montreal)."""
    if isinstance(ts, pd.Timestamp):
        return ts.tz_convert(TZ_LOCAL)
    if hasattr(ts, 'tzinfo') and ts.tzinfo:
        return ts.astimezone(TZ_LOCAL)
    return ts
import plotly.graph_objects as go

from config import (
    DARK, TEXT, MUTED, ACCENT, BORDER, SURFACE, PALETTE,
    MAX_SELECTED_TAGS, C_EWON_NAME, C_TAG_NAME, C_EWON_ID,
    C_TIMESTAMP, C_VALUE, C_QUALITY, TAG_CONVERSIONS, TAG_FILTERS,
    TAG_EMPHASIS, TAG_BIT_FIELDS, TAG_TEXT_ENCODED, ALL_COLS, _now_utc,
)
from database import _kv_set, cache_stats, _db_invalidate_day
from azure_client import load_azure_data, get_all_partition_keys
from server_store import store_put, store_get, store_stats


# ── Helpers ───────────────────────────────────────────────────────────────────
def ts_to_unix(dt) -> int:
    return int(pd.Timestamp(dt).timestamp())

def unix_to_ts(unix: int) -> datetime:
    return datetime.fromtimestamp(unix, tz=timezone.utc).astimezone(TZ_LOCAL)

def make_hour_marks(t_min, t_max) -> dict:
    marks  = {}
    total_h = (ts_to_unix(t_max) - ts_to_unix(t_min)) / 3600
    step_h  = 1 if total_h <= 12 else (2 if total_h <= 24 else 4)
    t     = pd.Timestamp(t_min).ceil("h")
    t_end = pd.Timestamp(t_max)
    while t <= t_end:
        t_local = t.tz_convert(TZ_LOCAL) if t.tzinfo else t
        marks[int(t.timestamp())] = t_local.strftime("%H:%M")
        t += pd.Timedelta(hours=step_h)
    t_min_local = pd.Timestamp(t_min).tz_convert(TZ_LOCAL) if pd.Timestamp(t_min).tzinfo else pd.Timestamp(t_min)
    t_max_local = pd.Timestamp(t_max).tz_convert(TZ_LOCAL) if pd.Timestamp(t_max).tzinfo else pd.Timestamp(t_max)
    marks[ts_to_unix(t_min)] = t_min_local.strftime("%H:%M")
    marks[ts_to_unix(t_max)] = t_max_local.strftime("%H:%M")
    return marks

def _base_layout(title="", n_days=1) -> dict:
    """n_days adapte la densité de l'axe X. Les couleurs suivent le thème système via JS."""
    if n_days <= 1:
        dtick, tick_fmt = 3600000 * 2,  "%H:%M"
    elif n_days <= 7:
        dtick, tick_fmt = 3600000 * 12, "%d/%m %H:%M"
    elif n_days <= 30:
        dtick, tick_fmt = 86400000,     "%d/%m"
    else:
        dtick, tick_fmt = 86400000 * 3, "%d/%m"

    return dict(
        paper_bgcolor=DARK,
        plot_bgcolor=DARK,
        font=dict(family="Consolas, monospace", color=TEXT, size=11),
        title=dict(text=title, font=dict(size=13, color=MUTED)) if title else {},
        xaxis=dict(
            gridcolor=BORDER, gridwidth=0.5, color=MUTED,
            tickfont=dict(color=MUTED, size=9), tickangle=-45,
            dtick=dtick, tickformat=tick_fmt,
            showline=True, linecolor=BORDER, zeroline=False, type="date",
        ),
        yaxis=dict(
            gridcolor=BORDER, gridwidth=0.5, color=MUTED,
            tickfont=dict(color=MUTED, size=9),
            zeroline=False,
        ),
        margin=dict(l=55, r=55, t=25, b=55),
        hovermode="x unified",
        hoverlabel=dict(bgcolor=SURFACE, bordercolor=BORDER,
                        font=dict(color=TEXT, size=11, family="Consolas, monospace")),
        legend=dict(orientation="h", yanchor="bottom", y=1.02,
                    xanchor="right", x=1,
                    font=dict(size=10, color=TEXT),
                    bgcolor="rgba(0,0,0,0)"),
        autosize=True,
    )

def apply_tag_conversion(tag_name: str, values: pd.Series):
    key = tag_name.lower().strip()
    if key in TAG_FILTERS:
        flt    = TAG_FILTERS[key]
        values = values.copy()
        if "max" in flt: values = values.where(values <= flt["max"])
        if "min" in flt: values = values.where(values >= flt["min"])
    cfg = TAG_CONVERSIONS.get(key)
    if cfg is None:
        return values, None
    return values * cfg["slope"] + cfg["offset"], cfg

def _hex_to_rgba(hex_color: str, alpha: float = 1.0) -> str:
    h = hex_color.lstrip("#")
    r, g, b = int(h[0:2], 16), int(h[2:4], 16), int(h[4:6], 16)
    return f"rgba({r},{g},{b},{alpha})"


def _decode_bits(value: float, bit_labels: list[str]) -> str:
    """
    Décode un entier en liste des bits actifs avec leur label.
    Retourne une chaîne HTML pour le hover Plotly.
    Ex: 0b0000_0000_0000_0101 → "● Sensor Error\n● Enclosure High Temp"
    """
    try:
        v = int(value)
    except (ValueError, TypeError):
        return ""
    if v == 0:
        return "✅ Aucune erreur active"
    active = []
    for i, label in enumerate(bit_labels):
        if v & (1 << i):
            active.append(f"⚠ {label}")
    return "<br>".join(active) if active else "✅ Aucune erreur active"


# ── register_callbacks ────────────────────────────────────────────────────────
def register_callbacks(app):

    # ── Raccourcis plage ─────────────────────────────────────────────────────
    @app.callback(
        [Output("date-picker", "value", allow_duplicate=True),
         Output("date-end",    "value", allow_duplicate=True)],
        [Input("btn-range-1",  "n_clicks"), Input("btn-range-7",  "n_clicks"),
         Input("btn-range-14", "n_clicks"), Input("btn-range-30", "n_clicks"),
         Input("btn-range-90", "n_clicks")],
        prevent_initial_call=True,
    )
    def set_date_range(n1, n7, n14, n30, n90):
        trig = callback_context.triggered[0]["prop_id"].split(".")[0]
        days = {"btn-range-1":1,"btn-range-7":7,"btn-range-14":14,
                "btn-range-30":30,"btn-range-90":90}.get(trig, 7)
        today     = _now_utc.strftime("%Y-%m-%d")
        new_start = (_now_utc - timedelta(days=days-1)).strftime("%Y-%m-%d")
        return new_start, today

    # ── Chargement des données → stockage serveur, UUID dans dcc.Store ─────────
    @app.callback(
        [Output("time-slider",  "min"),
         Output("time-slider",  "max"),
         Output("time-slider",  "value"),
         Output("time-slider",  "marks"),
         Output("load-status",  "children"),
         Output("header-date",  "children"),
         Output("data-store",   "data")],
        Input("btn-refresh", "n_clicks"),           # UNIQUEMENT btn-refresh
        [State("date-picker",   "value"),
         State("date-end",      "value"),
         State("tag-checklist", "value"),
         State("data-store",    "data")],
        prevent_initial_call=True,
    )
    def load_data(n_clicks, date_val, end_val, selected_tags, old_store_id):

        if not n_clicks:
            raise PreventUpdate

        if not selected_tags:
            return 0, 0, [0,0], {}, "⚠ Sélectionnez des capteurs", "", None

        date_val = date_val or _now_utc.strftime("%Y-%m-%d")
        end_val  = end_val  or date_val


        try:
            day_s = datetime.fromisoformat(date_val).replace(tzinfo=timezone.utc)
        except Exception:
            day_s = _now_utc.replace(hour=0, minute=0, second=0, microsecond=0)
        try:
            day_e = datetime.fromisoformat(end_val).replace(tzinfo=timezone.utc)
        except Exception:
            day_e = day_s

        if day_e < day_s:
            day_e = day_s

        t_s = day_s.replace(hour=0,  minute=0,  second=0,  microsecond=0)
        t_e = day_e.replace(hour=23, minute=59, second=59, microsecond=0)
        n_days = (t_e - t_s).days + 1

        # Chargement jour par jour — exploite le cache SQLite
        # (Le cache n'est invalidé que si l'utilisateur maintient Shift + CHARGER,
        #  fonctionnalité future — pour l'instant on fait confiance au cache)
        if n_days > 1:
            all_dfs = []
            for _d in pd.date_range(t_s.date(), t_e.date(), freq="D"):
                _ds = _d.to_pydatetime().replace(tzinfo=timezone.utc)
                _de = _ds.replace(hour=23, minute=59, second=59)
                df_day = load_azure_data(partition_keys=selected_tags, start=_ds, end=_de)
                if not df_day.empty:
                    all_dfs.append(df_day)
            df = pd.concat(all_dfs, ignore_index=True) if all_dfs else pd.DataFrame(columns=ALL_COLS)
        else:
            df = load_azure_data(partition_keys=selected_tags, start=t_s, end=t_e)

        df[C_TIMESTAMP] = pd.to_datetime(df[C_TIMESTAMP], utc=True, errors="coerce")
        df = df.dropna(subset=[C_TIMESTAMP])

        if df.empty:
            header = (f"{t_s.strftime('%d/%m')} → {t_e.strftime('%d/%m/%Y')} ({n_days}j)"
                      if n_days > 1 else t_s.strftime("%A %d %B %Y").upper())
            return 0, 0, [0,0], {}, "⚠ Aucune donnée", header, None

        # Ajouter le label
        if C_EWON_NAME in df.columns and C_TAG_NAME in df.columns:
            df["_label"] = df[C_EWON_NAME].fillna("") + "  ·  " + df[C_TAG_NAME].fillna("")
        else:
            df["_label"] = df.index.astype(str)

        # Convertir en heure locale (GMT-5/GMT-4) pour l'affichage
        df[C_TIMESTAMP] = df[C_TIMESTAMP].dt.tz_convert(TZ_LOCAL)

        # ── Stocker côté serveur — NE PAS envoyer le DataFrame au navigateur ──
        store_id = store_put(df)
        print(f"    {store_stats()}")

        t_min = df[C_TIMESTAMP].min()
        t_max = df[C_TIMESTAMP].max()
        min_u = ts_to_unix(t_min)
        max_u = ts_to_unix(t_max)
        marks = make_hour_marks(t_min, t_max)

        n_tags = df[C_TAG_NAME].nunique() if C_TAG_NAME in df.columns else "?"
        header = (f"{t_s.strftime('%d/%m')} → {t_e.strftime('%d/%m/%Y')} ({n_days}j)"
                  if n_days > 1 else t_s.strftime("%A %d %B %Y").upper())
        status = f"✅ {len(df):,} pts · {n_tags} tags · {cache_stats()}"

        return min_u, max_u, [min_u, max_u], marks, status, header, store_id

    # ── Cacher le placeholder quand des données sont chargées ──────────────────
    @app.callback(
        [Output("chart-placeholder", "style"),
         Output("main-chart",        "style")],
        Input("data-store", "data"),
        prevent_initial_call=True,
    )
    def toggle_chart_visibility(store_id):
        if store_id:
            return {"display": "none"}, {"display": "block", "width": "100%",
                                          "height": "calc(100vh - 210px)"}
        return ({"display":"flex","alignItems":"center","justifyContent":"center",
                 "height":"calc(100vh - 210px)","color":MUTED,"fontSize":"13px",
                 "letterSpacing":"2px","flexDirection":"column","gap":"12px"},
                {"display": "none"})

    # ── Graphique — lit le DataFrame depuis le store serveur ──────────────────
    @app.callback(
        [Output("main-chart",        "figure"),
         Output("slider-range-label","children"),
         Output("stats-bar",         "children")],
        [Input("data-store",    "data"),       # ← UUID uniquement
         Input("time-slider",   "value"),
         Input("y-axis-mode",   "value"),
         Input("chart-type",    "value"),
         Input("resample-freq", "value")],
        prevent_initial_call=True,
    )
    def update_chart(store_id, slider_val, y_mode, chart_type, resample):
        trig_chart = (callback_context.triggered[0]["prop_id"].split(".")[0]
                      if callback_context.triggered else "")

        print(f"🎨 update_chart: trig={trig_chart} store_id={store_id!r:.30} slider={slider_val}")

        if not store_id:
            if trig_chart in ("chart-type", "y-axis-mode", "resample-freq", "time-slider"):
                raise PreventUpdate
            return go.Figure(), "", []

        # ── Lecture depuis la mémoire serveur ────────────────────────────────
        df = store_get(store_id)
        print(f"🎨 store_get → {'None' if df is None else f'{len(df)} lignes, cols={list(df.columns[:4])}'}")
        if df is None:
            return go.Figure(layout=_base_layout("Session expirée — cliquez CHARGER")), "", []
        if df.empty:
            return go.Figure(layout=_base_layout("Aucune donnée")), "", []

        # Filtre slider
        if slider_val and slider_val != [0, 0]:
            t_start = unix_to_ts(slider_val[0])
            t_end   = unix_to_ts(slider_val[1])
            df = df[(df[C_TIMESTAMP] >= t_start) & (df[C_TIMESTAMP] <= t_end)]

        range_label = ""
        if slider_val and slider_val != [0, 0]:
            range_label = (f"{unix_to_ts(slider_val[0]).strftime('%H:%M')} — "
                           f"{unix_to_ts(slider_val[1]).strftime('%H:%M')}")

        if df.empty:
            return go.Figure(layout=_base_layout("Aucune donnée")), range_label, []

        # Normalisation
        if y_mode == "normalized" and "_label" in df.columns:
            def _norm(g):
                mn, mx = g[C_VALUE].min(), g[C_VALUE].max()
                g = g.copy()
                g[C_VALUE] = (g[C_VALUE] - mn) / (mx - mn) if mx != mn else 0.5
                return g
            df = df.groupby("_label", group_keys=False).apply(_norm)

        # Agrégation (boxplot)
        use_boxplot = resample != "raw"
        if use_boxplot:
            freq_map = {"1min":"1min","5min":"5min","15min":"15min","1h":"1h"}
            freq = freq_map.get(resample, "5min")
            try:
                df = df.copy()
                df["_bucket"] = df[C_TIMESTAMP].dt.floor(freq)
            except Exception:
                df["_bucket"] = df[C_TIMESTAMP].dt.floor(freq.replace("min","T"))

        all_labels = list(df["_label"].unique()) if "_label" in df.columns else []

        # Filtrer les labels qui ont réellement des données dans la plage courante
        labels = [lbl for lbl in all_labels
                  if not df[df["_label"] == lbl][C_VALUE].dropna().empty]

        fig    = go.Figure()
        stats  = []

        # ── Construire les axes Y indépendants AVANT la boucle ────────────────
        # Pré-calculer les unités par label (nécessaire avant de construire les axes)
        _label_units = {}
        for _lbl in labels:
            _tn  = _lbl.split("  ·  ")[-1] if "  ·  " in _lbl else _lbl
            _cfg = TAG_CONVERSIONS.get(_tn.lower().strip())
            _label_units[_lbl] = _cfg["unit"] if _cfg else ""

        axes_extra  = {}
        use_multi_y = (y_mode == "independent" and len(labels) > 1 and not use_boxplot)

        if use_multi_y:
            for idx, lbl in enumerate(labels):
                c      = PALETTE[idx % len(PALETTE)]
                ax_key = "yaxis" if idx == 0 else f"yaxis{idx+1}"
                unit   = _label_units.get(lbl, "")
                ax_cfg = dict(
                    tickfont=dict(color=c, size=9),
                    title=dict(text=unit, font=dict(color=c, size=10)) if unit else {},
                    ticksuffix=f" {unit}" if unit else "",
                    gridcolor=BORDER, gridwidth=0.5,
                    showgrid=(idx == 0),
                    side="left" if idx % 2 == 0 else "right",
                    showline=True, linecolor=c, linewidth=1,
                    zeroline=False, anchor="x",
                )
                if idx > 0:
                    ax_cfg["overlaying"] = "y"
                axes_extra[ax_key] = ax_cfg
        elif y_mode == "normalized":
            axes_extra["yaxis"] = dict(title="[0–1]", range=[0, 1],
                                       gridcolor=BORDER,
                                       tickfont=dict(color=MUTED), zeroline=False)
        else:
            # Mode valeurs brutes — unité commune si tous les tags ont la même
            units_set = set(u for u in _label_units.values() if u)
            if len(units_set) == 1:
                common_unit = units_set.pop()
                axes_extra["yaxis"] = dict(
                    ticksuffix=f" {common_unit}",
                    title=dict(text=common_unit, font=dict(color=MUTED, size=10)),
                    gridcolor=BORDER, tickfont=dict(color=MUTED), zeroline=False,
                )

        trace_idx = 0  # index des traces effectivement ajoutées
        for i, lbl in enumerate(labels):
            sub   = df[df["_label"] == lbl].sort_values(C_TIMESTAMP).copy()
            color = PALETTE[i % len(PALETTE)]
            tag_name  = lbl.split("  ·  ")[-1] if "  ·  " in lbl else lbl
            ewon_name = lbl.split("  ·  ")[0]  if "  ·  " in lbl else ""

            sub[C_VALUE], conv = apply_tag_conversion(tag_name, sub[C_VALUE])
            unit        = conv["unit"] if conv else ""
            val_fmt     = conv.get("fmt", ".3f") if conv else ".3f"
            unit_suffix = f" {unit}" if unit else ""

            # Axe Y basé sur trace_idx (pas i) pour éviter les trous
            yaxis_ref = ("y" if trace_idx == 0 else f"y{trace_idx+1}") if use_multi_y else "y"

            if sub.empty:
                continue

            if use_boxplot and "_bucket" in sub.columns:
                for bucket, grp in sub.groupby("_bucket"):
                    vals = grp[C_VALUE].dropna().tolist()
                    if not vals: continue
                    label_str = pd.Timestamp(bucket).strftime("%d/%m %H:%M")
                    fig.add_trace(go.Box(
                        y=vals, name=label_str, legendgroup=lbl, showlegend=False,
                        marker_color=color, line_color=color,
                        fillcolor=_hex_to_rgba(color, 0.15),
                        boxpoints=False, yaxis=yaxis_ref,
                        hovertemplate=(f"<b>{tag_name}</b> {label_str}<br>"
                                       f"Médiane: <b>%{{median:{val_fmt}}}{unit_suffix}</b><br>"
                                       "<extra></extra>"),
                    ))
                fig.add_trace(go.Box(y=[None], name=f"{tag_name}{unit_suffix}",
                                     legendgroup=lbl, showlegend=True,
                                     marker_color=color, line_color=color,
                                     yaxis=yaxis_ref))
            else:
                # Style renforcé pour Fe2, Fe3, HCl
                _emph = TAG_EMPHASIS.get(tag_name.lower().strip(), {})
                _lw   = _emph.get("line_width", 1.5)
                _ms   = _emph.get("marker_size", 4)

                # Hover spécial pour les tags texte encodé (ex: Barcode)
                _tag_key = tag_name.lower().strip()
                _is_text = _tag_key in TAG_TEXT_ENCODED
                if _is_text:
                    sub = sub.copy()
                    sub["_display"] = sub[C_VALUE].apply(
                        lambda v: str(int(v)) if v == int(v) else f"{v:.6g}"
                    )
                    fig.add_trace(go.Scatter(
                        x=sub[C_TIMESTAMP], y=sub[C_VALUE],
                        name=tag_name, mode=chart_type,
                        line=dict(color=color, width=_lw),
                        marker=dict(color=color, size=_ms),
                        customdata=sub["_display"],
                        yaxis=yaxis_ref,
                        hovertemplate=(
                            f"<b>{tag_name}</b> "
                            f"<span style='color:{MUTED}'>{ewon_name}</span><br>"
                            f"%{{x|%d/%m %H:%M}}<br>"
                            f"Code: <b>%{{customdata}}</b><br>"
                            "<extra></extra>"
                        ),
                    ))
                elif TAG_BIT_FIELDS.get(_tag_key) is not None:
                    _bit_labels = TAG_BIT_FIELDS[_tag_key]
                    _decoded = sub[C_VALUE].apply(lambda v: _decode_bits(v, _bit_labels))
                    sub = sub.copy()
                    sub["_bits"] = _decoded
                    fig.add_trace(go.Scatter(
                        x=sub[C_TIMESTAMP], y=sub[C_VALUE],
                        name=tag_name, mode=chart_type,
                        line=dict(color=color, width=_lw),
                        marker=dict(color=color, size=_ms),
                        customdata=sub["_bits"],
                        yaxis=yaxis_ref,
                        hovertemplate=(
                            f"<b>{tag_name}</b> "
                            f"<span style='color:{MUTED}'>{ewon_name}</span><br>"
                            f"%{{x|%d/%m %H:%M}}<br>"
                            f"Valeur brute: <b>%{{y:.0f}}</b><br>"
                            f"%{{customdata}}"
                            "<extra></extra>"
                        ),
                    ))
                else:
                    fig.add_trace(go.Scatter(
                        x=sub[C_TIMESTAMP], y=sub[C_VALUE],
                        name=f"{tag_name}{unit_suffix}", mode=chart_type,
                        line=dict(color=color, width=_lw), marker=dict(color=color, size=_ms),
                        yaxis=yaxis_ref,
                        hovertemplate=(f"<b>{tag_name}</b> "
                                       f"<span style='color:{MUTED}'>{ewon_name}</span><br>"
                                       f"%{{x|%d/%m %H:%M}}<br>"
                                       f"Valeur: <b>%{{y:{val_fmt}}}{unit_suffix}</b><br>"
                                       "<extra></extra>"),
                    ))

            trace_idx += 1  # incrémenter seulement si trace ajoutée
            fmt = f"{{:{val_fmt}}}".format
            v_act = fmt(sub[C_VALUE].iloc[-1])
            v_min = fmt(sub[C_VALUE].min())
            v_max = fmt(sub[C_VALUE].max())
            stats.append(html.Div(
                style={"display":"flex","alignItems":"center","gap":"6px",
                       "padding":"4px 16px 4px 0",
                       "borderRight":"1px solid var(--border)",
                       "marginRight":"16px"},
                children=[
                    # Indicateur couleur
                    html.Div(style={"width":"3px","height":"28px","borderRadius":"2px",
                                    "background":color,"flexShrink":"0"}),
                    html.Div([
                        # Ligne 1 : nom du tag
                        html.Div([
                            html.Span(tag_name,
                                      style={"color":color,"fontWeight":"700",
                                             "fontSize":"11px"}),
                            html.Span(f"  {ewon_name}",
                                      style={"color":"var(--muted)","fontSize":"10px"}),
                        ]),
                        # Ligne 2 : valeurs
                        html.Div([
                            html.Span("act ",  style={"color":"var(--muted)","fontSize":"10px"}),
                            html.Span(f"{v_act}{unit_suffix} ",
                                      style={"color":color,"fontWeight":"600","fontSize":"11px"}),
                            html.Span("  min ",style={"color":"var(--muted)","fontSize":"10px"}),
                            html.Span(f"{v_min}{unit_suffix}",
                                      style={"color":"var(--text)","fontSize":"10px"}),
                            html.Span("  max ",style={"color":"var(--muted)","fontSize":"10px"}),
                            html.Span(f"{v_max}{unit_suffix}",
                                      style={"color":"var(--text)","fontSize":"10px"}),
                            html.Span(f"  {len(sub):,} pts",
                                      style={"color":"var(--muted)","fontSize":"9px"}),
                        ]),
                    ]),
                ]
            ))

        # Calculer n_days depuis les données pour adapter l'axe X
        _n_days = max(1, (df[C_TIMESTAMP].max() - df[C_TIMESTAMP].min()).days + 1) if not df.empty else 1
        base = _base_layout(n_days=_n_days)

        # Fusionner axes_extra dans base pour éviter les conflits de clés dupliquées
        for k, v in axes_extra.items():
            if k in base:
                base[k] = {**base[k], **v}
            else:
                base[k] = v

        if use_boxplot:
            base["xaxis"] = {**base.get("xaxis",{}),
                             "type":"category","tickfont":dict(color=MUTED,size=9)}
            fig.update_layout(**base, boxmode="group")
        else:
            fig.update_layout(**base)

        # legend déjà défini dans _base_layout
        return fig, range_label, stats

    # ── Slider raccourcis ─────────────────────────────────────────────────────
    @app.callback(
        Output("time-slider","value",allow_duplicate=True),
        [Input("btn-1h","n_clicks"), Input("btn-2h","n_clicks"),
         Input("btn-4h","n_clicks"), Input("btn-8h","n_clicks"),
         Input("btn-all","n_clicks")],
        [State("time-slider","min"), State("time-slider","max")],
        prevent_initial_call=True,
    )
    def set_time_range(b1, b2, b4, b8, ball, min_ts, max_ts):
        trig = callback_context.triggered[0]["prop_id"].split(".")[0]
        if min_ts == max_ts: raise PreventUpdate
        durations = {"btn-1h":3600,"btn-2h":7200,"btn-4h":14400,"btn-8h":28800}
        if trig == "btn-all": return [min_ts, max_ts]
        return [max(min_ts, max_ts - durations.get(trig, max_ts-min_ts)), max_ts]



    # ── Rafraîchissement des tags — lance en arrière-plan + polling ──────────
    @app.callback(
        [Output("tags-cache-info",          "children"),
         Output("tag-progress-interval",    "disabled")],
        Input("btn-refresh-tags", "n_clicks"),
        prevent_initial_call=True,
    )
    def start_refresh_tags(n_clicks):
        """Lance le scan Azure en arrière-plan et active l'interval de polling."""
        import threading as _th
        from database import _tag_fetch_state

        if _tag_fetch_state.get("running"):
            return "⏳ Scan déjà en cours…", False

        def _bg():
            get_all_partition_keys(force_refresh=True)

        _th.Thread(target=_bg, daemon=True).start()
        return "⏳ Scan Azure en cours…", False   # interval activé

    @app.callback(
        [Output("tag-checklist",            "options",  allow_duplicate=True),
         Output("ewon-filter",              "options",  allow_duplicate=True),
         Output("tags-cache-info",          "children", allow_duplicate=True),
         Output("tag-progress-interval",    "disabled", allow_duplicate=True)],
        Input("tag-progress-interval", "n_intervals"),
        prevent_initial_call=True,
    )
    def poll_tag_progress(n):
        """Toutes les 400ms : vérifie scan PKs ET résolution labels."""
        from database import _tag_fetch_state, _resolve_state, _db_get_tag_meta_all
        fetch   = _tag_fetch_state
        resolve = _resolve_state

        # Rien en cours → ne rien faire
        if (not fetch.get("running") and not fetch.get("done")
                and not resolve.get("running") and not resolve.get("done")):
            raise PreventUpdate

        def _make_opts():
            pks  = get_all_partition_keys(force_refresh=False)
            meta = _db_get_tag_meta_all()
            tag_opts  = [{"label": meta.get(pk,{}).get("label") or pk, "value": pk}
                         for pk in sorted(pks)]
            ewons     = sorted(set(meta.get(pk,{}).get("ewon_name","")
                                   for pk in pks if meta.get(pk,{}).get("ewon_name")))
            ewon_opts = [{"label": e, "value": e} for e in ewons]
            return tag_opts, ewon_opts, len(pks)

        # ── Labels résolus → rafraîchir la checklist ─────────────────────────
        if resolve.get("done") and not fetch.get("running"):
            resolve["done"] = False
            tag_opts, ewon_opts, n_pks = _make_opts()
            resolved_n = resolve.get("resolved", 0)
            total_n    = resolve.get("total", 0)
            info = (f"✅ {n_pks} tags · {resolved_n}/{total_n} labels résolus "
                    f"· {datetime.now().strftime('%H:%M:%S')}")
            return tag_opts, ewon_opts, info, True

        # ── Scan PKs terminé ─────────────────────────────────────────────────
        if fetch.get("done"):
            fetch["done"] = False
            tag_opts, ewon_opts, n_pks = _make_opts()
            info = f"✅ {n_pks} tags · {datetime.now().strftime('%H:%M:%S')}"
            # Laisser l'interval actif si la résolution labels est encore en cours
            still_resolving = resolve.get("running", False)
            return tag_opts, ewon_opts, info, not still_resolving

        # ── En cours (scan ou résolution) — afficher progression ─────────────
        if fetch.get("running"):
            count = fetch.get("count", 0)
            total = fetch.get("total_est", 0)
            if total > 0:
                pct  = min(99, int(count / total * 100))
                bar  = "█" * (pct // 10) + "░" * (10 - pct // 10)
                info = f"⏳ {bar} {pct}% ({count}/{total})"
            else:
                info = f"⏳ {count} tags lus…"
        elif resolve.get("running"):
            r = resolve.get("resolved", 0)
            t = resolve.get("total", 0)
            info = f"⏳ Résolution labels {r}/{t}…"
        else:
            raise PreventUpdate

        return no_update, no_update, info, False

    # ── Limite de tags ────────────────────────────────────────────────────────
    @app.callback(
        Output("tag-limit-warning","children"),
        Input("tag-checklist","value"),
    )
    def tag_limit_warning(selected):
        if len(selected or []) > MAX_SELECTED_TAGS:
            return f"⚠ Limite {MAX_SELECTED_TAGS} capteurs atteinte"
        return ""

    # ── Sauvegarde préférences ────────────────────────────────────────────────
    @app.callback(
        Output("prefs-store","data"),
        [Input("date-picker",    "value"),
         Input("date-end",       "value"),
         Input("ewon-filter",    "value"),
         Input("tag-checklist",  "value"),
         Input("y-axis-mode",    "value"),
         Input("chart-type",     "value"),
         Input("resample-freq",  "value"),
         Input("quality-filter", "value")],
        prevent_initial_call=True,
    )
    def save_preferences(date, date_end, ewon, tags,
                          y_mode, chart_type, resample, quality):
        _kv_set("user_prefs", {
            "date": date, "date_end": date_end,
            "ewon_filter": ewon or [], "tags": tags or [],
            "y_axis_mode": y_mode or "independent", "chart_type": chart_type or "lines",
            "resample": resample or "raw", "quality": quality or [],
        })
        return no_update
