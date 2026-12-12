import { useCallback, useEffect, useRef, useState } from "react";
import {
  Sparkles,
  ChartNoAxesCombined,
  TriangleAlert,
  Smartphone,
  ShieldCheck,
  Bot,
  Sun,
  Moon,
  X,
  ArrowRight,
  RefreshCw,
  MapPin,
  Building2,
  Activity,
  LogOut,
} from "lucide-react";
import { api, saveToken } from "./api";
import ReactMarkdown from "react-markdown";
import remarkGfm from "remark-gfm";
import { Badge, Modal } from "./components";
import Chat from "./Chat";
import { Dashboard, Alerts } from "./Operations";
import Client from "./Client";
import AuthPage from "./AuthPage";
import OrgAdminView from "./OrgAdminView";
import SysAdminView from "./SysAdminView";
import StoreMapView from "./StoreMapView";
import type { Me, Role, User } from "./types";

const ROLES: { value: Role; label: string }[] = [
  { value: "store_manager", label: "门店店长 · 林志远" },
  { value: "region_manager", label: "华东区经理 · 周明" },
  { value: "hq_director", label: "总部总监 · 陈思语" },
  { value: "system_admin", label: "系统管理员 · 运维中心" },
];

interface TabDef {
  id: string;
  label: string;
  icon: typeof Sparkles;
  roles?: Role[];
}

const ALL_TABS: TabDef[] = [
  {
    id: "assistant",
    label: "AI 运营助手",
    icon: Sparkles,
    roles: ["store_manager", "region_manager", "hq_director"],
  },
  {
    id: "dashboard",
    label: "经营看板",
    icon: ChartNoAxesCombined,
    roles: ["store_manager", "region_manager", "hq_director"],
  },
  {
    id: "map",
    label: "全国店铺地图",
    icon: MapPin,
    roles: ["hq_director"],
  },
  {
    id: "org",
    label: "门店与人事",
    icon: Building2,
    roles: ["hq_director"],
  },
  {
    id: "alerts",
    label: "异常损耗 & 跨店补货",
    icon: TriangleAlert,
    roles: ["store_manager", "region_manager", "hq_director"],
  },
  {
    id: "sysadmin",
    label: "系统运维监控",
    icon: Activity,
    roles: ["system_admin"],
  },
  {
    id: "client",
    label: "C 端点餐演示",
    icon: Smartphone,
    roles: ["store_manager", "region_manager", "hq_director", "system_admin"],
  },
];

function tabsForRole(role: Role): TabDef[] {
  return ALL_TABS.filter((t) => !t.roles || t.roles.includes(role));
}

