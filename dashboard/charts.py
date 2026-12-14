"""Interactive ECharts charts that follow the dashboard's light / dark theme."""
import pandas as pd
from streamlit_echarts import st_echarts

import theme


def echo_chart(data, *, key, kind="bar", colors=None, percent=False, stacked=False,
               area=False, height=280):
    """Render a dashboard series or table as an interactive ECharts chart."""
    C = theme.colors()
    frame = data.to_frame() if isinstance(data, pd.Series) else data
    palette = colors or theme.series_colors()
    show_legend = len(frame.columns) > 1

    if isinstance(frame.index, pd.DatetimeIndex):
        single_day = frame.index.normalize().nunique() == 1
        date_format = "%H:%M" if single_day else "%b %d %H:%M"
        labels = frame.index.strftime(date_format).tolist()
    else:
        labels = frame.index.map(lambda v: str(v).title()).tolist()

    series = []
    for i, (name, values) in enumerate(frame.items()):
        trace = {
            "name": str(name).title() if not percent else str(name),
            "type": kind,
            "data": [None if pd.isna(value) else round(float(value), 2) for value in values],
            "emphasis": {"focus": "series"},
        }
        if kind == "bar":
            trace["barMaxWidth"] = 34
            trace["itemStyle"] = {"borderRadius": [4, 4, 0, 0], "borderColor": C["surface"],
                                  "borderWidth": 1}
            if stacked:
                trace["stack"] = "drops"
        else:
            trace["smooth"] = 0.25
            trace["showSymbol"] = len(frame) <= 2 or int(values.count()) <= 2
            trace["symbolSize"] = 8
            trace["lineStyle"] = {"width": 2.5}
            if area:
                color = palette[i % len(palette)]
                trace["areaStyle"] = {"color": {
                    "type": "linear", "x": 0, "y": 0, "x2": 0, "y2": 1,
                    "colorStops": [{"offset": 0, "color": color + "55"},
                                   {"offset": 1, "color": color + "05"}]}}
        series.append(trace)

    options = {
        "color": palette,
        "backgroundColor": "transparent",
        "textStyle": {"fontFamily": theme.FONT, "color": C["text"]},
        "tooltip": {
            "trigger": "axis",
            "axisPointer": {"type": "shadow" if kind == "bar" else "line"},
            "backgroundColor": C["surface"],
            "borderColor": C["border"],
            "textStyle": {"fontFamily": theme.FONT, "color": C["text"]},
            "valueFormatter": None,
        },
        "legend": {"show": show_legend, "type": "scroll", "top": 0, "icon": "roundRect",
                   "itemWidth": 12, "itemHeight": 12, "textStyle": {"color": C["text"]}},
        "grid": {"top": 40 if show_legend else 14, "left": 8, "right": 14, "bottom": 8,
                 "containLabel": True},
        "xAxis": {
            "type": "category",
            "data": labels,
            "boundaryGap": kind == "bar",
            "axisLabel": {"hideOverlap": True, "color": C["muted"]},
            "axisTick": {"show": False},
            "axisLine": {"lineStyle": {"color": C["border"]}},
        },
        "yAxis": {
            "type": "value",
            "min": 0,
            "axisLabel": {"color": C["muted"], "formatter": "{value}%" if percent else "{value}"},
            "splitLine": {"lineStyle": {"color": C["grid"], "type": "dashed"}},
        },
        "series": series,
    }
    del options["tooltip"]["valueFormatter"]
    if percent:
        options["yAxis"]["max"] = 100
    elif kind == "bar":
        options["yAxis"]["minInterval"] = 1
    st_echarts(options=options, height=f"{height}px", key=f"{key}-{C['name']}")


def bins_chart(counts, key):
    """Items per bin: one bar per bin, each in its bin's own colour."""
    C = theme.colors()
    bc = theme.bin_colors()
    data = [{"value": int(v), "itemStyle": {"color": bc.get(k, C["accent"]),
                                            "borderRadius": [4, 4, 0, 0]}}
            for k, v in counts.items()]
    options = {
        "backgroundColor": "transparent",
        "textStyle": {"fontFamily": theme.FONT, "color": C["text"]},
        "tooltip": {"trigger": "axis", "axisPointer": {"type": "shadow"},
                    "backgroundColor": C["surface"], "borderColor": C["border"],
                    "textStyle": {"color": C["text"]}},
        "grid": {"top": 24, "left": 8, "right": 14, "bottom": 8, "containLabel": True},
        "xAxis": {"type": "category", "data": [k.title() for k in counts.index],
                  "axisTick": {"show": False}, "axisLabel": {"color": C["muted"]},
                  "axisLine": {"lineStyle": {"color": C["border"]}}},
        "yAxis": {"type": "value", "minInterval": 1, "axisLabel": {"color": C["muted"]},
                  "splitLine": {"lineStyle": {"color": C["grid"], "type": "dashed"}}},
        "series": [{"name": "Items", "type": "bar", "barMaxWidth": 46, "data": data,
                    "label": {"show": True, "position": "top", "color": C["text"],
                              "fontWeight": 600}}],
    }
    st_echarts(options=options, height="280px", key=f"{key}-{C['name']}")
