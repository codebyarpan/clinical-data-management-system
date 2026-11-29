// Thin fetch wrapper: attaches the JWT and turns error responses into exceptions.
const BASE = "/api/v1";

export function getSession() {
  try { return JSON.parse(localStorage.getItem("cdms_session") || "null"); } catch { return null; }
}
export function setSession(s) {
  try { s ? localStorage.setItem("cdms_session", JSON.stringify(s)) : localStorage.removeItem("cdms_session"); } catch { /* ignore */ }
}

async function request(method, path, body, isForm = false) {
  const s = getSession();
  const headers = {};
  if (s?.access_token) headers.Authorization = `Bearer ${s.access_token}`;
  if (body && !isForm) headers["Content-Type"] = "application/json";
  const res = await fetch(BASE + path, { method, headers, body: isForm ? body : body ? JSON.stringify(body) : undefined });
  if (res.status === 401 && path !== "/auth/login") {
    setSession(null);
    window.location.href = "/login";
    throw new Error("Session expired");
  }
  const data = res.headers.get("content-type")?.includes("json") ? await res.json() : await res.text();
  if (!res.ok) {
    const msg = typeof data === "object" ? (Array.isArray(data.detail) ? data.detail.map(d => d.msg).join("; ") : data.detail) : data;
    throw new Error(msg || `Request failed (${res.status})`);
  }
  return data;
}

export const api = {
  get: (p) => request("GET", p),
  post: (p, b) => request("POST", p, b),
  patch: (p, b) => request("PATCH", p, b),
  upload: (p, form) => request("POST", p, form, true),
};

export const qs = (o) => {
  const e = Object.entries(o).filter(([, v]) => v !== undefined && v !== null && v !== "");
  return e.length ? "?" + new URLSearchParams(e).toString() : "";
};

export const fmtDate = (d) => (d ? String(d).slice(0, 10) : "—");
export const fmtNum = (n) => (n === null || n === undefined ? "—" : Number(n).toLocaleString());
export const title = (s) => (s || "").replace(/_/g, " ").replace(/\b\w/g, (c) => c.toUpperCase());
