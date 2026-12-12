import { useEffect, useRef, useState, type FormEvent } from "react";
import {
  ArrowRight,
  CheckCircle2,
  Eye,
  EyeOff,
  KeyRound,
  Lock,
  Moon,
  Phone,
  RefreshCw,
  ShieldAlert,
  ShieldCheck,
  Smartphone,
  Sparkles,
  Store,
  Sun,
  User as UserIcon,
  UserPlus,
} from "lucide-react";
import { api, saveToken } from "./api";
import type { Role, User } from "./types";

type AuthTab = "password" | "sms" | "register";

interface AuthResponse {
  access_token: string;
  token_type: string;
  user: User;
}

interface SMSSendResponse {
  sent: boolean;
  expires_in: number;
  cooldown_seconds: number;
  dev_code: string | null;
}

const PHONE_REGEX = /^1[3-9]\d{9}$/;

const DEMO_TEST_ACCOUNTS: {
  username: string;
  password: string;
  roleLabel: string;
  scope: string;
}[] = [
  {
    username: "admin",
    password: "Admin@2026",
    roleLabel: "系统管理员",
    scope: "平台运行监控 · 账号启停 · 审计",
  },
  {
    username: "chen_siyu",
    password: "DemoPass2026!",
    roleLabel: "总部总监",
    scope: "全国看板 · 地图 · 扩店与人事",
  },
  {
    username: "zhou_ming",
    password: "DemoPass2026!",
    roleLabel: "华东区经理",
    scope: "华东 4 店对比 · 跨店补货审批",
  },
  {
    username: "lin_zhiyuan",
    password: "DemoPass2026!",
    roleLabel: "门店店长",
    scope: "上海静安旗舰店 · 损耗归因",
  },
];

const QUICK_DEMO_ROLES: {
  role: Role;
  label: string;
  hint: string;
}[] = [
  { role: "store_manager", label: "门店店长", hint: "林志远 · S001" },
  { role: "region_manager", label: "华东区经理", hint: "周明 · 4店" },
  { role: "hq_director", label: "总部总监", hint: "陈思语 · 全局" },
  { role: "system_admin", label: "系统管理员", hint: "admin · 运维" },
];

