"""Charts (Apache ECharts, built into Streamlit) in the dashboard's light or dark colours."""
import pandas as pd
import streamlit as st

import theme


def chart(table, *, key, alt, kind="bar", colors=None, percent=False, height=280, threshold=None):
    """table: index = time buckets or categories, one column per series. Several bar series
    are stacked. threshold: a value to mark with a dashed line."""
    c = theme.colors()
    table = table.to_frame() if isinstance(table, pd.Series) else table
    table = table.rename(columns=str)
    palette = colors or [c["fill" if kind == "bar" else "accent"]]

    if isinstance(table.index, pd.DatetimeIndex):
        one_day = table.index.normalize().nunique() == 1
        whole_days = (table.index == table.index.normalize()).all()
        labels = table.index.strftime("%H:%M" if one_day and not whole_days
                                      else "%d %b" if whole_days else "%d %b %H:%M")
    else:
        labels = table.index.map(str)
    source = table.round(1).reset_index(drop=True)
    source.insert(0, "x", labels)

    series = []
    for i, name in enumerate(table.columns):
        s = {"type": kind, "name": name, "encode": {"x": "x", "y": name},
             "emphasis": {"focus": "series" if len(table.columns) > 1 else "none"}}
        if kind == "bar":
            s |= {"barMaxWidth": 28, "stack": "all",
                  "itemStyle": {"borderColor": c["surface"], "borderWidth": 1, "borderRadius": 2}}
        else:
            s |= {"connectNulls": True, "symbol": "circle", "symbolSize": 7,
                  "showSymbol": len(table) <= 2 or bool(table[name].isna().any()),
                  "lineStyle": {"width": 2}}
        if threshold and i == 0:
            s["markLine"] = {
                "silent": True, "symbol": "none", "data": [{"yAxis": threshold}],
                "lineStyle": {"color": c["bad"], "type": "dashed", "width": 1.5},
                "label": {"show": False}}
        series.append(s)

    text = {"fontFamily": theme.FONT, "color": c["ink"]}
    legend = len(series) > 1
    y_axis = {"type": "value", "min": 0,
              "axisLabel": {"color": c["muted"], "formatter": "{value}%" if percent else "{value}"},
              "splitLine": {"lineStyle": {"color": c["line"]}}}
    y_axis |= {"max": 100} if percent else {"minInterval": 1}
    st.echarts_chart({
        "color": palette, "backgroundColor": "transparent", "textStyle": text,
        "dataset": {"source": source},
        "tooltip": {"trigger": "axis", "axisPointer": {"type": "shadow" if kind == "bar" else "line"},
                    "backgroundColor": c["surface"], "borderColor": c["line2"], "textStyle": text,
                    **({"valueFormatter": "%.0f%%"} if percent else {})},
        "legend": {"show": legend, "type": "scroll", "top": 0, "left": 0, "icon": "roundRect",
                   "itemWidth": 10, "itemHeight": 10, "itemGap": 16, "textStyle": text},
        "grid": {"top": 38 if legend else 12, "left": 4, "right": 30, "bottom": 4,
                 "containLabel": True},
        "xAxis": {"type": "category", "boundaryGap": kind == "bar", "axisTick": {"show": False},
                  "axisLabel": {"color": c["muted"], "hideOverlap": True},
                  "axisLine": {"lineStyle": {"color": c["line2"]}}},
        "yAxis": y_axis, "series": series,
    }, theme=None, height=height, key=f"chart_{key}", alt=alt)
