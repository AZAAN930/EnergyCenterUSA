import React, { useState, useEffect } from "react";

export default function SettingsTab({ authToken, authUser }) {
  const API_BASE = import.meta.env.VITE_API_URL || "http://localhost:8000";
  
  const [serperKey, setSerperKey] = useState("");
  const [bouncerKey, setBouncerKey] = useState("");
  const [isLoading, setIsLoading] = useState(true);
  const [isSaving, setIsSaving] = useState(false);
  const [message, setMessage] = useState({ type: "", text: "" });

  useEffect(() => {
    fetch(`${API_BASE}/settings`, {
      headers: { "Authorization": `Bearer ${authToken}` }
    })
      .then(res => {
        if (!res.ok) throw new Error("Failed to fetch settings");
        return res.json();
      })
      .then(data => {
        setSerperKey(data.serper_api_key || "");
        setBouncerKey(data.bouncer_api_key || "");
      })
      .catch(err => {
        console.error(err);
        setMessage({ type: "error", text: "Failed to load settings." });
      })
      .finally(() => setIsLoading(false));
  }, [API_BASE, authToken]);

  const handleSave = async (e) => {
    e.preventDefault();
    setIsSaving(true);
    setMessage({ type: "", text: "" });

    try {
      const res = await fetch(`${API_BASE}/settings`, {
        method: "POST",
        headers: {
          "Content-Type": "application/json",
          "Authorization": `Bearer ${authToken}`
        },
        body: JSON.stringify({
          serper_api_key: serperKey,
          bouncer_api_key: bouncerKey
        })
      });

      if (!res.ok) throw new Error("Failed to save settings");
      
      setMessage({ type: "success", text: "Settings saved successfully!" });
    } catch (err) {
      console.error(err);
      setMessage({ type: "error", text: "Failed to save settings. Please try again." });
    } finally {
      setIsSaving(false);
    }
  };

  if (authUser?.role !== "admin") {
    return <div className="p-8 text-center text-red-500">Access Denied. Admins only.</div>;
  }

  return (
    <div className="p-6 md:p-8 max-w-2xl mx-auto w-full">
      <div className="mb-8">
        <h2 className="text-3xl font-light text-slate-800 tracking-tight">System Settings</h2>
        <p className="text-slate-500 mt-2">Manage global application configurations and API keys.</p>
      </div>

      {isLoading ? (
        <div className="flex justify-center items-center py-20">
          <div className="animate-spin w-8 h-8 border-4 border-indigo-600 border-t-transparent rounded-full"></div>
        </div>
      ) : (
        <div className="bg-white rounded-2xl shadow-sm border border-slate-100 overflow-hidden">
          <div className="p-6 border-b border-slate-100 bg-slate-50/50">
            <h3 className="font-medium text-slate-800">API Keys Configuration</h3>
            <p className="text-sm text-slate-500 mt-1">
              These keys are securely stored in the database and used for backend scraping and validation operations.
            </p>
          </div>
          
          <form onSubmit={handleSave} className="p-6 space-y-6">
            {message.text && (
              <div className={`p-4 rounded-xl text-sm ${message.type === 'success' ? 'bg-emerald-50 text-emerald-700 border border-emerald-100' : 'bg-red-50 text-red-700 border border-red-100'}`}>
                {message.text}
              </div>
            )}

            <div>
              <label className="block text-sm font-medium text-slate-700 mb-2">
                Serper.dev API Key
              </label>
              <input
                type="text"
                value={serperKey}
                onChange={(e) => setSerperKey(e.target.value)}
                placeholder="sk-..."
                className="w-full px-4 py-3 rounded-xl border border-slate-200 focus:border-indigo-500 focus:ring-4 focus:ring-indigo-500/10 transition-all outline-none font-mono text-sm"
              />
              <p className="text-xs text-slate-500 mt-2">Used for fetching Google Maps results and performing web searches.</p>
            </div>

            <div>
              <label className="block text-sm font-medium text-slate-700 mb-2">
                Bouncer API Key (Optional)
              </label>
              <input
                type="text"
                value={bouncerKey}
                onChange={(e) => setBouncerKey(e.target.value)}
                placeholder="sk-..."
                className="w-full px-4 py-3 rounded-xl border border-slate-200 focus:border-indigo-500 focus:ring-4 focus:ring-indigo-500/10 transition-all outline-none font-mono text-sm"
              />
              <p className="text-xs text-slate-500 mt-2">Used for verifying and validating scraped email addresses.</p>
            </div>

            <div className="pt-4 border-t border-slate-100 flex justify-end">
              <button
                type="submit"
                disabled={isSaving}
                className="px-6 py-3 bg-indigo-600 text-white rounded-xl font-medium hover:bg-indigo-700 focus:ring-4 focus:ring-indigo-500/20 transition-all disabled:opacity-70 flex items-center gap-2"
              >
                {isSaving ? (
                  <>
                    <div className="w-4 h-4 border-2 border-white/30 border-t-white rounded-full animate-spin" />
                    Saving...
                  </>
                ) : (
                  'Save Settings'
                )}
              </button>
            </div>
          </form>
        </div>
      )}
    </div>
  );
}
