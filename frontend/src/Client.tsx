import { useEffect, useRef, useState } from "react";
import {
  ShoppingBag,
  Plus,
  Minus,
  Sparkles,
  ArrowRight,
  CheckCircle2,
  Database,
  ScanLine,
  UtensilsCrossed,
  Crown,
  Radio,
  MapPin,
} from "lucide-react";
import { api } from "./api";
import { Badge, Empty, money, number } from "./components";
import type { Menu, Member, Order } from "./types";
const dishPhoto = (name: string) =>
  name.includes("肥牛锅")
    ? "/dish-1.jpg"
    : name.includes("鸡块")
      ? "/dish-2.jpg"
      : name.includes("柚子")
        ? "/dish-3.jpg"
        : null;

function resolveInitialStoreCode(code?: string): string {
  if (code && /^S\d+$/i.test(code.trim())) {
    return code.trim().toUpperCase();
  }
  return "S001";
}

export default function Client({
  notify,
  askAI,
  defaultStoreCode,
}: {
  notify: (s: string) => void;
  askAI: (s: string) => void;
  defaultStoreCode?: string;
}) {
  const [storeCode, setStoreCode] = useState(() =>
    resolveInitialStoreCode(defaultStoreCode),
  );
  const [menu, setMenu] = useState<Menu | null>(null);
  const [member, setMember] = useState<Member | null>(null);
  const [category, setCategory] = useState("");
  const [cart, setCart] = useState<Record<string, number>>({});
  const [order, setOrder] = useState<Order | null>(null);
  const [busy, setBusy] = useState(false);
  const busyRef = useRef(false);
  const [error, setError] = useState("");
  const [coupon, setCoupon] = useState(true);
  const [recommendation, setRecommendation] = useState("");
  const [revision, setRevision] = useState(0);

  useEffect(() => {
    const next = resolveInitialStoreCode(defaultStoreCode);
    setStoreCode(next);
    setCart({});
    setOrder(null);
  }, [defaultStoreCode]);

  useEffect(() => {
    const controller = new AbortController();
    setError("");
    Promise.all([
      api<Menu>(
        `/c-client/menu?store_code=${encodeURIComponent(storeCode)}`,
        undefined,
        controller.signal,
      ),
      api<Member>("/c-client/member/M001", undefined, controller.signal),
    ])
      .then(([m, u]) => {
        setMenu(m);
        setMember(u);
        setRecommendation(
          u.ai_recommendation ?? "为您精选门店招牌，享受新鲜好味。",
        );
      })
      .catch((e) => {
        if (e.name !== "AbortError") {
          setError(e.message);
          notify(e.message);
        }
      });
    return () => controller.abort();
  }, [storeCode, revision]);
  const count = Object.values(cart).reduce((a, b) => a + b, 0);
  const total = (menu?.dishes ?? []).reduce(
    (n, d) => n + d.price * (cart[d.dish_code] ?? 0),
    0,
  );
  const change = (id: string, delta: number) =>
    setCart((c) => ({ ...c, [id]: Math.max(0, (c[id] ?? 0) + delta) }));
  async function checkout() {
    if (busyRef.current) return;
    if (!count) {
      notify("请先选择心仪的菜品加入餐车。");
      return;
    }
    if (!menu) return;
    busyRef.current = true;
    setBusy(true);
    try {
      const result = await api<Order>("/c-client/orders", {
        store_code: menu.store.store_code,
        table_no: "A12",
        member_code: "M001",
        use_coupon: coupon,
        items: Object.entries(cart)
          .filter(([, q]) => q > 0)
          .map(([dish_code, quantity]) => ({ dish_code, quantity })),
      });
      setOrder(result);
      setMember(result.updated_member);
      setCart({});
      notify(`已在「${result.store_name}」下单成功！经营数据与库存已实时更新。`);
      api<Menu>(`/c-client/menu?store_code=${encodeURIComponent(storeCode)}`)
        .then(setMenu)
        .catch(() => {});
    } catch (e) {
      notify((e as Error).message);
    } finally {
      busyRef.current = false;
      setBusy(false);
    }
  }
  return (
    <>
      <div className="page-title row between wrap">
        <div>
          <div className="eyebrow">CONNECTED DINING EXPERIENCE</div>
          <h1>从一份好味，到一份实时洞察</h1>
          <p>体验 C 端下单，让订单、会员与门店经营数据即时相连。</p>
        </div>
        <div className="row wrap" style={{ gap: 10 }}>
          <label
            className="glass-panel row"
            style={{
              gap: 8,
              padding: "8px 14px",
              borderRadius: 12,
              fontSize: 13,
              fontWeight: 500,
              flexDirection: "row",
              alignItems: "center",
            }}
          >
            <MapPin size={15} style={{ color: "var(--primary)" }} />
            <span>当前模拟点餐门店</span>
            <select
              aria-label="选择模拟点餐门店"
              value={storeCode}
              disabled={busy}
              onChange={(e) => {
                setStoreCode(e.target.value);
                setCart({});
                setOrder(null);
              }}
              style={{
                minWidth: 190,
                padding: "5px 10px",
                borderRadius: 8,
                fontWeight: 600,
              }}
            >
              {(menu?.stores ?? [{ store_code: storeCode, store_name: menu?.store.store_name ?? storeCode }]).map(
                (st) => (
                  <option key={st.store_code} value={st.store_code}>
                    {st.store_code} · {st.store_name}
                  </option>
                ),
              )}
            </select>
          </label>
        </div>
      </div>
      {error && (
        <div className="permission-note row between">
          <span>{error}</span>
          <button
            className="liquid-glass-btn"
            onClick={() => setRevision((n) => n + 1)}
          >
            重试加载
          </button>
        </div>
      )}
      <div className="client-layout">
        <div className="phone-shell">
          <div className="phone-top">
            <span>9:41</span>
            <div className="phone-island" />
            <span>5G ▰</span>
          </div>
          <div className="phone-scroll culinary-glass-bg">
            <header className="store-header glass-panel">
              <img src="/logo.png" alt="餐饮智脑 AI" />
              <div>
                <strong>{menu?.store.store_name ?? "上海静安旗舰店"}</strong>
                <Badge>{menu?.store.table_no ?? "A12 桌"}</Badge>
                <small>{menu?.store.distance_text ?? "堂食扫码点餐"}</small>
              </div>
              <ScanLine size={22} />
            </header>
            <div className="phone-content">
              <section className="member-card liquid-metal-primary">
                <div className="row between">
                  <strong>
                    <Crown size={19} />
                    {member?.tier ?? "会员中心"} · {member?.name ?? "加载中"}
                  </strong>
                  <span>{member?.coupons_count ?? "—"} 张优惠券</span>
                </div>
                <div className="member-stats">
                  <div>
                    <small>可用积分</small>
                    <strong className="font-mono">
                      {member ? number(member.points) : "—"}
                    </strong>
                  </div>
                  <div>
                    <small>储值余额</small>
                    <strong className="font-mono">
                      {member ? money(member.balance) : "—"}
                    </strong>
                  </div>
                </div>
              </section>
              <section className="recommend glass-panel">
                <div className="row between">
                  <h3>
                    <Sparkles size={18} />
                    AI 智能点餐顾问
                  </h3>
                  <small>猜您喜欢</small>
                </div>
                <p>{recommendation}</p>
                <div className="row wrap">
                  <button
                    className="liquid-glass-btn chip"
                    onClick={() =>
                      setRecommendation(
                        "推荐双人微辣组合：鲜切肥牛锅搭配解腻气泡饮。您可以在下方选择菜品加入餐车。",
                      )
                    }
                  >
                    2人微辣推荐
                  </button>
                  <button
                    className="liquid-glass-btn chip"
                    onClick={() =>
                      setRecommendation(
                        "推荐低脂高蛋白搭配：鲜切肉类搭配时蔬，饮品选择少糖。请在分类中挑选心仪菜品。",
                      )
                    }
                  >
                    低卡轻食搭配
                  </button>
                </div>
              </section>
              <nav className="category-nav" aria-label="菜品分类">
                {["全部", ...(menu?.categories ?? [])].map((c) => (
                  <button
                    key={c}
                    className={
                      (category || "全部") === c
                        ? "liquid-metal-primary"
                        : "liquid-glass-btn"
                    }
                    aria-pressed={(category || "全部") === c}
                    onClick={() => setCategory(c === "全部" ? "" : c)}
                  >
                    {c}
                  </button>
                ))}
              </nav>
              <div className="dish-list">
                {!menu && !error && (
                  <div className="loading">正在加载新鲜好味…</div>
                )}
                {menu?.dishes
                  .filter((d) => !category || category === d.category)
                  .map((d) => (
                    <article className="dish glass-panel" key={d.dish_code}>
                      <div
                        className={`dish-art art-${menu.categories.indexOf(d.category) % 4}`}
                      >
                        {dishPhoto(d.dish_name) ? (
                          <img
                            src={dishPhoto(d.dish_name)!}
                            alt={d.dish_name}
                            loading="lazy"
                          />
                        ) : (
                          <>
                            <UtensilsCrossed size={32} />
                            <span>{d.category}</span>
                          </>
                        )}
                      </div>
                      <div className="dish-info">
                        <div className="row between">
                          <h3>{d.dish_name}</h3>
                          {d.badge && <Badge tone="warning">{d.badge}</Badge>}
                        </div>
                        <p>{d.description}</p>
                        <small>今日已售 {d.today_sales_qty} 份</small>
                        <div className="row between">
                          <strong className="price font-mono">
                            {money(d.price)}
                          </strong>
                          <div className="quantity-control">
                            {(cart[d.dish_code] ?? 0) > 0 && (
                              <>
                                <button
                                  className="icon-btn"
                                  disabled={busy}
                                  aria-label={`减少${d.dish_name}`}
                                  onClick={() => change(d.dish_code, -1)}
                                >
                                  <Minus size={14} />
                                </button>
                                <span>{cart[d.dish_code]}</span>
                              </>
                            )}
                            <button
                              disabled={!d.in_stock || busy}
                              className="liquid-metal-amber add-btn"
                              aria-label={`加入${d.dish_name}`}
                              onClick={() => change(d.dish_code, 1)}
                            >
                              {d.in_stock ? <Plus size={16} /> : "售罄"}
                            </button>
                          </div>
                        </div>
                      </div>
                    </article>
                  ))}
              </div>
            </div>
          </div>
          <footer className="cart-dock glass-panel">
            <div className="cart-bag">
              <ShoppingBag size={24} />
              <span aria-live="polite">{count}</span>
            </div>
            <div className="cart-total">
              <strong className="font-mono">{money(total)}</strong>
              <label>
                <input
                  type="checkbox"
                  checked={coupon}
                  disabled={busy}
                  onChange={(e) => setCoupon(e.target.checked)}
                />
                会员优惠券（如可用）
              </label>
            </div>
            <button
              className="liquid-metal-amber"
              onClick={checkout}
              disabled={busy || !menu}
            >
              {busy ? "提交中…" : "立即点餐"}
            </button>
          </footer>
        </div>
        <aside className="live-panel">
          <div className="row between">
            <div className="eyebrow">LIVE DATA SYNC</div>
            <Badge tone="success">
              <Radio size={12} />
              实时数据联动
            </Badge>
          </div>
          <h2>每次下单，都让经营更清晰。</h2>
          <p>
            订单进入门店，数据即刻进入工作台。
            <br />
            在这里查看本次点餐带来的真实变化。
          </p>
          <div className="sync-steps">
            <div>
              <ShoppingBag />
              <span>
                顾客提交订单<small>订单与菜品销量即时写入</small>
              </span>
            </div>
            <div>
              <Database />
              <span>
                业务数据同步<small>BOM 食材扣减 · 会员资产更新</small>
              </span>
            </div>
            <div>
              <Sparkles />
              <span>
                AI 获取最新洞察<small>缓存失效后，读取最新经营数据</small>
              </span>
            </div>
          </div>
          {order ? (
            <section className="order-result glass-panel">
              <div className="row">
                <CheckCircle2 className="success-text" />
                <h3>后厨已接单 · 数据同步成功</h3>
              </div>
              <p className="font-mono order-number">
                {order.order_no} · {order.store_name} ({order.store_code})
              </p>
              <div className="result-grid">
                <div>
                  <small>实付金额</small>
                  <strong>{money(order.paid_amount)}</strong>
                </div>
                <div>
                  <small>本单优惠</small>
                  <strong>{money(order.discount_amount)}</strong>
                </div>
                <div>
                  <small>会员最新积分</small>
                  <strong>
                    {number(order.updated_member.points)}{" "}
                    <small>+{order.points_earned}</small>
                  </strong>
                </div>
                <div>
                  <small>最新储值余额</small>
                  <strong>{money(order.updated_member.balance)}</strong>
                </div>
              </div>
              <h4>按 BOM 实时扣减食材</h4>
              {order.inventory_deductions.map((d) => (
                <div className="deduction row between" key={d.ingredient_code}>
                  <span>
                    {d.ingredient_name}
                    <small>剩余 {d.remaining_kg} kg</small>
                  </span>
                  <strong className="font-mono danger-text">
                    −{d.deducted_kg} kg
                  </strong>
                </div>
              ))}
              <Badge tone={order.cache_invalidated ? "success" : "warning"}>
                {order.cache_invalidated
                  ? "Redis 预聚合缓存已失效"
                  : "缓存状态待刷新"}
              </Badge>
              <button
                className="liquid-metal-primary full"
                onClick={() =>
                  askAI(
                    `${order.store_name}（${order.store_code}）今天营业额、菜品销量分别是多少？谷饲肥牛库存还剩多少？`,
                  )
                }
              >
                切回 B 端 AI 验证「{order.store_name}」最新数据
                <ArrowRight size={16} />
              </button>
            </section>
          ) : (
            <div className="sync-empty glass-panel">
              <Empty title="等待您的第一份订单">
                选好菜品，点击「立即点餐」
                <br />
                即可看到订单、库存与会员资产变化。
              </Empty>
            </div>
          )}
          <small className="muted">金额与优惠以服务端结算结果为准。</small>
        </aside>
      </div>
    </>
  );
}
