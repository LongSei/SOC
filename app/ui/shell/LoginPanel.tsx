import React, { useState } from "react";

interface LoginPanelProps {
  onLogin: (token: string) => Promise<void>;
}

// Token do người vận hành cấp (SOC_AUTH_TOKENS). Chỉ gửi một lần để server đặt cookie HttpOnly;
// UI không lưu token vào localStorage/sessionStorage.
export const LoginPanel: React.FC<LoginPanelProps> = ({ onLogin }) => {
  const [token, setToken] = useState("");
  const [error, setError] = useState<string | null>(null);
  const [busy, setBusy] = useState(false);

  const submit = async (event: React.FormEvent) => {
    event.preventDefault();
    setBusy(true);
    setError(null);
    try {
      await onLogin(token.trim());
      setToken("");
    } catch (err) {
      setError(err instanceof Error ? err.message : "Đăng nhập thất bại");
    } finally {
      setBusy(false);
    }
  };

  return (
    <div className="min-h-screen bg-page text-ink flex items-center justify-center p-4">
      <form onSubmit={submit} className="w-full max-w-sm bg-surface border border-line rounded-xl p-6 space-y-4">
        <div>
          <h1 className="text-lg font-semibold">SOC Copilot</h1>
          <p className="text-sm text-muted">Nhập token reader hoặc analyst do quản trị cấp.</p>
        </div>
        <input
          type="password"
          autoComplete="off"
          value={token}
          onChange={(e) => setToken(e.target.value)}
          className="w-full border border-line rounded-lg px-3 py-2 text-sm bg-page"
          aria-label="Token truy cập"
          required
        />
        {error && <p className="text-sm text-red-600">{error}</p>}
        <button
          type="submit"
          disabled={busy || !token.trim()}
          className="w-full rounded-lg bg-indigo-600 text-white py-2 text-sm font-semibold disabled:opacity-50"
        >
          {busy ? "Đang kiểm tra..." : "Đăng nhập"}
        </button>
      </form>
    </div>
  );
};
