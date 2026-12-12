import { useCallback, useEffect, useMemo, useState } from "react";
import {
  ArrowRightLeft,
  Award,
  Building2,
  CheckCircle2,
  ClipboardList,
  MapPin,
  Pencil,
  Plus,
  RefreshCw,
  Store as StoreIcon,
  UserCheck,
  UserCog,
  Users,
} from "lucide-react";
import { api } from "./api";
import { Badge, Empty, Modal } from "./components";
import type { AuditLogItem, OrgStaffItem, OrgStoreItem } from "./types";

interface RegionItem {
  region_code: string;
  region_name: string;
}

interface OrgOverviewResponse {
  regions: RegionItem[];
  stores: OrgStoreItem[];
  staff: OrgStaffItem[];
  recent_audits: AuditLogItem[];
}

interface CityPreset {
  city: string;
  region_code: string;
  region_name: string;
  latitude: number;
  longitude: number;
  sample_address: string;
}

const CITY_PRESETS: CityPreset[] = [
  {
    city: "深圳",
    region_code: "SOUTH",
    region_name: "华南大区",
    latitude: 22.5176,
    longitude: 113.943,
    sample_address: "深圳市南山区深南大道9668号万象天地",
  },
  {
    city: "成都",
    region_code: "SOUTHWEST",
    region_name: "西南大区",
    latitude: 30.6536,
    longitude: 104.0816,
    sample_address: "成都市锦江区中纱帽街8号太古里",
  },
  {
    city: "广州",
    region_code: "SOUTH",
    region_name: "华南大区",
    latitude: 23.1322,
    longitude: 113.3245,
    sample_address: "广州市天河区天河路228号正佳广场",
  },
  {
    city: "长沙",
    region_code: "CENTRAL",
    region_name: "华中大区",
    latitude: 28.2282,
    longitude: 112.9388,
    sample_address: "长沙市岳麓区尖山路尖山印象",
  },
  {
    city: "武汉",
    region_code: "CENTRAL",
    region_name: "华中大区",
    latitude: 30.5811,
    longitude: 114.2654,
    sample_address: "武汉市江汉区解放大道690号武商MALL",
  },
  {
    city: "苏州",
    region_code: "EAST",
    region_name: "华东大区",
    latitude: 31.3186,
    longitude: 120.6808,
    sample_address: "苏州市工业园区苏州中心广场北楼",
  },
  {
    city: "西安",
    region_code: "NORTHWEST",
    region_name: "西北大区",
    latitude: 34.2225,
    longitude: 108.9478,
    sample_address: "西安市雁塔区长安中路123号赛格国际",
  },
  {
    city: "重庆",
    region_code: "SOUTHWEST",
    region_name: "西南大区",
    latitude: 29.5572,
    longitude: 106.5771,
    sample_address: "重庆市渝中区民权路26号解放碑",
  },
];

const ROLE_LABEL: Record<string, string> = {
  store_manager: "门店店长",
  region_manager: "区域经理",
  hq_director: "总部总监",
  system_admin: "系统管理员",
};

const AUDIT_LABEL: Record<string, string> = {
  store_create: "扩店新建",
  store_update: "编辑门店",
  store_transfer_manager: "店铺移交",
  user_promote: "职级晋升",
  manager_reassign_stores: "门店划转",
};

type OrgTab = "stores" | "expand" | "staff" | "transfer";