function defaultTabForRole(role: Role): string {
  return role === "system_admin" ? "sysadmin" : "assistant";
}
export default function App() {
  const isAdminPath =
    typeof window !== "undefined" &&
    window.location.pathname.toLowerCase().startsWith("/admin");
  const [showAuth, setShowAuth] = useState(
    () => isAdminPath || !sessionStorage.getItem("culinary.jwt"),
  );
  const [tab, setTab] = useState(() =>
    ALL_TABS.some((t) => t.id === location.hash.slice(1))
      ? location.hash.slice(1)
      : isAdminPath
        ? "sysadmin"
        : "assistant",
  );
  const [role, setRole] = useState<Role>(
    isAdminPath ? "system_admin" : "store_manager",
  );
  const [me, setMe] = useState<Me | null>(null);
  const [authBusy, setAuthBusy] = useState(() =>
    Boolean(sessionStorage.getItem("culinary.jwt") && !isAdminPath),
  );
  const [authError, setAuthError] = useState("");
  const [dark, setDark] = useState(
    () => localStorage.getItem("culinary.theme") === "dark",
  );
  const [drawer, setDrawer] = useState(false);
  const [integration, setIntegration] = useState(false);
  const [notice, setNotice] = useState("");
  const [prompt, setPrompt] = useState("");
  const [focusStoreCode, setFocusStoreCode] = useState<string | null>(null);
  const loginCount = useRef(0);
  const main = useRef<HTMLElement>(null);
  const notify = useCallback((text: string) => setNotice(text), []);

  const visibleTabs = tabsForRole(role);

  const loadIdentity = useCallback(
    async (expectedRole?: Role) => {
      const version = ++loginCount.current;
      setAuthBusy(true);
      setAuthError("");
      try {
        const identity = await api<Me>("/auth/me");
        if (version !== loginCount.current) return;
        const resolvedRole = identity.user.role;
        setRole(resolvedRole);
        setMe(identity);
        setShowAuth(false);
        setPrompt("");
        const allowed = tabsForRole(resolvedRole);
        setTab((prev) =>
          allowed.some((t) => t.id === prev)
            ? prev
            : defaultTabForRole(resolvedRole),
        );
      } catch (e) {
        if (version === loginCount.current) {
          saveToken("");
          setMe(null);
          if (expectedRole) {
            setAuthError((e as Error).message);
            notify((e as Error).message);
          } else {
            setShowAuth(true);
          }
        }
      } finally {
        if (version === loginCount.current) setAuthBusy(false);
      }
    },
    [notify],
  );

  const login = useCallback(
    async (next: Role) => {
      const version = ++loginCount.current;
      setAuthBusy(true);
      setAuthError("");
      setMe(null);
      try {
        const result = await api<{ access_token: string }>("/auth/demo-login", {
          role: next,
        });
        if (version !== loginCount.current) return;
        saveToken(result.access_token);
        const identity = await api<Me>("/auth/me");
        if (version !== loginCount.current) return;
        setRole(identity.user.role);
        setMe(identity);
        setShowAuth(false);
        setPrompt("");
        const allowed = tabsForRole(identity.user.role);
        setTab((prev) =>
          allowed.some((t) => t.id === prev)
            ? prev
            : defaultTabForRole(identity.user.role),
        );
      } catch (e) {
        if (version === loginCount.current) {
          setAuthError((e as Error).message);
          notify((e as Error).message);
        }
      } finally {
        if (version === loginCount.current) setAuthBusy(false);
      }
    },
    [notify],
  );

  const handleAuthenticated = useCallback(
    async (token: string, user: User) => {
      saveToken(token);
      setRole(user.role);
      setShowAuth(false);
      await loadIdentity(user.role);
      notify(`欢迎回来，${user.display_name}（${user.title}）`);
    },
    [loadIdentity, notify],
  );

  const handleLogout = useCallback(() => {
    saveToken("");
    setMe(null);
    setShowAuth(true);
    setDrawer(false);
    setIntegration(false);
    notify("已安全退出登录，可重新使用账号密码或手机验证码登录。");
  }, [notify]);

  useEffect(() => {
    const existingToken = sessionStorage.getItem("culinary.jwt");
    if (existingToken) {
      void loadIdentity();
    } else {
      setAuthBusy(false);
      setShowAuth(true);
    }
  }, [loadIdentity]);

  useEffect(() => {
    document.documentElement.classList.toggle("dark", dark);
    localStorage.setItem("culinary.theme", dark ? "dark" : "light");
  }, [dark]);

  useEffect(() => {
    const sync = () => {
      const hashId = location.hash.slice(1);
      const allowed = tabsForRole(role);
      if (allowed.some((t) => t.id === hashId)) {
        setTab(hashId);
      }
    };
    window.addEventListener("hashchange", sync);
    return () => window.removeEventListener("hashchange", sync);
  }, [role]);

  function navigate(id: string) {
    setTab(id);
    location.hash = id;
    requestAnimationFrame(() => main.current?.focus());
  }
  function askAI(text: string) {
    setPrompt(text);
    navigate("assistant");
  }
  function openStoreDashboard(storeCode: string) {
    setFocusStoreCode(storeCode);
    navigate("dashboard");
  }

  if (showAuth) {
    return (
      <AuthPage
        initialAdminMode={isAdminPath}
        dark={dark}
        onToggleDark={() => setDark((v) => !v)}
        onAuthenticated={handleAuthenticated}
      />
    );
  }

  return (
    <>
      <a className="skip-link" href="#main-content">
        跳到主要内容
      </a>
      <header className="topbar glass-panel">
        <a
          className="brand"
          href={`#${defaultTabForRole(role)}`}
          onClick={(e) => {
            e.preventDefault();
            navigate(defaultTabForRole(role));
          }}
        >
          <img src="/logo.png" alt="" />
          <div>
            <strong>
              餐饮智脑 <span>AI</span>
            </strong>
            <small>连锁门店运营智能系统</small>
          </div>
        </a>
        <nav aria-label="主要导航">
          {visibleTabs.map((t) => (
            <button
              key={t.id}
              className={tab === t.id ? "active" : ""}
              aria-current={tab === t.id ? "page" : undefined}
              onClick={() => navigate(t.id)}
            >
              <t.icon size={17} />
              <span>{t.label}</span>
            </button>
          ))}
        </nav>
        <div className="top-controls">
          <label className="sr-only" htmlFor="role-select">
            切换演示角色
          </label>
          <select
            id="role-select"
            value={role}
            disabled={authBusy}
            onChange={(e) => void login(e.target.value as Role)}
          >
            {ROLES.map((r) => (
              <option value={r.value} key={r.value}>
                {r.label}
              </option>
            ))}
          </select>
          <button
            className="icon-btn"
            title="零信任 MCP 权限透视"
            aria-label="零信任 MCP 权限透视"
            onClick={() => setDrawer(true)}
          >
            <ShieldCheck size={20} />
          </button>
          <button
            className="icon-btn"
            title="钉钉 / 飞书机器人接入"
            aria-label="钉钉和飞书机器人接入"
            onClick={() => setIntegration(true)}
          >
            <Bot size={20} />
          </button>
          <button
            className="icon-btn"
            aria-label={dark ? "切换亮色主题" : "切换暗色主题"}
            onClick={() => setDark((v) => !v)}
          >
            {dark ? <Sun size={20} /> : <Moon size={20} />}
          </button>
          <button
            className="icon-btn"
            title="退出登录 / 切换登录注册页"
            aria-label="退出登录"
            onClick={handleLogout}
          >
            <LogOut size={19} />
          </button>
        </div>
      </header>
      <div className="workspace-meta row between">
        <div className="row">
          <span className="status-dot" />
          <span>
            {me
              ? `${me.user.display_name} · ${me.user.title}`
              : "连接您的运营工作空间"}
          </span>
          <span className="meta-divider">/</span>
          <strong>{visibleTabs.find((t) => t.id === tab)?.label}</strong>
        </div>
        <small>
          让好生意，每天发生。
          <span className="font-mono"> CULINARY AI / 01</span>
        </small>
      </div>
      {notice && (
        <div className="notice glass-panel" role="status">
          <span>{notice}</span>
          <button
            className="icon-btn"
            onClick={() => setNotice("")}
            aria-label="关闭提示"
          >
            <X size={16} />
          </button>
        </div>
      )}
      <main
        id="main-content"
        ref={main}
        tabIndex={-1}
        className={`main-content ${tab === "assistant" ? "chat-main" : ""}`}
      >
        {authBusy ? (
          <div className="boot glass-panel">
            <img src="/logo.png" alt="餐饮智脑" />
            <h2>正在连接您的运营工作空间</h2>
            <p>验证身份，加载权限内的 MCP 能力…</p>
            <RefreshCw className="spin" />
          </div>
        ) : authError && tab !== "client" ? (
          <div className="boot glass-panel">
            <ShieldCheck size={36} />
            <h2>暂时无法连接运营服务</h2>
            <p>{authError}</p>
            <button
              className="liquid-metal-primary"
              onClick={() => void login(role)}
            >
              重新连接
              <ArrowRight size={17} />
            </button>
            <button
              className="liquid-glass-btn"
              onClick={() => setShowAuth(true)}
            >
              返回登录页
            </button>
          </div>
        ) : (
          <>
            {tab === "assistant" && role !== "system_admin" && (
              <Chat
                key={`${role}-${me?.user.user_id ?? ""}`}
                role={role}
                dark={dark}
                notify={notify}
                prompt={prompt}
                onPromptUsed={() => setPrompt("")}
              />
            )}
            {tab === "dashboard" && role !== "system_admin" && (
              <Dashboard
                role={role}
                dark={dark}
                notify={notify}
                initialStoreCode={focusStoreCode}
                onStoreCodeConsumed={() => setFocusStoreCode(null)}
              />
            )}
            {tab === "map" && role === "hq_director" && (
              <StoreMapView
                dark={dark}
                notify={notify}
                onOpenStoreDashboard={openStoreDashboard}
                onDiagnoseStore={askAI}
              />
            )}
            {tab === "org" && role === "hq_director" && (
              <OrgAdminView notify={notify} />
            )}
            {tab === "alerts" && role !== "system_admin" && (
              <Alerts role={role} notify={notify} askAI={askAI} />
            )}
            {tab === "sysadmin" && role === "system_admin" && (
              <SysAdminView notify={notify} />
            )}
            {tab === "client" && (
              <Client
                notify={notify}
                askAI={askAI}
                defaultStoreCode={me?.user.store_code}
              />
            )}
          </>
        )}
      </main>
      <footer className="site-footer">
        <span>餐饮智脑 AI</span>
        <small>有温度的服务，有依据的经营。</small>
        <span>
          <ShieldCheck size={13} /> ZERO TRUST · HUMAN IN THE LOOP
        </span>
      </footer>
      {drawer && (
        <Modal
          title="零信任 MCP 权限透视"
          drawer
          onClose={() => setDrawer(false)}
        >
          <p>身份由服务端签名旁路注入，工具参数不携带可篡改的登录身份。</p>
          {me ? (
            <>
              <Badge tone="success">
                {me.user.display_name} · {me.user.title}
              </Badge>
              <h3>旁路注入上下文</h3>
              <pre>
                {JSON.stringify(me.mcp_capabilities.injected_context, null, 2)}
              </pre>
              <h3>
                当前可见 Tools{" "}
                <Badge tone="success">
                  {me.mcp_capabilities.visible_tools.length}
                </Badge>
              </h3>
              {me.mcp_capabilities.visible_tools.map((t) => (
                <div className="capability" key={t.name}>
                  <strong className="font-mono">{t.name}</strong>
                  <p>{t.description}</p>
                  <Badge>{t.category}</Badge>
                </div>
              ))}
              <h3>动态过滤与越权拦截</h3>
              {me.mcp_capabilities.blocked_tools.length ? (
                me.mcp_capabilities.blocked_tools.map((t) => (
                  <div className="capability blocked" key={t.name}>
                    <strong className="font-mono">{t.name}</strong>
                    <p>{t.reason}</p>
                    <Badge tone="danger">当前角色不可见 / 不可调用</Badge>
                  </div>
                ))
              ) : (
                <p>当前角色具有全部工具访问权限。</p>
              )}
              <h3>只读 Resources</h3>
              {me.mcp_capabilities.resources.map((r) => (
                <div className="resource font-mono" key={r}>
                  {r}
                </div>
              ))}
            </>
          ) : (
            <p>请先连接后端服务以获取真实权限数据。</p>
          )}
        </Modal>
      )}
      {integration && (
        <Integration onClose={() => setIntegration(false)} notify={notify} />
      )}
    </>
  );
}
function Integration({
  onClose,
  notify,
}: {
  onClose: () => void;
  notify: (s: string) => void;
}) {
  const [status, setStatus] = useState<unknown>(null);
  const [channel, setChannel] = useState("dingtalk");
  const [message, setMessage] = useState("今天门店经营情况怎么样？");
  const [card, setCard] = useState<Record<string, unknown> | null>(null);
  const [busy, setBusy] = useState(false);
  const inFlight = useRef(false);
  useEffect(() => {
    const controller = new AbortController();
    api("/integrations/status", undefined, controller.signal)
      .then(setStatus)
      .catch((e) => {
        if (e.name !== "AbortError") notify(e.message);
      });
    return () => controller.abort();
  }, []);
  async function send() {
    if (inFlight.current || !message.trim()) return;
    inFlight.current = true;
    setBusy(true);
    try {
      setCard(
        await api<Record<string, unknown>>("/integrations/mock-im/send", {
          channel,
          message,
        }),
      );
    } catch (e) {
      notify((e as Error).message);
    } finally {
      inFlight.current = false;
      setBusy(false);
    }
  }
  const payload = card as {
    actionCard?: { title?: string; text?: string };
    card?: {
      header?: { title?: { content?: string } };
      elements?: { content?: string; text?: { content?: string } }[];
    };
    title?: string;
    content?: string;
  } | null;
  return (
    <Modal title="钉钉 / 飞书机器人接入" onClose={onClose}>
      <p>通过同一套 LangGraph 与 MCP 能力，在团队办公平台中获取经营洞察。</p>
      <details className="integration-status" open>
        <summary>接入状态与配置指引</summary>
        <pre>
          {status ? JSON.stringify(status, null, 2) : "正在加载配置状态…"}
        </pre>
      </details>
      <div className="segmented">
        <button
          className={channel === "dingtalk" ? "active" : ""}
          onClick={() => {
            setChannel("dingtalk");
            setCard(null);
          }}
        >
          钉钉 ActionCard
        </button>
        <button
          className={channel === "feishu" ? "active" : ""}
          onClick={() => {
            setChannel("feishu");
            setCard(null);
          }}
        >
          飞书交互卡片
        </button>
      </div>
      <label>
        模拟机器人消息
        <textarea
          value={message}
          onChange={(e) => setMessage(e.target.value)}
          rows={3}
        />
      </label>
      <button className="liquid-metal-primary" disabled={busy} onClick={send}>
        <Bot size={17} />
        {busy ? "正在生成卡片…" : "发送并预览"}
      </button>
      {card && (
        <>
          <h3>卡片渲染预览</h3>
          <div className="im-card">
            <header>
              {channel === "dingtalk" ? "钉钉 · 经营助手" : "飞书 · 经营助手"}
            </header>
            <h3>
              {payload?.actionCard?.title ??
                payload?.card?.header?.title?.content ??
                payload?.title ??
                "餐饮智脑 AI"}
            </h3>
            <div className="markdown">
              <ReactMarkdown remarkPlugins={[remarkGfm]}>
                {payload?.actionCard?.text ??
                  payload?.content ??
                  payload?.card?.elements
                    ?.map((e) => e.content ?? e.text?.content ?? "")
                    .join("\n") ??
                  "平台卡片已生成，请查看下方完整结构。"}
              </ReactMarkdown>
            </div>
          </div>
          <details open>
            <summary>平台卡片 JSON</summary>
            <pre>{JSON.stringify(card, null, 2)}</pre>
          </details>
        </>
      )}
    </Modal>
  );
}
