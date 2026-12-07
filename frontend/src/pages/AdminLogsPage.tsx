import React, { useCallback, useEffect, useState } from "react";

interface LogsResponse {
  file: string;
  lines: string[];
  total_returned: number;
  note?: string;
}

const API_BASE =
  (import.meta as unknown as { env?: Record<string, string> }).env?.VITE_API_BASE_URL ||
  "http://127.0.0.1:8000";

export default function AdminLogsPage() {
  const [linesCount, setLinesCount] = useState<number>(200);
  const [filterText, setFilterText] = useState<string>("");
  const [autoRefresh, setAutoRefresh] = useState<boolean>(true);
  const [data, setData] = useState<LogsResponse | null>(null);
  const [error, setError] = useState<string | null>(null);
  const [loading, setLoading] = useState<boolean>(false);

  const fetchLogs = useCallback(async () => {
    setLoading(true);
    setError(null);
    try {
      const token =
        localStorage.getItem("access_token") ||
        localStorage.getItem("token") ||
        "";
      const params = new URLSearchParams({
        lines: String(linesCount),
        contains: filterText,
      });
      const res = await fetch(`${API_BASE}/api/v1/admin/system-logs?${params.toString()}`, {
        headers: token ? { Authorization: `Bearer ${token}` } : {},
      });
      if (!res.ok) {
        const body = await res.text();
        throw new Error(`HTTP ${res.status}: ${body || res.statusText}`);
      }
      const json: LogsResponse = await res.json();
      setData(json);
    } catch (err) {
      setError(err instanceof Error ? err.message : "Failed to load logs");
    } finally {
      setLoading(false);
    }
  }, [linesCount, filterText]);

  useEffect(() => {
    fetchLogs();
  }, [fetchLogs]);

  useEffect(() => {
    if (!autoRefresh) return;
    const timer = window.setInterval(fetchLogs, 3000);
    return () => window.clearInterval(timer);
  }, [autoRefresh, fetchLogs]);

  return (
    <div style={{ padding: "1.5rem", fontFamily: "system-ui, sans-serif" }}>
      <h1>Admin System Logs</h1>
      {data?.file && (
        <p style={{ fontSize: "0.875rem", color: "#555" }}>
          Source: <code>{data.file}</code> ({data.total_returned} lines)
        </p>
      )}

      <div style={{ display: "flex", gap: "0.75rem", flexWrap: "wrap", marginBottom: "1rem" }}>
        <input
          type="text"
          placeholder="Filter logs (e.g. /api/v1/catalog, 401, error)..."
          value={filterText}
          onChange={(e) => setFilterText(e.target.value)}
          style={{ padding: "0.45rem 0.7rem", minWidth: "260px" }}
        />
        <select
          value={linesCount}
          onChange={(e) => setLinesCount(Number(e.target.value))}
          style={{ padding: "0.45rem 0.7rem" }}
        >
          <option value={100}>Last 100 lines</option>
          <option value={200}>Last 200 lines</option>
          <option value={500}>Last 500 lines</option>
          <option value={1000}>Last 1000 lines</option>
        </select>
        <button type="button" onClick={fetchLogs} disabled={loading}>
          {loading ? "Refreshing..." : "Refresh Now"}
        </button>
        <label style={{ display: "flex", alignItems: "center", gap: "0.35rem" }}>
          <input
            type="checkbox"
            checked={autoRefresh}
            onChange={(e) => setAutoRefresh(e.target.checked)}
          />
          Auto-refresh (3s)
        </label>
      </div>

      {error && (
        <div style={{ padding: "0.75rem", background: "#fee2e2", color: "#991b1b", marginBottom: "1rem" }}>
          {error}
        </div>
      )}

      <pre
        style={{
          background: "#0f172a",
          color: "#e2e8f0",
          padding: "1rem",
          borderRadius: "8px",
          maxHeight: "70vh",
          overflow: "auto",
          fontSize: "0.8rem",
          lineHeight: 1.45,
        }}
      >
        {data?.lines?.length ? data.lines.join("\n") : data?.note || "No matching log lines."}
      </pre>
    </div>
  );
}
