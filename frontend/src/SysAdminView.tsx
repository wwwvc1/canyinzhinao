import { useCallback, useEffect, useState } from "react";
import {
  Activity,
  Bot,
  Database,
  FileText,
  HardDrive,
  MessageSquare,
  Power,
  RefreshCw,
  Server,
  ShieldCheck,
  Users,
  Zap,
} from "lucide-react";
import { api } from "./api";
import { Badge, Empty, number } from "./components";
import type { AuditLogItem, Role, SystemHealthSnapshot } from "./types";

interface AdminUserItem {
  user_id: string;
  username: string;
  phone: string | null;
  display_name: string;
  title: string;
  role: Role;
  store_code: string;
  region_code: string;
  is_active: boolean;
  created_at: string;
}

const ROLE_LABEL: Record<string, string> = {
  store_manager: "门店店长",
  region_manager: "区域经理",
  hq_director: "总部总监",
  system_admin: "系统管理员",
};

const SERVICE_STATUS_META: Record<
  "up" | "degraded" | "down",
  { label: string; tone: string; dotColor: string }
> = {
  up: { label: "运行正常", tone: "success", dotColor: "#15803D" },
  degraded: { label: "部分降级", tone: "warning", dotColor: "#D97706" },
  down: { label: "连接异常", tone: "danger", dotColor: "#BA1A1A" },
};

