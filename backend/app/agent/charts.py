from typing import Any
import uuid

# Culinary Glass + Liquid Metal color palette aligned with code.html
PALETTE = ["#791800", "#9C4400", "#FD853A", "#00319F", "#15803D", "#B45309"]


def build_charts_from_tool_traces(tool_traces: list[dict[str, Any]]) -> list[dict[str, Any]]:
    """Build ECharts Option JSON payloads from verified MCP tool results."""
    charts: list[dict[str, Any]] = []
    seen_types: set[str] = set()

    for trace in tool_traces:
        tool_name = trace.get("tool")
        data = trace.get("raw_result")
        if not isinstance(data, dict) or "error" in data:
            continue

        if tool_name == "query_multi_store_comparison" and data.get("stores"):
            stores = data["stores"]
            metric = data.get("metric", "revenue")
            metric_label = {"revenue": "营业额 (元)", "loss_rate": "损耗率 (%)", "avg_ticket": "客单价 (元)"}.get(
                metric, metric
            )
            values = [
                s["loss_rate_pct"] if metric == "loss_rate" else (s["avg_ticket"] if metric == "avg_ticket" else s["revenue"])
                for s in stores
            ]
            charts.append(
                {
                    "chart_id": f"ch_{uuid.uuid4().hex[:8]}",
                    "chart_type": "bar",
                    "title": f"多门店{metric_label}横向对比",
                    "subtitle": f"{data.get('date_from')} ~ {data.get('date_to')} · 权限内 {len(stores)} 家门店",
                    "echarts_option": {
                        "color": [PALETTE[0], PALETTE[2]],
                        "tooltip": {"trigger": "axis", "axisPointer": {"type": "shadow"}},
                        "grid": {"left": "4%", "right": "4%", "bottom": "8%", "containLabel": True},
                        "xAxis": {
                            "type": "category",
                            "data": [s["store_name"] for s in stores],
                            "axisLabel": {"interval": 0, "rotate": 12},
                        },
                        "yAxis": {"type": "value", "name": metric_label},
                        "series": [
                            {
                                "name": metric_label,
                                "type": "bar",
                                "barMaxWidth": 36,
                                "itemStyle": {"borderRadius": [8, 8, 0, 0]},
                                "data": values,
                            }
                        ],
                    },
                }
            )
            seen_types.add(tool_name)

        elif tool_name == "query_hq_region_overview" and data.get("regions"):
            regions = data["regions"]
            charts.append(
                {
                    "chart_id": f"ch_{uuid.uuid4().hex[:8]}",
                    "chart_type": "bar_line",
                    "title": "全国各大区经营汇总与健康度评分",
                    "subtitle": f"{data.get('date_from')} ~ {data.get('date_to')}",
                    "echarts_option": {
                        "color": [PALETTE[0], PALETTE[3]],
                        "tooltip": {"trigger": "axis"},
                        "legend": {"data": ["大区营业额 (元)", "运营健康度评分"]},
                        "grid": {"left": "4%", "right": "6%", "bottom": "6%", "containLabel": True},
                        "xAxis": {"type": "category", "data": [r["region_name"] for r in regions]},
                        "yAxis": [
                            {"type": "value", "name": "营业额 (元)"},
                            {"type": "value", "name": "健康度", "min": 50, "max": 100},
                        ],
                        "series": [
                            {
                                "name": "大区营业额 (元)",
                                "type": "bar",
                                "barMaxWidth": 42,
                                "itemStyle": {"borderRadius": [8, 8, 0, 0]},
                                "data": [r["revenue"] for r in regions],
                            },
                            {
                                "name": "运营健康度评分",
                                "type": "line",
                                "yAxisIndex": 1,
                                "smooth": True,
                                "data": [r["health_score"] for r in regions],
                            },
                        ],
                    },
                }
            )

        elif tool_name == "analyze_loss_attribution" and data.get("records"):
            records = sorted(data["records"][:10], key=lambda x: x["record_date"])
            charts.append(
                {
                    "chart_id": f"ch_{uuid.uuid4().hex[:8]}",
                    "chart_type": "bar_line",
                    "title": "理论耗用 vs 实际损耗与损耗率趋势",
                    "subtitle": f"实际损耗率 {data['summary']['actual_loss_rate_pct']}% · 行业基准 {data['summary']['baseline_loss_rate_pct']}%",
                    "echarts_option": {
                        "color": [PALETTE[2], PALETTE[0], PALETTE[3]],
                        "tooltip": {"trigger": "axis"},
                        "legend": {"data": ["理论耗用(kg)", "实际损耗(kg)", "损耗率(%)"]},
                        "grid": {"left": "4%", "right": "6%", "bottom": "6%", "containLabel": True},
                        "xAxis": {
                            "type": "category",
                            "data": [f"{r['record_date'][5:]} {r['ingredient_name'][:4]}" for r in records],
                        },
                        "yAxis": [
                            {"type": "value", "name": "重量 (kg)"},
                            {"type": "value", "name": "损耗率 (%)"},
                        ],
                        "series": [
                            {
                                "name": "理论耗用(kg)",
                                "type": "bar",
                                "itemStyle": {"borderRadius": [6, 6, 0, 0]},
                                "data": [r["theoretical_usage_qty"] for r in records],
                            },
                            {
                                "name": "实际损耗(kg)",
                                "type": "bar",
                                "itemStyle": {"borderRadius": [6, 6, 0, 0]},
                                "data": [r["loss_qty"] for r in records],
                            },
                            {
                                "name": "损耗率(%)",
                                "type": "line",
                                "yAxisIndex": 1,
                                "smooth": True,
                                "data": [r["loss_rate_pct"] for r in records],
                            },
                        ],
                    },
                }
            )

        elif tool_name == "query_store_revenue" and data.get("series") and tool_name not in seen_types:
            series = data["series"]
            charts.append(
                {
                    "chart_id": f"ch_{uuid.uuid4().hex[:8]}",
                    "chart_type": "bar_line",
                    "title": "门店营收与订单量趋势",
                    "subtitle": f"总营收 ¥{data.get('total_revenue', 0):,.2f} · 总订单 {data.get('total_orders', 0)} 单",
                    "echarts_option": {
                        "color": [PALETTE[0], PALETTE[2]],
                        "tooltip": {"trigger": "axis"},
                        "legend": {"data": ["营业额 (元)", "订单数"]},
                        "grid": {"left": "4%", "right": "6%", "bottom": "6%", "containLabel": True},
                        "xAxis": {"type": "category", "data": [s["period"] for s in series]},
                        "yAxis": [
                            {"type": "value", "name": "营业额 (元)"},
                            {"type": "value", "name": "订单数"},
                        ],
                        "series": [
                            {
                                "name": "营业额 (元)",
                                "type": "bar",
                                "barMaxWidth": 32,
                                "itemStyle": {"borderRadius": [6, 6, 0, 0]},
                                "data": [s["revenue"] for s in series],
                            },
                            {
                                "name": "订单数",
                                "type": "line",
                                "yAxisIndex": 1,
                                "smooth": True,
                                "data": [s["orders"] for s in series],
                            },
                        ],
                    },
                }
            )
            seen_types.add(tool_name)

        elif tool_name == "query_dish_sales_ranking" and data.get("items"):
            items = list(reversed(data["items"][:8]))
            charts.append(
                {
                    "chart_id": f"ch_{uuid.uuid4().hex[:8]}",
                    "chart_type": "bar",
                    "title": "菜品销量与营收排行",
                    "subtitle": f"{data.get('date_from')} ~ {data.get('date_to')}",
                    "echarts_option": {
                        "color": [PALETTE[1]],
                        "tooltip": {"trigger": "axis"},
                        "grid": {"left": "4%", "right": "6%", "bottom": "6%", "containLabel": True},
                        "xAxis": {"type": "value", "name": "销量 (份)"},
                        "yAxis": {"type": "category", "data": [it["dish_name"] for it in items]},
                        "series": [
                            {
                                "name": "销量 (份)",
                                "type": "bar",
                                "itemStyle": {"borderRadius": [0, 6, 6, 0]},
                                "data": [it["sales_qty"] for it in items],
                            }
                        ],
                    },
                }
            )

        elif tool_name == "query_member_metrics" and data.get("tiers"):
            tiers = data["tiers"]
            charts.append(
                {
                    "chart_id": f"ch_{uuid.uuid4().hex[:8]}",
                    "chart_type": "pie",
                    "title": "会员等级消费结构",
                    "subtitle": f"会员营收占比 {data.get('member_revenue_share_pct', 0)}% · 复购率 {data.get('repurchase_rate_pct', 0)}%",
                    "echarts_option": {
                        "color": PALETTE[: len(tiers)],
                        "tooltip": {"trigger": "item"},
                        "legend": {"bottom": "0%"},
                        "series": [
                            {
                                "name": "会员累计消费",
                                "type": "pie",
                                "radius": ["44%", "70%"],
                                "data": [{"name": t["tier"], "value": t["total_spend"]} for t in tiers],
                            }
                        ],
                    },
                }
            )

        elif tool_name == "compare_metrics":
            mode = data.get("mode")
            if mode == "period_compare" and data.get("period_a") and data.get("period_b"):
                pa = data["period_a"]
                pb = data["period_b"]
                deltas = data.get("deltas", {})
                rev_d = deltas.get("revenue", {})
                ord_d = deltas.get("orders", {})
                rev_pct = rev_d.get("delta_pct")
                ord_pct = ord_d.get("delta_pct")
                rev_pct_str = f"{rev_pct:+.1f}%" if rev_pct is not None else "基期为0"
                ord_pct_str = f"{ord_pct:+.1f}%" if ord_pct is not None else "基期为0"
                subtitle = (
                    f"A期 {pa.get('label')} vs B期 {pb.get('label')} · "
                    f"营收 {rev_pct_str} (¥{rev_d.get('delta', 0):+,.2f}) · 订单 {ord_pct_str}"
                )

                if data.get("metric") == "dish_sales" and pa.get("top_dishes"):
                    a_dishes = pa["top_dishes"][:6]
                    b_map = {d["dish_name"]: d["sales_qty"] for d in pb.get("top_dishes", [])}
                    names = [d["dish_name"] for d in a_dishes]
                    charts.append(
                        {
                            "chart_id": f"ch_{uuid.uuid4().hex[:8]}",
                            "chart_type": "bar",
                            "title": "A/B 周期菜品销量对比",
                            "subtitle": subtitle,
                            "echarts_option": {
                                "color": [PALETTE[0], PALETTE[2]],
                                "tooltip": {"trigger": "axis", "axisPointer": {"type": "shadow"}},
                                "legend": {"data": [f"A期 ({pa.get('label')})", f"B期 ({pb.get('label')})"], "bottom": 0},
                                "grid": {"left": "4%", "right": "4%", "bottom": "14%", "containLabel": True},
                                "xAxis": {"type": "category", "data": names, "axisLabel": {"interval": 0, "rotate": 12}},
                                "yAxis": {"type": "value", "name": "销量 (份)"},
                                "series": [
                                    {
                                        "name": f"A期 ({pa.get('label')})",
                                        "type": "bar",
                                        "barMaxWidth": 28,
                                        "itemStyle": {"borderRadius": [6, 6, 0, 0]},
                                        "data": [d["sales_qty"] for d in a_dishes],
                                    },
                                    {
                                        "name": f"B期 ({pb.get('label')})",
                                        "type": "bar",
                                        "barMaxWidth": 28,
                                        "itemStyle": {"borderRadius": [6, 6, 0, 0]},
                                        "data": [b_map.get(name, 0) for name in names],
                                    },
                                ],
                            },
                        }
                    )
                else:
                    ta = pa.get("daily_trend", [])
                    tb = pb.get("daily_trend", [])
                    max_len = max(len(ta), len(tb))
                    x_labels = [
                        (
                            f"{ta[i]['date'][5:]} vs {tb[i]['date'][5:]}"
                            if max_len == 1 and i < len(ta) and i < len(tb)
                            else f"D{i + 1} ({ta[i]['date'][5:] if i < len(ta) else '—'}/{tb[i]['date'][5:] if i < len(tb) else '—'})"
                        )
                        for i in range(max_len)
                    ]
                    charts.append(
                        {
                            "chart_id": f"ch_{uuid.uuid4().hex[:8]}",
                            "chart_type": "bar_line",
                            "title": "A/B 双周期营收与客单价对比",
                            "subtitle": subtitle,
                            "echarts_option": {
                                "color": [PALETTE[0], PALETTE[2], PALETTE[3]],
                                "tooltip": {"trigger": "axis", "axisPointer": {"type": "shadow"}},
                                "legend": {
                                    "data": [f"A期营收 ({pa.get('label')})", f"B期营收 ({pb.get('label')})"],
                                    "bottom": 0,
                                },
                                "grid": {"left": "4%", "right": "4%", "bottom": "14%", "containLabel": True},
                                "xAxis": {"type": "category", "data": x_labels},
                                "yAxis": {"type": "value", "name": "营业额 (元)"},
                                "series": [
                                    {
                                        "name": f"A期营收 ({pa.get('label')})",
                                        "type": "bar",
                                        "barMaxWidth": 32,
                                        "itemStyle": {"borderRadius": [6, 6, 0, 0]},
                                        "data": [ta[i]["revenue"] if i < len(ta) else 0.0 for i in range(max_len)],
                                    },
                                    {
                                        "name": f"B期营收 ({pb.get('label')})",
                                        "type": "bar",
                                        "barMaxWidth": 32,
                                        "itemStyle": {"borderRadius": [6, 6, 0, 0]},
                                        "data": [tb[i]["revenue"] if i < len(tb) else 0.0 for i in range(max_len)],
                                    },
                                ],
                            },
                        }
                    )

            elif mode == "store_pk" and data.get("stores"):
                stores = data["stores"]
                store_names = " vs ".join(s["store_name"] for s in stores[:3])
                daily_series = data.get("daily_series", {})
                dates = daily_series.get("dates", [])
                series_list = daily_series.get("series", [])
                if dates and series_list:
                    charts.append(
                        {
                            "chart_id": f"ch_{uuid.uuid4().hex[:8]}",
                            "chart_type": "line",
                            "title": "多店分日营收趋势 PK",
                            "subtitle": f"{data.get('date_from')} ~ {data.get('date_to')} · {store_names}",
                            "echarts_option": {
                                "color": PALETTE[: len(series_list)],
                                "tooltip": {"trigger": "axis"},
                                "legend": {
                                    "data": [s["store_name"] for s in series_list],
                                    "bottom": 0,
                                },
                                "grid": {"left": "4%", "right": "4%", "bottom": "14%", "containLabel": True},
                                "xAxis": {"type": "category", "data": [d[5:] for d in dates]},
                                "yAxis": {"type": "value", "name": "营业额 (元)"},
                                "series": [
                                    {
                                        "name": s["store_name"],
                                        "type": "line",
                                        "smooth": True,
                                        "data": s["revenues"],
                                    }
                                    for s in series_list
                                ],
                            },
                        }
                    )

                dish_matrix = data.get("dish_matrix", [])
                if dish_matrix:
                    dishes = [d["dish_name"] for d in dish_matrix]
                    charts.append(
                        {
                            "chart_id": f"ch_{uuid.uuid4().hex[:8]}",
                            "chart_type": "bar",
                            "title": "多店热销菜品销量 PK 矩阵",
                            "subtitle": f"{data.get('date_from')} ~ {data.get('date_to')} · Top {len(dishes)} 招牌菜品",
                            "echarts_option": {
                                "color": PALETTE[: len(stores)],
                                "tooltip": {"trigger": "axis", "axisPointer": {"type": "shadow"}},
                                "legend": {
                                    "data": [s["store_name"] for s in stores],
                                    "bottom": 0,
                                },
                                "grid": {"left": "4%", "right": "4%", "bottom": "14%", "containLabel": True},
                                "xAxis": {"type": "value", "name": "销量 (份)"},
                                "yAxis": {"type": "category", "inverse": True, "data": dishes},
                                "series": [
                                    {
                                        "name": s["store_name"],
                                        "type": "bar",
                                        "barMaxWidth": 16,
                                        "itemStyle": {"borderRadius": [0, 5, 5, 0]},
                                        "data": [d["by_store"].get(s["store_code"], 0) for d in dish_matrix],
                                    }
                                    for s in stores
                                ],
                            },
                        }
                    )

    return charts
