/** App shell: sidebar navigation, top bar, theme switching, live status. */
import { useEffect, useMemo, useState } from "react";
import { NavLink, useLocation } from "react-router-dom";
import {
  Building2,
  Database,
  FlaskConical,
  Handshake,
  LayoutDashboard,
  ListChecks,
  Menu,
  MessageSquare,
  Moon,
  Settings,
  ShieldCheck,
  Sparkles,
  Sun,
  Target,
  UploadCloud,
  X,
} from "lucide-react";
import { api } from "../lib/api";
import { useAsync, useLocalStorage } from "../lib/hooks";
import { Badge, useToast } from "./ui";

type NavItem = { to: string; label: string; icon: typeof LayoutDashboard; end?: boolean; badge?: number };

const PAGE_TITLES: Record<string, { title: string; sub: string }> = {
  "/": { title: "Overview", sub: "Everything happening in your property business" },
  "/inbox": { title: "Inbox", sub: "WhatsApp messages, voice notes and calls" },
  "/properties": { title: "Properties", sub: "Verified and cleaned inventory" },
  "/requirements": { title: "Buyer requirements", sub: "What your buyers and tenants are looking for" },
  "/matches": { title: "Matches", sub: "Buyer-listing matches worth sharing" },
  "/tasks": { title: "Follow-ups", sub: "Small commitments that move deals forward" },
  "/quality": { title: "Data quality", sub: "Duplicates, validation issues and the review queue" },
  "/ask": { title: "Ask your data", sub: "Plain-English questions answered from your database" },
  "/simulator": { title: "Test console", sub: "Try the WhatsApp and call pipeline without live credentials" },
  "/imports": { title: "Imports", sub: "Bring in your existing sheets and chat exports" },
  "/settings": { title: "Settings", sub: "Business profile, AI providers and integrations" },
};

function useTheme(): [string, () => void] {
  const [theme, setTheme] = useLocalStorage<string>("mpk-theme", "light");
  useEffect(() => {
    document.documentElement.dataset.theme = theme;
  }, [theme]);
  return [theme, () => setTheme(theme === "light" ? "dark" : "light")];
}

