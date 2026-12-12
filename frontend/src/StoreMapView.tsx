import { useEffect, useMemo, useRef, useState } from "react";
import * as echarts from "echarts/core";
import type { EChartsOption } from "echarts";
import { EffectScatterChart, ScatterChart } from "echarts/charts";
import {
  GeoComponent,
  LegendComponent,
  TooltipComponent,
  VisualMapComponent,
} from "echarts/components";
import { CanvasRenderer } from "echarts/renderers";
import {
  Activity,
  AlertTriangle,
  BarChart3,
  CheckCircle2,
  Compass,
  Flame,
  MapPin,
  RefreshCw,
  RotateCcw,
  ShieldAlert,
  Sparkles,
  Store as StoreIcon,
  TrendingUp,
  UserCheck,
  Users,
} from "lucide-react";
import { api } from "./api";
import { CHINA_GEO_JSON } from "./chinaGeo";
import { Badge, Empty, money, number } from "./components";
import type { StoreMapPoint, StoreMapResponse } from "./types";

echarts.use([
  GeoComponent,
  ScatterChart,
  EffectScatterChart,
  TooltipComponent,
  VisualMapComponent,
  LegendComponent,
  CanvasRenderer,
]);

if (!echarts.getMap("china")) {
  echarts.registerMap("china", CHINA_GEO_JSON as any);
}

type HealthFilter = "all" | "healthy" | "warning" | "critical";

const HEALTH_META: Record<
  "healthy" | "warning" | "critical",
  { label: string; color: string; badgeTone: "success" | "warning" | "danger" }
> = {
  healthy: { label: "健康经营", color: "#15803D", badgeTone: "success" },
  warning: { label: "需关注预警", color: "#D97706", badgeTone: "warning" },
  critical: { label: "高损耗风险", color: "#BA1A1A", badgeTone: "danger" },
};

const HEALTH_PRIORITY: Record<"critical" | "warning" | "healthy", number> = {
  critical: 0,
  warning: 1,
  healthy: 2,
};

function computeMarkerSize(revenue: number, maxRevenue: number): number {
  if (maxRevenue <= 0 || revenue <= 0) return 15;
  const ratio = Math.sqrt(revenue / maxRevenue);
  return Math.round(14 + ratio * 18);
}