export function AuthPage({
  initialAdminMode,
  dark,
  onToggleDark,
  onAuthenticated,
}: {
  initialAdminMode?: boolean;
  dark: boolean;
  onToggleDark: () => void;
  onAuthenticated: (token: string, user: User) => Promise<void> | void;
}) {
  const [tab, setTab] = useState<AuthTab>("password");
  const [busy, setBusy] = useState(false);
  const [demoRoleBusy, setDemoRoleBusy] = useState<Role | null>(null);
  const [error, setError] = useState("");

  // Password login state
  const [identifier, setIdentifier] = useState(initialAdminMode ? "admin" : "");
  const [password, setPassword] = useState("");
  const [showPwd, setShowPwd] = useState(false);

  // SMS login state
  const [smsPhone, setSmsPhone] = useState("");
  const [smsCode, setSmsCode] = useState("");
  const [smsCooldown, setSmsCooldown] = useState(0);
  const [smsSending, setSmsSending] = useState(false);
  const [smsDevCode, setSmsDevCode] = useState<string | null>(null);

  // Register state
  const [regUsername, setRegUsername] = useState("");
  const [regDisplayName, setRegDisplayName] = useState("");
  const [regPhone, setRegPhone] = useState("");
  const [regCode, setRegCode] = useState("");
  const [regPassword, setRegPassword] = useState("");
  const [regConfirmPassword, setRegConfirmPassword] = useState("");
  const [showRegPwd, setShowRegPwd] = useState(false);
  const [regCooldown, setRegCooldown] = useState(0);
  const [regSending, setRegSending] = useState(false);
  const [regDevCode, setRegDevCode] = useState<string | null>(null);

  const mountedRef = useRef(true);
  useEffect(() => {
    mountedRef.current = true;
    return () => {
      mountedRef.current = false;
    };
  }, []);

  useEffect(() => {
    if (initialAdminMode && !identifier) {
      setIdentifier("admin");
    }
  }, [initialAdminMode]);

  useEffect(() => {
    if (smsCooldown <= 0) return;
    const timer = window.setInterval(() => {
      setSmsCooldown((prev) => (prev <= 1 ? 0 : prev - 1));
    }, 1000);
    return () => window.clearInterval(timer);
  }, [smsCooldown]);

  useEffect(() => {
    if (regCooldown <= 0) return;
    const timer = window.setInterval(() => {
      setRegCooldown((prev) => (prev <= 1 ? 0 : prev - 1));
    }, 1000);
    return () => window.clearInterval(timer);
  }, [regCooldown]);

  function switchTab(next: AuthTab) {
    setTab(next);
    setError("");
  }

  async function finishAuth(result: AuthResponse) {
    saveToken(result.access_token);
    await onAuthenticated(result.access_token, result.user);
  }

  async function handlePasswordLogin(e: FormEvent) {
    e.preventDefault();
    if (busy) return;
    const cleanId = identifier.trim();
    if (!cleanId) {
      setError("请输入用户名或手机号");
      return;
    }
    if (!password) {
      setError("请输入登录密码");
      return;
    }
    setError("");
    setBusy(true);
    try {
      const result = await api<AuthResponse>("/auth/login", {
        identifier: cleanId,
        password,
      });
      await finishAuth(result);
    } catch (err) {
      if (mountedRef.current) {
        setError((err as Error).message || "登录失败，请检查账号和密码");
      }
    } finally {
      if (mountedRef.current) setBusy(false);
    }
  }

  async function handleSendOtp(purpose: "login" | "register") {
    const phone = (purpose === "login" ? smsPhone : regPhone).trim();
    if (!PHONE_REGEX.test(phone)) {
      setError("请输入有效的 11 位中国大陆手机号");
      return;
    }
    setError("");
    if (purpose === "login") setSmsSending(true);
    else setRegSending(true);

    try {
      const res = await api<SMSSendResponse>("/auth/sms/send", { phone, purpose });
      if (!mountedRef.current) return;
      const cooldown = res.cooldown_seconds || 60;
      if (purpose === "login") {
        setSmsCooldown(cooldown);
        setSmsDevCode(res.dev_code ?? null);
      } else {
        setRegCooldown(cooldown);
        setRegDevCode(res.dev_code ?? null);
      }
    } catch (err) {
      if (mountedRef.current) {
        setError((err as Error).message || "验证码发送失败，请稍后重试");
      }
    } finally {
      if (mountedRef.current) {
        if (purpose === "login") setSmsSending(false);
        else setRegSending(false);
      }
    }
  }

  async function handleSmsLogin(e: FormEvent) {
    e.preventDefault();
    if (busy) return;
    const phone = smsPhone.trim();
    const code = smsCode.trim();
    if (!PHONE_REGEX.test(phone)) {
      setError("请输入有效的 11 位中国大陆手机号");
      return;
    }
    if (!/^\d{6}$/.test(code)) {
      setError("请输入 6 位数字短信验证码");
      return;
    }
    setError("");
    setBusy(true);
    try {
      const result = await api<AuthResponse>("/auth/login/sms", { phone, code });
      await finishAuth(result);
    } catch (err) {
      if (mountedRef.current) {
        setError((err as Error).message || "验证码登录失败");
      }
    } finally {
      if (mountedRef.current) setBusy(false);
    }
  }

  async function handleRegister(e: FormEvent) {
    e.preventDefault();
    if (busy) return;
    const username = regUsername.trim();
    const displayName = regDisplayName.trim();
    const phone = regPhone.trim();
    const code = regCode.trim();

    if (username.length < 3 || /\s/.test(username)) {
      setError("用户名需为 3~32 位非空白字符");
      return;
    }
    if (!displayName) {
      setError("请输入真实姓名或昵称");
      return;
    }
    if (!PHONE_REGEX.test(phone)) {
      setError("请输入有效的 11 位中国大陆手机号");
      return;
    }
    if (!/^\d{6}$/.test(code)) {
      setError("请输入 6 位数字短信验证码");
      return;
    }
    if (regPassword.length < 6) {
      setError("密码长度至少需要 6 位");
      return;
    }
    if (regPassword !== regConfirmPassword) {
      setError("两次输入的密码不一致");
      return;
    }

    setError("");
    setBusy(true);
    try {
      const result = await api<AuthResponse>("/auth/register", {
        username,
        display_name: displayName,
        phone,
        code,
        password: regPassword,
      });
      await finishAuth(result);
    } catch (err) {
      if (mountedRef.current) {
        setError((err as Error).message || "注册失败，请检查填写信息");
      }
    } finally {
      if (mountedRef.current) setBusy(false);
    }
  }

  async function handleDemoLogin(role: Role) {
    if (busy || demoRoleBusy) return;
    setError("");
    setDemoRoleBusy(role);
    try {
      const result = await api<AuthResponse>("/auth/demo-login", { role });
      await finishAuth(result);
    } catch (err) {
      if (mountedRef.current) {
        setError((err as Error).message || "演示账号登录失败");
      }
    } finally {
      if (mountedRef.current) setDemoRoleBusy(null);
    }
  }

  const isDisabled = busy || demoRoleBusy !== null;

  return (
    <div className="auth-shell culinary-glass-bg">
      <style>{`
        .auth-shell {
          min-height: 100dvh;
          display: flex;
          flex-direction: column;
          padding: 20px clamp(16px, 4vw, 48px) 28px;
        }
        .auth-header {
          max-width: 1240px;
          width: 100%;
          margin: 0 auto 24px;
          display: flex;
          align-items: center;
          justify-content: space-between;
          gap: 16px;
        }
        .auth-grid {
          max-width: 1240px;
          width: 100%;
          margin: auto;
          display: grid;
          grid-template-columns: minmax(0, 1.05fr) minmax(0, 500px);
          gap: clamp(24px, 4vw, 56px);
          align-items: center;
        }
        .auth-hero {
          display: flex;
          flex-direction: column;
          gap: 20px;
          padding: 12px 0;
        }
        .auth-hero h1 {
          font-size: clamp(30px, 3.6vw, 46px);
          line-height: 1.24;
          letter-spacing: -0.9px;
        }
        .auth-hero-accent {
          color: var(--primary);
        }
        .auth-feature-grid {
          display: grid;
          grid-template-columns: repeat(3, minmax(0, 1fr));
          gap: 12px;
          margin-top: 8px;
        }
        .auth-feature-card {
          padding: 16px;
          border-radius: 14px;
          display: flex;
          flex-direction: column;
          gap: 8px;
        }
        .auth-feature-card svg {
          color: var(--primary);
        }
        .auth-feature-card strong {
          font-size: 13px;
        }
        .auth-feature-card span {
          font-size: 11px;
          line-height: 1.6;
          color: var(--muted);
        }
        .auth-card {
          border-radius: 22px;
          padding: clamp(22px, 3vw, 32px);
          display: flex;
          flex-direction: column;
          gap: 18px;
          min-width: 0;
        }
        .auth-admin-banner {
          display: flex;
          align-items: flex-start;
          gap: 10px;
          padding: 12px 14px;
          border-radius: 12px;
          background: var(--warning-bg);
          color: var(--warning);
          border: 1px solid rgba(180, 83, 9, 0.28);
          font-size: 12px;
          line-height: 1.6;
        }
        .auth-admin-banner strong {
          display: block;
          font-size: 13px;
        }
        .auth-tabs {
          width: 100%;
          display: grid;
          grid-template-columns: repeat(3, minmax(0, 1fr));
        }
        .auth-tabs button {
          padding: 9px 8px;
          font-size: 12px;
          font-weight: 600;
        }
        .auth-form {
          display: flex;
          flex-direction: column;
          gap: 14px;
        }
        .auth-two-col {
          display: grid;
          grid-template-columns: repeat(2, minmax(0, 1fr));
          gap: 12px;
        }
        .auth-input-box {
          position: relative;
          display: flex;
          align-items: center;
        }
        .auth-input-icon {
          position: absolute;
          left: 12px;
          color: var(--muted);
          pointer-events: none;
        }
        .auth-input {
          width: 100%;
          padding: 10px 12px 10px 38px;
          border-radius: 10px;
          font-size: 13px;
        }
        .auth-input.with-right {
          padding-right: 40px;
        }
        .auth-eye-btn {
          position: absolute;
          right: 6px;
          width: 30px;
          height: 30px;
          padding: 0;
          border-radius: 7px;
          background: transparent;
          color: var(--muted);
        }
        .auth-eye-btn:hover:not(:disabled) {
          background: var(--surface-mid);
        }
        .auth-otp-row {
          display: flex;
          gap: 8px;
          align-items: stretch;
        }
        .auth-otp-row .auth-input-box {
          flex: 1;
          min-width: 0;
        }
        .auth-otp-btn {
          white-space: nowrap;
          padding: 0 14px;
          font-size: 12px;
          font-weight: 600;
          border-radius: 10px;
          flex-shrink: 0;
        }
        .auth-dev-echo {
          display: flex;
          align-items: center;
          justify-content: space-between;
          gap: 10px;
          padding: 10px 12px;
          border-radius: 10px;
          background: var(--warning-bg);
          color: var(--warning);
          border: 1px dashed rgba(180, 83, 9, 0.4);
          font-size: 12px;
        }
        .auth-dev-fill-btn {
          padding: 5px 10px;
          font-size: 11px;
          font-weight: 600;
          border-radius: 7px;
          background: var(--surface);
          border: 1px solid var(--border);
          color: var(--primary);
          white-space: nowrap;
        }
        .auth-error {
          padding: 10px 12px;
          border-radius: 10px;
          background: var(--error-bg);
          color: var(--error);
          font-size: 12px;
          line-height: 1.5;
        }
        .auth-submit {
          width: 100%;
          padding: 12px 16px;
          font-size: 14px;
          font-weight: 600;
          border-radius: 11px;
          margin-top: 2px;
        }
        .auth-accounts-details {
          border: 1px solid var(--border);
          background: var(--surface-low);
          border-radius: 11px;
          padding: 10px 12px;
          font-size: 12px;
        }
        .auth-accounts-details summary {
          font-weight: 600;
          color: var(--muted);
          display: flex;
          align-items: center;
          justify-content: space-between;
        }
        .auth-account-list {
          display: flex;
          flex-direction: column;
          gap: 8px;
          margin-top: 10px;
        }
        .auth-account-item {
          display: flex;
          align-items: center;
          justify-content: space-between;
          gap: 8px;
          padding: 8px 10px;
          border-radius: 9px;
          background: var(--surface);
          border: 1px solid var(--border);
        }
        .auth-account-item small {
          display: block;
          font-size: 11px;
        }
        .auth-fill-mini {
          padding: 5px 10px;
          font-size: 11px;
          border-radius: 7px;
          white-space: nowrap;
        }
        .auth-divider {
          display: flex;
          align-items: center;
          gap: 10px;
          color: var(--muted);
          font-size: 11px;
          margin-top: 2px;
        }
        .auth-divider::before,
        .auth-divider::after {
          content: "";
          flex: 1;
          height: 1px;
          background: var(--border);
        }
        .auth-demo-grid {
          display: grid;
          grid-template-columns: repeat(2, minmax(0, 1fr));
          gap: 8px;
        }
        .auth-demo-btn {
          justify-content: flex-start;
          text-align: left;
          padding: 9px 12px;
          border-radius: 10px;
          flex-direction: column;
          align-items: flex-start;
          gap: 2px;
        }
        .auth-demo-btn strong {
          font-size: 12px;
        }
        .auth-demo-btn small {
          font-size: 10px;
          opacity: 0.85;
        }
        .auth-footer {
          max-width: 1240px;
          width: 100%;
          margin: 24px auto 0;
          display: flex;
          align-items: center;
          justify-content: space-between;
          gap: 12px;
          color: var(--muted);
          font-size: 11px;
        }
        @media (max-width: 960px) {
          .auth-grid {
            grid-template-columns: 1fr;
          }
          .auth-feature-grid {
            grid-template-columns: 1fr;
          }
        }
        @media (max-width: 520px) {
          .auth-two-col,
          .auth-demo-grid {
            grid-template-columns: 1fr;
          }
        }
      `}</style>

      <header className="auth-header">
        <div className="brand">
          <img src="/logo.png" alt="餐饮智脑 AI" />
          <div>
            <strong>
              餐饮智脑 <span>AI</span>
            </strong>
            <small>连锁门店运营智能系统</small>
          </div>
        </div>
        <div className="row">
          <span className="badge">
            <ShieldCheck size={13} />
            ZERO TRUST RBAC
          </span>
          <button
            type="button"
            className="icon-btn glass-panel"
            aria-label={dark ? "切换亮色主题" : "切换暗色主题"}
            onClick={onToggleDark}
          >
            {dark ? <Sun size={19} /> : <Moon size={19} />}
          </button>
        </div>
      </header>

      <main className="auth-grid">
        <section className="auth-hero" aria-label="系统概览">
          <div className="eyebrow">
            <span />
            {initialAdminMode
              ? "SYSTEM OPERATIONS · ADMIN CONSOLE"
              : "CULINARY GLASS · INTELLIGENT OPERATIONS"}
          </div>
          {initialAdminMode ? (
            <>
              <h1>
                平台运维与<span className="auth-hero-accent">零信任治理</span>中心
              </h1>
              <p className="muted">
                面向系统管理员的专属运维入口，实时掌握 MySQL 读写双库、Redis 预聚合缓存、独立
                MCP Server 探活状态、全站操作审计与账号启停权限管控。
              </p>
              <div className="auth-feature-grid">
                <div className="auth-feature-card glass-panel">
                  <ShieldCheck size={18} />
                  <strong>实时服务探活</strong>
                  <span>MySQL RW/RO、Redis 与 MCP 网关毫秒级健康监测</span>
                </div>
                <div className="auth-feature-card glass-panel">
                  <KeyRound size={18} />
                  <strong>账号与审计治理</strong>
                  <span>员工启停即时生效，登录与组织变更全链路留痕</span>
                </div>
                <div className="auth-feature-card glass-panel">
                  <RefreshCw size={18} />
                  <strong>缓存一键预聚合</strong>
                  <span>支持即时刷新门店经营看板 Redis 预聚合缓存</span>
                </div>
              </div>
            </>
          ) : (
            <>
              <h1>
                让好生意，<span className="auth-hero-accent">每天发生。</span>
              </h1>
              <p className="muted">
                通过 HMAC 签名零信任旁路鉴权、LangGraph 人工确认闭环与 B/C
                端秒级数据联动，将单店损耗归因、跨店调拨审批与全国门店地图统一在一个温暖高效的工作台。
              </p>
              <div className="auth-feature-grid">
                <div className="auth-feature-card glass-panel">
                  <ShieldCheck size={18} />
                  <strong>零信任动态过滤</strong>
                  <span>按店长 / 区域经理 / 总部总监 / 管理员严格裁剪工具与数据范围</span>
                </div>
                <div className="auth-feature-card glass-panel">
                  <Sparkles size={18} />
                  <strong>HITL 决策闭环</strong>
                  <span>AI 归因并拟定跨店补货草案，人工确认后落库执行</span>
                </div>
                <div className="auth-feature-card glass-panel">
                  <Store size={18} />
                  <strong>B/C 实时联动</strong>
                  <span>C 端下单扣减库存并失效缓存，B 端看板与地图即时同步</span>
                </div>
              </div>
            </>
          )}
        </section>

        <section className="auth-card glass-panel" aria-label="身份认证表单">
          {initialAdminMode && (
            <div className="auth-admin-banner" role="note">
              <ShieldAlert size={18} style={{ flexShrink: 0, marginTop: 2 }} />
              <div>
                <strong>平台系统管理员运维登录入口</strong>
                <span>
                  当前处于管理员专属入口（/admin），已预填运维账号{" "}
                  <code className="font-mono">admin</code>，默认测试密码{" "}
                  <code className="font-mono">Admin@2026</code>。
                </span>
              </div>
            </div>
          )}

          <div className="segmented auth-tabs" role="tablist" aria-label="登录与注册方式">
            <button
              type="button"
              role="tab"
              aria-selected={tab === "password"}
              className={tab === "password" ? "active" : ""}
              onClick={() => switchTab("password")}
            >
              账号密码登录
            </button>
            <button
              type="button"
              role="tab"
              aria-selected={tab === "sms"}
              className={tab === "sms" ? "active" : ""}
              onClick={() => switchTab("sms")}
            >
              手机验证码登录
            </button>
            <button
              type="button"
              role="tab"
              aria-selected={tab === "register"}
              className={tab === "register" ? "active" : ""}
              onClick={() => switchTab("register")}
            >
              注册新账号
            </button>
          </div>

          {error && (
            <div className="auth-error" role="alert">
              {error}
            </div>
          )}

          {tab === "password" && (
            <form className="auth-form" onSubmit={(e) => void handlePasswordLogin(e)}>
              <label>
                用户名或手机号
                <div className="auth-input-box">
                  <UserIcon size={16} className="auth-input-icon" />
                  <input
                    className="auth-input"
                    type="text"
                    autoComplete="username"
                    placeholder="如 admin、chen_siyu 或 13800138001"
                    value={identifier}
                    disabled={isDisabled}
                    onChange={(e) => setIdentifier(e.target.value)}
                  />
                </div>
              </label>

              <label>
                登录密码
                <div className="auth-input-box">
                  <Lock size={16} className="auth-input-icon" />
                  <input
                    className="auth-input with-right"
                    type={showPwd ? "text" : "password"}
                    autoComplete="current-password"
                    placeholder="请输入登录密码"
                    value={password}
                    disabled={isDisabled}
                    onChange={(e) => setPassword(e.target.value)}
                  />
                  <button
                    type="button"
                    className="auth-eye-btn"
                    aria-label={showPwd ? "隐藏密码" : "显示密码"}
                    onClick={() => setShowPwd((v) => !v)}
                  >
                    {showPwd ? <EyeOff size={15} /> : <Eye size={15} />}
                  </button>
                </div>
              </label>

              <button
                type="submit"
                className="liquid-metal-primary auth-submit"
                disabled={isDisabled}
              >
                {busy ? <RefreshCw size={16} className="spin" /> : <ArrowRight size={16} />}
                {busy ? "正在验证身份…" : "登录工作台"}
              </button>

              <details className="auth-accounts-details">
                <summary>
                  <span>查看默认测试账号（点击一键填入）</span>
                  <small className="font-mono">4 个预设角色</small>
                </summary>
                <div className="auth-account-list">
                  {DEMO_TEST_ACCOUNTS.map((acc) => (
                    <div className="auth-account-item" key={acc.username}>
                      <div>
                        <strong>
                          {acc.roleLabel} ·{" "}
                          <code className="font-mono">
                            {acc.username} / {acc.password}
                          </code>
                        </strong>
                        <small className="muted">{acc.scope}</small>
                      </div>
                      <button
                        type="button"
                        className="liquid-glass-btn auth-fill-mini"
                        disabled={isDisabled}
                        onClick={() => {
                          setIdentifier(acc.username);
                          setPassword(acc.password);
                          setError("");
                        }}
                      >
                        填入
                      </button>
                    </div>
                  ))}
                </div>
              </details>
            </form>
          )}

          {tab === "sms" && (
            <form className="auth-form" onSubmit={(e) => void handleSmsLogin(e)}>
              <label>
                中国大陆手机号
                <div className="auth-otp-row">
                  <div className="auth-input-box">
                    <Phone size={16} className="auth-input-icon" />
                    <input
                      className="auth-input"
                      type="tel"
                      inputMode="numeric"
                      maxLength={11}
                      placeholder="请输入 11 位手机号，如 13800138001"
                      value={smsPhone}
                      disabled={isDisabled}
                      onChange={(e) => setSmsPhone(e.target.value)}
                    />
                  </div>
                  <button
                    type="button"
                    className="liquid-glass-btn auth-otp-btn"
                    disabled={isDisabled || smsSending || smsCooldown > 0}
                    onClick={() => void handleSendOtp("login")}
                  >
                    {smsSending
                      ? "发送中…"
                      : smsCooldown > 0
                        ? `${smsCooldown}s 后重发`
                        : "获取验证码"}
                  </button>
                </div>
              </label>

              {smsDevCode && (
                <div className="auth-dev-echo" role="status">
                  <span>
                    开发测试验证码回显：
                    <strong className="font-mono">{smsDevCode}</strong>（5 分钟内有效）
                  </span>
                  <button
                    type="button"
                    className="auth-dev-fill-btn"
                    onClick={() => setSmsCode(smsDevCode)}
                  >
                    一键填入
                  </button>
                </div>
              )}

              <label>
                6 位短信验证码
                <div className="auth-input-box">
                  <Smartphone size={16} className="auth-input-icon" />
                  <input
                    className="auth-input font-mono"
                    type="text"
                    inputMode="numeric"
                    maxLength={6}
                    placeholder="请输入 6 位数字验证码"
                    value={smsCode}
                    disabled={isDisabled}
                    onChange={(e) => setSmsCode(e.target.value)}
                  />
                </div>
              </label>

              <button
                type="submit"
                className="liquid-metal-primary auth-submit"
                disabled={isDisabled}
              >
                {busy ? <RefreshCw size={16} className="spin" /> : <CheckCircle2 size={16} />}
                {busy ? "正在核验验证码…" : "验证并登录"}
              </button>

              <small className="muted">
                已启用 Redis 60 秒防刷限流与单次核销防重放保护；测试号段可使用 13800138001~13800138008。
              </small>
            </form>
          )}

          {tab === "register" && (
            <form className="auth-form" onSubmit={(e) => void handleRegister(e)}>
              <div className="auth-two-col">
                <label>
                  用户名
                  <div className="auth-input-box">
                    <UserIcon size={16} className="auth-input-icon" />
                    <input
                      className="auth-input"
                      type="text"
                      placeholder="3~32 位字母/数字"
                      value={regUsername}
                      disabled={isDisabled}
                      onChange={(e) => setRegUsername(e.target.value)}
                    />
                  </div>
                </label>
                <label>
                  姓名
                  <div className="auth-input-box">
                    <UserPlus size={16} className="auth-input-icon" />
                    <input
                      className="auth-input"
                      type="text"
                      placeholder="请输入真实姓名"
                      value={regDisplayName}
                      disabled={isDisabled}
                      onChange={(e) => setRegDisplayName(e.target.value)}
                    />
                  </div>
                </label>
              </div>

              <label>
                手机号
                <div className="auth-otp-row">
                  <div className="auth-input-box">
                    <Phone size={16} className="auth-input-icon" />
                    <input
                      className="auth-input"
                      type="tel"
                      inputMode="numeric"
                      maxLength={11}
                      placeholder="请输入 11 位大陆手机号"
                      value={regPhone}
                      disabled={isDisabled}
                      onChange={(e) => setRegPhone(e.target.value)}
                    />
                  </div>
                  <button
                    type="button"
                    className="liquid-glass-btn auth-otp-btn"
                    disabled={isDisabled || regSending || regCooldown > 0}
                    onClick={() => void handleSendOtp("register")}
                  >
                    {regSending
                      ? "发送中…"
                      : regCooldown > 0
                        ? `${regCooldown}s 后重发`
                        : "获取验证码"}
                  </button>
                </div>
              </label>

              {regDevCode && (
                <div className="auth-dev-echo" role="status">
                  <span>
                    开发测试验证码回显：
                    <strong className="font-mono">{regDevCode}</strong>（5 分钟内有效）
                  </span>
                  <button
                    type="button"
                    className="auth-dev-fill-btn"
                    onClick={() => setRegCode(regDevCode)}
                  >
                    一键填入
                  </button>
                </div>
              )}

              <label>
                短信验证码
                <div className="auth-input-box">
                  <Smartphone size={16} className="auth-input-icon" />
                  <input
                    className="auth-input font-mono"
                    type="text"
                    inputMode="numeric"
                    maxLength={6}
                    placeholder="请输入 6 位短信验证码"
                    value={regCode}
                    disabled={isDisabled}
                    onChange={(e) => setRegCode(e.target.value)}
                  />
                </div>
              </label>

              <div className="auth-two-col">
                <label>
                  设置密码（至少 6 位）
                  <div className="auth-input-box">
                    <Lock size={16} className="auth-input-icon" />
                    <input
                      className="auth-input with-right"
                      type={showRegPwd ? "text" : "password"}
                      autoComplete="new-password"
                      placeholder="至少 6 位密码"
                      value={regPassword}
                      disabled={isDisabled}
                      onChange={(e) => setRegPassword(e.target.value)}
                    />
                    <button
                      type="button"
                      className="auth-eye-btn"
                      aria-label={showRegPwd ? "隐藏密码" : "显示密码"}
                      onClick={() => setShowRegPwd((v) => !v)}
                    >
                      {showRegPwd ? <EyeOff size={15} /> : <Eye size={15} />}
                    </button>
                  </div>
                </label>

                <label>
                  确认密码
                  <div className="auth-input-box">
                    <Lock size={16} className="auth-input-icon" />
                    <input
                      className="auth-input"
                      type={showRegPwd ? "text" : "password"}
                      autoComplete="new-password"
                      placeholder="再次输入密码"
                      value={regConfirmPassword}
                      disabled={isDisabled}
                      onChange={(e) => setRegConfirmPassword(e.target.value)}
                    />
                  </div>
                </label>
              </div>

              <button
                type="submit"
                className="liquid-metal-primary auth-submit"
                disabled={isDisabled}
              >
                {busy ? <RefreshCw size={16} className="spin" /> : <UserPlus size={16} />}
                {busy ? "正在创建账号…" : "注册并登录"}
              </button>

              <small className="muted">
                注册后默认授予「待分配门店 · 见习店长」身份，可由总部总监在组织管理台分配门店或提拔。
              </small>
            </form>
          )}

          <div className="auth-divider">演示角色一键体验</div>

          <div className="auth-demo-grid" role="group" aria-label="演示角色快捷登录">
            {QUICK_DEMO_ROLES.map((item) => {
              const isHighlighted = initialAdminMode && item.role === "system_admin";
              const isRoleLoading = demoRoleBusy === item.role;
              return (
                <button
                  key={item.role}
                  type="button"
                  disabled={isDisabled}
                  className={`${isHighlighted ? "liquid-metal-amber" : "liquid-glass-btn"} auth-demo-btn`}
                  onClick={() => void handleDemoLogin(item.role)}
                >
                  <span className="row" style={{ gap: 6 }}>
                    {isRoleLoading ? <RefreshCw size={13} className="spin" /> : <Sparkles size={13} />}
                    <strong>{item.label}</strong>
                  </span>
                  <small>{item.hint}</small>
                </button>
              );
            })}
          </div>
        </section>
      </main>

      <footer className="auth-footer">
        <span>餐饮智脑 AI · 连锁门店运营智能系统</span>
        <span className="font-mono">JWT + HMAC ZERO TRUST · BCRYPT + REDIS OTP</span>
      </footer>
    </div>
  );
}

export default AuthPage;
