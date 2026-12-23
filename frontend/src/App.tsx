// The signed-in application shell: sidebar, top bar, and one route per page.
import { Suspense, lazy, useEffect, useState, type ComponentType } from "react";
import { NavLink, Navigate, Route, Routes, useLocation, useNavigate } from "react-router-dom";
import {
  ArrowRight,
  ChartGantt,
  ChartNoAxesCombined,
  ChevronUp,
  Command,
  FileUp,
  HelpCircle,
  History,
  LayoutDashboard,
  LogOut,
  Menu,
  PanelLeftClose,
  Search,
  Settings2,
  Users,
} from "lucide-react";
import { PageTitle, WorkspaceProvider, useSession, useWorkspace } from "./lib/context";
import { ErrorBox, Loading, Logo, useAction } from "./components/ui";
import { Login } from "./pages/Login";

// Each page loads on first visit, so signing in does not download every chart and form.
const page = <K extends string>(load: () => Promise<Record<K, ComponentType>>, name: K) =>
  lazy(() => load().then((module) => ({ default: module[name] })));
const Overview = page(() => import("./pages/Overview"), "Overview");
const Employees = page(() => import("./pages/Employees"), "Employees");
const EmployeeDetail = page(() => import("./pages/EmployeeDetail"), "EmployeeDetail");
const Analytics = page(() => import("./pages/Analytics"), "Analytics");
const SalaryBands = page(() => import("./pages/SalaryBands"), "SalaryBands");
const Imports = page(() => import("./pages/Imports"), "Imports");
const Settings = page(() => import("./pages/Settings"), "Settings");
const AuditLog = page(() => import("./pages/AuditLog"), "AuditLog");

type NavItem = { to: string; label: string; title?: string; icon: typeof Users };

const navigation: NavItem[] = [
  { to: "/", label: "Overview", title: "Compensation overview", icon: LayoutDashboard },
  { to: "/employees", label: "Employees", icon: Users },
  { to: "/analytics", label: "Analytics", title: "Compensation analytics", icon: ChartNoAxesCombined },
  { to: "/salary-bands", label: "Salary bands", icon: ChartGantt },
  { to: "/imports", label: "Import & export", icon: FileUp },
];
const administration: NavItem[] = [
  { to: "/settings", label: "Settings", icon: Settings2 },
  { to: "/audit", label: "Audit log", icon: History },
];

export default function App() {
  const session = useSession();
  if (session.loading) {
    return (
      <div className="startup">
        <Logo />
        <Loading label="Connecting to ACME…" />
      </div>
    );
  }
  if (!session.user) return <Login />;
  return (
    <WorkspaceProvider>
      <Shell />
    </WorkspaceProvider>
  );
}

function Shell() {
  const workspace = useWorkspace();
  const location = useLocation();
  const [collapsed, setCollapsed] = useState(false);
  // Menus remember the page they were opened on, so navigating closes them.
  const [mobileOpenOn, setMobileOpenOn] = useState<string | null>(null);
  const mobileOpen = mobileOpenOn === location.pathname;
  const setMobileOpen = (open: boolean) => setMobileOpenOn(open ? location.pathname : null);
  const [pageTitle, setPageTitle] = useState<string>();
  useEffect(() => {
    // Ctrl+K / Cmd+K focuses the visible employee search (top bar, or the directory's own).
    const focusSearch = (event: KeyboardEvent) => {
      const search = document.querySelector<HTMLInputElement>("input[data-employee-search]");
      if ((event.metaKey || event.ctrlKey) && event.key.toLowerCase() === "k" && search) {
        event.preventDefault();
        search.focus();
      }
    };
    window.addEventListener("keydown", focusSearch);
    return () => window.removeEventListener("keydown", focusSearch);
  }, []);

  const section = [...navigation, ...administration].find(
    ({ to }) => location.pathname === to || (to !== "/" && location.pathname.startsWith(to + "/")),
  );
  const title = pageTitle ?? section?.title ?? section?.label;

  return (
    <div className={"app-shell" + (collapsed ? " collapsed" : "")}>
      {mobileOpen && (
        <button className="mobile-overlay" aria-label="Close navigation" onClick={() => setMobileOpen(false)} />
      )}
      <Sidebar mobileOpen={mobileOpen} collapsed={collapsed} onCollapse={() => setCollapsed((x) => !x)} />
      <div className="app-main">
        <header className="topbar">
          <div className="topbar-left">
            <button
              className="mobile-menu icon-button"
              aria-label="Open navigation"
              onClick={() => setMobileOpen(true)}
            >
              <Menu size={22} />
            </button>
            <h1 className="topbar-title" title={title}>
              {title}
            </h1>
          </div>
          {location.pathname !== "/employees" && <EmployeeSearch />}
        </header>
        <main className="main-content">
          {workspace.loading ? (
            <Loading label="Loading application data…" />
          ) : workspace.error ? (
            <ErrorBox error={workspace.error} retry={() => window.location.reload()} />
          ) : (
            <PageTitle.Provider value={setPageTitle}>
              <Suspense fallback={<Loading />}>
                <Routes>
                  <Route path="/" element={<Overview />} />
                  <Route path="/employees" element={<Employees />} />
                  <Route path="/employees/:id" element={<EmployeeDetail />} />
                  <Route path="/analytics" element={<Analytics />} />
                  <Route path="/salary-bands" element={<SalaryBands />} />
                  <Route path="/imports" element={<Imports />} />
                  <Route path="/settings" element={<Settings />} />
                  <Route path="/audit" element={<AuditLog />} />
                  <Route path="*" element={<Navigate to="/" replace />} />
                </Routes>
              </Suspense>
            </PageTitle.Provider>
          )}
        </main>
      </div>
    </div>
  );
}

