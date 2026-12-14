---
name: 3Rhythm
description: Warm paper and graphite, one deep green, and the real sound of materials
colors:
  page: "#f5f4ef"
  surface: "#ffffff"
  surface-2: "#eceae3"
  ink: "#1e211f"
  muted: "#5e645f"
  line: "#e0ded5"
  primary: "#1d6a47"
  primary-hover: "#17573a"
  warning: "#a8690a"
  danger: "#c2382e"
  material-glass: "#2f78b5"
  material-metal: "#bd5f22"
  material-plastic: "#0e8c7c"
  material-paper: "#b8890c"
  material-reject: "#7d62b0"
typography:
  display:
    fontFamily: "Archivo, Segoe UI, system-ui, sans-serif"
    fontSize: "clamp(2.4rem, 1.25rem + 2.7vw, 3.7rem)"
    fontWeight: 640
    lineHeight: 1.03
    letterSpacing: "-0.035em"
rounded:
  control: "10px"
  panel: "14px"
---

# Design

## Overview
The homepage sells the product with one drawing of the real machine that sorts an item when you choose a material. The dashboard uses the same colours and font at normal width, and stays quiet so a full bin stands out.

## Colors
- Light and dark values are in `theme.py` (`LIGHT`, `DARK`). The light ones are repeated in `.streamlit/config.toml` for Streamlit's own controls: change both together.
- Dark mode is its own set of graphite tones, not an inversion.
- Each material has one fixed colour (`BIN_COLORS`), used only to tell materials apart. Status uses green, amber and red, always with words. In dark mode large areas use the deeper `*-fill` tones and only text, dots and lines use the lighter ones.
- Streamlit cannot switch its own theme from a button without reloading the page, which would sign the administrator out. So dark mode is done with CSS variables, and tables (drawn on a canvas) are inverted with a filter.

## Typography
One family, Archivo. Wider letters (`font-stretch` 108 to 118%) for headings and the brand, normal width for everything else. Sentence case. Numbers in columns use tabular figures.

## Layout
Public pages are up to 1340 px wide with generous space between sections. Admin pages have a grouped menu on the left, then title, period and live controls, status, and panels. On phones the panels stack and the five bins become horizontal bars.

## Components
- **Panel** (`ui.panel`): native bordered container with a title. Never a panel inside a panel.
- **KPI cards** (`ui.kpis`): native `st.metric`.
- **Bin levels** (`ui.bin_levels`): five tanks with one alert line at 80%.
- **Rows** (`ui.rows`): name, value and a detail line, for lists that are not tables.
- **Charts** (`charts.chart`): one axis, thin lines, legend from two series.

## Do's and Don'ts
- Do use Streamlit's own components first. Style them through their `key`.
- Do keep the homepage drawing as the only larger animation.
- Don't add gradients, decorative shapes, icon cards or a second accent colour.
- Don't show a value that was not measured without calling it an estimate.
