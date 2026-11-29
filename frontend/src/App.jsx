import { createContext, useContext, useState } from "react";
import { Navigate, NavLink, Route, Routes, useLocation } from "react-router-dom";
import { getSession, setSession } from "./api.js";
import Login from "./pages/Login.jsx";
import Overview from "./pages/Overview.jsx";
import Patients from "./pages/Patients.jsx";
import PatientDetail from "./pages/PatientDetail.jsx";
import DataImport from "./pages/DataImport.jsx";
import DataQuality from "./pages/DataQuality.jsx";
import Anomalies from "./pages/Anomalies.jsx";
import AskAI from "./pages/AskAI.jsx";
import Reports from "./pages/Reports.jsx";
import Users from "./pages/Users.jsx";
import Research from "./pages/Research.jsx";

const AuthCtx = createContext(null);
export const useAuth = () => useContext(AuthCtx);

// Screens and the roles allowed to open them (mirrors the API's role checks).
const NAV = [
  { to: "/", label: "Overview", el: <Overview />, roles: ["admin", "data_manager", "clinician", "researcher"] },
  { to: "/patients", label: "Patients", el: <Patients />, roles: ["admin", "data_manager", "clinician"] },
  { to: "/import", label: "Data Import", el: <DataImport />, roles: ["admin", "data_manager"] },
  { to: "/quality", label: "Data Quality", el: <DataQuality />, roles: ["admin", "data_manager"] },
  { to: "/anomalies", label: "Anomalies", el: <Anomalies />, roles: ["admin", "data_manager", "clinician"] },
  { to: "/ask", label: "Ask AI", el: <AskAI />, roles: ["admin", "data_manager", "clinician"] },
  { to: "/reports", label: "Reports", el: <Reports />, roles: ["admin", "data_manager", "clinician"] },
  { to: "/research", label: "Research", el: <Research />, roles: ["admin", "researcher"] },
  { to: "/users", label: "Users & Audit", el: <Users />, roles: ["admin"] },
];
const TITLES = { "/": "Overview", "/patients": "Patients", "/import": "Data Import", "/quality": "Data Quality Review",
  "/anomalies": "Anomaly Review", "/ask": "Ask AI", "/reports": "Reports", "/research": "Research Statistics",
  "/users": "Users & Audit Log" };
const ROLE_LABEL = { admin: "Administrator", data_manager: "Data Manager", clinician: "Clinician", researcher: "Researcher" };

function Shell({ children }) {
  const { session, logout } = useAuth();
  const loc = useLocation();
  const base = "/" + (loc.pathname.split("/")[1] || "");
  const items = NAV.filter((n) => n.roles.includes(session.role));
  return (
    <div className="shell">
      <aside className="side">
        <div className="brand">ClinData AI<small>Clinical Data Management</small></div>
        <nav className="nav">
          {items.map((n) => (
            <NavLink key={n.to} to={n.to} end={n.to === "/"}><span className="ic" />{n.label}</NavLink>
          ))}
        </nav>
      </aside>
      <div className="main">
        <header className="top">
          <h1>{TITLES[base] || (base === "/patients" ? "Patient Record" : "")}</h1>
          <div className="user">
            {ROLE_LABEL[session.role]} · {session.username}
            <div className="av">{session.username.slice(0, 2)}</div>
            <button className="btn" onClick={logout}>Log out</button>
          </div>
        </header>
        <main className="content">{children}</main>
      </div>
    </div>
  );
}

export default function App() {
  const [session, setS] = useState(getSession());
  const login = (s) => { setSession(s); setS(s); };
  const logout = () => { setSession(null); setS(null); };
  if (!session) {
    return (
      <AuthCtx.Provider value={{ session, login, logout }}>
        <Routes><Route path="*" element={<Login />} /></Routes>
      </AuthCtx.Provider>
    );
  }
  const allowed = NAV.filter((n) => n.roles.includes(session.role));
  return (
    <AuthCtx.Provider value={{ session, login, logout }}>
      <Shell>
        <Routes>
          {allowed.map((n) => <Route key={n.to} path={n.to} element={n.el} />)}
          {allowed.some((n) => n.to === "/patients") && <Route path="/patients/:id" element={<PatientDetail />} />}
          <Route path="*" element={<Navigate to="/" replace />} />
        </Routes>
      </Shell>
    </AuthCtx.Provider>
  );
}
