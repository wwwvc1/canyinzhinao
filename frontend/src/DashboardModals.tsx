import { useEffect, useMemo, useRef, useState } from "react";
import type { EChartsOption } from "echarts";
import {
  ArrowLeftRight,
  Calendar,
  Check,
  ChevronDown,
  Crown,
  GitCompareArrows,
  Search,
  Store as StoreIcon,
  TrendingDown,
  TrendingUp,
  X,
} from "lucide-react";
import { api } from "./api";
import { Badge, Chart, Empty, Modal, money, number } from "./components";
import type {
  AvailableStore,
  ChartDetailResponse,
  ChartType,
  DatePreset,
  DeltaMetric,
  Role,
  StoreCompareResponse,
} from "./types";

function toLocalIso(d: Date): string {
  const y = d.getFullYear();
  const m = String(d.getMonth() + 1).padStart(2, "0");
  const day = String(d.getDate()).padStart(2, "0");
  return `${y}-${m}-${day}`;
}

function shiftIso(baseIso: string, deltaDays: number): string {
  const [y, m, d] = baseIso.split("-").map(Number);
  const dt = new Date(y, (m || 1) - 1, d || 1);
  dt.setDate(dt.getDate() + deltaDays);
  return toLocalIso(dt);
}

function daysBetween(fromIso: string, toIso: string): number {
  const [y1, m1, d1] = fromIso.split("-").map(Number);
  const [y2, m2, d2] = toIso.split("-").map(Number);
  const a = new Date(y1, m1 - 1, d1).getTime();
  const b = new Date(y2, m2 - 1, d2).getTime();
  return Math.max(1, Math.round((b - a) / 86400000) + 1);
}

function defaultPeriodDates(preset: DatePreset): { from: string; to: string } {
  const today = toLocalIso(new Date());
  if (preset === "today" || preset === "single_date") return { from: today, to: today };
  if (preset === "30d") return { from: shiftIso(today, -29), to: today };
  return { from: shiftIso(today, -6), to: today };
}

const CHART_META: Record<ChartType, { title: string; subtitle: string }> = {
  revenue_trend: {
    title: "营收与客单价趋势",
    subtitle: "按日追踪营业额、订单量与平均客单价波动",
  },
  top_dishes: {
    title: "热销菜品榜",
    subtitle: "统计菜品销量份额、销售额与均价表现",
  },
  member_tiers: {
    title: "会员等级构成",
    subtitle: "分析各等级会员活跃消费订单与营收贡献",
  },
  store_comparison: {
    title: "辖区门店营收对比",
    subtitle: "仅统计当前角色授权范围内的门店营收与损耗",
  },
};

const PRESET_OPTIONS: { value: DatePreset; label: string }[] = [
  { value: "today", label: "今天" },
  { value: "7d", label: "近 7 天" },
  { value: "30d", label: "近 30 天" },
  { value: "single_date", label: "单日" },
  { value: "custom_range", label: "时间段" },
];

export function StoreSearchCombobox({
  stores,
  selectedStoreCode,
  onSelect,
  role,
}: {
  stores: AvailableStore[];
  selectedStoreCode: string | null;
  onSelect: (code: string | null) => void;
  role: Role;
}) {
  const [open, setOpen] = useState(false);
  const [query, setQuery] = useState("");
  const [activeIndex, setActiveIndex] = useState(0);
  const wrapRef = useRef<HTMLDivElement>(null);

  const selectedStore = useMemo(
    () => stores.find((s) => s.store_code === selectedStoreCode) ?? null,
    [stores, selectedStoreCode],
  );

  const filtered = useMemo(() => {
    const q = query.trim().toLowerCase();
    if (!q) return stores;
    return stores.filter(
      (s) =>
        s.store_name.toLowerCase().includes(q) ||
        s.store_code.toLowerCase().includes(q) ||
        s.region_name.toLowerCase().includes(q),
    );
  }, [stores, query]);

  useEffect(() => {
    function handleOutside(e: MouseEvent) {
      if (wrapRef.current && !wrapRef.current.contains(e.target as Node)) {
        setOpen(false);
      }
    }
    document.addEventListener("mousedown", handleOutside);
    return () => document.removeEventListener("mousedown", handleOutside);
  }, []);

  useEffect(() => {
    setActiveIndex(0);
  }, [query, open]);

  const showAllOption = role !== "store_manager";
  const totalOptions = (showAllOption ? 1 : 0) + filtered.length;

  function choose(code: string | null) {
    onSelect(code);
    setQuery("");
    setOpen(false);
  }

  return (
    <div className="store-combobox" ref={wrapRef}>
      <div className={`store-combobox-input glass-panel ${open ? "open" : ""}`}>
        <Search size={15} className="combobox-icon" />
        <input
          type="text"
          role="combobox"
          aria-expanded={open}
          aria-controls="store-combobox-list"
          aria-label="搜索权限内门店"
          placeholder={
            selectedStore
              ? `${selectedStore.store_code} · ${selectedStore.store_name}`
              : `搜索权限门店（共 ${stores.length} 家）…`
          }
          value={query}
          onFocus={() => setOpen(true)}
          onChange={(e) => {
            setQuery(e.target.value);
            setOpen(true);
          }}
          onKeyDown={(e) => {
            if (!open && (e.key === "ArrowDown" || e.key === "Enter")) {
              setOpen(true);
              return;
            }
            if (e.key === "Escape") {
              setOpen(false);
              return;
            }
            if (e.key === "ArrowDown" && totalOptions > 0) {
              e.preventDefault();
              setActiveIndex((i) => (i + 1) % totalOptions);
            } else if (e.key === "ArrowUp" && totalOptions > 0) {
              e.preventDefault();
              setActiveIndex((i) => (i - 1 + totalOptions) % totalOptions);
            } else if (e.key === "Enter" && open) {
              e.preventDefault();
              if (showAllOption && activeIndex === 0) {
                choose(null);
              } else {
                const idx = showAllOption ? activeIndex - 1 : activeIndex;
                if (filtered[idx]) choose(filtered[idx].store_code);
              }
            }
          }}
        />
        {selectedStoreCode && role !== "store_manager" && (
          <button
            type="button"
            className="combobox-clear"
            onClick={() => choose(null)}
            title="还原为全部权限门店"
            aria-label="全部权限门店"
          >
            <X size={13} />
            <span>全部权限门店</span>
          </button>
        )}
        <button
          type="button"
          className="combobox-toggle"
          onClick={() => setOpen((v) => !v)}
          aria-label="展开门店列表"
        >
          <ChevronDown size={15} className={open ? "rotated" : ""} />
        </button>
      </div>

      {open && (
        <div
          id="store-combobox-list"
          role="listbox"
          aria-label="权限门店列表"
          className="store-combobox-menu glass-panel"
        >
          {showAllOption && (
            <button
              type="button"
              role="option"
              aria-selected={selectedStoreCode === null}
              className={`combobox-option ${selectedStoreCode === null ? "selected" : ""} ${
                activeIndex === 0 ? "highlighted" : ""
              }`}
              onClick={() => choose(null)}
            >
              <div>
                <strong>全部权限门店（汇总视图）</strong>
                <small>查看当前角色辖区全部 {stores.length} 家门店聚合指标</small>
              </div>
              {selectedStoreCode === null && <Check size={15} />}
            </button>
          )}
          {filtered.map((s, idx) => {
            const optionIdx = showAllOption ? idx + 1 : idx;
            const isSelected = selectedStoreCode === s.store_code;
            return (
              <button
                type="button"
                key={s.store_code}
                role="option"
                aria-selected={isSelected}
                className={`combobox-option ${isSelected ? "selected" : ""} ${
                  activeIndex === optionIdx ? "highlighted" : ""
                }`}
                onClick={() => choose(s.store_code)}
              >
                <div>
                  <div className="row">
                    <span className="store-code-pill font-mono">{s.store_code}</span>
                    <strong>{s.store_name}</strong>
                  </div>
                  <small>{s.region_name}</small>
                </div>
                {isSelected && <Check size={15} />}
              </button>
            );
          })}
          {!filtered.length && (
            <div className="combobox-empty">未在当前角色权限门店中匹配到 “{query}”</div>
          )}
          <div className="combobox-foot">
            <StoreIcon size={12} />
            <span>
              {role === "store_manager"
                ? "零信任边界 · 门店店长仅可查看本店数据"
                : `零信任边界 · 已授权 ${stores.length} 家门店`}
            </span>
          </div>
        </div>
      )}
    </div>
  );
}