function escapeHtml(text: string): string {
  return text
    .replace(/&/g, "&amp;")
    .replace(/</g, "&lt;")
    .replace(/>/g, "&gt;")
    .replace(/"/g, "&quot;");
}

export function StoreMapView({
  dark,
  notify,
  onOpenStoreDashboard,
  onDiagnoseStore,
}: {
  dark: boolean;
  notify: (s: string) => void;
  onOpenStoreDashboard: (storeCode: string) => void;
  onDiagnoseStore: (prompt: string) => void;
}) {
  const [days, setDays] = useState<7 | 30>(7);
  const [healthFilter, setHealthFilter] = useState<HealthFilter>("all");
  const [data, setData] = useState<StoreMapResponse | null>(null);
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState("");
  const [revision, setRevision] = useState(0);
  const [selectedStoreCode, setSelectedStoreCode] = useState<string | null>(null);
  const [mapResetTick, setMapResetTick] = useState(0);

  const chartHostRef = useRef<HTMLDivElement>(null);
  const chartInstanceRef = useRef<echarts.ECharts | null>(null);

  useEffect(() => {
    const controller = new AbortController();
    setBusy(true);
    setError("");
    api<StoreMapResponse>(
      `/map/stores?days=${days}`,
      undefined,
      controller.signal,
    )
      .then((res) => {
        setData(res);
      })
      .catch((e) => {
        if (e.name !== "AbortError") {
          setError(e.message);
          notify(e.message);
        }
      })
      .finally(() => {
        if (!controller.signal.aborted) setBusy(false);
      });
    return () => controller.abort();
  }, [days, revision, notify]);

  const sortedPoints = useMemo(() => {
    if (!data?.points) return [];
    return [...data.points].sort((a, b) => {
      const pDiff =
        HEALTH_PRIORITY[a.health_level] - HEALTH_PRIORITY[b.health_level];
      if (pDiff !== 0) return pDiff;
      return b.period_revenue - a.period_revenue;
    });
  }, [data]);

  const filteredPoints = useMemo(() => {
    if (healthFilter === "all") return sortedPoints;
    return sortedPoints.filter((p) => p.health_level === healthFilter);
  }, [sortedPoints, healthFilter]);

  useEffect(() => {
    if (!filteredPoints.length) {
      setSelectedStoreCode(null);
      return;
    }
    if (
      !selectedStoreCode ||
      !filteredPoints.some((p) => p.store_code === selectedStoreCode)
    ) {
      setSelectedStoreCode(filteredPoints[0].store_code);
    }
  }, [filteredPoints, selectedStoreCode]);

  const selectedPoint: StoreMapPoint | null = useMemo(
    () =>
      filteredPoints.find((p) => p.store_code === selectedStoreCode) ??
      filteredPoints[0] ??
      null,
    [filteredPoints, selectedStoreCode],
  );

  const maxRevenue = useMemo(() => {
    const pts = data?.points ?? [];
    return pts.reduce((acc, p) => Math.max(acc, p.period_revenue), 0);
  }, [data]);

  const hasSummary = Boolean(data?.summary);

  useEffect(() => {
    if (!hasSummary) return;
    const host = chartHostRef.current;
    if (!host) return;

    const chart = echarts.init(host, dark ? "dark" : undefined);
    chartInstanceRef.current = chart;

    const handleClick = (params: any) => {
      const code = params?.data?.store_code;
      if (typeof code === "string" && code) {
        setSelectedStoreCode(code);
      }
    };
    chart.on("click", handleClick);

    const observer = new ResizeObserver(() => chart.resize());
    observer.observe(host);

    return () => {
      observer.disconnect();
      chart.off("click", handleClick);
      chart.dispose();
      chartInstanceRef.current = null;
    };
  }, [dark, hasSummary]);

  useEffect(() => {
    const chart = chartInstanceRef.current;
    if (!chart) return;

    const toSeriesItem = (p: StoreMapPoint) => ({
      name: p.store_name,
      value: [p.longitude, p.latitude, p.period_revenue],
      store_code: p.store_code,
      store: p,
      symbolSize: computeMarkerSize(p.period_revenue, maxRevenue),
      itemStyle: {
        color: p.health_color,
        borderColor:
          p.store_code === selectedPoint?.store_code
            ? dark
              ? "#FFF8F6"
              : "#251915"
            : "rgba(255,255,255,0.92)",
        borderWidth: p.store_code === selectedPoint?.store_code ? 3 : 1.5,
        shadowBlur: p.store_code === selectedPoint?.store_code ? 18 : 8,
        shadowColor: p.health_color,
      },
    });

    const healthyData = filteredPoints
      .filter((p) => p.health_level === "healthy")
      .map(toSeriesItem);
    const warningData = filteredPoints
      .filter((p) => p.health_level === "warning")
      .map(toSeriesItem);
    const criticalData = filteredPoints
      .filter((p) => p.health_level === "critical")
      .map(toSeriesItem);

    const selectedHaloData = selectedPoint
      ? [
          {
            name: `${selectedPoint.store_name}（当前选中）`,
            value: [
              selectedPoint.longitude,
              selectedPoint.latitude,
              selectedPoint.period_revenue,
            ],
            store_code: selectedPoint.store_code,
            store: selectedPoint,
            symbolSize:
              computeMarkerSize(selectedPoint.period_revenue, maxRevenue) + 12,
          },
        ]
      : [];

    const option: EChartsOption = {
      backgroundColor: "transparent",
      tooltip: {
        trigger: "item",
        confine: true,
        backgroundColor: dark
          ? "rgba(42, 28, 25, 0.94)"
          : "rgba(255, 248, 246, 0.96)",
        borderColor: dark ? "#65463C" : "#E5C9C1",
        borderWidth: 1,
        padding: [12, 14],
        textStyle: {
          color: dark ? "#F6DDD8" : "#251915",
          fontFamily: "Instrument Sans, PingFang SC, Microsoft YaHei, sans-serif",
          fontSize: 12,
        },
        formatter: (params: any) => {
          const st: StoreMapPoint | undefined = params?.data?.store;
          if (!st) return escapeHtml(String(params?.name ?? ""));
          return `
            <div style="min-width:225px;line-height:1.65;">
              <div style="display:flex;align-items:center;justify-content:space-between;gap:10px;margin-bottom:6px;">
                <strong style="font-size:13px;">${escapeHtml(st.store_name)}</strong>
                <span style="display:inline-flex;align-items:center;gap:4px;font-size:11px;font-weight:600;color:${escapeHtml(st.health_color)};">
                  <span style="width:7px;height:7px;border-radius:999px;background:${escapeHtml(st.health_color)};display:inline-block;"></span>
                  ${escapeHtml(st.health_label)}
                </span>
              </div>
              <div style="font-size:11px;opacity:0.78;margin-bottom:8px;">
                ${escapeHtml(st.store_code)} · ${escapeHtml(st.city)} · ${escapeHtml(st.region_name)}
              </div>
              <div style="display:grid;grid-template-columns:1fr 1fr;gap:4px 12px;font-size:11px;">
                <span>周期营收</span><strong style="text-align:right;font-family:'Red Hat Mono',monospace;">${escapeHtml(money(st.period_revenue))}</strong>
                <span>今日营收</span><strong style="text-align:right;font-family:'Red Hat Mono',monospace;">${escapeHtml(money(st.today_revenue))}</strong>
                <span>平均客单价</span><strong style="text-align:right;font-family:'Red Hat Mono',monospace;">${escapeHtml(money(st.avg_ticket))}</strong>
                <span>综合损耗率</span><strong style="text-align:right;font-family:'Red Hat Mono',monospace;color:${escapeHtml(st.health_color)};">${st.loss_rate_pct}% (${st.alert_count}预警)</strong>
              </div>
              <div style="margin-top:8px;padding-top:6px;border-top:1px solid ${dark ? "#65463C" : "#E5C9C1"};font-size:11px;">
                热销 Top1：<strong>${escapeHtml(st.top_dish_name)}</strong>
              </div>
            </div>
          `;
        },
      },
      geo: {
        map: "china",
        roam: true,
        zoom: 1.24,
        center: [105.5, 35.2],
        scaleLimit: { min: 0.9, max: 8 },
        itemStyle: {
          areaColor: dark ? "#2A1C19" : "#FFF1ED",
          borderColor: dark ? "#65463C" : "#D9B2A8",
          borderWidth: 1,
          shadowColor: dark
            ? "rgba(0, 0, 0, 0.35)"
            : "rgba(121, 24, 0, 0.08)",
          shadowBlur: 10,
        },
        emphasis: {
          label: {
            show: true,
            color: dark ? "#FFB4A2" : "#791800",
            fontSize: 11,
            fontWeight: 600,
          },
          itemStyle: {
            areaColor: dark ? "#412C25" : "#FFE2DA",
            borderColor: dark ? "#FFB4A2" : "#9E2A0B",
            borderWidth: 1.3,
          },
        },
        select: {
          disabled: true,
        },
      },
      series: [
        {
          name: "选中焦点",
          type: "scatter",
          coordinateSystem: "geo",
          symbol: "circle",
          silent: true,
          zlevel: 1,
          itemStyle: {
            color: "transparent",
            borderColor: dark ? "#FFB68F" : "#791800",
            borderWidth: 2,
            shadowBlur: 16,
            shadowColor: dark ? "#FFB68F" : "#9E2A0B",
          },
          data: selectedHaloData,
        },
        {
          name: "健康经营",
          type: "scatter",
          coordinateSystem: "geo",
          zlevel: 2,
          label: {
            show: true,
            position: "right",
            distance: 6,
            formatter: (p: any) => p?.data?.store?.city ?? "",
            color: dark ? "#F6DDD8" : "#251915",
            fontSize: 11,
            fontWeight: 500,
            backgroundColor: dark
              ? "rgba(28, 16, 14, 0.72)"
              : "rgba(255, 255, 255, 0.78)",
            borderRadius: 4,
            padding: [2, 5],
          },
          emphasis: { scale: 1.28 },
          data: healthyData,
        },
        {
          name: "需关注预警",
          type: "scatter",
          coordinateSystem: "geo",
          zlevel: 3,
          label: {
            show: true,
            position: "right",
            distance: 6,
            formatter: (p: any) => p?.data?.store?.city ?? "",
            color: dark ? "#FFCD8B" : "#9C4400",
            fontSize: 11,
            fontWeight: 600,
            backgroundColor: dark
              ? "rgba(28, 16, 14, 0.78)"
              : "rgba(255, 248, 246, 0.88)",
            borderRadius: 4,
            padding: [2, 5],
          },
          emphasis: { scale: 1.28 },
          data: warningData,
        },
        {
          name: "高损耗风险",
          type: "effectScatter",
          coordinateSystem: "geo",
          zlevel: 4,
          showEffectOn: "render",
          rippleEffect: {
            brushType: "stroke",
            scale: 3.5,
            period: 3.4,
          },
          label: {
            show: true,
            position: "top",
            distance: 8,
            formatter: (p: any) => p?.data?.store?.store_name ?? "",
            color: dark ? "#FFB4AB" : "#BA1A1A",
            fontSize: 11,
            fontWeight: 700,
            backgroundColor: dark
              ? "rgba(81, 35, 31, 0.9)"
              : "rgba(255, 218, 214, 0.92)",
            borderColor: dark ? "#FFB4AB" : "#BA1A1A",
            borderWidth: 1,
            borderRadius: 6,
            padding: [3, 7],
          },
          emphasis: { scale: 1.22 },
          data: criticalData,
        },
      ],
    };

    chart.setOption(option, { notMerge: true });
    chart.resize();
  }, [filteredPoints, selectedPoint, maxRevenue, dark, mapResetTick, hasSummary]);

  const summary = data?.summary;

  return (
    <div className="flex flex-col gap-5">
      {/* Header & Controls */}
      <div className="page-title row between wrap" style={{ marginBottom: 4 }}>
        <div>
          <div className="eyebrow">
            <span />
            NATIONAL STORE HEALTH MAP
          </div>
          <h1>全国店铺经营态势地图</h1>
          <p>
            总部总监全局地理沙盘 · 实时追踪全国门店营收规模、损耗预警与店长履职状态
            {data?.period && (
              <span className="font-mono ml-2">
                ({data.period.date_from} ~ {data.period.date_to})
              </span>
            )}
          </p>
        </div>

        <div className="row wrap">
          <div className="segmented" role="group" aria-label="统计周期">
            {([7, 30] as const).map((n) => (
              <button
                key={n}
                type="button"
                aria-pressed={days === n}
                className={days === n ? "active" : ""}
                onClick={() => setDays(n)}
              >
                近 {n} 天
              </button>
            ))}
          </div>
          <button
            type="button"
            className="liquid-glass-btn"
            disabled={busy}
            onClick={() => setRevision((v) => v + 1)}
          >
            <RefreshCw size={16} className={busy ? "spin" : ""} />
            刷新地图
          </button>
        </div>
      </div>

      {/* Health Filter Chips */}
      <div className="row wrap" role="group" aria-label="门店健康度筛选">
        {[
          {
            key: "all" as const,
            label: "全部门店",
            count: summary?.total_stores ?? 0,
            dot: "var(--primary)",
          },
          {
            key: "healthy" as const,
            label: "健康经营",
            count: summary?.healthy_count ?? 0,
            dot: "#15803D",
          },
          {
            key: "warning" as const,
            label: "需关注预警",
            count: summary?.warning_count ?? 0,
            dot: "#D97706",
          },
          {
            key: "critical" as const,
            label: "高损耗风险",
            count: summary?.critical_count ?? 0,
            dot: "#BA1A1A",
          },
        ].map((chip) => {
          const active = healthFilter === chip.key;
          return (
            <button
              key={chip.key}
              type="button"
              aria-pressed={active}
              className={active ? "liquid-metal-primary" : "liquid-glass-btn"}
              style={{
                borderRadius: 999,
                padding: "7px 14px",
                fontSize: 12,
                fontWeight: active ? 600 : 500,
              }}
              onClick={() => setHealthFilter(chip.key)}
            >
              <span
                style={{
                  width: 8,
                  height: 8,
                  borderRadius: 999,
                  background: active ? "#FFFFFF" : chip.dot,
                  display: "inline-block",
                }}
              />
              <span>{chip.label}</span>
              <span className="font-mono" style={{ opacity: active ? 0.95 : 0.75 }}>
                {chip.count}
              </span>
            </button>
          );
        })}
      </div>

      {busy && !data && (
        <div className="loading glass-panel" role="status">
          正在加载全国门店地理分布与经营健康度…
        </div>
      )}

      {error && !data && (
        <Empty title="全国经营地图暂不可用">{error}，请确认总监权限或点击刷新重试。</Empty>
      )}

      {summary && (
        <>
          {/* Top 6 KPI Strip */}
          <div className="grid grid-cols-2 md:grid-cols-3 xl:grid-cols-6 gap-3.5">
            {[
              {
                label: "全国门店总数",
                value: `${summary.total_stores}`,
                unit: "家",
                sub: "已纳入零信任监管",
                icon: StoreIcon,
                color: "var(--primary)",
              },
              {
                label: "健康经营门店",
                value: `${summary.healthy_count}`,
                unit: "家",
                sub: "损耗率 < 4.0% 且无预警",
                icon: CheckCircle2,
                color: "#15803D",
              },
              {
                label: "需关注预警",
                value: `${summary.warning_count}`,
                unit: "家",
                sub: "损耗 >= 4.0% 或 1 项预警",
                icon: AlertTriangle,
                color: "#D97706",
              },
              {
                label: "高损耗风险",
                value: `${summary.critical_count}`,
                unit: "家",
                sub: "损耗 >= 6.0% 或 >= 2 项预警",
                icon: ShieldAlert,
                color: "#BA1A1A",
              },
              {
                label: `近 ${days} 天全国营收`,
                value: money(summary.total_revenue),
                unit: "",
                sub: "全品牌多门店汇总",
                icon: TrendingUp,
                color: "var(--primary)",
              },
              {
                label: "全国综合损耗率",
                value: `${summary.avg_loss_rate_pct}%`,
                unit: "",
                sub: "门店均值 · 基准线 3.0%",
                icon: Activity,
                color:
                  summary.avg_loss_rate_pct >= 6
                    ? "#BA1A1A"
                    : summary.avg_loss_rate_pct >= 4
                      ? "#D97706"
                      : "#15803D",
              },
            ].map((item) => (
              <section
                key={item.label}
                className="glass-panel rounded-2xl p-4 flex flex-col justify-between gap-2"
              >
                <div className="row between">
                  <small>{item.label}</small>
                  <item.icon size={17} style={{ color: item.color }} />
                </div>
                <strong
                  className="font-mono"
                  style={{
                    fontSize: 22,
                    lineHeight: 1.3,
                    color: item.color,
                    fontWeight: 600,
                  }}
                >
                  {item.value}
                  {item.unit && (
                    <span
                      style={{
                        fontSize: 12,
                        marginLeft: 4,
                        fontWeight: 400,
                        color: "var(--muted)",
                      }}
                    >
                      {item.unit}
                    </span>
                  )}
                </strong>
                <small style={{ fontSize: 11 }}>{item.sub}</small>
              </section>
            ))}
          </div>

          {/* Main Split: Interactive Map (Left) + Equal-Height Selected Store Profile (Right) */}
          <div className="grid grid-cols-1 xl:grid-cols-12 gap-5 items-stretch">
            {/* Left Map Panel */}
            <section className="xl:col-span-7 glass-panel rounded-2xl p-5 flex flex-col justify-between gap-3 h-full">
              <div className="row between wrap">
                <div>
                  <h2 style={{ display: "flex", alignItems: "center", gap: 8 }}>
                    <Compass size={19} style={{ color: "var(--primary)" }} />
                    中国区域门店经营热力分布
                  </h2>
                  <small>
                    点位面积映射近 {days} 天营收规模 · 高风险门店开启呼吸涟漪预警
                  </small>
                </div>
                <div className="row wrap" style={{ gap: 8 }}>
                  <span className="badge success">健康 #15803D</span>
                  <span className="badge warning">预警 #D97706</span>
                  <span className="badge danger">高危 #BA1A1A</span>
                  <button
                    type="button"
                    className="liquid-glass-btn"
                    style={{ padding: "6px 11px", fontSize: 12 }}
                    onClick={() => setMapResetTick((t) => t + 1)}
                    title="重置地图缩放与中心视角"
                  >
                    <RotateCcw size={14} />
                    重置视角
                  </button>
                </div>
              </div>

              <div
                style={{
                  position: "relative",
                  width: "100%",
                  height: 540,
                  borderRadius: 14,
                  border: "1px solid var(--border)",
                  background: dark
                    ? "radial-gradient(circle at 55% 42%, rgba(180, 77, 0, 0.12), rgba(23, 11, 9, 0.65))"
                    : "radial-gradient(circle at 55% 42%, rgba(253, 133, 58, 0.11), rgba(255, 255, 255, 0.6))",
                  overflow: "hidden",
                }}
              >
                <div
                  ref={chartHostRef}
                  role="img"
                  aria-label="全国门店经营健康度分布地图"
                  style={{ width: "100%", height: "100%" }}
                />
                {filteredPoints.length === 0 && (
                  <div
                    style={{
                      position: "absolute",
                      inset: 0,
                      display: "grid",
                      placeItems: "center",
                      pointerEvents: "none",
                    }}
                  >
                    <div className="glass-panel rounded-xl px-5 py-3 text-center">
                      <strong>当前筛选条件下暂无门店</strong>
                      <p style={{ fontSize: 12, color: "var(--muted)" }}>
                        请点击上方筛选芯片切换查看其他健康度分级门店
                      </p>
                    </div>
                  </div>
                )}
              </div>

              <div className="row between wrap">
                <small>
                  离线内置标准中国省级 GeoJSON 轮廓 · 零外部地图 Key 依赖
                </small>
                <small className="font-mono">
                  当前显示 {filteredPoints.length} / {summary.total_stores} 家门店
                </small>
              </div>
            </section>

            {/* Right Sidebar: Selected Store Profile Card (equal height with Map) */}
            <aside className="xl:col-span-5 flex flex-col">
              <section className="glass-panel rounded-2xl p-5 flex flex-col justify-between gap-4 h-full">
                {selectedPoint ? (
                  <>
                    <div className="flex flex-col gap-4">
                      <div className="row between wrap" style={{ alignItems: "flex-start" }}>
                        <div>
                          <div className="row" style={{ gap: 8, marginBottom: 4 }}>
                            <span className="badge font-mono">
                              {selectedPoint.store_code}
                            </span>
                            <Badge
                              tone={
                                HEALTH_META[selectedPoint.health_level].badgeTone
                              }
                            >
                              {selectedPoint.health_label}
                            </Badge>
                            <Badge>
                              {selectedPoint.status === "open"
                                ? "正常营业"
                                : selectedPoint.status}
                            </Badge>
                          </div>
                          <h2 style={{ fontSize: 22, marginTop: 6 }}>
                            {selectedPoint.store_name}
                          </h2>
                          <small>
                            {selectedPoint.region_name} · {selectedPoint.city}
                          </small>
                        </div>
                        <div
                          style={{
                            width: 42,
                            height: 42,
                            borderRadius: 12,
                            display: "grid",
                            placeItems: "center",
                            background: `${selectedPoint.health_color}1A`,
                            color: selectedPoint.health_color,
                            border: `1px solid ${selectedPoint.health_color}55`,
                          }}
                        >
                          <MapPin size={20} />
                        </div>
                      </div>

                      <div
                        style={{
                          padding: "12px 14px",
                          borderRadius: 12,
                          background: "var(--surface-low)",
                          border: "1px solid var(--border)",
                          fontSize: 12,
                          display: "flex",
                          flexDirection: "column",
                          gap: 8,
                        }}
                      >
                        <div className="row between wrap">
                          <span className="muted">门店地址</span>
                          <span style={{ fontWeight: 500 }}>
                            {selectedPoint.address}
                          </span>
                        </div>
                        <div className="row between wrap">
                          <span className="muted">地理坐标</span>
                          <span className="font-mono">
                            {selectedPoint.longitude.toFixed(4)}°E,{" "}
                            {selectedPoint.latitude.toFixed(4)}°N
                          </span>
                        </div>
                        <div className="row between wrap">
                          <span className="muted" style={{ display: "inline-flex", alignItems: "center", gap: 4 }}>
                            <UserCheck size={13} /> 负责店长 / 区域经理
                          </span>
                          <span style={{ fontWeight: 500 }}>
                            {selectedPoint.manager_name ?? "待分配"} ·{" "}
                            {selectedPoint.region_manager_name ?? "待分配"}
                          </span>
                        </div>
                      </div>

                      <div className="grid grid-cols-2 sm:grid-cols-3 gap-3">
                        {[
                          {
                            label: `近 ${days} 天营收`,
                            value: money(selectedPoint.period_revenue),
                          },
                          {
                            label: "今日营收",
                            value: money(selectedPoint.today_revenue),
                          },
                          {
                            label: "平均客单价",
                            value: money(selectedPoint.avg_ticket),
                          },
                          {
                            label: `近 ${days} 天订单`,
                            value: `${number(selectedPoint.period_orders)} 单`,
                          },
                          {
                            label: "综合损耗率",
                            value: `${selectedPoint.loss_rate_pct}%`,
                            color: selectedPoint.health_color,
                          },
                          {
                            label: "近 3 日预警",
                            value: `${selectedPoint.alert_count} 项`,
                            color:
                              selectedPoint.alert_count > 0
                                ? selectedPoint.health_color
                                : undefined,
                          },
                        ].map((m) => (
                          <div
                            key={m.label}
                            style={{
                              padding: "12px 12px",
                              borderRadius: 11,
                              background: "var(--surface)",
                              border: "1px solid var(--border)",
                            }}
                          >
                            <small style={{ display: "block", fontSize: 11 }}>
                              {m.label}
                            </small>
                            <strong
                              className="font-mono"
                              style={{
                                display: "block",
                                fontSize: 16,
                                marginTop: 6,
                                color: m.color ?? "var(--text)",
                              }}
                            >
                              {m.value}
                            </strong>
                          </div>
                        ))}
                      </div>

                      <div
                        className="row between"
                        style={{
                          padding: "12px 14px",
                          borderRadius: 12,
                          background: "var(--surface-low)",
                          border: "1px solid var(--border)",
                        }}
                      >
                        <span
                          className="row"
                          style={{ gap: 6, fontSize: 12, color: "var(--muted)" }}
                        >
                          <Flame size={15} style={{ color: "var(--secondary)" }} />
                          周期热销 Top 1
                        </span>
                        <strong style={{ fontSize: 13 }}>
                          {selectedPoint.top_dish_name}
                        </strong>
                      </div>
                    </div>

                    <div className="grid grid-cols-1 sm:grid-cols-2 gap-3 pt-2 border-t border-[var(--border)]">
                      <button
                        type="button"
                        className="liquid-glass-btn"
                        style={{ width: "100%", fontSize: 13, fontWeight: 500, padding: "11px 14px" }}
                        onClick={() =>
                          onOpenStoreDashboard(selectedPoint.store_code)
                        }
                      >
                        <BarChart3 size={16} />
                        查看该店经营看板
                      </button>
                      <button
                        type="button"
                        className="liquid-metal-primary"
                        style={{ width: "100%", fontSize: 13, fontWeight: 600, padding: "11px 14px" }}
                        onClick={() =>
                          onDiagnoseStore(
                            `请对${selectedPoint.store_name}（${selectedPoint.store_code}，${selectedPoint.city}）近${days}天经营情况做一次全面AI诊断：当前综合损耗率 ${selectedPoint.loss_rate_pct}%、近3日中高危预警 ${selectedPoint.alert_count} 项、周期营收 ${money(selectedPoint.period_revenue)}、热销Top1为「${selectedPoint.top_dish_name}」。请分析异常损耗原因并给出库存调拨或经营优化建议。`,
                          )
                        }
                      >
                        <Sparkles size={16} />
                        AI 一键诊断该店
                      </button>
                    </div>
                  </>
                ) : (
                  <Empty title="暂未选中门店">
                    点击左侧地图上的门店点位或下方列表查看详细经营档案。
                  </Empty>
                )}
              </section>
            </aside>
          </div>

          {/* Full-Width Horizontal Store Health Ranking Grid */}
          <section className="glass-panel rounded-2xl p-5 flex flex-col gap-3.5">
            <div className="row between wrap">
              <h3 style={{ display: "flex", alignItems: "center", gap: 7 }}>
                <Users size={16} style={{ color: "var(--primary)" }} />
                全国门店健康度列表
              </h3>
              <small className="font-mono">
                按风险优先级排序 · 横向平铺 · 共 {filteredPoints.length} 家
              </small>
            </div>

            <div className="grid grid-cols-1 md:grid-cols-2 xl:grid-cols-3 gap-3">
              {filteredPoints.map((pt) => {
                const isSelected = selectedPoint?.store_code === pt.store_code;
                return (
                  <button
                    key={pt.store_code}
                    type="button"
                    onClick={() => setSelectedStoreCode(pt.store_code)}
                    style={{
                      width: "100%",
                      justifyContent: "space-between",
                      textAlign: "left",
                      padding: "13px 15px",
                      borderRadius: 13,
                      border: isSelected
                        ? "1.5px solid var(--primary)"
                        : "1px solid var(--border)",
                      background: isSelected
                        ? "var(--surface-mid)"
                        : "var(--surface)",
                      boxShadow: isSelected
                        ? "0 4px 14px -4px var(--shadow)"
                        : "none",
                    }}
                  >
                    <div style={{ minWidth: 0 }}>
                      <div className="row" style={{ gap: 8 }}>
                        <span
                          style={{
                            width: 9,
                            height: 9,
                            borderRadius: 999,
                            background: pt.health_color,
                            boxShadow:
                              pt.health_level === "critical"
                                ? `0 0 8px ${pt.health_color}`
                                : undefined,
                            display: "inline-block",
                            flexShrink: 0,
                          }}
                        />
                        <strong
                          style={{
                            fontSize: 13,
                            overflow: "hidden",
                            textOverflow: "ellipsis",
                            whiteSpace: "nowrap",
                          }}
                        >
                          {pt.store_name}
                        </strong>
                        <span
                          className="font-mono"
                          style={{ fontSize: 11, color: "var(--muted)" }}
                        >
                          {pt.store_code}
                        </span>
                      </div>
                      <small style={{ display: "block", marginTop: 4 }}>
                        {pt.city} · {pt.region_name} · 店长{" "}
                        {pt.manager_name ?? "待分配"}
                      </small>
                    </div>

                    <div style={{ textAlign: "right", flexShrink: 0 }}>
                      <strong
                        className="font-mono"
                        style={{ display: "block", fontSize: 13 }}
                      >
                        {money(pt.period_revenue)}
                      </strong>
                      <small
                        className="font-mono"
                        style={{
                          color: pt.health_color,
                          fontWeight: 600,
                        }}
                      >
                        损耗 {pt.loss_rate_pct}% · {pt.alert_count} 预警
                      </small>
                    </div>
                  </button>
                );
              })}
            </div>
          </section>
        </>
      )}
    </div>
  );
}

export default StoreMapView;