export function SysAdminView({ notify }: { notify: (s: string) => void }) {
  const [health, setHealth] = useState<SystemHealthSnapshot | null>(null);
  const [users, setUsers] = useState<AdminUserItem[]>([]);
  const [audits, setAudits] = useState<AuditLogItem[]>([]);
  const [busy, setBusy] = useState(false);
  const [refreshingCache, setRefreshingCache] = useState(false);
  const [togglingUserId, setTogglingUserId] = useState<string | null>(null);
  const [error, setError] = useState("");

  const loadAll = useCallback(async () => {
    setBusy(true);
    setError("");
    try {
      const [hRes, uRes, aRes] = await Promise.all([
        api<SystemHealthSnapshot>("/admin/health"),
        api<{ items: AdminUserItem[] }>("/admin/users"),
        api<{ items: AuditLogItem[] }>("/admin/audit-logs?limit=50"),
      ]);
      setHealth(hRes);
      setUsers(uRes.items);
      setAudits(aRes.items);
    } catch (e) {
      const msg = (e as Error).message;
      setError(msg);
      notify(msg);
    } finally {
      setBusy(false);
    }
  }, [notify]);

  useEffect(() => {
    void loadAll();
  }, [loadAll]);

  async function handleRefreshCache() {
    setRefreshingCache(true);
    try {
      const res = await api<{ refreshed: boolean; cached_keys: number }>("/admin/cache/refresh", {});
      notify(`Redis 预聚合缓存刷新完成，当前活跃缓存键 ${res.cached_keys} 个`);
      await loadAll();
    } catch (e) {
      notify((e as Error).message);
    } finally {
      setRefreshingCache(false);
    }
  }

  async function handleToggleUser(u: AdminUserItem) {
    setTogglingUserId(u.user_id);
    try {
      const updated = await api<AdminUserItem>(`/admin/users/${u.user_id}/toggle-active`, {});
      notify(`账号 ${updated.display_name} 已${updated.is_active ? "启用" : "停用"}`);
      await loadAll();
    } catch (e) {
      notify((e as Error).message);
    } finally {
      setTogglingUserId(null);
    }
  }

  return (
    <div className="space-y-6">
      <div className="page-title row between wrap">
        <div>
          <div className="eyebrow">
            <span />
            SYSTEM OPERATIONS & ZERO-TRUST MONITOR
          </div>
          <h1>系统运行监控与全站运维台</h1>
          <p>系统管理员专属 · 基础设施探活、预聚合缓存调度、账号安全启停与全站审计流</p>
        </div>
        <div className="row wrap">
          <button
            className="liquid-glass-btn"
            disabled={busy}
            onClick={() => void loadAll()}
          >
            <RefreshCw size={16} className={busy ? "spin" : ""} />
            重新探活
          </button>
          <button
            className="liquid-metal-primary"
            disabled={refreshingCache}
            onClick={() => void handleRefreshCache()}
          >
            <Zap size={16} />
            {refreshingCache ? "正在刷新缓存…" : "立即刷新预聚合缓存"}
          </button>
        </div>
      </div>

      {busy && !health && (
        <div className="loading glass-panel" role="status">
          正在执行全链路异步探活（MySQL / Redis / MCP Server / FastAPI）…
        </div>
      )}

      {error && !health && <Empty title="系统监控加载失败">{error}</Empty>}

      {health && (
        <>
          {/* Service Health Probes */}
          <section className="space-y-3">
            <div className="row between wrap">
              <h2 className="flex items-center gap-2">
                <Activity size={18} />
                核心基础设施异步探活
              </h2>
              <div className="row">
                <Badge tone={health.overall_status === "healthy" ? "success" : "warning"}>
                  整体状态：{health.overall_status === "healthy" ? "全部健康" : "存在降级服务"}
                </Badge>
                <small className="font-mono">
                  检测于 {new Date(health.checked_at).toLocaleString("zh-CN")}
                </small>
              </div>
            </div>

            <div className="grid grid-cols-1 md:grid-cols-2 xl:grid-cols-4 gap-4">
              {health.services.map((svc) => {
                const meta = SERVICE_STATUS_META[svc.status];
                return (
                  <article key={svc.key} className="glass-panel rounded-2xl p-5 space-y-3">
                    <div className="row between">
                      <span className="flex items-center gap-2 font-medium text-sm">
                        <span
                          style={{
                            width: 9,
                            height: 9,
                            borderRadius: "50%",
                            backgroundColor: meta.dotColor,
                            display: "inline-block",
                          }}
                        />
                        {svc.name}
                      </span>
                      <Badge tone={meta.tone}>{meta.label}</Badge>
                    </div>
                    <div className="row between items-baseline">
                      <strong className="font-mono text-2xl">
                        {svc.latency_ms !== null ? `${svc.latency_ms} ms` : "N/A"}
                      </strong>
                      <small className="font-mono">{svc.key}</small>
                    </div>
                    <p className="text-xs text-[var(--muted)]">{svc.detail}</p>
                  </article>
                );
              })}
            </div>
          </section>

          {/* Scale Metrics + Integration Readiness */}
          <section className="grid grid-cols-1 lg:grid-cols-3 gap-5">
            <div className="lg:col-span-2 glass-panel rounded-2xl p-5 space-y-4">
              <h2 className="flex items-center gap-2">
                <Database size={18} />
                平台运行规模指标
              </h2>
              <div className="grid grid-cols-2 sm:grid-cols-3 gap-4">
                <div className="rounded-xl border border-[var(--border)] bg-[var(--surface-low)] p-3.5">
                  <small>门店规模（营业 / 总数）</small>
                  <strong className="font-mono text-xl block mt-1">
                    {health.metrics.open_stores} / {health.metrics.total_stores}
                  </strong>
                </div>
                <div className="rounded-xl border border-[var(--border)] bg-[var(--surface-low)] p-3.5">
                  <small>系统账号（在职 / 总数）</small>
                  <strong className="font-mono text-xl block mt-1">
                    {health.metrics.active_users} / {health.metrics.total_users}
                  </strong>
                </div>
                <div className="rounded-xl border border-[var(--border)] bg-[var(--surface-low)] p-3.5">
                  <small>全站累计订单</small>
                  <strong className="font-mono text-xl block mt-1">
                    {number(health.metrics.total_orders)}
                  </strong>
                </div>
                <div className="rounded-xl border border-[var(--border)] bg-[var(--surface-low)] p-3.5">
                  <small>待审批跨店补货单</small>
                  <strong className="font-mono text-xl block mt-1">
                    {health.metrics.pending_replenishments}
                  </strong>
                </div>
                <div className="rounded-xl border border-[var(--border)] bg-[var(--surface-low)] p-3.5 sm:col-span-2">
                  <small className="flex items-center gap-1.5">
                    <HardDrive size={13} /> Redis 活跃预聚合与验证码键数
                  </small>
                  <strong className="font-mono text-xl block mt-1">
                    {health.metrics.redis_cached_keys} keys
                  </strong>
                </div>
              </div>
            </div>

            <div className="glass-panel rounded-2xl p-5 space-y-4">
              <h2 className="flex items-center gap-2">
                <Server size={18} />
                模型与通道配置就绪状态
              </h2>
              <div className="space-y-2.5 text-xs">
                <div className="row between py-1.5 border-b border-[var(--border)]">
                  <span className="flex items-center gap-1.5">
                    <Bot size={14} /> 主推理模型
                  </span>
                  <strong className="font-mono">{health.integrations.llm_primary_model}</strong>
                </div>
                <div className="row between py-1.5 border-b border-[var(--border)]">
                  <span>备用模型 Fallback</span>
                  <Badge tone={health.integrations.llm_fallback_configured ? "success" : "neutral"}>
                    {health.integrations.llm_fallback_configured ? "已配置" : "未启用"}
                  </Badge>
                </div>
                <div className="row between py-1.5 border-b border-[var(--border)]">
                  <span className="flex items-center gap-1.5">
                    <MessageSquare size={14} /> 钉钉机器人通道
                  </span>
                  <Badge tone={health.integrations.dingtalk_configured ? "success" : "warning"}>
                    {health.integrations.dingtalk_configured ? "已配置密钥" : "演示沙箱"}
                  </Badge>
                </div>
                <div className="row between py-1.5 border-b border-[var(--border)]">
                  <span className="flex items-center gap-1.5">
                    <MessageSquare size={14} /> 飞书机器人通道
                  </span>
                  <Badge tone={health.integrations.feishu_configured ? "success" : "warning"}>
                    {health.integrations.feishu_configured ? "已配置密钥" : "演示沙箱"}
                  </Badge>
                </div>
                <div className="row between py-1.5">
                  <span>短信验证码通道</span>
                  <Badge tone="neutral">{health.integrations.sms_provider}</Badge>
                </div>
              </div>
              <small className="block text-[var(--muted)]">
                安全策略：仅输出就绪状态，严禁向前端或日志暴露任何 API Key / Secret。
              </small>
            </div>
          </section>
        </>
      )}

      {/* User Account Enable/Disable Table */}
      <section className="glass-panel rounded-2xl p-6 space-y-4">
        <div className="row between wrap">
          <h2 className="flex items-center gap-2">
            <Users size={18} />
            全站用户账号启停管控（{users.length} 个账号）
          </h2>
          <Badge tone="neutral">
            <ShieldCheck size={13} /> 禁止停用当前正在操作的管理员自身账号
          </Badge>
        </div>

        <div className="overflow-x-auto">
          <table>
            <thead>
              <tr>
                <th>工号</th>
                <th>姓名 / 登录名</th>
                <th>手机号</th>
                <th>角色</th>
                <th>门店 / 大区</th>
                <th>状态</th>
                <th>管控操作</th>
              </tr>
            </thead>
            <tbody>
              {users.map((u) => {
                const isSelf = u.role === "system_admin" && u.user_id === "U000";
                return (
                  <tr key={u.user_id}>
                    <td className="font-mono">{u.user_id}</td>
                    <td>
                      <strong>{u.display_name}</strong>
                      <small className="block font-mono">{u.username}</small>
                    </td>
                    <td className="font-mono">{u.phone ?? "—"}</td>
                    <td>
                      <Badge tone={u.role === "system_admin" ? "warning" : "neutral"}>
                        {ROLE_LABEL[u.role] ?? u.role}
                      </Badge>
                    </td>
                    <td>
                      <span className="font-mono text-xs">
                        {u.store_code} · {u.region_code}
                      </span>
                      <small className="block">{u.title}</small>
                    </td>
                    <td>
                      <Badge tone={u.is_active ? "success" : "danger"}>
                        {u.is_active ? "已启用" : "已停用"}
                      </Badge>
                    </td>
                    <td>
                      <button
                        className="liquid-glass-btn text-xs py-1.5 px-3"
                        disabled={togglingUserId === u.user_id || isSelf}
                        title={isSelf ? "安全限制：不可停用管理员自身账号" : undefined}
                        onClick={() => void handleToggleUser(u)}
                      >
                        <Power size={13} />
                        {togglingUserId === u.user_id
                          ? "处理中…"
                          : u.is_active
                            ? "停用账号"
                            : "启用账号"}
                      </button>
                    </td>
                  </tr>
                );
              })}
            </tbody>
          </table>
        </div>
      </section>

      {/* Site-wide Audit Log Stream */}
      <section className="glass-panel rounded-2xl p-6 space-y-3">
        <div className="row between wrap">
          <h2 className="flex items-center gap-2">
            <FileText size={18} />
            全站系统操作审计日志流（最近 {audits.length} 条）
          </h2>
          <small>覆盖登录、扩店、移交、晋升、划转、账号启停与缓存刷新</small>
        </div>

        {audits.length === 0 ? (
          <p className="text-xs text-[var(--muted)]">暂无系统审计日志。</p>
        ) : (
          <div className="space-y-2 max-h-96 overflow-y-auto">
            {audits.map((log) => (
              <div
                key={log.id}
                className="flex flex-wrap items-center justify-between gap-2 rounded-xl border border-[var(--border)] bg-[var(--surface-low)] px-4 py-2.5 text-xs"
              >
                <div className="flex items-center gap-2.5 flex-wrap">
                  <Badge tone="neutral">{log.action}</Badge>
                  <Badge tone="warning">
                    {log.target_type}:{log.target_id}
                  </Badge>
                  <span>{log.summary}</span>
                </div>
                <div className="flex items-center gap-3 text-[var(--muted)] font-mono">
                  <span>
                    {log.actor_name} ({log.actor_role})
                  </span>
                  <span>{new Date(log.created_at).toLocaleString("zh-CN")}</span>
                </div>
              </div>
            ))}
          </div>
        )}
      </section>
    </div>
  );
}

export default SysAdminView;