function DeltaBadge({ metric }: { metric: DeltaMetric }) {
  const up = metric.delta >= 0;
  const pctText =
    metric.delta_pct === null
      ? "基期为 0"
      : `${metric.delta_pct >= 0 ? "+" : ""}${metric.delta_pct}%`;
  return (
    <span className={`delta-pill ${up ? "up" : "down"}`}>
      {up ? <TrendingUp size={12} /> : <TrendingDown size={12} />}
      <span className="font-mono tabular-nums">{pctText}</span>
    </span>
  );
}

function buildDetailChartOption(data: ChartDetailResponse): EChartsOption {
  const { chart_type, primary_period, compare_period } = data;
  const pRows = primary_period.rows;
  const cRows = compare_period?.rows ?? null;

  if (chart_type === "revenue_trend") {
    if (!cRows) {
      return {
        tooltip: { trigger: "axis" },
        legend: { bottom: 0 },
        grid: { left: 65, right: 65, top: 32, bottom: 56 },
        xAxis: {
          type: "category",
          data: pRows.map((r) => String(r.date).slice(5)),
        },
        yAxis: [
          { type: "value", name: "营收 / 元" },
          { type: "value", name: "客单价 / 元" },
        ],
        series: [
          {
            name: "营收",
            type: "bar",
            barMaxWidth: 28,
            data: pRows.map((r) => Number(r.revenue)),
            itemStyle: { borderRadius: [6, 6, 0, 0] },
          },
          {
            name: "客单价",
            type: "line",
            smooth: true,
            yAxisIndex: 1,
            data: pRows.map((r) => Number(r.avg_ticket)),
          },
        ],
      };
    }
    const maxLen = Math.max(pRows.length, cRows.length);
    const xLabels = Array.from({ length: maxLen }, (_, idx) => {
      const pd = pRows[idx]?.date ? String(pRows[idx].date).slice(5) : "—";
      const cd = cRows[idx]?.date ? String(cRows[idx].date).slice(5) : "—";
      return maxLen === 1 ? `${pd} vs ${cd}` : `D${idx + 1} (${pd}/${cd})`;
    });
    return {
      tooltip: { trigger: "axis" },
      legend: { bottom: 0 },
      grid: { left: 65, right: 25, top: 32, bottom: 58 },
      xAxis: { type: "category", data: xLabels },
      yAxis: { type: "value", name: "营收 / 元" },
      series: [
        {
          name: `A期营收 (${primary_period.label})`,
          type: "bar",
          barMaxWidth: 26,
          data: Array.from({ length: maxLen }, (_, i) => Number(pRows[i]?.revenue ?? 0)),
          itemStyle: { borderRadius: [6, 6, 0, 0] },
        },
        {
          name: `B期营收 (${compare_period?.label})`,
          type: "bar",
          barMaxWidth: 26,
          data: Array.from({ length: maxLen }, (_, i) => Number(cRows[i]?.revenue ?? 0)),
          itemStyle: { borderRadius: [6, 6, 0, 0] },
        },
      ],
    };
  }

  if (chart_type === "top_dishes") {
    const cMap = new Map(cRows?.map((r) => [String(r.dish_name), Number(r.sales_qty)]) ?? []);
    const names = pRows.map((r) => String(r.dish_name));
    if (!cRows) {
      return {
        tooltip: { trigger: "axis" },
        grid: { left: 140, right: 48, top: 20, bottom: 32 },
        xAxis: { type: "value", name: "销量 / 份" },
        yAxis: { type: "category", inverse: true, data: names },
        series: [
          {
            name: "销量",
            type: "bar",
            barMaxWidth: 22,
            label: { show: true, position: "right" },
            data: pRows.map((r) => Number(r.sales_qty)),
            itemStyle: { borderRadius: [0, 6, 6, 0] },
          },
        ],
      };
    }
    return {
      tooltip: { trigger: "axis" },
      legend: { bottom: 0 },
      grid: { left: 140, right: 32, top: 24, bottom: 50 },
      xAxis: { type: "value", name: "销量 / 份" },
      yAxis: { type: "category", inverse: true, data: names },
      series: [
        {
          name: "A期销量",
          type: "bar",
          barMaxWidth: 16,
          data: pRows.map((r) => Number(r.sales_qty)),
          itemStyle: { borderRadius: [0, 5, 5, 0] },
        },
        {
          name: "B期销量",
          type: "bar",
          barMaxWidth: 16,
          data: pRows.map((r) => cMap.get(String(r.dish_name)) ?? 0),
          itemStyle: { borderRadius: [0, 5, 5, 0] },
        },
      ],
    };
  }

  if (chart_type === "member_tiers") {
    if (!cRows) {
      return {
        tooltip: { trigger: "item" },
        legend: { bottom: 0 },
        series: [
          {
            name: "会员消费额",
            type: "pie",
            radius: ["45%", "72%"],
            center: ["50%", "44%"],
            label: { show: true, formatter: "{b}\n¥{c} ({d}%)" },
            data: pRows.map((r) => ({
              name: String(r.tier),
              value: Number(r.revenue),
            })),
          },
        ],
      };
    }
    const tiers = Array.from(
      new Set([...pRows.map((r) => String(r.tier)), ...cRows.map((r) => String(r.tier))]),
    );
    const pMap = new Map(pRows.map((r) => [String(r.tier), Number(r.revenue)]));
    const cMap = new Map(cRows.map((r) => [String(r.tier), Number(r.revenue)]));
    return {
      tooltip: { trigger: "axis" },
      legend: { bottom: 0 },
      grid: { left: 65, right: 25, top: 28, bottom: 52 },
      xAxis: { type: "category", data: tiers },
      yAxis: { type: "value", name: "消费额 / 元" },
      series: [
        {
          name: "A期消费额",
          type: "bar",
          barMaxWidth: 34,
          data: tiers.map((t) => pMap.get(t) ?? 0),
          itemStyle: { borderRadius: [6, 6, 0, 0] },
        },
        {
          name: "B期消费额",
          type: "bar",
          barMaxWidth: 34,
          data: tiers.map((t) => cMap.get(t) ?? 0),
          itemStyle: { borderRadius: [6, 6, 0, 0] },
        },
      ],
    };
  }

  // store_comparison
  const cMap = new Map(cRows?.map((r) => [String(r.store_code), Number(r.revenue)]) ?? []);
  const storeLabels = pRows.map((r) =>
    String(r.store_name).replace("上海", "").replace("旗舰店", ""),
  );
  if (!cRows) {
    return {
      tooltip: { trigger: "axis" },
      grid: { left: 65, right: 25, top: 28, bottom: 56 },
      xAxis: { type: "category", data: storeLabels },
      yAxis: { type: "value", name: "营收 / 元" },
      series: [
        {
          name: "营收",
          type: "bar",
          barMaxWidth: 42,
          data: pRows.map((r) => Number(r.revenue)),
          itemStyle: { borderRadius: [6, 6, 0, 0] },
        },
      ],
    };
  }
  return {
    tooltip: { trigger: "axis" },
    legend: { bottom: 0 },
    grid: { left: 65, right: 25, top: 28, bottom: 56 },
    xAxis: { type: "category", data: storeLabels },
    yAxis: { type: "value", name: "营收 / 元" },
    series: [
      {
        name: "A期营收",
        type: "bar",
        barMaxWidth: 28,
        data: pRows.map((r) => Number(r.revenue)),
        itemStyle: { borderRadius: [6, 6, 0, 0] },
      },
      {
        name: "B期营收",
        type: "bar",
        barMaxWidth: 28,
        data: pRows.map((r) => cMap.get(String(r.store_code)) ?? 0),
        itemStyle: { borderRadius: [6, 6, 0, 0] },
      },
    ],
  };
}

