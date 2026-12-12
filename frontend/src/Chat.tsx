import { useEffect, useRef, useState } from "react";
import {
  ArrowUp,
  Plus,
  MessageSquare,
  Sparkles,
  LockKeyhole,
  Activity,
  ChevronRight,
  CircleStop,
} from "lucide-react";
import ReactMarkdown from "react-markdown";
import remarkGfm from "remark-gfm";
import { api, stream } from "./api";
import { Badge, Chart, Confirmation } from "./components";
import type {
  Message,
  Session,
  Trace,
  ChartData,
  Interrupt,
  Role,
} from "./types";
export const SCENARIOS = [
  {
    label: "01 / 零信任权限验证",
    title: "全国门店经营对比",
    text: "对比一下全国各门店和北京国贸店的营业额",
    icon: LockKeyhole,
  },
  {
    label: "02 / 归因与补货协同",
    title: "追踪肥牛异常损耗",
    text: "帮我排查静安店最近3天谷饲肥牛损耗为什么偏高，库存不够的话帮我找附近门店调拨25kg",
    icon: Activity,
  },
  {
    label: "03 / B + C 实时联动",
    title: "验证最新销量与库存",
    text: "上海静安旗舰店今天招牌鲜切肥牛锅卖了多少份？肥牛库存还剩多少？",
    icon: Sparkles,
  },
];
const QUICK_COMPARE_PROMPTS: Record<Role, { label: string; text: string }[]> = {
  store_manager: [
    {
      label: "今日 vs 昨日对比",
      text: "对比静安店今天与昨天营业额和销量",
    },
    {
      label: "近 7 天环比对比",
      text: "把静安店最近7天与上个7天的营业额、订单量和客单价做个详细对比",
    },
  ],
  region_manager: [
    {
      label: "静安 vs 徐汇 7 天 PK",
      text: "把上海静安旗舰店和徐汇美罗店近7天的营业额、客单价、损耗率和热销菜品做个详细PK",
    },
    {
      label: "华东大区双周期对比",
      text: "对比华东大区今天与昨天的营业额和订单变化",
    },
  ],
  hq_director: [
    {
      label: "静安 vs 徐汇 7 天 PK",
      text: "把上海静安旗舰店和徐汇美罗店近7天的营业额、客单价、损耗率和热销菜品做个详细PK",
    },
    {
      label: "沪京旗舰店跨区 PK",
      text: "把上海静安旗舰店和北京国贸旗舰店近7天的营业额、客单价、损耗率和热销菜品做个详细PK",
    },
  ],
  system_admin: [],
};
export default function Chat({
  role,
  dark,
  notify,
  prompt,
  onPromptUsed,
}: {
  role: Role;
  dark: boolean;
  notify: (text: string) => void;
  prompt: string;
  onPromptUsed: () => void;
}) {
  const [sessions, setSessions] = useState<Session[]>([]);
  const [session, setSession] = useState<string>(() => crypto.randomUUID());
  const [messages, setMessages] = useState<Message[]>([]);
  const [input, setInput] = useState("");
  const [busy, setBusy] = useState(false);
  const [thinking, setThinking] = useState("");
  const controller = useRef<AbortController | null>(null);
  const busyRef = useRef(false);
  const bottom = useRef<HTMLDivElement>(null);
  const generation = useRef(0);
  const loadSessions = () =>
    api<{ sessions: Session[] }>("/chat/sessions").then((r) =>
      setSessions(r.sessions),
    );
  useEffect(() => {
    loadSessions().catch((e) => notify(e.message));
    return () => {
      generation.current++;
      controller.current?.abort();
    };
  }, [role]);
  useEffect(() => {
    bottom.current?.scrollIntoView({ block: "nearest", behavior: "instant" });
  }, [messages, thinking]);
  useEffect(() => {
    if (prompt) {
      send(prompt);
      onPromptUsed();
    }
  }, [prompt]);
  async function openHistory(id: string) {
    if (busyRef.current) {
      notify("当前分析尚未结束，请先停止或等待完成。");
      return;
    }
    try {
      const r = await api<{ messages: Message[] }>(
        `/chat/sessions/${encodeURIComponent(id)}/history`,
      );
      setSession(id);
      setMessages(
        r.messages.map((m, index) => ({
          ...m,
          interrupt: index === r.messages.length - 1 ? m.interrupt : null,
        })),
      );
    } catch (e) {
      notify((e as Error).message);
    }
  }
  function newSession() {
    if (busyRef.current) return;
    setSession(crypto.randomUUID());
    setMessages([]);
    setInput("");
  }
  async function run(path: string, body: unknown, id: string) {
    const current = generation.current;
    let failed = false;
    controller.current = new AbortController();
    busyRef.current = true;
    setBusy(true);
    setThinking("正在建立安全连接…");
    try {
      await stream(
        path,
        body,
        (event, data) => {
          if (generation.current !== current) return;
          if (event === "thinking") setThinking(String(data.message ?? ""));
          if (event === "error") {
            failed = true;
            notify(String(data.message ?? "智能分析出现错误"));
          }
          setMessages((old) =>
            old.map((m) => {
              if (m.id !== id) return m;
              switch (event) {
                case "token":
                  return {
                    ...m,
                    content: m.content + String(data.delta ?? ""),
                  };
                case "tool_call":
                  return {
                    ...m,
                    tool_traces: [
                      ...(m.tool_traces ?? []),
                      data as unknown as Trace,
                    ],
                  };
                case "tool_result": {
                  const traces = m.tool_traces ?? [];
                  const found = traces.some((t) => t.call_id === data.call_id);
                  return {
                    ...m,
                    tool_traces: found
                      ? traces.map((t) =>
                          t.call_id === data.call_id ? { ...t, ...data } : t,
                        )
                      : [...traces, data as unknown as Trace],
                  };
                }
                case "chart":
                  return {
                    ...m,
                    charts: [...(m.charts ?? []), data as unknown as ChartData],
                  };
                case "interrupt":
                  return { ...m, interrupt: data as unknown as Interrupt };
                default:
                  return m;
              }
            }),
          );
        },
        controller.current.signal,
      );
      loadSessions().catch(() => {});
      return !failed;
    } catch (e) {
      if ((e as Error).name !== "AbortError") notify((e as Error).message);
      return false;
    } finally {
      if (current === generation.current) {
        busyRef.current = false;
        setBusy(false);
        setThinking("");
      }
    }
  }
  function send(text: string) {
    if (busyRef.current) {
      notify("上一轮智能分析仍在执行中，请稍候完成后再发送。");
      return;
    }
    if (!text.trim()) return;
    if (messages.some((m) => m.interrupt)) {
      notify("请先确认或取消当前补货草案。");
      return;
    }
    const id = crypto.randomUUID();
    setMessages((old) => [
      ...old,
      { id: crypto.randomUUID(), role: "user", content: text },
      { id, role: "assistant", content: "", tool_traces: [], charts: [] },
    ]);
    setInput("");
    void run("/chat/stream", { session_id: session, message: text }, id);
  }
  function resume(
    message: Message,
    action: "approve" | "reject",
    quantity: number,
    comment: string,
  ) {
    if (busyRef.current) return;
    setMessages((old) =>
      old.map((m) => (m.id === message.id ? { ...m, interrupt: null } : m)),
    );
    void run(
      "/chat/resume",
      { session_id: session, action, comment, edited_quantity: quantity },
      message.id,
    ).then((succeeded) => {
      if (generation.current !== 0) return;
      if (succeeded) void openHistory(session);
      else
        setMessages((old) =>
          old.map((m) =>
            m.id === message.id ? { ...m, interrupt: message.interrupt } : m,
          ),
        );
    });
  }
  return (
    <div className="chat-layout">
      <aside className="session-sidebar glass-panel">
        <button
          className="liquid-metal-primary full"
          onClick={newSession}
          disabled={busy}
        >
          <Plus size={17} />
          开启新会话
        </button>
        <div className="sidebar-label">工作空间 / 会话记录</div>
        {sessions.map((s) => (
          <button
            key={s.session_id}
            disabled={busy}
            className={`session-item ${session === s.session_id ? "selected" : ""}`}
            onClick={() => openHistory(s.session_id)}
          >
            <MessageSquare size={16} />
            <span>
              {s.title}
              {s.has_pending_interrupt && <small>待确认补货申请</small>}
            </span>
          </button>
        ))}
        {!sessions.length && (
          <p className="muted text-sm">新的经营洞察，从一句提问开始。</p>
        )}
        <div className="sidebar-foot">
          <LockKeyhole size={18} />
          <strong>安全始终在线</strong>
          <p>
            身份由网关旁路注入
            <br />
            数据查询限定当前权限范围
          </p>
          <Badge tone="success">MCP · 零信任隔离</Badge>
        </div>
      </aside>
      <section className="conversation glass-panel">
        <header className="conversation-header row between">
          <div className="row">
            <div className="assistant-icon">
              <Sparkles size={20} />
            </div>
            <div>
              <strong>AI 运营助手</strong>
              <small>把数据变成下一步行动</small>
            </div>
          </div>
          <Badge tone={busy ? "warning" : "success"}>
            {busy ? "正在分析" : "安全连接 · 按权限查询"}
          </Badge>
        </header>
        <div className="conversation-body">
          {!messages.length && (
            <div className="welcome">
              <div className="eyebrow">
                <span /> CULINARY INTELLIGENCE
              </div>
              <h1>
                每一家好门店，
                <br />
                都有更聪明的经营方式。
              </h1>
              <p>
                营收洞察、损耗归因、跨店协同。
                <br />
                您的 AI 运营伙伴，已准备就绪。
              </p>
              <div className="scenario-grid">
                {SCENARIOS.map((s) => (
                  <button
                    key={s.label}
                    className="scenario-card"
                    onClick={() => send(s.text)}
                  >
                    <s.icon size={21} />
                    <small>{s.label}</small>
                    <strong>{s.title}</strong>
                    <span>{s.text}</span>
                    <ChevronRight size={16} />
                  </button>
                ))}
              </div>
              <div className="quick-pk-chips" aria-label="快捷对比分析入口">
                {(QUICK_COMPARE_PROMPTS[role] ?? []).map((q) => (
                  <button
                    key={q.label}
                    type="button"
                    className="liquid-glass-btn quick-pk-chip"
                    onClick={() => send(q.text)}
                  >
                    <Sparkles size={13} />
                    <span>{q.label}</span>
                    <ChevronRight size={13} />
                  </button>
                ))}
              </div>
              <div className="welcome-note">
                <LockKeyhole size={14} />
                所有分析均通过受控 MCP 工具执行，敏感操作需人工确认。
              </div>
            </div>
          )}
          {messages.map((m) => (
            <article key={m.id} className={`message ${m.role}`}>
              <div className="message-label">
                {m.role === "assistant" ? (
                  <>
                    <Sparkles size={15} /> 餐饮智脑 AI
                  </>
                ) : (
                  "您"
                )}
              </div>
              {m.tool_traces?.map((t, i) => (
                <details className="trace" key={t.call_id ?? i}>
                  <summary>
                    <Activity size={14} />
                    <strong>{t.tool}</strong>
                    <Badge
                      tone={t.duration_ms !== undefined ? "success" : "neutral"}
                    >
                      {t.duration_ms !== undefined
                        ? `${t.rows ?? 0} 行 · ${t.duration_ms} ms`
                        : "MCP 调用"}
                    </Badge>
                  </summary>
                  <p>{t.summary}</p>
                  <div className="row wrap">
                    {t.injected_context &&
                      Object.entries(t.injected_context).map(([k, v]) => (
                        <Badge key={k}>
                          {k}: {v}
                        </Badge>
                      ))}
                    {t.cached !== undefined && (
                      <Badge>{t.cached ? "缓存命中" : "实时查询"}</Badge>
                    )}
                  </div>
                  <pre>{JSON.stringify(t.args ?? {}, null, 2)}</pre>
                </details>
              ))}
              {m.content && (
                <div className="markdown">
                  <ReactMarkdown remarkPlugins={[remarkGfm]}>
                    {m.content}
                  </ReactMarkdown>
                </div>
              )}
              {m.charts?.map((c, i) => (
                <section className="inline-chart" key={c.chart_id ?? i}>
                  <h3>{c.title}</h3>
                  <small>{c.subtitle}</small>
                  <Chart
                    option={c.echarts_option}
                    dark={dark}
                    title={c.title}
                  />
                </section>
              ))}
              {m.interrupt && (
                <Confirmation
                  interrupt={m.interrupt}
                  busy={busy}
                  onDecision={(a, q, c) => resume(m, a, q, c)}
                />
              )}
            </article>
          ))}
          {busy && (
            <div className="thinking" role="status">
              <span className="thinking-dot" />
              <span>{thinking}</span>
              <div className="thinking-track" />
            </div>
          )}
          <div ref={bottom} />
        </div>
        <form
          className="composer"
          onSubmit={(e) => {
            e.preventDefault();
            send(input);
          }}
        >
          <label htmlFor="chat-input" className="sr-only">
            向 AI 运营助手提问
          </label>
          <textarea
            id="chat-input"
            value={input}
            onChange={(e) => setInput(e.target.value)}
            onKeyDown={(e) => {
              if (
                e.key === "Enter" &&
                !e.shiftKey &&
                !e.nativeEvent.isComposing
              ) {
                e.preventDefault();
                send(input);
              }
            }}
            placeholder="问问今天的经营表现，或让 AI 帮您排查异常…"
            rows={2}
          />
          <div className="row between">
            <small>
              <LockKeyhole size={12} />
              受权限保护 · Enter 发送 / Shift + Enter 换行
            </small>
            {busy ? (
              <button
                type="button"
                className="liquid-glass-btn"
                onClick={() => controller.current?.abort()}
              >
                <CircleStop size={17} />
                停止
              </button>
            ) : (
              <button
                className="liquid-metal-primary"
                type="submit"
                aria-label="发送消息"
              >
                <ArrowUp size={20} />
              </button>
            )}
          </div>
        </form>
      </section>
    </div>
  );
}