export default function Layout({ children }: { children: React.ReactNode }) {
  const location = useLocation();
  const [theme, toggleTheme] = useTheme();
  const [menuOpen, setMenuOpen] = useState(false);
  const toast = useToast();

  const health = useAsync(() => api.health(), []);
  const stats = useAsync(() => api.inbox.stats().catch(() => null), []);
  const quality = useAsync(() => api.quality.reviews({ status: "open", page_size: 1 }).catch(() => null), []);

  useEffect(() => {
    setMenuOpen(false);
    const key = `/${location.pathname.split("/")[1] || ""}`;
    document.title = `${PAGE_TITLES[key]?.title || "MPK Property Desk"} · MPK Property Desk`;
  }, [location.pathname]);

  useEffect(() => {
    if (health.error) toast.error("Cannot reach the local server. Is it running?");
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [health.error]);

  const page = PAGE_TITLES[`/${location.pathname.split("/")[1] || ""}`] || {
    title: "MPK Property Desk",
    sub: "",
  };

  const nav = useMemo<{ group: string; items: NavItem[] }[]>(() => {
    const unread = stats.data?.unread_messages || 0;
    const pending = quality.data?.total || 0;
    return [
      {
        group: "Workspace",
        items: [
          { to: "/", label: "Overview", icon: LayoutDashboard, end: true },
          { to: "/inbox", label: "Inbox", icon: MessageSquare, badge: unread || undefined },
          { to: "/properties", label: "Properties", icon: Building2 },
          { to: "/requirements", label: "Requirements", icon: Target },
          { to: "/matches", label: "Matches", icon: Handshake },
          { to: "/tasks", label: "Follow-ups", icon: ListChecks },
        ],
      },
      {
        group: "Intelligence",
        items: [
          { to: "/quality", label: "Data quality", icon: ShieldCheck, badge: pending || undefined },
          { to: "/ask", label: "Ask your data", icon: Sparkles },
        ],
      },
      {
        group: "Setup",
        items: [
          { to: "/simulator", label: "Test console", icon: FlaskConical },
          { to: "/imports", label: "Imports", icon: UploadCloud },
          { to: "/settings", label: "Settings", icon: Settings },
        ],
      },
    ];
  }, [stats.data, quality.data]);

  const healthy = health.data?.database.status === "ok";
  const aiMode = health.data?.ai_mode || "heuristic";

  return (
    <div className="app-shell">
      {menuOpen ? <div className="drawer-overlay" onClick={() => setMenuOpen(false)} style={{ zIndex: 39 }} /> : null}
      <aside className={`sidebar ${menuOpen ? "open" : ""}`}>
        <div className="brand">
          <div className="brand-mark" aria-hidden>
            <Building2 size={21} />
          </div>
          <div>
            <div className="brand-name">MPK Property Desk</div>
            <div className="brand-sub">Pune · property operations</div>
          </div>
          <button
            className="btn btn-ghost btn-icon btn-sm mobile-only"
            style={{ marginLeft: "auto" }}
            onClick={() => setMenuOpen(false)}
            aria-label="Close menu"
          >
            <X size={16} />
          </button>
        </div>

        <nav style={{ display: "grid", gap: 2, overflow: "auto" }}>
          {nav.map((section) => (
            <div key={section.group}>
              <div className="nav-group-label">{section.group}</div>
              {section.items.map((item) => (
                <NavLink
                  key={item.to}
                  to={item.to}
                  end={item.end}
                  className={({ isActive }) => `nav-item ${isActive ? "active" : ""}`}
                >
                  <item.icon size={17} strokeWidth={1.9} />
                  <span>{item.label}</span>
                  {item.badge ? <span className="nav-count">{item.badge > 99 ? "99+" : item.badge}</span> : null}
                </NavLink>
              ))}
            </div>
          ))}
        </nav>

        <div className="sidebar-footer">
          <div className="row" style={{ gap: 7 }}>
            <span
              style={{
                width: 7,
                height: 7,
                borderRadius: 999,
                background: healthy ? "var(--success)" : "var(--danger)",
                boxShadow: healthy ? "0 0 0 3px color-mix(in srgb, var(--success) 18%, transparent)" : "none",
              }}
            />
            <span className="xs muted">
              {healthy ? "Database connected" : "Database unavailable"} ·{" "}
              {health.data?.database.dialect?.toUpperCase() || "—"}
            </span>
          </div>
          <div className="sidebar-user">
            <span className="avatar avatar-sm">MP</span>
            <div style={{ minWidth: 0 }}>
              <div className="truncate" style={{ color: "var(--ink-2)", fontWeight: 600 }}>
                Business owner
              </div>
              <div className="xs muted">Local workspace</div>
            </div>
            <button
              className="btn btn-ghost btn-icon btn-sm"
              style={{ marginLeft: "auto" }}
              onClick={toggleTheme}
              title={theme === "light" ? "Switch to dark mode" : "Switch to light mode"}
              aria-label="Toggle theme"
            >
              {theme === "light" ? <Moon size={15} /> : <Sun size={15} />}
            </button>
          </div>
        </div>
      </aside>

      <div className="main">
        <header className="topbar">
          <button className="btn btn-ghost btn-icon btn-sm mobile-only" onClick={() => setMenuOpen(true)} aria-label="Open menu">
            <Menu size={17} />
          </button>
          <div style={{ minWidth: 0 }}>
            <div className="topbar-title">{page.title}</div>
            {page.sub ? <div className="topbar-sub">{page.sub}</div> : null}
          </div>
          <div className="topbar-actions">
            <Badge tone={aiMode === "deepseek" ? "brand" : "muted"} dot>
              <span className="xs">{aiMode === "deepseek" ? "DeepSeek AI" : "Rules mode"}</span>
            </Badge>
            {health.data?.demo_data ? <Badge tone="accent">Demo data</Badge> : null}
            <NavLink to="/simulator" className="btn btn-outline btn-sm" style={{ textDecoration: "none" }}>
              <FlaskConical size={14} /> Try a message
            </NavLink>
            <NavLink to="/ask" className="btn btn-primary btn-sm" style={{ textDecoration: "none" }}>
              <Database size={14} /> Ask data
            </NavLink>
          </div>
        </header>

        <main>{children}</main>
      </div>
    </div>
  );
}