function Sidebar({
  mobileOpen,
  collapsed,
  onCollapse,
}: {
  mobileOpen: boolean;
  collapsed: boolean;
  onCollapse: () => void;
}) {
  const session = useSession();
  const navigate = useNavigate();
  const location = useLocation();
  const [profileOpenOn, setProfileOpenOn] = useState<string | null>(null);
  const profileOpen = profileOpenOn === location.pathname;
  const signOut = useAction();

  const links = (items: NavItem[]) =>
    items.map(({ to, label, icon: Icon }) => (
      <NavLink key={to} to={to} end={to === "/"} title={label}>
        <Icon size={19} strokeWidth={1.8} />
        <span>{label}</span>
      </NavLink>
    ));

  return (
    <aside className={"sidebar" + (mobileOpen ? " mobile-open" : "")}>
      <div className="sidebar-top">
        <Logo />
        <button
          className="sidebar-collapse"
          title={collapsed ? "Expand sidebar" : "Collapse sidebar"}
          aria-label="Toggle sidebar"
          onClick={onCollapse}
        >
          <PanelLeftClose size={18} />
        </button>
      </div>
      <nav aria-label="Main navigation">
        {links(navigation)}
        <div className="nav-label">ADMINISTRATION</div>
        {links(administration)}
      </nav>
      <div className="sidebar-bottom">
        <div className="sidebar-help">
          <HelpCircle size={18} />
          <div>
            <strong>Need help?</strong>
            <small>Spreadsheet templates</small>
          </div>
          <NavLink to="/imports" title="Import & export help">
            <ArrowRight size={16} />
          </NavLink>
        </div>
        <div className="profile-control">
          <button
            className="profile-button"
            aria-label="HR Manager profile"
            aria-expanded={profileOpen}
            onClick={() => setProfileOpenOn(profileOpen ? null : location.pathname)}
          >
            <span className="avatar manager-avatar" aria-hidden="true">
              HR
            </span>
            <span className="profile-details">
              <strong>HR Manager</strong>
              <small>{session.user?.email}</small>
            </span>
            <ChevronUp size={15} aria-hidden="true" />
          </button>
          {profileOpen && (
            <div className="profile-menu">
              <div className="profile-email">{session.user?.email}</div>
              <button
                onClick={() =>
                  signOut.run(async () => {
                    await session.logout();
                    navigate("/");
                  })
                }
              >
                <LogOut size={17} />
                Sign out
              </button>
              <ErrorBox error={signOut.error} />
            </div>
          )}
        </div>
      </div>
    </aside>
  );
}

function EmployeeSearch() {
  const navigate = useNavigate();
  const [query, setQuery] = useState("");
  return (
    <form
      className="top-search"
      onSubmit={(event) => {
        event.preventDefault();
        navigate("/employees?q=" + encodeURIComponent(query));
        setQuery("");
      }}
    >
      <Search size={17} />
      <input
        data-employee-search
        value={query}
        onChange={(e) => setQuery(e.target.value)}
        placeholder="Search employees"
        aria-label="Search employees"
      />
      <span className="search-key">
        <Command size={12} />
        <span>K</span>
      </span>
    </form>
  );
}
