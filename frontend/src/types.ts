import type { EChartsOption } from "echarts";
export type Role =
  | "store_manager"
  | "region_manager"
  | "hq_director"
  | "system_admin";
export interface User {
  user_id: string;
  username?: string;
  phone?: string | null;
  display_name: string;
  title: string;
  role: Role;
  store_code?: string;
  store_name?: string;
  region_code?: string;
  region_name?: string;
}
export interface Me {
  user: User;
  mcp_capabilities: {
    injected_context: Record<string, string>;
    visible_tools: { name: string; description: string; category: string }[];
    blocked_tools: { name: string; reason: string }[];
    resources: string[];
  };
}
export interface Session {
  session_id: string;
  title: string;
  updated_at: string;
  has_pending_interrupt: boolean;
}
export interface Trace {
  call_id: string;
  tool: string;
  args?: Record<string, unknown>;
  injected_context?: Record<string, string>;
  rows?: number;
  cached?: boolean;
  duration_ms?: number;
  summary?: string;
}
export interface ChartData {
  chart_id: string;
  title: string;
  subtitle?: string;
  echarts_option: EChartsOption;
}
export interface Interrupt {
  interrupt_id: string;
  session_id: string;
  title: string;
  draft: {
    source_store_name: string;
    target_store_name: string;
    ingredient_name: string;
    quantity: number;
    unit: string;
    reason: string;
    estimated_distance_km: number;
    source_available_qty: number;
  };
}
export interface Message {
  id: string;
  role: "user" | "assistant";
  content: string;
  tool_traces?: Trace[];
  charts?: ChartData[];
  interrupt?: Interrupt | null;
}
export interface AvailableStore {
  store_code: string;
  store_name: string;
  region_name: string;
}
export type ChartType =
  | "revenue_trend"
  | "top_dishes"
  | "member_tiers"
  | "store_comparison";
export type DatePreset =
  | "today"
  | "7d"
  | "30d"
  | "single_date"
  | "custom_range";