export function ChartDetailModal({
  chartType,
  storeCode,
  initialDays,
  dark,
  onClose,
  notify,
}: {
  chartType: ChartType;
  storeCode: string | null;
  initialDays: number;
  dark: boolean;
  onClose: () => void;
  notify: (s: string) => void;
}) {
  const initialPreset: DatePreset = initialDays === 30 ? "30d" : "7d";
  const initRange = defaultPeriodDates(initialPreset);

  const [preset, setPreset] = useState<DatePreset>(initialPreset);
  const [dateFrom, setDateFrom] = useState(initRange.from);
  const [dateTo, setDateTo] = useState(initRange.to);

  const [compareEnabled, setCompareEnabled] = useState(false);
  const [compareMode, setCompareMode] = useState<"single" | "range">("range");
  const [compareFrom, setCompareFrom] = useState(shiftIso(initRange.from, -7));
  const [compareTo, setCompareTo] = useState(shiftIso(initRange.from, -1));

  const [detail, setDetail] = useState<ChartDetailResponse | null>(null);
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState("");

  function syncAdjacentCompare(pFrom: string, pTo: string, pPreset: DatePreset) {
    const span = daysBetween(pFrom, pTo);
    const prevTo = shiftIso(pFrom, -1);
    const prevFrom = shiftIso(prevTo, -(span - 1));
    setCompareMode(pPreset === "today" || pPreset === "single_date" ? "single" : "range");
    setCompareFrom(prevFrom);
    setCompareTo(prevTo);
  }

  function handlePresetChange(next: DatePreset) {
    const range = defaultPeriodDates(next);
    setPreset(next);
    setDateFrom(range.from);
    setDateTo(range.to);
    syncAdjacentCompare(range.from, range.to, next);
  }

  function handleToggleCompare(checked: boolean) {
    setCompareEnabled(checked);
    if (checked) {
      const eff =
        preset === "single_date"
          ? { from: dateFrom, to: dateFrom }
          : preset === "custom_range"
            ? { from: dateFrom, to: dateTo }
            : defaultPeriodDates(preset);
      syncAdjacentCompare(eff.from, eff.to, preset);
    }
  }

  useEffect(() => {
    if (preset === "custom_range" && (!dateFrom || !dateTo || dateFrom > dateTo)) {
      return;
    }
    if (compareEnabled && compareMode === "range" && compareFrom > compareTo) {
      return;
    }
    const controller = new AbortController();
    setBusy(true);
    setError("");
    const params = new URLSearchParams({
      chart_type: chartType,
      preset,
    });
    if (storeCode) params.set("store_code", storeCode);
    if (preset === "single_date") {
      params.set("date_from", dateFrom);
      params.set("date_to", dateFrom);
    } else if (preset === "custom_range") {
      params.set("date_from", dateFrom);
      params.set("date_to", dateTo);
    }
    if (compareEnabled) {
      params.set("compare_enabled", "true");
      params.set("compare_date_from", compareFrom);
      params.set("compare_date_to", compareMode === "single" ? compareFrom : compareTo);
    }

    api<ChartDetailResponse>(
      `/dashboard/chart-detail?${params.toString()}`,
      undefined,
      controller.signal,
    )
      .then(setDetail)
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
  }, [
    chartType,
    storeCode,
    preset,
    dateFrom,
    dateTo,
    compareEnabled,
    compareMode,
    compareFrom,
    compareTo,
  ]);

  const meta = CHART_META[chartType];
  const chartOption = useMemo(() => (detail ? buildDetailChartOption(detail) : null), [detail]);

  const summaryCards = useMemo(() => {
    if (!detail) return [];
    const s = detail.primary_period.summary;
    const cs = detail.compare_period?.summary;
    const deltas = detail.comparison_deltas;
    if (chartType === "top_dishes") {
      return [
        {
          label: "菜品总销量",
          value: `${number(s.total_sales_qty ?? 0)} 份`,
          compare: cs ? `${number(cs.total_sales_qty ?? 0)} 份` : null,
          delta: deltas?.sales_qty ?? null,
        },
        {
          label: "菜品总营收",
          value: money(s.total_revenue ?? 0),
          compare: cs ? money(cs.total_revenue ?? 0) : null,
          delta: deltas?.revenue ?? null,
        },
        {
          label: "上榜菜品数",
          value: `${number(s.dish_count ?? 0)} 款`,
          compare: cs ? `${number(cs.dish_count ?? 0)} 款` : null,
          delta: null,
        },
      ];
    }
    if (chartType === "member_tiers") {
      return [
        {
          label: "会员消费营收",
          value: money(s.total_revenue ?? 0),
          compare: cs ? money(cs.total_revenue ?? 0) : null,
          delta: deltas?.revenue ?? null,
        },
        {
          label: "会员订单量",
          value: `${number(s.total_orders ?? 0)} 单`,
          compare: cs ? `${number(cs.total_orders ?? 0)} 单` : null,
          delta: deltas?.orders ?? null,
        },
        {
          label: "周期活跃会员",
          value: `${number(s.active_members ?? 0)} 位`,
          compare: cs ? `${number(cs.active_members ?? 0)} 位` : null,
          delta: deltas?.active_members ?? null,
        },
      ];
    }
    return [
      {
        label: "周期总营收",
        value: money(s.total_revenue ?? 0),
        compare: cs ? money(cs.total_revenue ?? 0) : null,
        delta: deltas?.revenue ?? null,
      },
      {
        label: "周期总订单",
        value: `${number(s.total_orders ?? 0)} 单`,
        compare: cs ? `${number(cs.total_orders ?? 0)} 单` : null,
        delta: deltas?.orders ?? null,
      },
      {
        label: "周期客单价",
        value: money(s.avg_ticket ?? 0),
        compare: cs ? money(cs.avg_ticket ?? 0) : null,
        delta: deltas?.avg_ticket ?? null,
      },
    ];
  }, [detail, chartType]);

  return (
    <Modal title={`${meta.title} · 数据明细与周期对比`} wide onClose={onClose}>
      <div className="detail-subtitle row between wrap">
        <span>{meta.subtitle}</span>
        {detail && <Badge tone="success">{detail.scope.label}</Badge>}
      </div>

      <section className="detail-toolbar glass-panel">
        <div className="row between wrap">
          <div className="row wrap">
            <span className="toolbar-label">
              <Calendar size={14} /> 统计周期
            </span>
            <div className="segmented">
              {PRESET_OPTIONS.map((opt) => (
                <button
                  key={opt.value}
                  type="button"
                  aria-pressed={preset === opt.value}
                  className={preset === opt.value ? "active" : ""}
                  onClick={() => handlePresetChange(opt.value)}
                >
                  {opt.label}
                </button>
              ))}
            </div>
          </div>

          <label className="compare-switch">
            <input
              type="checkbox"
              checked={compareEnabled}
              onChange={(e) => handleToggleCompare(e.target.checked)}
            />
            <GitCompareArrows size={14} />
            <span>开启日期 / 时间段对比</span>
          </label>
        </div>

        {(preset === "single_date" || preset === "custom_range") && (
          <div className="date-picker-row row wrap">
            {preset === "single_date" ? (
              <label className="inline-date-label">
                <span>查询单日</span>
                <input
                  type="date"
                  aria-label="查询单日"
                  value={dateFrom}
                  onChange={(e) => {
                    setDateFrom(e.target.value);
                    setDateTo(e.target.value);
                  }}
                />
              </label>
            ) : (
              <>
                <label className="inline-date-label">
                  <span>开始日期</span>
                  <input
                    type="date"
                    aria-label="开始日期"
                    value={dateFrom}
                    onChange={(e) => setDateFrom(e.target.value)}
                  />
                </label>
                <span className="muted">至</span>
                <label className="inline-date-label">
                  <span>结束日期</span>
                  <input
                    type="date"
                    aria-label="结束日期"
                    value={dateTo}
                    onChange={(e) => setDateTo(e.target.value)}
                  />
                </label>
              </>
            )}
          </div>
        )}

        {compareEnabled && (
          <div className="compare-bar row wrap">
            <Badge tone="warning">B 期对比基准</Badge>
            <div className="segmented">
              <button
                type="button"
                className={compareMode === "single" ? "active" : ""}
                onClick={() => {
                  setCompareMode("single");
                  setCompareTo(compareFrom);
                }}
              >
                对比单日
              </button>
              <button
                type="button"
                className={compareMode === "range" ? "active" : ""}
                onClick={() => setCompareMode("range")}
              >
                对比时间段
              </button>
            </div>
            {compareMode === "single" ? (
              <label className="inline-date-label">
                <span>对比日期</span>
                <input
                  type="date"
                  aria-label="对比日期"
                  value={compareFrom}
                  onChange={(e) => {
                    setCompareFrom(e.target.value);
                    setCompareTo(e.target.value);
                  }}
                />
              </label>
            ) : (
              <>
                <label className="inline-date-label">
                  <span>对比起</span>
                  <input
                    type="date"
                    aria-label="对比开始日期"
                    value={compareFrom}
                    onChange={(e) => setCompareFrom(e.target.value)}
                  />
                </label>
                <span className="muted">至</span>
                <label className="inline-date-label">
                  <span>对比止</span>
                  <input
                    type="date"
                    aria-label="对比结束日期"
                    value={compareTo}
                    onChange={(e) => setCompareTo(e.target.value)}
                  />
                </label>
              </>
            )}
          </div>
        )}
      </section>

      {busy && (
        <div className="loading glass-panel" role="status">
          正在加载图表明细与对比数据…
        </div>
      )}
      {error && <Empty title="图表明细加载失败">{error}</Empty>}

      {detail && !busy && (
        <>
          <div className="detail-kpi-strip">
            {summaryCards.map((c) => (
              <div className="detail-kpi-card glass-panel" key={c.label}>
                <div className="row between">
                  <small>{c.label}</small>
                  {c.delta && <DeltaBadge metric={c.delta} />}
                </div>
                <strong className="font-mono tabular-nums">{c.value}</strong>
                {c.compare !== null && (
                  <small className="font-mono tabular-nums">
                    B期：{c.compare}
                    {c.delta ? ` · 差值 ${c.delta.delta >= 0 ? "+" : ""}${number(c.delta.delta)}` : ""}
                  </small>
                )}
              </div>
            ))}
          </div>

          {chartOption && (
            <div className="detail-chart-box glass-panel">
              <div className="row between wrap" style={{ marginBottom: 8 }}>
                <strong>
                  A期：{detail.primary_period.label}
                  {detail.compare_period ? ` vs B期：${detail.compare_period.label}` : ""}
                </strong>
                <small className="font-mono">
                  {detail.primary_period.date_from} ~ {detail.primary_period.date_to}
                </small>
              </div>
              <Chart dark={dark} title={meta.title} option={chartOption} />
            </div>
          )}

          <div className="detail-table-wrap glass-panel">
            <DetailDataTable detail={detail} />
          </div>
        </>
      )}
    </Modal>
  );
}

