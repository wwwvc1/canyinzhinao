import { useEffect, useRef, useState, type ReactNode } from "react";
import * as echarts from "echarts/core";
import type { EChartsOption } from "echarts";
import { BarChart, LineChart, PieChart } from "echarts/charts";
import {
  GridComponent,
  TooltipComponent,
  LegendComponent,
  AriaComponent,
  TitleComponent,
  DatasetComponent,
} from "echarts/components";
import { CanvasRenderer } from "echarts/renderers";
import { X, ArrowRight, Check, ShieldCheck } from "lucide-react";
import type { Interrupt } from "./types";
echarts.use([
  BarChart,
  LineChart,
  PieChart,
  GridComponent,
  TooltipComponent,
  LegendComponent,
  AriaComponent,
  TitleComponent,
  DatasetComponent,
  CanvasRenderer,
]);
export const money = (n: number) =>
  new Intl.NumberFormat("zh-CN", { style: "currency", currency: "CNY" }).format(
    n,
  );
export const number = (n: number) =>
  new Intl.NumberFormat("zh-CN", { maximumFractionDigits: 2 }).format(n);
export function Badge({
  children,
  tone = "neutral",
}: {
  children: ReactNode;
  tone?: string;
}) {
  return <span className={`badge ${tone}`}>{children}</span>;
}
export function Empty({
  title,
  children,
}: {
  title: string;
  children?: ReactNode;
}) {
  return (
    <div className="empty">
      <ShieldCheck size={30} />
      <h3>{title}</h3>
      <p>{children}</p>
    </div>
  );
}
export function Chart({
  option,
  dark,
  title,
}: {
  option: EChartsOption;
  dark: boolean;
  title: string;
}) {
  const element = useRef<HTMLDivElement>(null);
  useEffect(() => {
    if (!element.current) return;
    const chart = echarts.init(element.current, dark ? "dark" : undefined);
    chart.setOption({
      backgroundColor: "transparent",
      color: ["#B84927", "#E79B4C", "#5474B8", "#72A38A"],
      textStyle: { fontFamily: "Instrument Sans, Microsoft YaHei, sans-serif" },
      ...option,
      aria: { enabled: true },
      animation: !matchMedia("(prefers-reduced-motion: reduce)").matches,
    });
    const observer = new ResizeObserver(() => chart.resize());
    observer.observe(element.current);
    return () => {
      observer.disconnect();
      chart.dispose();
    };
  }, [option, dark]);
  return <div ref={element} className="chart" role="img" aria-label={title} />;
}
export function Modal({
  title,
  children,
  onClose,
  drawer = false,
  wide = false,
}: {
  title: string;
  children: ReactNode;
  onClose: () => void;
  drawer?: boolean;
  wide?: boolean;
}) {
  const ref = useRef<HTMLDialogElement>(null);
  useEffect(() => {
    const dialog = ref.current;
    const previous = document.activeElement as HTMLElement;
    dialog?.showModal();
    return () => {
      dialog?.close();
      previous?.focus();
    };
  }, []);
  return (
    <dialog
      ref={ref}
      role="dialog"
      aria-modal="true"
      aria-label={title}
      onCancel={(e) => {
        e.preventDefault();
        onClose();
      }}
      onClick={(e) => {
        if (e.target === ref.current) onClose();
      }}
      className={drawer ? "drawer" : wide ? "modal modal-wide" : "modal"}
    >
      <div className="dialog-inner glass-panel">
        <header className="row between">
          <h2>{title}</h2>
          <button className="icon-btn" onClick={onClose} aria-label="关闭弹窗">
            <X size={20} />
          </button>
        </header>
        {children}
      </div>
    </dialog>
  );
}
export function Confirmation({
  interrupt,
  onDecision,
  busy,
}: {
  interrupt: Interrupt;
  onDecision: (
    action: "approve" | "reject",
    quantity: number,
    comment: string,
  ) => void;
  busy: boolean;
}) {
  const d = interrupt.draft;
  const [quantity, setQuantity] = useState(d.quantity);
  const [comment, setComment] = useState(d.reason);
  const [validation, setValidation] = useState("");
  return (
    <section className="confirmation">
      <div className="row between">
        <Badge tone="warning">等待人工确认 · HITL</Badge>
        <ShieldCheck size={19} />
      </div>
      <h3>{interrupt.title}</h3>
      <div className="transfer-route">
        <div>
          <small>调出门店</small>
          <strong>{d.source_store_name}</strong>
          <small>
            盈余库存 {d.source_available_qty} {d.unit}
          </small>
        </div>
        <ArrowRight />
        <div>
          <small>调入门店</small>
          <strong>{d.target_store_name}</strong>
          <small>相距 {d.estimated_distance_km} km</small>
        </div>
      </div>
      <p>{d.ingredient_name}</p>
      <label>
        调拨数量（{d.unit}）
        <input
          type="number"
          min="0.01"
          step="0.1"
          max={d.source_available_qty}
          value={quantity}
          onChange={(e) => {
            setQuantity(Number(e.target.value));
            setValidation("");
          }}
        />
      </label>
      <label>
        调拨备注
        <textarea
          value={comment}
          onChange={(e) => setComment(e.target.value)}
        />
      </label>
      {validation && <p role="alert">{validation}</p>}
      <div className="row">
        <button
          className="liquid-metal-primary"
          disabled={busy}
          onClick={() => {
            if (
              !Number.isFinite(quantity) ||
              quantity <= 0 ||
              quantity > d.source_available_qty
            ) {
              setValidation("请输入大于 0 且不超过盈余库存的数量");
              return;
            }
            onDecision("approve", quantity, comment);
          }}
        >
          <Check size={16} />
          确认提交
        </button>
        <button
          className="liquid-glass-btn"
          disabled={busy}
          onClick={() => onDecision("reject", quantity, comment)}
        >
          取消调拨
        </button>
      </div>
      <small>确认后生成正式申请，审批权限由服务端校验。</small>
    </section>
  );
}
