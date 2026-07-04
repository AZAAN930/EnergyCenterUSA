import React, { useState } from "react";
import { Sun, Shield, Lock, User, Loader2, AlertCircle } from "lucide-react";

const API_BASE = import.meta.env.VITE_API_URL || "http://localhost:8000";

export default function LoginPage({ onLoginSuccess }) {
  const [username, setUsername] = useState("");
  const [password, setPassword] = useState("");
  const [loading, setLoading] = useState(false);
  const [error, setError] = useState("");

  const handleSubmit = async (e) => {
    e.preventDefault();
    setError("");
    setLoading(true);

    try {
      const res = await fetch(`${API_BASE}/auth/login`, {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({ username, password })
      });

      if (!res.ok) {
        const errData = await res.json().catch(() => ({}));
        throw new Error(errData.detail || "Invalid credentials. Please try again.");
      }

      const data = await res.json();
      onLoginSuccess(data.token, data.user);
    } catch (err) {
      setError(err.message);
    } finally {
      setLoading(false);
    }
  };

  return (
    <div className="relative min-h-screen flex items-center justify-center bg-[#000F22] overflow-hidden font-sans">
      
      {/* Golden Solar/Sun Gradient Glow Backdrop */}
      <div className="absolute top-[-20%] left-[-10%] w-[60vw] h-[60vw] rounded-full bg-gradient-to-br from-yellow-500/20 via-amber-500/5 to-transparent blur-[120px] pointer-events-none animate-pulse duration-[8000ms]" />
      <div className="absolute bottom-[-10%] right-[-10%] w-[50vw] h-[50vw] rounded-full bg-gradient-to-tl from-blue-500/10 via-brand-600/5 to-transparent blur-[100px] pointer-events-none" />

      {/* Grid pattern representation for solar panels */}
      <div 
        className="absolute inset-0 opacity-[0.03] pointer-events-none"
        style={{
          backgroundImage: `linear-gradient(#fff 1px, transparent 1px), linear-gradient(90deg, #fff 1px, transparent 1px)`,
          backgroundSize: '40px 40px'
        }}
      />

      <div className="w-full max-w-[420px] px-6 z-10 animate-fade-in">
        
        {/* Header/Logo section */}
        <div className="flex flex-col items-center mb-8">
          <div className="w-16 h-16 rounded-2xl bg-gradient-to-tr from-yellow-400 to-amber-500 flex items-center justify-center shadow-[0_0_30px_rgba(245,158,11,0.35)] mb-3 relative overflow-hidden group">
            <div className="absolute inset-0 bg-white/20 translate-y-full group-hover:translate-y-0 transition-transform duration-300" />
            <Sun className="w-8 h-8 text-[#000F22] animate-spin-slow" />
          </div>
          <h1 className="text-xl font-bold text-white tracking-tight text-center">
            ENERGY CENTER USA
          </h1>
          <p className="text-[12px] text-brand-400 uppercase tracking-widest font-bold mt-1">
            CRM Portal & Lead Scraper
          </p>
        </div>

        {/* Login Form Card */}
        <div className="bg-white/5 backdrop-blur-xl border border-white/10 rounded-2xl p-8 shadow-modal relative overflow-hidden">
          
          {/* Subtle top solar energy bar */}
          <div className="absolute top-0 left-0 right-0 h-[3px] bg-gradient-to-r from-yellow-400 via-amber-500 to-yellow-400" />

          <h2 className="text-lg font-bold text-white mb-6">Sign In</h2>

          {error && (
            <div className="mb-5 flex items-start gap-2.5 p-3.5 bg-red-950/40 border border-red-500/30 rounded-lg text-red-200 text-[12px]">
              <AlertCircle className="w-4 h-4 shrink-0 text-red-400 mt-0.5" />
              <span>{error}</span>
            </div>
          )}

          <form onSubmit={handleSubmit} className="space-y-5">
            <div>
              <label className="block text-[11px] font-bold text-brand-400 uppercase tracking-wider mb-2">
                Username
              </label>
              <div className="relative">
                <span className="absolute left-3.5 top-2.5 text-brand-400">
                  <User className="w-4 h-4" />
                </span>
                <input
                  type="text"
                  required
                  placeholder="Enter your username"
                  value={username}
                  onChange={(e) => setUsername(e.target.value)}
                  className="w-full bg-white/5 border border-white/10 rounded-lg pl-11 pr-4 py-2.5 text-[13px] text-white placeholder-brand-500 outline-none focus:border-yellow-400/70 focus:ring-1 focus:ring-yellow-400/50 transition-all"
                />
              </div>
            </div>

            <div>
              <label className="block text-[11px] font-bold text-brand-400 uppercase tracking-wider mb-2">
                Password
              </label>
              <div className="relative">
                <span className="absolute left-3.5 top-2.5 text-brand-400">
                  <Lock className="w-4 h-4" />
                </span>
                <input
                  type="password"
                  required
                  placeholder="Enter your password"
                  value={password}
                  onChange={(e) => setPassword(e.target.value)}
                  className="w-full bg-white/5 border border-white/10 rounded-lg pl-11 pr-4 py-2.5 text-[13px] text-white placeholder-brand-500 outline-none focus:border-yellow-400/70 focus:ring-1 focus:ring-yellow-400/50 transition-all"
                />
              </div>
            </div>

            <div className="pt-2">
              <button
                type="submit"
                disabled={loading}
                className="w-full py-2.5 rounded-lg bg-gradient-to-r from-yellow-400 via-amber-500 to-yellow-500 text-[#000F22] font-bold text-[13px] tracking-wide uppercase hover:shadow-[0_0_20px_rgba(245,158,11,0.3)] active:scale-[0.98] transition-all flex items-center justify-center gap-2 cursor-pointer disabled:opacity-50 disabled:cursor-not-allowed"
              >
                {loading ? (
                  <>
                    <Loader2 className="w-4 h-4 animate-spin" />
                    Signing in...
                  </>
                ) : (
                  "Access CRM Portal"
                )}
              </button>
            </div>
          </form>
        </div>

        {/* Demo credentials hint box */}
        <div className="mt-6 p-4 rounded-xl bg-white/[0.02] border border-white/5 text-center">
          <p className="text-[11px] text-brand-400 font-medium flex items-center justify-center gap-1">
            <Shield className="w-3.5 h-3.5 text-yellow-400/70" />
            Roles: Admin (admin) | Manager (manager) | Sales (sales)
          </p>
        </div>
      </div>
    </div>
  );
}
