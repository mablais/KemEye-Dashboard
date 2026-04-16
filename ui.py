# ui.py
# Dash UI layout

import dash
from dash import dcc, html
from config import (
    DARK, SURFACE, BORDER, TEXT, MUTED, ACCENT, PALETTE,
    MAX_SELECTED_TAGS, LOGO_B64, DEFAULT_PREFS, _now_utc,
    CONNECTION_STRING, _CACHE_FILE,           # ✅ _CACHE_FILE importé
)

def _get_cache_info_text() -> str:
    """Texte d'info cache au démarrage."""
    try:
        import json
        with open(_CACHE_FILE, encoding="utf-8") as f:   # ✅ chemin absolu depuis config
            data = json.load(f)
        return f"📦 cache · {data.get('count','?')} tags · {data.get('saved_at','?')}"
    except Exception:
        return "⚠ pas de cache — cliquez ↺ MAJ tags"


def create_app_layout():
    from database import _load_prefs, cache_stats
    from azure_client import get_all_partition_keys, _pk_to_meta
    from database import _db_get_tag_meta_all

    # Charger les prefs sauvegardées pour initialiser l'UI
    prefs = _load_prefs()

    app = dash.Dash(
        __name__,
        title="Sensor Dashboard",
        meta_tags=[{"name": "viewport", "content": "width=device-width, initial-scale=1"}],
    )

    app.index_string = """<!DOCTYPE html>
<html>
<head>
{%metas%}
<title>{%title%}</title>
{%favicon%}
{%css%}
<style>
  /* ── Variables globales — thème sombre (défaut) ──────────────────────── */
  :root {
    --dark:    #0D1117;
    --surface: #161B22;
    --border:  #30363D;
    --text:    #E6EDF3;
    --muted:   #8B949E;
    --accent:  #00C8FF;
  }

  /* ── Thème clair — suit le système OS ─────────────────────────────────── */
  @media (prefers-color-scheme: light) {
    :root {
      --dark:    #F6F8FA;
      --surface: #FFFFFF;
      --border:  #D0D7DE;
      --text:    #1F2328;
      --muted:   #656D76;
      --accent:  #0969DA;
    }
  }

  /* ── Base ─────────────────────────────────────────────────────────────── */
  body, html { background: var(--dark) !important; color: var(--text) !important; }

  /* ── Date inputs ──────────────────────────────────────────────────────── */
  input[type="date"] {
    color-scheme: dark;
    background: var(--surface) !important;
    color: var(--text) !important;
    -webkit-text-fill-color: var(--text) !important;
  }
  input[type="date"]::-webkit-calendar-picker-indicator {
    filter: invert(0.7) sepia(1) saturate(2) hue-rotate(175deg);
    cursor: pointer;
  }

  /* ── Dropdowns Dash — React-Select v1 ────────────────────────────────── */
  .Select-control {
    background-color: var(--surface) !important;
    border-color: var(--border) !important;
  }
  .Select-menu-outer {
    background-color: var(--surface) !important;
    border-color: var(--border) !important;
    z-index: 9999 !important;
  }
  .Select-option, .VirtualizedSelectOption {
    background-color: var(--surface) !important;
    color: var(--text) !important;
    font-family: Consolas, monospace !important;
    font-size: 11px !important;
  }
  .Select-option.is-focused,
  .Select-option:hover               { background-color: #0D1F2D !important; color: var(--accent) !important; }
  .Select-option.is-selected         { background-color: #0D2233 !important; color: var(--accent) !important; }
  .Select-input > input,
  .Select-value-label,
  .Select-single-value               { color: var(--text) !important; background: transparent !important; }
  .Select-placeholder                { color: var(--muted) !important; }
  .Select-arrow                      { border-top-color: var(--muted) !important; }
  .Select--multi .Select-value       { background-color: #0D2233 !important; border-color: var(--accent) !important; }
  .Select--multi .Select-value-label { color: var(--accent) !important; }
  .Select--multi .Select-value-icon  { border-right-color: var(--accent) !important; color: var(--accent) !important; }

  /* ── Dropdowns Dash — React-Select v2/v3 ─────────────────────────────── */
  .dash-dropdown > div,
  [class$="-control"]   { background-color: var(--surface) !important; border-color: var(--border) !important; }
  [class$="-menu"],
  [class$="-MenuList"]  { background-color: var(--surface) !important; border-color: var(--border) !important; z-index:9999 !important; }
  [class$="-option"]    { background-color: var(--surface) !important; color: var(--text) !important; font-size:11px !important; }
  [class$="-option"]:hover,
  [class$="-option--is-focused"]  { background-color: #0D1F2D !important; color: var(--accent) !important; }
  [class$="-option--is-selected"] { background-color: #0D2233 !important; color: var(--accent) !important; }
  [class$="-singleValue"]         { color: var(--text)  !important; }
  [class$="-placeholder"]         { color: var(--muted) !important; }
  [class$="-Input"] input         { color: var(--text)  !important; background: transparent !important; }
  [class$="-indicatorSeparator"]  { background-color: var(--border) !important; }
  [class$="-dropdownIndicator"],
  [class$="-clearIndicator"]      { color: var(--muted) !important; }
  [class$="-dropdownIndicator"]:hover,
  [class$="-clearIndicator"]:hover { color: var(--text) !important; }
  [class$="-multiValue"]           { background-color: #0D2233 !important; border: 1px solid var(--accent) !important; }
  [class$="-multiValueLabel"]      { color: var(--accent) !important; }
  [class$="-multiValueRemove"]:hover { background-color: var(--accent) !important; color: var(--dark) !important; }

  /* ── Forcer le fond blanc natif de certains dropdowns ─────────────────── */
  .dash-dropdown .Select,
  .dash-dropdown .Select-control,
  .VirtualizedSelectFocusedOption   { background-color: var(--surface) !important; }

  /* ── Checklists ───────────────────────────────────────────────────────── */
  .dash-checklist label             { color: var(--text)   !important; background: transparent !important; }
  .dash-checklist label:hover       { color: var(--accent) !important; }
  .dash-checklist input[type="checkbox"] { accent-color: var(--accent) !important; }

  /* ── Radio buttons ────────────────────────────────────────────────────── */
  .dash-radioitems label            { color: var(--text)   !important; }
  .dash-radioitems label:hover      { color: var(--accent) !important; }
  .dash-radioitems input[type="radio"] { accent-color: var(--accent) !important; }

  /* ── Slider ───────────────────────────────────────────────────────────── */
  .rc-slider-track                  { background-color: var(--accent) !important; }
  .rc-slider-handle                 { border-color: var(--accent) !important; background-color: var(--dark) !important; }
  .rc-slider-rail                   { background-color: var(--border) !important; }
  .rc-slider-mark-text              { color: var(--muted) !important; font-size: 9px !important; }
  .rc-slider-dot                    { border-color: var(--border) !important; background: var(--dark) !important; }

  /* ── Scrollbar ────────────────────────────────────────────────────────── */
  ::-webkit-scrollbar               { width: 5px; height: 5px; }
  ::-webkit-scrollbar-track         { background: var(--dark); }
  ::-webkit-scrollbar-thumb         { background: var(--border); border-radius: 3px; }
  ::-webkit-scrollbar-thumb:hover   { background: var(--muted); }

  /* ── Boutons ──────────────────────────────────────────────────────────── */
  button { font-family: Consolas, monospace !important; }

  /* ── Loading spinner Dash ─────────────────────────────────────────────── */
  ._dash-loading { color: var(--accent) !important; }
</style>
</head>
<body>
{%app_entry%}
<footer>{%config%}{%scripts%}{%renderer%}</footer>
<script>
  /* ── Helpers CSS vars ────────────────────────────────────────────────── */
  function getCSSVar(name) {
    return getComputedStyle(document.documentElement).getPropertyValue(name).trim();
  }

  /* ── Resize graphique — occupe tout l'espace disponible ─────────────── */
  function resizePlotlyChart() {
    var wrapper = document.getElementById('chart-wrapper');
    var graph   = document.getElementById('main-chart');
    if (!graph || !wrapper) return;

    // Hauteur = wrapper - padding (24px)
    var wrapperH = wrapper.getBoundingClientRect().height;
    var h = Math.max(200, wrapperH - 24);

    // Appliquer via style direct ET Plotly.relayout
    graph.style.height = h + 'px';
    var inner = graph.querySelector('.js-plotly-plot');
    if (inner && window.Plotly) {
      window.Plotly.relayout(inner, {height: h});
    }
  }
  window.addEventListener('resize', resizePlotlyChart);

  /* ── Thème Plotly — synchronise avec prefers-color-scheme ───────────── */
  function applyPlotlyTheme() {
    var inner = document.querySelector('.js-plotly-plot');
    if (!inner || !window.Plotly) return;

    var dark    = getCSSVar('--dark');
    var surface = getCSSVar('--surface');
    var border  = getCSSVar('--border');
    var text    = getCSSVar('--text');
    var muted   = getCSSVar('--muted');

    Plotly.relayout(inner, {
      'paper_bgcolor': dark,
      'plot_bgcolor':  dark,
      'font.color':    text,
      'xaxis.color':   muted,
      'xaxis.gridcolor': border,
      'xaxis.linecolor': border,
      'yaxis.color':   muted,
      'yaxis.gridcolor': border,
      'yaxis.linecolor': border,
      'legend.font.color': text,
      'legend.bgcolor': surface,
    });
  }

  /* ── Sync styles inline Dash ─────────────────────────────────────────── */
  function applyThemeToInlineStyles() {
    var dark    = getCSSVar('--dark');
    var surface = getCSSVar('--surface');
    var border  = getCSSVar('--border');
    var text    = getCSSVar('--text');
    var muted   = getCSSVar('--muted');
    var accent  = getCSSVar('--accent');

    document.querySelectorAll('[style]').forEach(function(el) {
      var s = el.style;
      if (s.backgroundColor === 'rgb(13, 17, 23)')  s.backgroundColor = dark;
      if (s.backgroundColor === 'rgb(22, 27, 34)')  s.backgroundColor = surface;
      if (s.backgroundColor === 'rgb(28, 36, 51)')  s.backgroundColor = surface;
      if (s.color === 'rgb(230, 237, 243)')          s.color = text;
      if (s.color === 'rgb(139, 148, 158)')          s.color = muted;
      if (s.color === 'rgb(0, 200, 255)')            s.color = accent;
      if (s.borderColor === 'rgb(48, 54, 61)')      s.borderColor = border;
    });

    applyPlotlyTheme();
    resizePlotlyChart();
  }

  // Appliquer au chargement (avec retry car Plotly charge en async)
  window.addEventListener('load', function() {
    [200, 600, 1500].forEach(function(ms) {
      setTimeout(applyThemeToInlineStyles, ms);
    });
  });

  // Observer les mutations DOM pour détecter quand le graphique est rendu
  var _observer = new MutationObserver(function(mutations) {
    mutations.forEach(function(m) {
      m.addedNodes.forEach(function(node) {
        if (node.classList && node.classList.contains('js-plotly-plot')) {
          setTimeout(function() { applyThemeToInlineStyles(); resizePlotlyChart(); }, 100);
        }
      });
    });
  });
  document.addEventListener('DOMContentLoaded', function() {
    _observer.observe(document.body, {childList: true, subtree: true});
  });

  if (window.matchMedia) {
    window.matchMedia('(prefers-color-scheme: light)').addEventListener('change', function() {
      setTimeout(applyThemeToInlineStyles, 100);
    });
  }

  /* ── Formatter les tooltips du slider en HH:MM ────────────────────────── */
  window.formatSliderTimestamp = function(value) {
    var d = new Date(value * 1000);
    var h = String(d.getUTCHours()).padStart(2, '0');
    var m = String(d.getUTCMinutes()).padStart(2, '0');
    return h + ':' + m;
  };
</script>
</body>
</html>"""

    # Charger les options de tags depuis SQLite (sans appel Azure supplémentaire)
    db_meta  = _db_get_tag_meta_all()
    all_pks  = get_all_partition_keys(force_refresh=False)
    tag_opts = [
        {"label": db_meta.get(pk, {}).get("label") or pk, "value": pk}
        for pk in sorted(all_pks)
    ]
    ewons = sorted(set(
        db_meta.get(pk, {}).get("ewon_name", "") for pk in all_pks
        if db_meta.get(pk, {}).get("ewon_name")
    ))
    ewon_opts = [{"label": e, "value": e} for e in ewons]

    _mode = prefs.get("date_mode", "day")

    def _btn_style(active: bool) -> dict:
        return {"flex":"1","padding":"5px","fontSize":"10px","letterSpacing":"1px",
                "cursor":"pointer","border":"none",
                "background": "var(--accent)" if active else "transparent",
                "color": "var(--dark)" if active else MUTED,
                "fontWeight": "700" if active else "400"}

    app.layout = html.Div(
        style={"background": "var(--dark)", "minHeight": "100vh",
               "fontFamily": "'Consolas', monospace", "color": "var(--text)"},
        children=[
            # ── Header ───────────────────────────────────────────────────────
            html.Div(
                style={"padding": "12px 32px", "borderBottom": "1px solid var(--border)",
                       "display": "flex", "alignItems": "center", "gap": "20px",
                       "background": "var(--surface)"},
                children=[
                    html.Img(src=LOGO_B64, style={"height": "36px", "objectFit": "contain"}),
                    html.Div(style={"width":"1px","height":"32px","background":"var(--border)"}),
                    html.Div([
                        html.Span("SENSOR DASHBOARD",
                                  style={"fontSize":"13px","letterSpacing":"4px",
                                         "color": "var(--text)","fontWeight":"bold"}),
                        html.P(id="header-date", style={"margin":0,"fontSize":"10px","color": "var(--muted)"}),
                    ]),
                    html.Div(id="status-badge",
                             style={"marginLeft":"auto","background":"#1C2A1C","color":"#4ADE80",
                                    "border":"1px solid #4ADE80","borderRadius":"4px",
                                    "padding":"4px 12px","fontSize":"11px","letterSpacing":"2px"},
                             children="● CONNECTÉ" if CONNECTION_STRING else "● DÉMO"),
                ]
            ),

            # ── Contenu principal ─────────────────────────────────────────────
            html.Div(
                style={"display":"flex","height":"calc(100vh - 57px)"},
                children=[
                    # ── Sidebar ───────────────────────────────────────────────
                    html.Div(
                        style={"width":"260px","minWidth":"260px","background": "var(--surface)",
                               "borderRight":"1px solid var(--border)","padding":"16px",
                               "overflowY":"auto","display":"flex","flexDirection":"column","gap":"20px"},
                        children=[
                            # Date (mode plage uniquement)
                            html.Div([
                                html.Label("DÉBUT",
                                           style={"fontSize":"11px","letterSpacing":"3px",
                                                  "color": "var(--muted)","marginBottom":"4px","display":"block"}),
                                dcc.Input(id="date-picker", type="date",
                                          value=prefs.get("date") or _now_utc.strftime("%Y-%m-%d"),
                                          style={"width":"100%","boxSizing":"border-box",
                                                 "background": "var(--surface)","color": "var(--text)",
                                                 "border":"1px solid var(--border)","borderRadius":"3px",
                                                 "padding":"6px 10px","fontSize":"13px",
                                                 "fontFamily":"Consolas, monospace","fontWeight":"600",
                                                 "colorScheme":"dark","cursor":"pointer"}),
                                html.Label("FIN",
                                           style={"fontSize":"11px","letterSpacing":"3px",
                                                  "color": "var(--muted)","marginBottom":"4px",
                                                  "marginTop":"8px","display":"block"}),
                                dcc.Input(id="date-end", type="date",
                                          value=prefs.get("date_end") or _now_utc.strftime("%Y-%m-%d"),
                                          style={"width":"100%","boxSizing":"border-box",
                                                 "background": "var(--surface)","color": "var(--text)",
                                                 "border":"1px solid var(--border)","borderRadius":"3px",
                                                 "padding":"6px 10px","fontSize":"13px",
                                                 "fontFamily":"Consolas, monospace","fontWeight":"600",
                                                 "colorScheme":"dark","cursor":"pointer"}),
                                # Raccourcis plage
                                html.Div(
                                    style={"display":"flex","gap":"4px","marginTop":"6px","flexWrap":"wrap"},
                                    children=[
                                        html.Button(lbl, id=bid, n_clicks=0,
                                            style={"flex":"1","minWidth":"40px","background":"transparent",
                                                   "color": "var(--muted)","border":"1px solid var(--border)",
                                                   "borderRadius":"3px","padding":"4px 2px",
                                                   "cursor":"pointer","fontSize":"9px","letterSpacing":"1px"})
                                        for lbl, bid in [("1J","btn-range-1"),("7J","btn-range-7"),
                                                         ("14J","btn-range-14"),("30J","btn-range-30"),
                                                         ("90J","btn-range-90")]
                                    ]
                                ),
                                html.Button("⟳  CHARGER", id="btn-refresh",
                                    style={"width":"100%","background":"#1C2433","color": "var(--accent)",
                                           "border":"1px solid var(--accent)","borderRadius":"3px",
                                           "padding":"8px","cursor":"pointer","fontSize":"11px",
                                           "letterSpacing":"2px","marginTop":"8px"}),
                                dcc.Loading(id="loading-day", type="circle", color=ACCENT,
                                    style={"marginTop":"6px"},
                                    children=html.Div(id="load-status",
                                                      style={"fontSize":"10px","color": "var(--muted)",
                                                             "textAlign":"center","minHeight":"16px"})),
                            ]),

                            # Capteurs
                            html.Div([
                                html.Div(style={"display":"flex","justifyContent":"space-between",
                                                "alignItems":"center","marginBottom":"6px"},
                                         children=[
                                    html.Label("CAPTEURS", style={"fontSize":"11px","letterSpacing":"3px",
                                                                    "color": "var(--muted)","margin":0}),
                                    html.Button("↺ MAJ tags", id="btn-refresh-tags",
                                        style={"background":"transparent","color": "var(--muted)",
                                               "border":"1px solid var(--border)","borderRadius":"3px",
                                               "padding":"2px 8px","cursor":"pointer",
                                               "fontSize":"9px","letterSpacing":"1px"}),
                                ]),
                                dcc.Loading(id="loading-tags", type="circle", color=ACCENT,
                                    style={"marginBottom":"4px"},
                                    children=html.Div(id="tags-cache-info",
                                                      children=_get_cache_info_text(),
                                                      style={"fontSize":"9px","color": "var(--muted)",
                                                             "fontStyle":"italic","minHeight":"12px"})),
                                html.Div(id="tag-limit-warning",
                                         style={"fontSize":"10px","color":"#FFE66D",
                                                "marginBottom":"6px","minHeight":"14px"}),
                                dcc.Dropdown(id="ewon-filter", options=ewon_opts,
                                             value=prefs.get("ewon_filter") or [],
                                             placeholder="Filtrer par eWON…", multi=True,
                                             style={"fontSize":"11px","marginBottom":"8px"}),
                                dcc.Checklist(id="tag-checklist", options=tag_opts,
                                              value=prefs.get("tags") or [],
                                              style={"display":"flex","flexDirection":"column","gap":"5px",
                                                     "maxHeight":"260px","overflowY":"auto","padding":"4px 2px"},
                                              inputStyle={"accentColor": ACCENT}),
                            ]),

                            # Qualité
                            html.Div([
                                html.Label("QUALITÉ", style={"fontSize":"11px","letterSpacing":"3px",
                                                              "color": "var(--muted)","marginBottom":"8px","display":"block"}),
                                dcc.Checklist(id="quality-filter",
                                    options=[
                                        {"label": html.Span("good",     style={"fontSize":"11px","marginLeft":"8px","color":"#4ADE80"}), "value":"good"},
                                        {"label": html.Span("bad",      style={"fontSize":"11px","marginLeft":"8px","color":"#F87171"}), "value":"bad"},
                                        {"label": html.Span("uncertain",style={"fontSize":"11px","marginLeft":"8px","color": "var(--muted)"}),     "value":"uncertain"},
                                    ],
                                    value=prefs.get("quality", ["good"]),
                                    style={"display":"flex","flexDirection":"column","gap":"5px"},
                                    inputStyle={"accentColor": ACCENT}),
                            ]),

                            # Axe Y
                            html.Div([
                                html.Label("AXE Y", style={"fontSize":"11px","letterSpacing":"3px",
                                                            "color": "var(--muted)","marginBottom":"8px","display":"block"}),
                                dcc.RadioItems(id="y-axis-mode",
                                    options=[
                                        {"label": html.Span("Axes indépendants", style={"fontSize":"11px","marginLeft":"8px"}), "value":"independent"},
                                        {"label": html.Span("Normalisé [0–1]",   style={"fontSize":"11px","marginLeft":"8px"}), "value":"normalized"},
                                        {"label": html.Span("Valeurs brutes",    style={"fontSize":"11px","marginLeft":"8px"}), "value":"shared"},
                                    ],
                                    value=prefs.get("y_axis_mode") or "independent",
                                    style={"display":"flex","flexDirection":"column","gap":"6px"},
                                    inputStyle={"accentColor": ACCENT}),
                            ]),

                            # Rendu
                            html.Div([
                                html.Label("RENDU", style={"fontSize":"11px","letterSpacing":"3px",
                                                           "color": "var(--muted)","marginBottom":"8px","display":"block"}),
                                dcc.RadioItems(id="chart-type",
                                    options=[
                                        {"label": html.Span("Ligne",          style={"fontSize":"11px","marginLeft":"8px"}), "value":"lines"},
                                        {"label": html.Span("Ligne + Points", style={"fontSize":"11px","marginLeft":"8px"}), "value":"lines+markers"},
                                        {"label": html.Span("Points seuls",   style={"fontSize":"11px","marginLeft":"8px"}), "value":"markers"},
                                    ],
                                    value=prefs.get("chart_type","lines"),
                                    style={"display":"flex","flexDirection":"column","gap":"6px"},
                                    inputStyle={"accentColor": ACCENT}),
                            ]),

                            # Agrégation
                            html.Div([
                                html.Label("AGRÉGATION", style={"fontSize":"11px","letterSpacing":"3px",
                                                                 "color": "var(--muted)","marginBottom":"8px","display":"block"}),
                                dcc.Dropdown(id="resample-freq",
                                    options=[
                                        {"label":"Aucune (brut)","value":"raw"},
                                        {"label":"1 minute",     "value":"1min"},
                                        {"label":"5 minutes",    "value":"5min"},
                                        {"label":"15 minutes",   "value":"15min"},
                                        {"label":"1 heure",      "value":"1h"},
                                    ],
                                    value=prefs.get("resample","raw"),
                                    clearable=False,
                                    style={"fontSize":"11px"}),
                            ]),
                        ],
                    ),

                    # ── Zone graphique ────────────────────────────────────────
                    html.Div(
                        style={"flex":"1","display":"flex","flexDirection":"column",
                               "overflow":"hidden","minHeight":"0"},
                        children=[
                            # Slider
                            html.Div(
                                style={"padding":"12px 32px 8px","background": "var(--surface)",
                                       "borderBottom":"1px solid var(--border)"},
                                children=[
                                    html.Div(style={"display":"flex","justifyContent":"space-between",
                                                    "alignItems":"center","marginBottom":"10px"},
                                             children=[
                                        html.Label("HEURE", style={"fontSize":"11px","letterSpacing":"3px","color": "var(--muted)"}),
                                        html.Div(id="slider-range-label", style={"fontSize":"11px","color": "var(--accent)","letterSpacing":"1px"}),
                                    ]),
                                    dcc.RangeSlider(id="time-slider", min=0, max=0, value=[0,0],
                                                    marks={}, step=60,
                                                    tooltip={
                                                        "placement": "bottom",
                                                        "always_visible": False,
                                                        "transform": "formatSliderTimestamp",
                                                    },
                                                    updatemode="mouseup"),
                                    html.Div(style={"display":"flex","gap":"6px","marginTop":"6px"},
                                             children=[
                                        html.Button(lbl, id=f"btn-{key}",
                                            style={"background":"transparent","color": "var(--muted)",
                                                   "border":"1px solid var(--border)","borderRadius":"3px",
                                                   "padding":"2px 10px","cursor":"pointer",
                                                   "fontSize":"10px","letterSpacing":"1px"})
                                        for lbl, key in [("1H","1h"),("2H","2h"),("4H","4h"),("8H","8h"),("Tout","all")]
                                    ]),
                                ]
                            ),
                            # Graphique — caché au démarrage, affiché après le premier chargement
                            html.Div(id="chart-wrapper",
                                     style={"flex":"1","padding":"8px 16px",
                                            "overflow":"hidden","position":"relative"},
                                     children=[
                                # Message initial avant chargement
                                html.Div(id="chart-placeholder",
                                    style={"display":"flex","alignItems":"center","justifyContent":"center",
                                           "height":"100%","color": "var(--muted)","fontSize":"13px",
                                           "letterSpacing":"2px","flexDirection":"column","gap":"12px"},
                                    children=[
                                        html.Div("⟳", style={"fontSize":"32px","color":"var(--border)"}),
                                        html.Span("Sélectionnez des capteurs et cliquez CHARGER"),
                                    ]
                                ),
                                dcc.Loading(type="circle", color=ACCENT,
                                    children=dcc.Graph(id="main-chart",
                                        config={"displayModeBar":True,
                                                "modeBarButtonsToRemove":["lasso2d","select2d"],
                                                "displaylogo":False,
                                                "toImageButtonOptions":{"format":"png","scale":2}},
                                        style={"display":"none"})),
                            ]),
                            # Stats
                            html.Div(id="stats-bar",
                                     style={"borderTop":"2px solid var(--border)",
                                            "background":"var(--surface)",
                                            "padding":"8px 16px",
                                            "display":"flex","gap":"0","flexWrap":"nowrap",
                                            "fontSize":"11px","fontFamily":"Consolas,monospace",
                                            "color":"var(--muted)","overflowX":"auto",
                                            "whiteSpace":"nowrap","alignItems":"center",
                                            "minHeight":"36px"}),
                        ],
                    ),
                ],
            ),

            dcc.Store(id="data-store"),
            dcc.Store(id="prefs-store"),
            dcc.Interval(id="tag-progress-interval", interval=400, n_intervals=0, disabled=False),
            dcc.Interval(id="resize-interval", interval=500, n_intervals=0, max_intervals=5),
        ]
    )

    return app