export function OrgAdminView({ notify }: { notify: (s: string) => void }) {
  const [data, setData] = useState<OrgOverviewResponse | null>(null);
  const [busy, setBusy] = useState(false);
  const [submitting, setSubmitting] = useState(false);
  const [error, setError] = useState("");
  const [activeTab, setActiveTab] = useState<OrgTab>("stores");

  // Store manager handover modal state
  const [handoverStore, setHandoverStore] = useState<OrgStoreItem | null>(null);
  const [handoverManagerId, setHandoverManagerId] = useState("");
  const [handoverNote, setHandoverNote] = useState("");

  // Edit store modal state
  const [editStore, setEditStore] = useState<OrgStoreItem | null>(null);
  const [editStoreName, setEditStoreName] = useState("");
  const [editCity, setEditCity] = useState("");
  const [editAddress, setEditAddress] = useState("");
  const [editRegionCode, setEditRegionCode] = useState("");
  const [editRegionName, setEditRegionName] = useState("");
  const [editLatitude, setEditLatitude] = useState("");
  const [editLongitude, setEditLongitude] = useState("");
  const [editStatus, setEditStatus] = useState<"open" | "paused" | "closed">("open");

  // Expand store form state
  const [storeCode, setStoreCode] = useState("S006");
  const [storeName, setStoreName] = useState("");
  const [city, setCity] = useState("深圳");
  const [regionCode, setRegionCode] = useState("SOUTH");
  const [regionName, setRegionName] = useState("华南大区");
  const [address, setAddress] = useState("深圳市南山区深南大道9668号万象天地");
  const [latitude, setLatitude] = useState("22.5176");
  const [longitude, setLongitude] = useState("113.9430");
  const [initManagerId, setInitManagerId] = useState("");
  const [initRegionManagerId, setInitRegionManagerId] = useState("");

  // Promote staff modal state
  const [promoteUser, setPromoteUser] = useState<OrgStaffItem | null>(null);
  const [promoteRole, setPromoteRole] = useState<"region_manager" | "store_manager">("region_manager");
  const [promoteRegionCode, setPromoteRegionCode] = useState("EAST");
  const [promoteStoreCodes, setPromoteStoreCodes] = useState<string[]>([]);

  // Manager store transfer state
  const [fromManagerId, setFromManagerId] = useState("");
  const [toManagerId, setToManagerId] = useState("");
  const [transferStoreCodes, setTransferStoreCodes] = useState<string[]>([]);
  const [transferNote, setTransferNote] = useState("");

  const loadOverview = useCallback(async () => {
    setBusy(true);
    setError("");
    try {
      const res = await api<OrgOverviewResponse>("/org/overview");
      setData(res);
    } catch (e) {
      const msg = (e as Error).message;
      setError(msg);
      notify(msg);
    } finally {
      setBusy(false);
    }
  }, [notify]);

  useEffect(() => {
    void loadOverview();
  }, [loadOverview]);

  const stores = data?.stores ?? [];
  const staff = data?.staff ?? [];
  const regions = data?.regions ?? [];
  const audits = data?.recent_audits ?? [];

  const regionManagers = useMemo(
    () => staff.filter((u) => u.role === "region_manager" && u.is_active),
    [staff],
  );
  const storeManagers = useMemo(
    () => staff.filter((u) => u.role === "store_manager" && u.is_active),
    [staff],
  );
  const unassignedStaff = useMemo(
    () => staff.filter((u) => u.role === "store_manager" && u.store_code === "UNASSIGNED"),
    [staff],
  );
  const assignableManagerCandidates = useMemo(
    () => staff.filter((u) => u.is_active && u.role !== "hq_director" && u.role !== "system_admin"),
    [staff],
  );
  const operationalStaff = useMemo(
    () => staff.filter((u) => u.role === "store_manager" || u.role === "region_manager"),
    [staff],
  );

  // Suggest next store code automatically when stores update
  useEffect(() => {
    if (!stores.length) return;
    const maxNum = stores.reduce((acc, s) => {
      const m = /^S(\d+)$/i.exec(s.store_code);
      return m ? Math.max(acc, Number(m[1])) : acc;
    }, stores.length);
    setStoreCode(`S${String(maxNum + 1).padStart(3, "0")}`);
  }, [stores]);

  // Keep transfer defaults synchronized with regionManagers
  useEffect(() => {
    if (!regionManagers.length) return;
    if (!fromManagerId || !regionManagers.some((m) => m.user_id === fromManagerId)) {
      const withStores = regionManagers.find((m) => m.managed_store_codes.length > 0) ?? regionManagers[0];
      setFromManagerId(withStores.user_id);
      setTransferStoreCodes([]);
    }
    if (!toManagerId || toManagerId === fromManagerId || !regionManagers.some((m) => m.user_id === toManagerId)) {
      const alt = regionManagers.find((m) => m.user_id !== (fromManagerId || regionManagers[0].user_id));
      setToManagerId(alt ? alt.user_id : "");
    }
  }, [regionManagers, fromManagerId, toManagerId]);

  const fromManager = useMemo(
    () => regionManagers.find((m) => m.user_id === fromManagerId) ?? null,
    [regionManagers, fromManagerId],
  );

  const fromManagerStores = useMemo(
    () => stores.filter((s) => s.region_manager_user_id === fromManagerId),
    [stores, fromManagerId],
  );

  function applyCityPreset(preset: CityPreset) {
    setCity(preset.city);
    setRegionCode(preset.region_code);
    setRegionName(preset.region_name);
    setLatitude(preset.latitude.toFixed(4));
    setLongitude(preset.longitude.toFixed(4));
    setAddress(preset.sample_address);
    if (!storeName.trim()) {
      setStoreName(`${preset.city}旗舰店`);
    }
  }

  async function submitCreateStore(e: React.FormEvent) {
    e.preventDefault();
    const latNum = Number(latitude);
    const lngNum = Number(longitude);
    if (!storeCode.trim() || !storeName.trim() || !city.trim() || !address.trim()) {
      notify("请完整填写门店编码、名称、城市与地址");
      return;
    }
    if (!Number.isFinite(latNum) || !Number.isFinite(lngNum)) {
      notify("请输入有效的经纬度数值");
      return;
    }
    setSubmitting(true);
    try {
      const created = await api<OrgStoreItem>("/org/stores", {
        store_code: storeCode.trim().toUpperCase(),
        store_name: storeName.trim(),
        region_code: regionCode.trim().toUpperCase(),
        region_name: regionName.trim(),
        city: city.trim(),
        address: address.trim(),
        latitude: latNum,
        longitude: lngNum,
        manager_user_id: initManagerId || null,
        region_manager_user_id: initRegionManagerId || null,
      });
      notify(`扩店成功：${created.store_name}（${created.store_code}）已初始化安全库存并同步全国地图`);
      setStoreName("");
      setInitManagerId("");
      setActiveTab("stores");
      await loadOverview();
    } catch (err) {
      notify((err as Error).message);
    } finally {
      setSubmitting(false);
    }
  }

  function openHandoverModal(store: OrgStoreItem) {
    setHandoverStore(store);
    const preferred =
      unassignedStaff[0]?.user_id ??
      assignableManagerCandidates.find((u) => u.user_id !== store.manager_user_id)?.user_id ??
      "";
    setHandoverManagerId(preferred);
    setHandoverNote("");
  }

  async function submitHandover(e: React.FormEvent) {
    e.preventDefault();
    if (!handoverStore || !handoverManagerId) return;
    setSubmitting(true);
    try {
      const updated = await api<OrgStoreItem>(`/org/stores/${handoverStore.store_code}/assign-manager`, {
        manager_user_id: handoverManagerId,
        note: handoverNote.trim() || null,
      });
      notify(`门店 ${updated.store_name} 已移交至店长 ${updated.manager_name ?? handoverManagerId}`);
      setHandoverStore(null);
      await loadOverview();
    } catch (err) {
      notify((err as Error).message);
    } finally {
      setSubmitting(false);
    }
  }

  function openPromoteModal(user: OrgStaffItem) {
    setPromoteUser(user);
    setPromoteRole(user.role === "region_manager" ? "store_manager" : "region_manager");
    setPromoteRegionCode(user.region_code && user.region_code !== "ALL" ? user.region_code : regions[0]?.region_code ?? "EAST");
    setPromoteStoreCodes([]);
  }

  async function submitPromote(e: React.FormEvent) {
    e.preventDefault();
    if (!promoteUser) return;
    setSubmitting(true);
    try {
      const updated = await api<OrgStaffItem>(`/org/staff/${promoteUser.user_id}/promote`, {
        target_role: promoteRole,
        region_code: promoteRegionCode,
        assign_store_codes: promoteStoreCodes.length ? promoteStoreCodes : null,
      });
      notify(`已完成职级调整：${updated.display_name} 当前为 ${ROLE_LABEL[updated.role] ?? updated.role}`);
      setPromoteUser(null);
      await loadOverview();
    } catch (err) {
      notify((err as Error).message);
    } finally {
      setSubmitting(false);
    }
  }

  async function submitTransferStores(e: React.FormEvent) {
    e.preventDefault();
    if (!fromManagerId || !toManagerId) {
      notify("请选择转出区域经理与接收区域经理");
      return;
    }
    if (fromManagerId === toManagerId) {
      notify("转出经理与接收经理不能为同一人");
      return;
    }
    if (!transferStoreCodes.length) {
      notify("请至少勾选一家需要划转的门店");
      return;
    }
    setSubmitting(true);
    try {
      const res = await api<{ count: number; transferred_store_codes: string[] }>("/org/managers/transfer-stores", {
        from_manager_user_id: fromManagerId,
        to_manager_user_id: toManagerId,
        store_codes: transferStoreCodes,
        note: transferNote.trim() || null,
      });
      notify(`成功划转 ${res.count} 家门店（${res.transferred_store_codes.join("、")}）`);
      setTransferStoreCodes([]);
      setTransferNote("");
      await loadOverview();
    } catch (err) {
      notify((err as Error).message);
    } finally {
      setSubmitting(false);
    }
  }

  function openEditStoreModal(store: OrgStoreItem) {
    setEditStore(store);
    setEditStoreName(store.store_name);
    setEditCity(store.city);
    setEditAddress(store.address);
    setEditRegionCode(store.region_code);
    setEditRegionName(store.region_name);
    setEditLatitude(String(store.latitude));
    setEditLongitude(String(store.longitude));
    setEditStatus(
      store.status === "paused" || store.status === "closed"
        ? store.status
        : "open",
    );
  }

  function applyEditCityPreset(preset: CityPreset) {
    setEditCity(preset.city);
    setEditRegionCode(preset.region_code);
    setEditRegionName(preset.region_name);
    setEditLatitude(String(preset.latitude));
    setEditLongitude(String(preset.longitude));
  }

  async function submitEditStore(e: React.FormEvent) {
    e.preventDefault();
    if (!editStore) return;
    const lat = Number(editLatitude);
    const lng = Number(editLongitude);
    if (!Number.isFinite(lat) || lat < -90 || lat > 90 || !Number.isFinite(lng) || lng < -180 || lng > 180) {
      notify("请输入有效的经纬度坐标（纬度 -90~90，经度 -180~180）");
      return;
    }
    setSubmitting(true);
    try {
      const updated = await api<OrgStoreItem>(`/org/stores/${editStore.store_code}/update`, {
        store_name: editStoreName.trim(),
        city: editCity.trim(),
        address: editAddress.trim(),
        region_code: editRegionCode.trim().toUpperCase(),
        region_name: editRegionName.trim(),
        latitude: lat,
        longitude: lng,
        status: editStatus,
      });
      notify(`已更新门店 ${updated.store_code}「${updated.store_name}」，全国地图点位已实时同步`);
      setEditStore(null);
      await loadOverview();
    } catch (err) {
      notify((err as Error).message);
    } finally {
      setSubmitting(false);
    }
  }

  function toggleCheckbox(list: string[], code: string, setter: (next: string[]) => void) {
    setter(list.includes(code) ? list.filter((c) => c !== code) : [...list, code]);
  }

  return (
    <div className="space-y-6">
      <div className="page-title row between wrap">
        <div>
          <div className="eyebrow">
            <span />
            HQ ORGANIZATION & EXPANSION
          </div>
          <h1>门店扩店与旗下员工组织管理</h1>
          <p>全国总部总监专属 · 实时完成新店开拓、店长移交、店长晋升与大区门店划转</p>
        </div>
        <div className="row wrap">
          <button
            className="liquid-glass-btn"
            disabled={busy}
            onClick={() => void loadOverview()}
          >
            <RefreshCw size={16} className={busy ? "spin" : ""} />
            刷新组织视图
          </button>
          <button
            className="liquid-metal-primary"
            onClick={() => setActiveTab("expand")}
          >
            <Plus size={16} />
            + 扩张新店
          </button>
        </div>
      </div>

      {/* Top KPI Summary Strip */}
      <div className="grid grid-cols-2 lg:grid-cols-4 gap-4">
        <div className="kpi glass-panel">
          <div className="row between">
            <span>全国门店数</span>
            <Building2 size={18} />
          </div>
          <strong className="font-mono">{stores.length}</strong>
          <small>覆盖 {regions.length} 个运营大区</small>
        </div>
        <div className="kpi glass-panel">
          <div className="row between">
            <span>在职店长数</span>
            <UserCheck size={18} />
          </div>
          <strong className="font-mono">{storeManagers.length}</strong>
          <small>负责单店日常运营与损耗管控</small>
        </div>
        <div className="kpi glass-panel">
          <div className="row between">
            <span>区域经理数</span>
            <Award size={18} />
          </div>
          <strong className="font-mono">{regionManagers.length}</strong>
          <small>管辖大区多店与补货审批</small>
        </div>
        <div className="kpi glass-panel">
          <div className="row between">
            <span>待分配人员数</span>
            <Users size={18} />
          </div>
          <strong className="font-mono">{unassignedStaff.length}</strong>
          <small>新注册见习店长 / 待岗候任</small>
        </div>
      </div>

      {/* Sub-navigation Tabs */}
      <div className="row between wrap">
        <div className="segmented" role="tablist" aria-label="组织管理功能区">
          <button
            role="tab"
            aria-selected={activeTab === "stores"}
            className={activeTab === "stores" ? "active" : ""}
            onClick={() => setActiveTab("stores")}
          >
            门店列表与店铺移交 ({stores.length})
          </button>
          <button
            role="tab"
            aria-selected={activeTab === "expand"}
            className={activeTab === "expand" ? "active" : ""}
            onClick={() => setActiveTab("expand")}
          >
            扩店录入面板
          </button>
          <button
            role="tab"
            aria-selected={activeTab === "staff"}
            className={activeTab === "staff" ? "active" : ""}
            onClick={() => setActiveTab("staff")}
          >
            员工晋升与职级调整 ({operationalStaff.length})
          </button>
          <button
            role="tab"
            aria-selected={activeTab === "transfer"}
            className={activeTab === "transfer" ? "active" : ""}
            onClick={() => setActiveTab("transfer")}
          >
            经理名下门店划转
          </button>
        </div>
        <Badge tone="neutral">零信任权限：仅 hq_director 可执行变更并记入审计日志</Badge>
      </div>

      {busy && !data && (
        <div className="loading glass-panel" role="status">
          正在加载全国门店与人事组织架构…
        </div>
      )}

      {error && !data && <Empty title="组织架构读取失败">{error}</Empty>}

      {/* Tab 1: Stores & Handover */}
      {activeTab === "stores" && (
        <section className="grid grid-cols-1 md:grid-cols-2 xl:grid-cols-3 gap-4">
          {stores.map((s) => (
            <article
              key={s.store_code}
              className="glass-panel rounded-2xl p-5 flex flex-col justify-between gap-4"
            >
              <div className="space-y-3">
                <div className="row between">
                  <div className="row">
                    <Badge tone="neutral">{s.store_code}</Badge>
                    <Badge tone={s.status === "open" ? "success" : "warning"}>
                      {s.status === "open" ? "营业中" : s.status}
                    </Badge>
                  </div>
                  <Badge tone="warning">{s.region_name}</Badge>
                </div>

                <div>
                  <h3 className="text-base font-semibold">{s.store_name}</h3>
                  <p className="text-xs text-[var(--muted)] mt-1 flex items-center gap-1.5">
                    <MapPin size={13} />
                    <span>
                      {s.city} · {s.address}
                    </span>
                  </p>
                  <small className="font-mono block mt-1">
                    坐标 {s.latitude.toFixed(4)}, {s.longitude.toFixed(4)}
                  </small>
                </div>

                <div className="grid grid-cols-2 gap-2 pt-3 border-t border-[var(--border)] text-xs">
                  <div>
                    <small className="block">现任店长</small>
                    <strong className={s.manager_name ? "" : "text-[var(--warning)]"}>
                      {s.manager_name ?? "暂空缺 · 待移交"}
                    </strong>
                  </div>
                  <div>
                    <small className="block">所属区域经理</small>
                    <strong className={s.region_manager_name ? "" : "text-[var(--muted)]"}>
                      {s.region_manager_name ?? "未归属"}
                    </strong>
                  </div>
                </div>
              </div>

              <div className="row between pt-2 border-t border-[var(--border)]">
                <small>{s.region_code} 大区</small>
                <div className="row" style={{ gap: 8 }}>
                  <button
                    className="liquid-glass-btn text-xs py-2 px-3"
                    onClick={() => openEditStoreModal(s)}
                  >
                    <Pencil size={13} />
                    编辑门店
                  </button>
                  <button
                    className="liquid-glass-btn text-xs py-2 px-3"
                    onClick={() => openHandoverModal(s)}
                  >
                    <StoreIcon size={14} />
                    移交店长
                  </button>
                </div>
              </div>
            </article>
          ))}
        </section>
      )}

      {/* Tab 2: Store Expansion Form */}
      {activeTab === "expand" && (
        <section className="glass-panel rounded-2xl p-6 space-y-5">
          <div className="row between wrap">
            <div>
              <h2 className="flex items-center gap-2">
                <Building2 size={19} />
                开拓全国新门店
              </h2>
              <small>提交后自动建区、初始化 16 项核心食材安全库存并刷新地图与经营缓存</small>
            </div>
            <div className="row wrap">
              <small>城市坐标快捷预设：</small>
              {CITY_PRESETS.map((preset) => (
                <button
                  key={preset.city}
                  type="button"
                  className={`liquid-glass-btn text-xs py-1.5 px-3 ${
                    city === preset.city ? "border-[var(--primary)] text-[var(--primary)]" : ""
                  }`}
                  onClick={() => applyCityPreset(preset)}
                >
                  {preset.city}
                </button>
              ))}
            </div>
          </div>

          <form onSubmit={submitCreateStore} className="grid grid-cols-1 md:grid-cols-3 gap-4">
            <label>
              门店编码 (唯一)
              <input
                value={storeCode}
                onChange={(e) => setStoreCode(e.target.value.toUpperCase())}
                placeholder="例如 S006"
                required
              />
            </label>
            <label>
              门店名称
              <input
                value={storeName}
                onChange={(e) => setStoreName(e.target.value)}
                placeholder="例如 深圳南山万象城店"
                required
              />
            </label>
            <label>
              所在城市
              <input
                value={city}
                onChange={(e) => setCity(e.target.value)}
                placeholder="例如 深圳"
                required
              />
            </label>

            <label>
              大区编码
              <input
                value={regionCode}
                onChange={(e) => setRegionCode(e.target.value.toUpperCase())}
                placeholder="例如 SOUTH"
                required
              />
            </label>
            <label>
              大区名称 (不存在时自动创建)
              <input
                value={regionName}
                onChange={(e) => setRegionName(e.target.value)}
                placeholder="例如 华南大区"
                required
              />
            </label>
            <label>
              详细地址
              <input
                value={address}
                onChange={(e) => setAddress(e.target.value)}
                placeholder="门店商圈街道地址"
                required
              />
            </label>

            <label>
              纬度 (Latitude)
              <input
                type="number"
                step="0.0001"
                value={latitude}
                onChange={(e) => setLatitude(e.target.value)}
                required
              />
            </label>
            <label>
              经度 (Longitude)
              <input
                type="number"
                step="0.0001"
                value={longitude}
                onChange={(e) => setLongitude(e.target.value)}
                required
              />
            </label>
            <label>
              指派初始店长（可选）
              <select value={initManagerId} onChange={(e) => setInitManagerId(e.target.value)}>
                <option value="">暂不指定（后续移交）</option>
                {assignableManagerCandidates.map((u) => (
                  <option key={u.user_id} value={u.user_id}>
                    {u.display_name}（{u.store_code === "UNASSIGNED" ? "待分配" : u.store_code}）
                  </option>
                ))}
              </select>
            </label>

            <label>
              归属区域经理（可选）
              <select value={initRegionManagerId} onChange={(e) => setInitRegionManagerId(e.target.value)}>
                <option value="">暂不归属区域经理</option>
                {regionManagers.map((m) => (
                  <option key={m.user_id} value={m.user_id}>
                    {m.display_name}（{m.region_code} · 管辖 {m.managed_store_codes.length} 店）
                  </option>
                ))}
              </select>
            </label>

            <div className="md:col-span-2 flex items-end justify-end gap-3">
              <button
                type="submit"
                className="liquid-metal-primary"
                disabled={submitting}
              >
                <CheckCircle2 size={16} />
                {submitting ? "正在开店并初始化库存…" : "确认扩店并同步全国地图"}
              </button>
            </div>
          </form>
        </section>
      )}

      {/* Tab 3: Staff Promotion & Role Adjustment */}
      {activeTab === "staff" && (
        <section className="glass-panel rounded-2xl p-6 space-y-4">
          <div className="row between wrap">
            <div>
              <h2 className="flex items-center gap-2">
                <UserCog size={19} />
                员工晋升与职级调整
              </h2>
              <small>支持将表现优异的门店店长提拔为区域运营经理，并顺带勾选划拨管辖门店</small>
            </div>
          </div>

          <div className="overflow-x-auto">
            <table>
              <thead>
                <tr>
                  <th>工号</th>
                  <th>姓名 / 账号</th>
                  <th>当前职级</th>
                  <th>头衔</th>
                  <th>所属大区</th>
                  <th>管辖门店</th>
                  <th>状态</th>
                  <th>操作</th>
                </tr>
              </thead>
              <tbody>
                {operationalStaff.map((u) => (
                  <tr key={u.user_id}>
                    <td className="font-mono">{u.user_id}</td>
                    <td>
                      <strong>{u.display_name}</strong>
                      <small className="block font-mono">
                        {u.username}
                        {u.phone ? ` · ${u.phone}` : ""}
                      </small>
                    </td>
                    <td>
                      <Badge tone={u.role === "region_manager" ? "warning" : "neutral"}>
                        {ROLE_LABEL[u.role] ?? u.role}
                      </Badge>
                    </td>
                    <td>{u.title}</td>
                    <td className="font-mono">{u.region_code}</td>
                    <td>
                      {u.managed_store_codes.length ? (
                        <div className="row wrap">
                          {u.managed_store_codes.map((code) => (
                            <Badge key={code} tone="success">
                              {code}
                            </Badge>
                          ))}
                        </div>
                      ) : (
                        <small>{u.store_code === "UNASSIGNED" ? "待分配门店" : "暂无绑定门店"}</small>
                      )}
                    </td>
                    <td>
                      <Badge tone={u.is_active ? "success" : "danger"}>
                        {u.is_active ? "在职" : "已停用"}
                      </Badge>
                    </td>
                    <td>
                      <button
                        className={u.role === "store_manager" ? "liquid-metal-amber text-xs py-1.5 px-3" : "liquid-glass-btn text-xs py-1.5 px-3"}
                        disabled={!u.is_active}
                        onClick={() => openPromoteModal(u)}
                      >
                        <Award size={14} />
                        {u.role === "store_manager" ? "提拔为区域经理" : "调整职级 / 划拨"}
                      </button>
                    </td>
                  </tr>
                ))}
              </tbody>
            </table>
          </div>
        </section>
      )}

      {/* Tab 4: Transfer Stores Between Region Managers */}
      {activeTab === "transfer" && (
        <section className="glass-panel rounded-2xl p-6 space-y-5">
          <div>
            <h2 className="flex items-center gap-2">
              <ArrowRightLeft size={19} />
              区域经理名下门店划转
            </h2>
            <small>选择转出区域经理后自动列出其名下全部管辖门店，支持勾选部分或全部门店原子转移至新经理</small>
          </div>

          {regionManagers.length < 2 ? (
            <Empty title="至少需要 2 位在职区域经理">
              请先在「员工晋升与职级调整」中提拔一位店长为区域经理，再执行门店跨经理划转。
            </Empty>
          ) : (
            <form onSubmit={submitTransferStores} className="grid grid-cols-1 lg:grid-cols-2 gap-6">
              {/* Left: Source manager & store checkboxes */}
              <div className="rounded-xl border border-[var(--border)] bg-[var(--surface-low)] p-4 space-y-4">
                <label>
                  1. 选择转出区域经理
                  <select
                    value={fromManagerId}
                    onChange={(e) => {
                      const nextFrom = e.target.value;
                      setFromManagerId(nextFrom);
                      setTransferStoreCodes([]);
                      if (toManagerId === nextFrom) {
                        const alt = regionManagers.find((m) => m.user_id !== nextFrom);
                        setToManagerId(alt?.user_id ?? "");
                      }
                    }}
                  >
                    {regionManagers.map((m) => (
                      <option key={m.user_id} value={m.user_id}>
                        {m.display_name}（{m.region_code} · 名下 {m.managed_store_codes.length} 家门店）
                      </option>
                    ))}
                  </select>
                </label>

                <div className="row between">
                  <small>
                    {fromManager?.display_name ?? "当前经理"} 名下门店（{fromManagerStores.length} 家）
                  </small>
                  <div className="row">
                    <button
                      type="button"
                      className="liquid-glass-btn text-xs py-1 px-2.5"
                      onClick={() => setTransferStoreCodes(fromManagerStores.map((s) => s.store_code))}
                    >
                      全选
                    </button>
                    <button
                      type="button"
                      className="liquid-glass-btn text-xs py-1 px-2.5"
                      onClick={() => setTransferStoreCodes([])}
                    >
                      清空
                    </button>
                  </div>
                </div>

                {fromManagerStores.length === 0 ? (
                  <p className="text-xs text-[var(--muted)] py-4">该区域经理名下暂无管辖门店。</p>
                ) : (
                  <div className="space-y-2 max-h-64 overflow-y-auto">
                    {fromManagerStores.map((st) => {
                      const checked = transferStoreCodes.includes(st.store_code);
                      return (
                        <label
                          key={st.store_code}
                          className={`flex-row items-center justify-between p-3 rounded-xl border cursor-pointer ${
                            checked
                              ? "border-[var(--primary)] bg-[var(--surface)]"
                              : "border-[var(--border)] bg-[var(--surface)]/70"
                          }`}
                        >
                          <span className="flex items-center gap-2.5">
                            <input
                              type="checkbox"
                              checked={checked}
                              onChange={() =>
                                toggleCheckbox(transferStoreCodes, st.store_code, setTransferStoreCodes)
                              }
                            />
                            <span>
                              <strong className="text-sm">{st.store_name}</strong>
                              <small className="block">
                                {st.store_code} · {st.city} · 店长：{st.manager_name ?? "空缺"}
                              </small>
                            </span>
                          </span>
                          <Badge tone="neutral">{st.region_name}</Badge>
                        </label>
                      );
                    })}
                  </div>
                )}
              </div>

              {/* Right: Target manager & confirm */}
              <div className="rounded-xl border border-[var(--border)] bg-[var(--surface-low)] p-4 flex flex-col justify-between gap-4">
                <div className="space-y-4">
                  <label>
                    2. 选择接收新区域经理
                    <select value={toManagerId} onChange={(e) => setToManagerId(e.target.value)}>
                      {regionManagers
                        .filter((m) => m.user_id !== fromManagerId)
                        .map((m) => (
                          <option key={m.user_id} value={m.user_id}>
                            {m.display_name}（{m.region_code} · 当前管辖 {m.managed_store_codes.length} 家）
                          </option>
                        ))}
                    </select>
                  </label>

                  <label>
                    3. 划转说明 / 审批备注（可选）
                    <textarea
                      rows={3}
                      value={transferNote}
                      onChange={(e) => setTransferNote(e.target.value)}
                      placeholder="例如：华东大区管理半径拆分，将杭州与南京门店划归新任区域经理"
                    />
                  </label>

                  <div className="rounded-xl border border-[var(--border)] bg-[var(--surface)] p-3 text-xs space-y-1">
                    <div className="row between">
                      <span>已选择划转门店</span>
                      <strong className="font-mono">{transferStoreCodes.length} 家</strong>
                    </div>
                    <p className="text-[var(--muted)]">
                      {transferStoreCodes.length
                        ? `将转移：${transferStoreCodes.join("、")}（若新经理所属大区不同将同步更新大区归属并失效缓存）`
                        : "请在左侧勾选需要去除并转移的门店"}
                    </p>
                  </div>
                </div>

                <button
                  type="submit"
                  className="liquid-metal-primary w-full"
                  disabled={submitting || transferStoreCodes.length === 0 || !toManagerId}
                >
                  <ArrowRightLeft size={16} />
                  {submitting ? "正在执行原子划转…" : "确认去除并划转至新经理"}
                </button>
              </div>
            </form>
          )}
        </section>
      )}

      {/* Recent Organization Audit Stream */}
      <section className="glass-panel rounded-2xl p-6 space-y-3">
        <div className="row between">
          <h2 className="flex items-center gap-2">
            <ClipboardList size={18} />
            组织架构变更审计流（最近 20 条）
          </h2>
          <small>所有扩店、移交、晋升与划转操作均永久留痕</small>
        </div>
        {audits.length === 0 ? (
          <p className="text-xs text-[var(--muted)]">暂无组织架构变更记录。</p>
        ) : (
          <div className="space-y-2 max-h-72 overflow-y-auto">
            {audits.map((log) => (
              <div
                key={log.id}
                className="flex flex-wrap items-center justify-between gap-2 rounded-xl border border-[var(--border)] bg-[var(--surface-low)] px-4 py-2.5 text-xs"
              >
                <div className="flex items-center gap-2.5 flex-wrap">
                  <Badge tone="warning">{AUDIT_LABEL[log.action] ?? log.action}</Badge>
                  <span className="font-medium">{log.summary}</span>
                </div>
                <div className="flex items-center gap-3 text-[var(--muted)] font-mono">
                  <span>{log.actor_name}</span>
                  <span>{new Date(log.created_at).toLocaleString("zh-CN")}</span>
                </div>
              </div>
            ))}
          </div>
        )}
      </section>

      {/* Handover Store Manager Modal */}
      {handoverStore && (
        <Modal title={`店铺移交 · ${handoverStore.store_name}`} onClose={() => setHandoverStore(null)}>
          <form onSubmit={submitHandover} className="space-y-4">
            <div className="rounded-xl border border-[var(--border)] bg-[var(--surface-low)] p-3 text-xs space-y-1">
              <div>
                门店编码：<strong className="font-mono">{handoverStore.store_code}</strong> · {handoverStore.region_name}
              </div>
              <div>
                当前店长：<strong>{handoverStore.manager_name ?? "空缺"}</strong>
              </div>
            </div>
            <label>
              选择接任店长（含待分配见习店长）
              <select
                value={handoverManagerId}
                onChange={(e) => setHandoverManagerId(e.target.value)}
                required
              >
                <option value="">请选择员工</option>
                {assignableManagerCandidates.map((u) => (
                  <option key={u.user_id} value={u.user_id}>
                    {u.display_name}（{u.user_id} · {u.store_code === "UNASSIGNED" ? "待分配见习店长" : u.title}）
                  </option>
                ))}
              </select>
            </label>
            <label>
              移交说明（可选）
              <input
                value={handoverNote}
                onChange={(e) => setHandoverNote(e.target.value)}
                placeholder="例如：门店轮岗移交 / 见习店长转正上岗"
              />
            </label>
            <div className="row justify-end">
              <button
                type="button"
                className="liquid-glass-btn"
                onClick={() => setHandoverStore(null)}
              >
                取消
              </button>
              <button
                type="submit"
                className="liquid-metal-primary"
                disabled={submitting || !handoverManagerId}
              >
                {submitting ? "正在移交…" : "确认移交店铺"}
              </button>
            </div>
          </form>
        </Modal>
      )}

      {/* Edit Store Modal */}
      {editStore && (
        <Modal title={`编辑门店 · ${editStore.store_code}`} onClose={() => setEditStore(null)}>
          <form onSubmit={submitEditStore} className="space-y-4">
            <div className="row wrap" style={{ gap: 6 }}>
              <small style={{ color: "var(--muted)" }}>快速套用城市坐标：</small>
              {CITY_PRESETS.map((preset) => (
                <button
                  key={preset.city}
                  type="button"
                  className="liquid-glass-btn text-xs py-1 px-2.5"
                  onClick={() => applyEditCityPreset(preset)}
                >
                  {preset.city}
                </button>
              ))}
            </div>

            <div className="grid grid-cols-1 md:grid-cols-2 gap-3">
              <label>
                门店名称
                <input
                  value={editStoreName}
                  onChange={(e) => setEditStoreName(e.target.value)}
                  required
                />
              </label>
              <label>
                营业状态
                <select
                  value={editStatus}
                  onChange={(e) => setEditStatus(e.target.value as "open" | "paused" | "closed")}
                >
                  <option value="open">营业中 (open)</option>
                  <option value="paused">暂停营业 (paused)</option>
                  <option value="closed">已闭店 (closed)</option>
                </select>
              </label>
              <label>
                所在城市
                <input
                  value={editCity}
                  onChange={(e) => setEditCity(e.target.value)}
                  required
                />
              </label>
              <label>
                详细地址
                <input
                  value={editAddress}
                  onChange={(e) => setEditAddress(e.target.value)}
                  required
                />
              </label>
              <label>
                大区编码
                <input
                  value={editRegionCode}
                  onChange={(e) => setEditRegionCode(e.target.value)}
                  required
                />
              </label>
              <label>
                大区名称
                <input
                  value={editRegionName}
                  onChange={(e) => setEditRegionName(e.target.value)}
                  required
                />
              </label>
              <label>
                纬度 (Latitude)
                <input
                  type="number"
                  step="0.0001"
                  value={editLatitude}
                  onChange={(e) => setEditLatitude(e.target.value)}
                  required
                />
              </label>
              <label>
                经度 (Longitude)
                <input
                  type="number"
                  step="0.0001"
                  value={editLongitude}
                  onChange={(e) => setEditLongitude(e.target.value)}
                  required
                />
              </label>
            </div>

            <div className="row justify-end">
              <button
                type="button"
                className="liquid-glass-btn"
                onClick={() => setEditStore(null)}
              >
                取消
              </button>
              <button
                type="submit"
                className="liquid-metal-primary"
                disabled={submitting}
              >
                {submitting ? "正在保存…" : "保存门店信息"}
              </button>
            </div>
          </form>
        </Modal>
      )}

      {/* Promote Staff Modal */}
      {promoteUser && (
        <Modal title={`职级调整 · ${promoteUser.display_name}`} onClose={() => setPromoteUser(null)}>
          <form onSubmit={submitPromote} className="space-y-4">
            <div className="rounded-xl border border-[var(--border)] bg-[var(--surface-low)] p-3 text-xs">
              当前岗位：<strong>{promoteUser.title}</strong>（{ROLE_LABEL[promoteUser.role] ?? promoteUser.role}）
            </div>

            <label>
              目标职级
              <select
                value={promoteRole}
                onChange={(e) => setPromoteRole(e.target.value as "region_manager" | "store_manager")}
              >
                <option value="region_manager">区域运营经理 (region_manager)</option>
                <option value="store_manager">门店店长 (store_manager)</option>
              </select>
            </label>

            <label>
              所属大区
              <select
                value={promoteRegionCode}
                onChange={(e) => setPromoteRegionCode(e.target.value)}
              >
                {regions.map((r) => (
                  <option key={r.region_code} value={r.region_code}>
                    {r.region_name} ({r.region_code})
                  </option>
                ))}
              </select>
            </label>

            {promoteRole === "region_manager" && (
              <div className="space-y-2">
                <small className="block font-medium">顺带划拨管辖门店（可选，多选）</small>
                <div className="grid grid-cols-2 gap-2 max-h-48 overflow-y-auto">
                  {stores.map((st) => {
                    const checked = promoteStoreCodes.includes(st.store_code);
                    return (
                      <label
                        key={st.store_code}
                        className="flex-row items-center gap-2 rounded-lg border border-[var(--border)] p-2 text-xs cursor-pointer"
                      >
                        <input
                          type="checkbox"
                          checked={checked}
                          onChange={() =>
                            toggleCheckbox(promoteStoreCodes, st.store_code, setPromoteStoreCodes)
                          }
                        />
                        <span>
                          <strong>{st.store_code}</strong> {st.store_name}
                        </span>
                      </label>
                    );
                  })}
                </div>
              </div>
            )}

            <div className="row justify-end">
              <button
                type="button"
                className="liquid-glass-btn"
                onClick={() => setPromoteUser(null)}
              >
                取消
              </button>
              <button
                type="submit"
                className="liquid-metal-amber"
                disabled={submitting}
              >
                {submitting ? "正在提交…" : "确认调整职级"}
              </button>
            </div>
          </form>
        </Modal>
      )}
    </div>
  );
}

export default OrgAdminView;