function DetailDataTable({ detail }: { detail: ChartDetailResponse }) {
  const { chart_type, primary_period, compare_period } = detail;
  const pRows = primary_period.rows;
  const cRows = compare_period?.rows ?? null;

  if (!pRows.length) {
    return <Empty title="该时间段暂无明细记录">请尝试切换其他日期或扩大查询范围。</Empty>;
  }

  if (chart_type === "revenue_trend") {
    const maxLen = cRows ? Math.max(pRows.length, cRows.length) : pRows.length;
    return (
      <table>
        <thead>
          <tr>
            <th>{cRows ? "A期日期" : "日期"}</th>
            <th>A期营收</th>
            <th>A期订单</th>
            <th>A期客单价</th>
            {cRows && (
              <>
                <th>B期日期</th>
                <th>B期营收</th>
                <th>营收差值</th>
                <th>变化率</th>
              </>
            )}
          </tr>
        </thead>
        <tbody>
          {Array.from({ length: maxLen }, (_, idx) => {
            const p = pRows[idx];
            const c = cRows?.[idx];
            const pRev = Number(p?.revenue ?? 0);
            const cRev = Number(c?.revenue ?? 0);
            const diff = pRev - cRev;
            const pct = cRev > 0 ? ((diff / cRev) * 100).toFixed(1) : null;
            return (
              <tr key={idx}>
                <td className="font-mono tabular-nums">{p ? String(p.date) : "—"}</td>
                <td className="font-mono tabular-nums">{p ? money(pRev) : "—"}</td>
                <td className="font-mono tabular-nums">{p ? number(Number(p.orders)) : "—"}</td>
                <td className="font-mono tabular-nums">
                  {p ? money(Number(p.avg_ticket)) : "—"}
                </td>
                {cRows && (
                  <>
                    <td className="font-mono tabular-nums">{c ? String(c.date) : "—"}</td>
                    <td className="font-mono tabular-nums">{c ? money(cRev) : "—"}</td>
                    <td className={`font-mono tabular-nums ${diff >= 0 ? "success-text" : "danger-text"}`}>
                      {diff >= 0 ? "+" : ""}
                      {money(diff)}
                    </td>
                    <td className={`font-mono tabular-nums ${diff >= 0 ? "success-text" : "danger-text"}`}>
                      {pct === null ? "—" : `${diff >= 0 ? "+" : ""}${pct}%`}
                    </td>
                  </>
                )}
              </tr>
            );
          })}
        </tbody>
      </table>
    );
  }

  if (chart_type === "top_dishes") {
    const cMap = new Map(cRows?.map((r) => [String(r.dish_name), r]) ?? []);
    return (
      <table>
        <thead>
          <tr>
            <th>菜品名称</th>
            <th>分类</th>
            <th>A期销量</th>
            <th>A期营收</th>
            <th>均价</th>
            {cRows && (
              <>
                <th>B期销量</th>
                <th>销量差值</th>
                <th>B期营收</th>
              </>
            )}
          </tr>
        </thead>
        <tbody>
          {pRows.map((p) => {
            const c = cMap.get(String(p.dish_name));
            const pQty = Number(p.sales_qty);
            const cQty = Number(c?.sales_qty ?? 0);
            const diff = pQty - cQty;
            return (
              <tr key={String(p.dish_code ?? p.dish_name)}>
                <td>
                  <strong>{String(p.dish_name)}</strong>
                </td>
                <td>{String(p.category ?? "—")}</td>
                <td className="font-mono tabular-nums">{number(pQty)} 份</td>
                <td className="font-mono tabular-nums">{money(Number(p.revenue))}</td>
                <td className="font-mono tabular-nums">{money(Number(p.avg_price ?? 0))}</td>
                {cRows && (
                  <>
                    <td className="font-mono tabular-nums">{number(cQty)} 份</td>
                    <td className={`font-mono tabular-nums ${diff >= 0 ? "success-text" : "danger-text"}`}>
                      {diff >= 0 ? "+" : ""}
                      {number(diff)} 份
                    </td>
                    <td className="font-mono tabular-nums">{money(Number(c?.revenue ?? 0))}</td>
                  </>
                )}
              </tr>
            );
          })}
        </tbody>
      </table>
    );
  }

  if (chart_type === "member_tiers") {
    const cMap = new Map(cRows?.map((r) => [String(r.tier), r]) ?? []);
    return (
      <table>
        <thead>
          <tr>
            <th>会员等级</th>
            <th>活跃人数</th>
            <th>订单数</th>
            <th>A期消费额</th>
            <th>占比</th>
            {cRows && (
              <>
                <th>B期消费额</th>
                <th>消费差值</th>
              </>
            )}
          </tr>
        </thead>
        <tbody>
          {pRows.map((p) => {
            const c = cMap.get(String(p.tier));
            const pRev = Number(p.revenue);
            const cRev = Number(c?.revenue ?? 0);
            const diff = pRev - cRev;
            return (
              <tr key={String(p.tier)}>
                <td>
                  <strong>{String(p.tier)}</strong>
                </td>
                <td className="font-mono tabular-nums">{number(Number(p.count))} 人</td>
                <td className="font-mono tabular-nums">{number(Number(p.orders ?? 0))} 单</td>
                <td className="font-mono tabular-nums">{money(pRev)}</td>
                <td className="font-mono tabular-nums">{Number(p.share_pct ?? 0)}%</td>
                {cRows && (
                  <>
                    <td className="font-mono tabular-nums">{money(cRev)}</td>
                    <td className={`font-mono tabular-nums ${diff >= 0 ? "success-text" : "danger-text"}`}>
                      {diff >= 0 ? "+" : ""}
                      {money(diff)}
                    </td>
                  </>
                )}
              </tr>
            );
          })}
        </tbody>
      </table>
    );
  }

  // store_comparison
  const cMap = new Map(cRows?.map((r) => [String(r.store_code), r]) ?? []);
  return (
    <table>
      <thead>
        <tr>
          <th>门店</th>
          <th>大区</th>
          <th>A期营收</th>
          <th>订单量</th>
          <th>客单价</th>
          <th>损耗率</th>
          {cRows && (
            <>
              <th>B期营收</th>
              <th>营收差值</th>
            </>
          )}
        </tr>
      </thead>
      <tbody>
        {pRows.map((p) => {
          const c = cMap.get(String(p.store_code));
          const pRev = Number(p.revenue);
          const cRev = Number(c?.revenue ?? 0);
          const diff = pRev - cRev;
          return (
            <tr key={String(p.store_code)}>
              <td>
                <span className="store-code-pill font-mono">{String(p.store_code)}</span>{" "}
                <strong>{String(p.store_name)}</strong>
              </td>
              <td>{String(p.region_name ?? "—")}</td>
              <td className="font-mono tabular-nums">{money(pRev)}</td>
              <td className="font-mono tabular-nums">{number(Number(p.orders))}</td>
              <td className="font-mono tabular-nums">{money(Number(p.avg_ticket ?? 0))}</td>
              <td className="font-mono tabular-nums">{Number(p.loss_rate_pct ?? 0)}%</td>
              {cRows && (
                <>
                  <td className="font-mono tabular-nums">{money(cRev)}</td>
                  <td className={`font-mono tabular-nums ${diff >= 0 ? "success-text" : "danger-text"}`}>
                    {diff >= 0 ? "+" : ""}
                    {money(diff)}
                  </td>
                </>
              )}
            </tr>
          );
        })}
      </tbody>
    </table>
  );
}

