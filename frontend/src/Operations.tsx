import { useEffect, useState } from "react";
import {
  RefreshCw,
  TrendingUp,
  ShoppingBag,
  Receipt,
  TriangleAlert,
  Users,
  ArrowUpRight,
  Sparkles,
  PackageCheck,
  BarChart3,
} from "lucide-react";
import { api } from "./api";
import { Badge, Chart, Empty, money, number } from "./components";
import {
  ChartDetailModal,
  MultiStoreCompareSection,
  StoreSearchCombobox,
} from "./DashboardModals";
import type {
  ChartType,
  LossAlert,
  Overview,
  Replenishment,
  Role,
} from "./types";
export function Dashboard({
  role,
  dark,
  notify,
  initialStoreCode,
  onStoreCodeConsumed,
}: {
  role: Role;
  dark: boolean;
  notify: (s: string) => void;
  initialStoreCode?: string | null;
  onStoreCodeConsumed?: () => void;
}) {
  const [days, setDays] = useState(7);
  const [selectedStoreCode, setSelectedStoreCode] = useState<string | null>(
    initialStoreCode ?? null,
  );
  const [detailChart, setDetailChart] = useState<ChartType | null>(null);
  const [data, setData] = useState<Overview | null>(null);
  const [busy, setBusy] = useState(false);
  const [revision, setRevision] = useState(0);
  const [error, setError] = useState("");

  useEffect(() => {
    setSelectedStoreCode(initialStoreCode ?? null);
    setDetailChart(null);
  }, [role]);

  useEffect(() => {
    if (initialStoreCode) {
      setSelectedStoreCode(initialStoreCode);
      onStoreCodeConsumed?.();
    }
  }, [initialStoreCode, onStoreCodeConsumed]);

  useEffect(() => {
    const controller = new AbortController();
    setBusy(true);
    setError("");
    const query = new URLSearchParams({ days: String(days) });
    if (selectedStoreCode) query.set("store_code", selectedStoreCode);
    api<Overview>(
      `/dashboard/overview?${query.toString()}`,
      undefined,
      controller.signal,
    )
      .then(setData)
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
  }, [role, days, selectedStoreCode, revision]);
  const k = data?.kpis;
  const availableStores = data?.available_stores ?? [];
  return (
    <>
      <div className="page-title row between">
        <div>
          <div className="eyebrow">BUSINESS OVERVIEW</div>
          <h1>把握经营的每一个变化</h1>
          <p>{data?.scope.label ?? "当前权限范围"} · 数据驱动，经营有数</p>
        </div>
        <div className="dashboard-controls row wrap">
          {availableStores.length > 0 && (
            <StoreSearchCombobox
              stores={availableStores}
              selectedStoreCode={selectedStoreCode}
              onSelect={(code) => setSelectedStoreCode(code)}
              role={role}
            />
          )}
          <div className="segmented">
            {[7, 30].map((n) => (
              <button
                key={n}
                aria-pressed={days === n}
                className={days === n ? "active" : ""}
                onClick={() => setDays(n)}
              >
                近 {n} 天
              </button>
            ))}
          </div>
          <button
            className="liquid-glass-btn"
            disabled={busy}
            onClick={() => setRevision((v) => v + 1)}
          >
            <RefreshCw size={16} className={busy ? "spin" : ""} />
            刷新
          </button>
        </div>
      </div>
      {data && (
        <div className="cache-line row wrap">
          <Badge tone={data.cache_meta.cached ? "success" : "neutral"}>
            {data.cache_meta.cached ? "Redis 缓存命中" : "实时数据"}
          </Badge>
          {data.scope.selected_store_code && (
            <Badge tone="warning">
              单店精细视图 · {data.scope.selected_store_code}
            </Badge>
          )}
          <small>来源：{data.cache_meta.source}</small>
          <small>
            更新于{" "}
            {new Date(data.cache_meta.updated_at).toLocaleString("zh-CN")}
          </small>
        </div>
      )}
      {busy && (
        <div className="loading glass-panel" role="status">
          正在读取经营指标…
        </div>
      )}
      {error && (
        <Empty title="经营数据暂不可用">{error}，请点击刷新重试。</Empty>
      )}
      {k && data && (
        <>
          <div className="kpi-grid">
            {[
              {
                label: "今日营业额",
                value: money(k.today_revenue),
                detail: `${k.revenue_mom_pct >= 0 ? "+" : ""}${k.revenue_mom_pct}% 较上一周期`,
                icon: TrendingUp,
              },
              {
                label: "今日订单量",
                value: number(k.today_orders),
                detail: "每一份订单，都是一份信任",
                icon: ShoppingBag,
              },
              {
                label: "平均客单价",
                value: money(k.avg_ticket),
                detail: "营业额 / 有效订单数",
                icon: Receipt,
              },
              {
                label: "综合损耗率",
                value: `${k.avg_loss_rate_pct}%`,
                detail: `${k.alert_count} 项库存与损耗预警`,
                icon: TriangleAlert,
              },
              {
                label: "会员营收占比",
                value: `${k.member_revenue_share_pct}%`,
                detail: "持续经营每一位回头客",
                icon: Users,
              },
            ].map((item) => (
              <section className="kpi glass-panel" key={item.label}>
                <div className="row between">
                  <span>{item.label}</span>
                  <item.icon size={18} />
                </div>
                <strong className="font-mono tabular-nums">{item.value}</strong>
                <small>{item.detail}</small>
              </section>
            ))}
          </div>
          <div className="charts-grid">
            <section className="chart-panel glass-panel">
              <div className="row between">
                <h2>营收与客单价趋势</h2>
                <Badge>近 {days} 天</Badge>
              </div>
              <p>关注增长，也关注每一次消费的价值</p>
              <Chart
                dark={dark}
                title="营收与客单价趋势"
                option={{
                  tooltip: { trigger: "axis" },
                  legend: { bottom: 0 },
                  grid: { left: 60, right: 65, top: 30, bottom: 60 },
                  xAxis: {
                    type: "category",
                    data: data.revenue_trend.map((x) => x.date.slice(5)),
                  },
                  yAxis: [
                    { type: "value", name: "营收 / 元" },
                    { type: "value", name: "客单价 / 元" },
                  ],
                  series: [
                    {
                      name: "营收",
                      type: "bar",
                      barMaxWidth: 22,
                      data: data.revenue_trend.map((x) => x.revenue),
                      itemStyle: { borderRadius: [5, 5, 0, 0] },
                    },
                    {
                      name: "客单价",
                      type: "line",
                      smooth: true,
                      yAxisIndex: 1,
                      data: data.revenue_trend.map((x) => x.avg_ticket),
                    },
                  ],
                }}
              />
              <div className="chart-panel-actions">
                <button
                  type="button"
                  className="liquid-glass-btn chart-detail-btn"
                  onClick={() => setDetailChart("revenue_trend")}
                >
                  <BarChart3 size={15} />
                  查看图表数据与对比
                  <ArrowUpRight size={14} />
                </button>
              </div>
            </section>
            <section className="chart-panel glass-panel">
              <h2>热销菜品榜</h2>
              <p>食客最喜爱的招牌味道</p>
              <Chart
                dark={dark}
                title="热销菜品销量排行"
                option={{
                  tooltip: { trigger: "axis" },
                  grid: { left: 130, right: 40, top: 20, bottom: 30 },
                  xAxis: { type: "value", name: "份" },
                  yAxis: {
                    type: "category",
                    inverse: true,
                    data: data.top_dishes.map((x) => x.dish_name),
                  },
                  series: [
                    {
                      name: "销量",
                      type: "bar",
                      barMaxWidth: 20,
                      label: { show: true, position: "right" },
                      data: data.top_dishes.map((x) => x.sales_qty),
                      itemStyle: { borderRadius: [0, 5, 5, 0] },
                    },
                  ],
                }}
              />
              <div className="chart-panel-actions">
                <button
                  type="button"
                  className="liquid-glass-btn chart-detail-btn"
                  onClick={() => setDetailChart("top_dishes")}
                >
                  <BarChart3 size={15} />
                  查看图表数据与对比
                  <ArrowUpRight size={14} />
                </button>
              </div>
            </section>
            <section className="chart-panel glass-panel">
              <h2>会员等级构成</h2>
              <p>读懂会员，连接长期价值</p>
              <Chart
                dark={dark}
                title="会员等级构成"
                option={{
                  tooltip: { trigger: "item" },
                  legend: { bottom: 0 },
                  series: [
                    {
                      name: "会员人数",
                      type: "pie",
                      radius: ["48%", "72%"],
                      center: ["50%", "43%"],
                      label: { show: true, formatter: "{b}\n{d}%" },
                      data: data.member_tiers.map((x) => ({
                        name: x.tier,
                        value: x.count,
                      })),
                    },
                  ],
                }}
              />
              <div className="chart-panel-actions">
                <button
                  type="button"
                  className="liquid-glass-btn chart-detail-btn"
                  onClick={() => setDetailChart("member_tiers")}
                >
                  <BarChart3 size={15} />
                  查看图表数据与对比
                  <ArrowUpRight size={14} />
                </button>
              </div>
            </section>
            <section className="chart-panel glass-panel">
              <h2>辖区门店营收对比</h2>
              <p>仅显示当前角色有权访问的门店</p>
              <Chart
                dark={dark}
                title="辖区门店营收对比"
                option={{
                  tooltip: { trigger: "axis" },
                  grid: { left: 65, right: 20, top: 30, bottom: 65 },
                  xAxis: {
                    type: "category",
                    data: data.store_comparison.map((x) =>
                      x.store_name.replace("上海", "").replace("旗舰店", ""),
                    ),
                  },
                  yAxis: { type: "value", name: "营收 / 元" },
                  series: [
                    {
                      name: "营收",
                      type: "bar",
                      barMaxWidth: 40,
                      data: data.store_comparison.map((x) => x.revenue),
                      itemStyle: { borderRadius: [6, 6, 0, 0] },
                    },
                  ],
                }}
              />
              <div className="chart-panel-actions">
                <button
                  type="button"
                  className="liquid-glass-btn chart-detail-btn"
                  onClick={() => setDetailChart("store_comparison")}
                >
                  <BarChart3 size={15} />
                  查看图表数据与对比
                  <ArrowUpRight size={14} />
                </button>
              </div>
            </section>
          </div>
          {role !== "store_manager" && availableStores.length >= 2 && (
            <MultiStoreCompareSection
              role={role}
              availableStores={availableStores}
              dark={dark}
              notify={notify}
            />
          )}
        </>
      )}
      {detailChart && (
        <ChartDetailModal
          chartType={detailChart}
          storeCode={selectedStoreCode}
          initialDays={days}
          dark={dark}
          onClose={() => setDetailChart(null)}
          notify={notify}
        />
      )}
    </>
  );
}
export function Alerts({
  role,
  notify,
  askAI,
}: {
  role: Role;
  notify: (s: string) => void;
  askAI: (s: string) => void;
}) {
  const [alerts, setAlerts] = useState<LossAlert[]>([]);
  const [requests, setRequests] = useState<Replenishment[]>([]);
  const [busy, setBusy] = useState(false);
  const [loaded, setLoaded] = useState(false);
  const [error, setError] = useState("");
  const [acting, setActing] = useState<number | null>(null);
  const [comments, setComments] = useState<Record<number, string>>({});
  const [revision, setRevision] = useState(0);
  useEffect(() => {
    const controller = new AbortController();
    setBusy(true);
    setLoaded(false);
    setError("");
    setAlerts([]);
    setRequests([]);
    Promise.all([
      api<{ items: LossAlert[] }>("/alerts/loss", undefined, controller.signal),
      api<{ items: Replenishment[] }>(
        "/replenishment/requests",
        undefined,
        controller.signal,
      ),
    ])
      .then(([a, r]) => {
        setAlerts(a.items);
        setRequests(r.items);
        setLoaded(true);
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
  }, [role, revision]);
  async function decide(id: number, decision: "approved" | "rejected") {
    if (acting !== null) return;
    setActing(id);
    try {
      await api(`/replenishment/requests/${id}/decision`, {
        decision,
        comment:
          comments[id] ?? (decision === "approved" ? "同意调拨" : "驳回调拨"),
      });
      notify(decision === "approved" ? "调拨申请已审批通过" : "调拨申请已驳回");
      setRevision((x) => x + 1);
    } catch (e) {
      notify((e as Error).message);
    } finally {
      setActing(null);
    }
  }
  return (
    <>
      <div className="page-title row between">
        <div>
          <div className="eyebrow">LOSS CONTROL & COLLABORATION</div>
          <h1>发现异常，让协同先行</h1>
          <p>从损耗归因到跨店补货，把每一个问题跟进到底。</p>
        </div>
        <button
          className="liquid-glass-btn"
          onClick={() => setRevision((x) => x + 1)}
          disabled={busy}
        >
          <RefreshCw size={16} />
          刷新巡检
        </button>
      </div>
      {busy && (
        <div className="loading glass-panel">正在巡检当前权限内的门店…</div>
      )}
      {error && <Empty title="巡检数据暂不可用">{error}</Empty>}
      <div className="section-heading row between">
        <h2>
          <TriangleAlert size={20} />
          异常损耗预警
        </h2>
        <Badge tone="warning">{alerts.length} 项待关注</Badge>
      </div>
      <div className="alert-grid">
        {alerts.map((a) => (
          <article className="loss-card glass-panel" key={a.alert_id}>
            <div className="row between">
              <Badge tone="danger">
                {a.severity === "high" ? "高风险预警" : "损耗预警"}
              </Badge>
              <small>{a.store_name}</small>
            </div>
            <h2>{a.ingredient_name}</h2>
            <div className="loss-metrics">
              <div>
                <small>现存量 / 安全水位</small>
                <strong>
                  {a.current_stock_kg}
                  <span> / {a.safety_stock_kg} kg</span>
                </strong>
                <progress
                  value={a.current_stock_kg}
                  max={Math.max(a.safety_stock_kg, a.current_stock_kg)}
                />
              </div>
              <div>
                <small>实际 / 基准损耗率</small>
                <strong className="danger-text">
                  {a.actual_loss_rate_pct}%
                  <span> / {a.baseline_loss_rate_pct}%</span>
                </strong>
              </div>
            </div>
            <p className="cause">核心归因 · {a.primary_cause}</p>
            <button
              className="liquid-metal-primary full"
              onClick={() => askAI(a.recommended_prompt)}
            >
              <Sparkles size={16} />
              一键 AI 归因与补货
              <ArrowUpRight size={16} />
            </button>
          </article>
        ))}
      </div>
      {loaded && !alerts.length && (
        <Empty title="当前没有异常损耗">库存与损耗均在持续监测中。</Empty>
      )}
      <div className="section-heading row between">
        <h2>
          <PackageCheck size={20} />
          跨店补货协同
        </h2>
        <Badge>{requests.length} 份补货单</Badge>
      </div>
      {role === "store_manager" && (
        <div className="permission-note">
          您当前为门店店长，可查看与发起本店补货申请；审批需由区域经理或总部总监完成。
        </div>
      )}
      <div className="request-list">
        {requests.map((r) => (
          <article className="request glass-panel" key={r.id}>
            <div className="row between wrap">
              <div>
                <small className="font-mono">{r.request_no}</small>
                <h3>
                  {r.ingredient_name}{" "}
                  <span className="font-mono">
                    {r.quantity} {r.unit}
                  </span>
                </h3>
              </div>
              <Badge
                tone={
                  r.status === "approved"
                    ? "success"
                    : r.status === "rejected"
                      ? "danger"
                      : "warning"
                }
              >
                {
                  { pending: "待审批", approved: "已通过", rejected: "已驳回" }[
                    r.status
                  ]
                }
              </Badge>
            </div>
            <p>
              {r.source_store_name} <ArrowUpRight size={14} />{" "}
              {r.target_store_name}
            </p>
            <p className="muted">{r.reason}</p>
            <small>
              申请人：{r.created_by}
              {r.approval_comment && ` · 审批备注：${r.approval_comment}`}
            </small>
            {r.status === "pending" && role !== "store_manager" && (
              <div className="decision-row">
                <label className="sr-only" htmlFor={`comment-${r.id}`}>
                  审批备注
                </label>
                <input
                  id={`comment-${r.id}`}
                  placeholder="填写审批备注（选填）"
                  value={comments[r.id] ?? ""}
                  onChange={(e) =>
                    setComments({ ...comments, [r.id]: e.target.value })
                  }
                />
                <button
                  disabled={acting !== null}
                  className="liquid-metal-primary"
                  onClick={() => decide(r.id, "approved")}
                >
                  同意调拨
                </button>
                <button
                  disabled={acting !== null}
                  className="liquid-glass-btn danger-text"
                  onClick={() => decide(r.id, "rejected")}
                >
                  驳回
                </button>
              </div>
            )}
          </article>
        ))}
      </div>
      {loaded && !requests.length && (
        <Empty title="暂无补货申请">
          在 AI 助手中完成归因，即可发起跨店协同。
        </Empty>
      )}
    </>
  );
}