export interface Overview {
  scope: {
    role?: Role;
    label: string;
    store_codes?: string[];
    selected_store_code?: string | null;
  };
  available_stores?: AvailableStore[];
  cache_meta: { cached: boolean; source: string; updated_at: string };
  kpis: {
    today_revenue: number;
    revenue_mom_pct: number;
    today_orders: number;
    avg_ticket: number;
    avg_loss_rate_pct: number;
    alert_count: number;
    member_revenue_share_pct: number;
  };
  revenue_trend: {
    date: string;
    revenue: number;
    orders: number;
    avg_ticket: number;
  }[];
  top_dishes: {
    dish_code?: string;
    dish_name: string;
    category?: string;
    sales_qty: number;
    revenue?: number;
  }[];
  member_tiers: { tier: string; count: number; revenue?: number }[];
  store_comparison: {
    store_code?: string;
    store_name: string;
    region_name?: string;
    revenue: number;
    orders?: number;
    loss_rate_pct?: number;
  }[];
}
export interface DeltaMetric {
  primary: number;
  compare: number;
  delta: number;
  delta_pct: number | null;
}
export interface ChartPeriodData {
  label: string;
  date_from: string;
  date_to: string;
  summary: Record<string, number>;
  rows: Record<string, string | number>[];
}
export interface ChartDetailResponse {
  chart_type: ChartType;
  scope: {
    role: Role;
    label: string;
    store_codes: string[];
    selected_store_code: string | null;
  };
  primary_period: ChartPeriodData;
  compare_period: ChartPeriodData | null;
  comparison_deltas: Record<string, DeltaMetric> | null;
}
export interface StoreCompareCard {
  store_code: string;
  store_name: string;
  region_name: string;
  revenue: number;
  orders: number;
  avg_ticket: number;
  loss_rate_pct: number;
  member_revenue_share_pct: number;
  alert_count: number;
  top_dish_name: string;
  top_dish_qty: number;
}
export interface HeadToHeadMetric {
  key: string;
  label: string;
  unit: string;
  a_val: number;
  b_val: number;
  delta: number;
  delta_pct: number | null;
  winner: string;
}
export interface StoreCompareResponse {
  period: { date_from: string; date_to: string; label: string };
  stores: StoreCompareCard[];
  daily_series: {
    dates: string[];
    series: {
      store_code: string;
      store_name: string;
      revenues: number[];
      orders: number[];
    }[];
  };
  dish_matrix: {
    dish_name: string;
    by_store: Record<string, number>;
  }[];
  head_to_head: {
    store_a: { store_code: string; store_name: string };
    store_b: { store_code: string; store_name: string };
    metrics: HeadToHeadMetric[];
    revenue_leader: string;
    revenue_gap: number;
  } | null;
}
export interface LossAlert {
  alert_id: string;
  store_name: string;
  ingredient_name: string;
  current_stock_kg: number;
  safety_stock_kg: number;
  actual_loss_rate_pct: number;
  baseline_loss_rate_pct: number;
  primary_cause: string;
  recommended_prompt: string;
  severity: string;
}
export interface Replenishment {
  id: number;
  request_no: string;
  source_store_name: string;
  target_store_name: string;
  ingredient_name: string;
  quantity: number;
  unit: string;
  reason: string;
  status: "pending" | "approved" | "rejected";
  created_by: string;
  approval_comment?: string;
}
export interface Dish {
  dish_code: string;
  dish_name: string;
  category: string;
  price: number;
  description: string;
  badge?: string;
  today_sales_qty: number;
  in_stock: boolean;
}
export interface Menu {
  store: {
    store_code: string;
    store_name: string;
    table_no: string;
    distance_text: string;
  };
  stores: { store_code: string; store_name: string }[];
  categories: string[];
  dishes: Dish[];
}
export interface Member {
  member_code: string;
  name: string;
  tier: string;
  points: number;
  balance: number;
  coupons_count: number;
  ai_recommendation?: string;
}
export interface Order {
  order_no: string;
  store_code: string;
  store_name: string;
  gross_amount: number;
  discount_amount: number;
  paid_amount: number;
  points_earned: number;
  updated_member: Member;
  inventory_deductions: {
    ingredient_code: string;
    ingredient_name: string;
    deducted_kg: number;
    remaining_kg: number;
  }[];
  cache_invalidated: boolean;
}
export interface OrgStoreItem {
  store_code: string;
  store_name: string;
  region_code: string;
  region_name: string;
  city: string;
  address: string;
  latitude: number;
  longitude: number;
  status: string;
  manager_user_id: string | null;
  manager_name: string | null;
  region_manager_user_id: string | null;
  region_manager_name: string | null;
}
export interface OrgStaffItem {
  user_id: string;
  username: string;
  phone: string | null;
  display_name: string;
  title: string;
  role: Role;
  store_code: string;
  region_code: string;
  is_active: boolean;
  managed_store_codes: string[];
}
export interface AuditLogItem {
  id: number;
  actor_user_id: string;
  actor_name: string;
  actor_role: string;
  action: string;
  target_type: string;
  target_id: string;
  summary: string;
  detail_json: Record<string, unknown> | null;
  created_at: string;
}
export interface SystemHealthSnapshot {
  checked_at: string;
  overall_status: "healthy" | "degraded";
  services: {
    name: string;
    key: string;
    status: "up" | "degraded" | "down";
    latency_ms: number | null;
    detail: string;
  }[];
  metrics: {
    total_stores: number;
    open_stores: number;
    total_users: number;
    active_users: number;
    total_orders: number;
    pending_replenishments: number;
    redis_cached_keys: number;
  };
  integrations: {
    llm_primary_model: string;
    llm_fallback_configured: boolean;
    dingtalk_configured: boolean;
    feishu_configured: boolean;
    sms_provider: string;
  };
}
export interface StoreMapPoint {
  store_code: string;
  store_name: string;
  region_code: string;
  region_name: string;
  city: string;
  address: string;
  latitude: number;
  longitude: number;
  status: string;
  manager_name: string | null;
  region_manager_name: string | null;
  health_level: "healthy" | "warning" | "critical";
  health_label: string;
  health_color: string;
  period_revenue: number;
  today_revenue: number;
  period_orders: number;
  avg_ticket: number;
  loss_rate_pct: number;
  alert_count: number;
  top_dish_name: string;
}
export interface StoreMapResponse {
  period: { days: number; date_from: string; date_to: string };
  summary: {
    total_stores: number;
    healthy_count: number;
    warning_count: number;
    critical_count: number;
    total_revenue: number;
    avg_loss_rate_pct: number;
  };
  points: StoreMapPoint[];
}