export function MultiStoreCompareSection({
  role,
  availableStores,
  dark,
  notify,
}: {
  role: Role;
  availableStores: AvailableStore[];
  dark: boolean;
  notify: (s: string) => void;
}) {
  const canCompare = role !== "store_manager" && availableStores.length >= 2;
  const [selectedCodes, setSelectedCodes] = useState<string[]>(() =>
    availableStores.slice(0, 2).map((s) => s.store_code),
  );
  const [preset, setPreset] = useState<DatePreset>("7d");
  const initRange = defaultPeriodDates("7d");
  const [dateFrom, setDateFrom] = useState(initRange.from);
  const [dateTo, setDateTo] = useState(initRange.to);
  const [compareData, setCompareData] = useState<StoreCompareResponse | null>(null);
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState("");

  // Reset default 2 selected stores whenever role or availableStores changes
  const storeListKey = availableStores.map((s) => s.store_code).join(",");
  useEffect(() => {
    setSelectedCodes(availableStores.slice(0, 2).map((s) => s.store_code));
  }, [role, storeListKey]);

  const selectedKey = selectedCodes.join(",");
  useEffect(() => {
    if (!canCompare || selectedCodes.length < 2) return;
    if (preset === "custom_range" && (!dateFrom || !dateTo || dateFrom > dateTo)) return;

    const controller = new AbortController();
    setBusy(true);
    setError("");
    const params = new URLSearchParams({
      store_codes: selectedKey,
      preset,
    });
    if (preset === "single_date") {
      params.set("date_from", dateFrom);
      params.set("date_to", dateFrom);
    } else if (preset === "custom_range") {
      params.set("date_from", dateFrom);
      params.set("date_to", dateTo);
    }

    api<StoreCompareResponse>(
      `/dashboard/store-compare?${params.toString()}`,
      undefined,
      controller.signal,
    )
      .then(setCompareData)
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
  }, [canCompare, selectedKey, preset, dateFrom, dateTo]);

  function toggleStore(code: string) {
    setSelectedCodes((prev) => {
      if (prev.includes(code)) {
        if (prev.length <= 2) {
          notify("请至少保留 2 家门店进行横向对比");
          return prev;
        }
        return prev.filter((c) => c !== code);
      }
      return [...prev, code];
    });
  }

  const dailyOption = useMemo<EChartsOption | null>(() => {
    if (!compareData) return null;
    return {
      tooltip: { trigger: "axis" },
      legend: { bottom: 0 },
      grid: { left: 65, right: 24, top: 30, bottom: 58 },
      xAxis: {
        type: "category",
        data: compareData.daily_series.dates.map((d) => d.slice(5)),
      },
      yAxis: { type: "value", name: "营收 / 元" },
      series: compareData.daily_series.series.map((s) => ({
        name: s.store_name.replace("上海", "").replace("旗舰店", ""),
        type: "line",
        smooth: true,
        data: s.revenues,
      })),
    };
  }, [compareData]);

  const dishMatrixOption = useMemo<EChartsOption | null>(() => {
    if (!compareData) return null;
    const dishes = compareData.dish_matrix.map((d) => d.dish_name);
    return {
      tooltip: { trigger: "axis" },
      legend: { bottom: 0 },
      grid: { left: 130, right: 24, top: 24, bottom: 58 },
      xAxis: { type: "value", name: "销量 / 份" },
      yAxis: { type: "category", inverse: true, data: dishes },
      series: compareData.stores.map((st) => ({
        name: st.store_name.replace("上海", "").replace("旗舰店", ""),
        type: "bar",
        barMaxWidth: 14,
        data: compareData.dish_matrix.map((d) => d.by_store[st.store_code] ?? 0),
        itemStyle: { borderRadius: [0, 4, 4, 0] },
      })),
    };
  }, [compareData]);

  const bestStats = useMemo(() => {
    if (!compareData || !compareData.stores.length) return null;
    const stores = compareData.stores;
    return {
      maxRev: Math.max(...stores.map((s) => s.revenue)),
      maxOrders: Math.max(...stores.map((s) => s.orders)),
      maxTicket: Math.max(...stores.map((s) => s.avg_ticket)),
      minLoss: Math.min(...stores.map((s) => s.loss_rate_pct)),
      maxMemberShare: Math.max(...stores.map((s) => s.member_revenue_share_pct)),
    };
  }, [compareData]);

  if (!canCompare) return null;

  return (
    <section className="multi-compare-section glass-panel" aria-label="多店深度数据对比">
      <div className="row between wrap" style={{ marginBottom: 14 }}>
        <div>
          <div className="eyebrow">
            <span />
            MULTI-STORE BENCHMARK
          </div>
          <h2 style={{ fontSize: 22 }}>多店 / 两店深度数据对比</h2>
          <small>
            自由选择 2 家门店进行 PK 差异分析，或勾选 3~{availableStores.length} 家门店同屏对比趋势与菜品矩阵
          </small>
        </div>
        <div className="row wrap">
          <button
            type="button"
            className="liquid-glass-btn compact-btn"
            onClick={() => setSelectedCodes(availableStores.slice(0, 2).map((s) => s.store_code))}
          >
            <ArrowLeftRight size={14} />
            仅比前两店
          </button>
          <button
            type="button"
            className="liquid-metal-amber compact-btn"
            onClick={() => setSelectedCodes(availableStores.map((s) => s.store_code))}
          >
            全选辖区门店 ({availableStores.length})
          </button>
        </div>
      </div>

      <div className="compare-controls-box">
        <div className="store-chip-row" role="group" aria-label="选择对比门店">
          {availableStores.map((s) => {
            const active = selectedCodes.includes(s.store_code);
            return (
              <button
                key={s.store_code}
                type="button"
                aria-pressed={active}
                className={`store-chip ${active ? "active" : ""}`}
                onClick={() => toggleStore(s.store_code)}
              >
                <span className="font-mono">{s.store_code}</span>
                <span>{s.store_name}</span>
                {active && <Check size={13} />}
              </button>
            );
          })}
        </div>

        <div className="row wrap" style={{ marginTop: 12 }}>
          <div className="segmented">
            {PRESET_OPTIONS.map((opt) => (
              <button
                key={opt.value}
                type="button"
                aria-pressed={preset === opt.value}
                className={preset === opt.value ? "active" : ""}
                onClick={() => {
                  const r = defaultPeriodDates(opt.value);
                  setPreset(opt.value);
                  setDateFrom(r.from);
                  setDateTo(r.to);
                }}
              >
                {opt.label}
              </button>
            ))}
          </div>
          {preset === "single_date" && (
            <input
              type="date"
              aria-label="多店对比单日"
              value={dateFrom}
              onChange={(e) => {
                setDateFrom(e.target.value);
                setDateTo(e.target.value);
              }}
            />
          )}
          {preset === "custom_range" && (
            <div className="row">
              <input
                type="date"
                aria-label="多店对比开始日期"
                value={dateFrom}
                onChange={(e) => setDateFrom(e.target.value)}
              />
              <span className="muted">至</span>
              <input
                type="date"
                aria-label="多店对比结束日期"
                value={dateTo}
                onChange={(e) => setDateTo(e.target.value)}
              />
            </div>
          )}
          {compareData && <Badge>{compareData.period.label}</Badge>}
        </div>
      </div>

      {busy && (
        <div className="loading glass-panel" role="status" style={{ marginTop: 16 }}>
          正在聚合多店横向对比指标…
        </div>
      )}
      {error && <Empty title="多店对比加载失败">{error}</Empty>}

      {compareData && !busy && (
        <>
          {compareData.head_to_head && (
            <div className="h2h-panel">
              <div className="row between wrap" style={{ marginBottom: 12 }}>
                <div className="row">
                  <Badge tone="warning">两店 PK 模式</Badge>
                  <strong>
                    {compareData.head_to_head.store_a.store_name} vs{" "}
                    {compareData.head_to_head.store_b.store_name}
                  </strong>
                </div>
                <small className="font-mono">
                  营收领先方：{compareData.head_to_head.revenue_leader} · 差额{" "}
                  {money(compareData.head_to_head.revenue_gap)}
                </small>
              </div>
              <div className="h2h-grid">
                {compareData.head_to_head.metrics.map((m) => {
                  const total = Math.abs(m.a_val) + Math.abs(m.b_val);
                  const aShare = total > 0 ? Math.round((Math.abs(m.a_val) / total) * 100) : 50;
                  const fmt = (v: number) =>
                    m.unit === "元" ? money(v) : `${number(v)}${m.unit}`;
                  return (
                    <div className="h2h-row" key={m.key}>
                      <div className="row between">
                        <span className="font-mono tabular-nums">
                          {fmt(m.a_val)}
                          {m.winner === compareData.head_to_head?.store_a.store_code && (
                            <Crown size={12} className="winner-crown" />
                          )}
                        </span>
                        <small>{m.label}</small>
                        <span className="font-mono tabular-nums">
                          {m.winner === compareData.head_to_head?.store_b.store_code && (
                            <Crown size={12} className="winner-crown" />
                          )}
                          {fmt(m.b_val)}
                        </span>
                      </div>
                      <div className="h2h-bar">
                        <div className="h2h-bar-a" style={{ width: `${aShare}%` }} />
                      </div>
                      <div className="row between">
                        <small className="font-mono">
                          差异：{m.delta >= 0 ? "+" : ""}
                          {number(m.delta)}
                          {m.unit}
                        </small>
                        <small className="font-mono">
                          {m.delta_pct !== null
                            ? `${m.delta_pct >= 0 ? "+" : ""}${m.delta_pct}%`
                            : "—"}
                        </small>
                      </div>
                    </div>
                  );
                })}
              </div>
            </div>
          )}

          <div className="store-compare-cards">
            {compareData.stores.map((st) => (
              <article className="store-compare-card" key={st.store_code}>
                <div className="row between">
                  <span className="store-code-pill font-mono">{st.store_code}</span>
                  <Badge tone={st.alert_count > 0 ? "danger" : "success"}>
                    {st.alert_count > 0 ? `${st.alert_count} 项预警` : "损耗正常"}
                  </Badge>
                </div>
                <h3>{st.store_name}</h3>
                <small>{st.region_name}</small>
                <strong className="font-mono tabular-nums">{money(st.revenue)}</strong>
                <div className="store-card-meta font-mono tabular-nums">
                  <span>订单 {number(st.orders)}</span>
                  <span>客单 {money(st.avg_ticket)}</span>
                  <span>损耗 {st.loss_rate_pct}%</span>
                </div>
                <small className="muted">
                  招牌Top1：{st.top_dish_name}（{st.top_dish_qty}份）
                </small>
              </article>
            ))}
          </div>

          <div className="charts-grid" style={{ marginTop: 18 }}>
            <section className="chart-panel inner-chart-panel">
              <h3>多店分日营收趋势对比</h3>
              <p>同周期逐日营业额走势折线对比</p>
              {dailyOption && <Chart dark={dark} title="多店分日营收趋势对比" option={dailyOption} />}
            </section>
            <section className="chart-panel inner-chart-panel">
              <h3>多店热销菜品销量矩阵</h3>
              <p>所选门店汇总 Top 6 招牌菜品销量分布</p>
              {dishMatrixOption && (
                <Chart dark={dark} title="多店热销菜品销量矩阵" option={dishMatrixOption} />
              )}
            </section>
          </div>

          <div className="detail-table-wrap" style={{ marginTop: 18 }}>
            <table>
              <thead>
                <tr>
                  <th>门店</th>
                  <th>大区</th>
                  <th>周期营收</th>
                  <th>订单总量</th>
                  <th>客单价</th>
                  <th>综合损耗率</th>
                  <th>会员营收占比</th>
                  <th>Top 1 热销菜品</th>
                </tr>
              </thead>
              <tbody>
                {compareData.stores.map((st) => (
                  <tr key={st.store_code}>
                    <td>
                      <span className="store-code-pill font-mono">{st.store_code}</span>{" "}
                      <strong>{st.store_name}</strong>
                    </td>
                    <td>{st.region_name}</td>
                    <td
                      className={`font-mono tabular-nums ${
                        bestStats && st.revenue === bestStats.maxRev ? "best-cell" : ""
                      }`}
                    >
                      {money(st.revenue)}
                    </td>
                    <td
                      className={`font-mono tabular-nums ${
                        bestStats && st.orders === bestStats.maxOrders ? "best-cell" : ""
                      }`}
                    >
                      {number(st.orders)}
                    </td>
                    <td
                      className={`font-mono tabular-nums ${
                        bestStats && st.avg_ticket === bestStats.maxTicket ? "best-cell" : ""
                      }`}
                    >
                      {money(st.avg_ticket)}
                    </td>
                    <td
                      className={`font-mono tabular-nums ${
                        bestStats && st.loss_rate_pct === bestStats.minLoss ? "best-cell" : ""
                      }`}
                    >
                      {st.loss_rate_pct}%
                    </td>
                    <td
                      className={`font-mono tabular-nums ${
                        bestStats && st.member_revenue_share_pct === bestStats.maxMemberShare
                          ? "best-cell"
                          : ""
                      }`}
                    >
                      {st.member_revenue_share_pct}%
                    </td>
                    <td>
                      {st.top_dish_name}{" "}
                      <span className="font-mono muted">({st.top_dish_qty}份)</span>
                    </td>
                  </tr>
                ))}
              </tbody>
            </table>
          </div>
        </>
      )}
    </section>
  );
}
