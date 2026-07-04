import React, { useState, useEffect } from "react";
import Sidebar from "./components/Sidebar";
import BottomNavBar from "./components/BottomNavBar";
import AllLeadsTab from "./components/AllLeadsTab";
import LiveFeedTab from "./components/LiveFeedTab";
import LeadDetailsModal from "./components/LeadDetailsModal";
import AddLeadModal from "./components/AddLeadModal";
import CallOverlay from "./components/CallOverlay";
import ToastContainer from "./components/ToastContainer";
import ScrapeLeadsPage from "./components/ScrapeLeadsPage";
import Header from "./components/Header";
import LoginPage from "./components/LoginPage";
import UserManagementTab from "./components/UserManagementTab";
import SettingsTab from "./components/SettingsTab";
import { useScraper } from "./hooks/useScraper";

const API_BASE = import.meta.env.VITE_API_URL || "http://localhost:8000";

// ─── Root: Auth Gate ───────────────────────────────────────
export default function App() {
  const [authToken, setAuthToken] = useState(() => sessionStorage.getItem("ecusa_token") || null);
  const [authUser, setAuthUser] = useState(() => {
    const stored = sessionStorage.getItem("ecusa_user");
    return stored ? JSON.parse(stored) : null;
  });

  const handleLoginSuccess = (token, user) => {
    sessionStorage.setItem("ecusa_token", token);
    sessionStorage.setItem("ecusa_user", JSON.stringify(user));
    setAuthToken(token);
    setAuthUser(user);
  };

  const handleLogout = async () => {
    try {
      await fetch(`${API_BASE}/auth/logout`, {
        method: "POST",
        headers: { "Authorization": `Bearer ${authToken}` }
      });
    } catch (_) {}
    sessionStorage.removeItem("ecusa_token");
    sessionStorage.removeItem("ecusa_user");
    setAuthToken(null);
    setAuthUser(null);
  };

  if (!authToken || !authUser) {
    return <LoginPage onLoginSuccess={handleLoginSuccess} />;
  }

  return <AuthenticatedApp authToken={authToken} authUser={authUser} onLogout={handleLogout} />;
}

// ─── CRM App (requires auth) ───────────────────────────────
function AuthenticatedApp({ authToken, authUser, onLogout }) {
  const scraperState = useScraper(authToken);

  const validTabs = ["leads", "feed", ...(authUser.role === "admin" ? ["scrape", "users", "settings"] : [])];

  const [activeTab, setActiveTab] = useState(() => {
    const hash = window.location.hash.replace("#", "");
    return validTabs.includes(hash) ? hash : "leads";
  });

  useEffect(() => {
    const handleHashChange = () => {
      const hash = window.location.hash.replace("#", "");
      if (validTabs.includes(hash)) setActiveTab(hash);
    };
    window.addEventListener("hashchange", handleHashChange);
    return () => window.removeEventListener("hashchange", handleHashChange);
  }, []);

  // Leads data
  const [leads, setLeads] = useState([]);
  const [feedEvents, setFeedEvents] = useState([]);

  useEffect(() => {
    fetch(`${API_BASE}/leads`, {
      headers: { "Authorization": `Bearer ${authToken}` }
    })
      .then(res => { if (!res.ok) throw new Error("Unauthorized"); return res.json(); })
      .then(data => {
        setLeads(data.map(l => ({
          id: String(l.id),
          name: l.business_name || "Unknown",
          zip: l.zip_code || "N/A",
          businessType: l.business_type || "N/A",
          phone: l.phone || "N/A",
          email: l.email || "N/A",
          status: (l.status || "new").charAt(0).toUpperCase() + (l.status || "new").slice(1),
          dateAdded: l.scraped_at
            ? new Date(l.scraped_at).toLocaleDateString("en-US", { month: "short", day: "numeric", year: "numeric" })
            : new Date().toLocaleDateString("en-US", { month: "short", day: "numeric", year: "numeric" })
        })));
      })
      .catch(err => console.error("Failed to fetch leads:", err));
  }, [authToken]);

  // UI state
  const [selectedLead, setSelectedLead] = useState(null);
  const [isAddModalOpen, setIsAddModalOpen] = useState(false);
  const [activeCall, setActiveCall] = useState(null);
  const [toasts, setToasts] = useState([]);
  const [unreadFeedCount, setUnreadFeedCount] = useState(2);
  const [profileOpen, setProfileOpen] = useState(false);
  const [mobileOpen, setMobileOpen] = useState(false);
  const [collapsed, setCollapsed] = useState(false);
  const [readEvents, setReadEvents] = useState(new Set(["feed-1", "feed-2", "feed-3"]));

  const handleMarkEventRead = (eventId) => {
    setReadEvents(prev => { const next = new Set(prev); next.add(eventId); return next; });
  };

  // Live feed simulator
  useEffect(() => {
    const liveSimulation = setInterval(() => {
      const names = ["Diana Prince", "Bruce Wayne", "Clark Kent", "Barry Allen", "Hal Jordan"];
      const zips = ["90210", "10021", "33139", "77002", "30303"];
      const actions = [
        { action: "Submitted Solar Form", icon: "assignment", urgent: true },
        { action: "Clicked Price Quote", icon: "calculate", urgent: false },
        { action: "Opened Outreach Email", icon: "mail", urgent: true },
        { action: "Scheduled Consultation", icon: "calendar_month", urgent: true }
      ];
      const rName = names[Math.floor(Math.random() * names.length)];
      const rZip = zips[Math.floor(Math.random() * zips.length)];
      const rAct = actions[Math.floor(Math.random() * actions.length)];
      const cleanName = rName.toLowerCase().replace(" ", ".");
      const newEvent = {
        id: "feed-sim-" + Date.now(), leadName: rName, action: rAct.action,
        icon: rAct.icon, timestamp: Date.now(),
        phone: `(555) ${Math.floor(100 + Math.random() * 900)}-${Math.floor(1000 + Math.random() * 9000)}`,
        zip: rZip, email: `${cleanName}@galaxyprospect.com`, isUrgent: rAct.urgent
      };
      setFeedEvents(prev => [newEvent, ...prev]);
      setUnreadFeedCount(prev => prev + 1);
      const newToast = { id: "toast-" + Date.now(), leadName: newEvent.leadName, phone: newEvent.phone, action: newEvent.action };
      setToasts(prev => [newToast, ...prev]);
      setTimeout(() => setToasts(prev => prev.filter(t => t.id !== newToast.id)), 8000);
    }, 22000);
    return () => clearInterval(liveSimulation);
  }, []);

  useEffect(() => {
    if (activeTab === "feed") setUnreadFeedCount(0);
  }, [activeTab]);

  // Lead handlers
  const handleAddLead = (newLead) => {
    setLeads(prev => [newLead, ...prev]);
    setFeedEvents(prev => [{
      id: "feed-add-" + Date.now(), leadName: newLead.name, action: "Lead Ingested",
      icon: "person_add", timestamp: Date.now(), phone: newLead.phone,
      zip: newLead.zip, email: newLead.email, isUrgent: false
    }, ...prev]);
  };

  const handleImportLeads = (leadsToImport) => {
    const newCRMLeads = leadsToImport.map(l => ({
      id: "lead-scraped-" + l.id + "-" + Date.now() + "-" + Math.random().toString(36).substr(2, 4),
      name: l.name, zip: l.zip, businessType: l.businessType,
      phone: l.phone, email: l.email, status: "New",
      dateAdded: new Date().toLocaleDateString("en-US", { month: "short", day: "numeric", year: "numeric" })
    }));
    setLeads(prev => [...newCRMLeads, ...prev]);
    newCRMLeads.forEach(lead => {
      setFeedEvents(prev => [{
        id: "feed-import-" + lead.id, leadName: lead.name, action: "Lead Imported",
        icon: "person_add", timestamp: Date.now(), phone: lead.phone,
        zip: lead.zip, email: lead.email, isUrgent: false
      }, ...prev]);
    });
    setUnreadFeedCount(prev => prev + newCRMLeads.length);
    const t = { id: "toast-import-" + Date.now(), leadName: `${newCRMLeads.length} Lead(s)`, phone: "Scraper Ingest", action: "Imported successfully" };
    setToasts(prev => [t, ...prev]);
    setTimeout(() => setToasts(prev => prev.filter(x => x.id !== t.id)), 8000);
  };

  const handleUpdateStatus = async (leadId, nextStatus) => {
    setLeads(prev => prev.map(lead => lead.id === leadId ? { ...lead, status: nextStatus } : lead));
    if (selectedLead && selectedLead.id === leadId) setSelectedLead(prev => ({ ...prev, status: nextStatus }));
    try {
      await fetch(`${API_BASE}/leads/${leadId}/status`, {
        method: "PATCH",
        headers: { "Content-Type": "application/json", "Authorization": `Bearer ${authToken}` },
        body: JSON.stringify({ status: nextStatus.toLowerCase() })
      });
    } catch (err) { console.error("Failed to update status in DB:", err); }
  };

  const handleStartCall = (caller) => setActiveCall(caller);

  const handleHangUp = () => {
    if (!activeCall) return;
    setFeedEvents(prev => [{
      id: "feed-call-" + Date.now(), leadName: activeCall.leadName || activeCall.name,
      action: "Completed Call Simulation", icon: "phone_callback", timestamp: Date.now(),
      phone: activeCall.phone, zip: activeCall.zip || "N/A", email: activeCall.email, isUrgent: false
    }, ...prev]);
    setActiveCall(null);
  };

  const sidebarWidth = collapsed ? 72 : 240;

  return (
    <div className="bg-[#f7f9fc] text-brand-900 h-screen flex flex-col font-sans antialiased overflow-hidden">
      <div className="flex flex-1 relative w-full h-full overflow-hidden">
        <Sidebar
          mobileOpen={mobileOpen}
          setMobileOpen={setMobileOpen}
          collapsed={collapsed}
          setCollapsed={setCollapsed}
          activeTab={activeTab}
          setActiveTab={setActiveTab}
          unreadCount={unreadFeedCount}
          onProfileClick={() => setProfileOpen(true)}
          user={authUser}
          onLogout={onLogout}
        />

        {/* Top Header Bar */}
        <div style={{ left: sidebarWidth }} className="fixed top-0 right-0 z-30 transition-all duration-300">
          <Header
            onOpenSidebar={() => {
              if (window.innerWidth >= 1024) setCollapsed(!collapsed);
              else setMobileOpen(true);
            }}
            onProfileClick={() => setProfileOpen(true)}
            isSidebarOpen={mobileOpen}
            collapsed={collapsed}
            activeTab={activeTab}
            unreadCount={unreadFeedCount}
          />
        </div>

        {/* Main Viewport */}
        <main style={{ marginLeft: sidebarWidth }} className="flex-1 flex flex-col min-h-screen bg-[#f7f9fc] transition-all duration-300 pt-14 pb-8 overflow-y-auto">
          {activeTab === "leads" ? (
            <AllLeadsTab leads={leads} onViewLead={(lead) => setSelectedLead(lead)} onTriggerScrape={() => setIsAddModalOpen(true)} />
          ) : activeTab === "scrape" && authUser.role === "admin" ? (
            <ScrapeLeadsPage onImportLeads={handleImportLeads} scraperState={scraperState} />
          ) : activeTab === "users" && authUser.role === "admin" ? (
            <UserManagementTab token={authToken} currentUser={authUser} />
          ) : activeTab === "settings" && authUser.role === "admin" ? (
            <SettingsTab authToken={authToken} authUser={authUser} />
          ) : (
            <LiveFeedTab feedEvents={feedEvents} onStartCall={handleStartCall} readEvents={readEvents} onMarkRead={handleMarkEventRead} />
          )}
        </main>
      </div>

      {/* Footer */}
      <footer style={{ left: sidebarWidth }} className="fixed bottom-[56px] lg:bottom-0 right-0 h-[32px] flex items-center justify-center bg-white z-20 border-t border-gray-200 select-none transition-all duration-300">
        <p className="text-[9px] tracking-widest uppercase text-gray-400 font-medium">
          powered by{" "}
          <a href="http://scalecarepros.com" target="_blank" rel="noopener noreferrer" className="text-[#507CA9] font-bold hover:text-[#042558] transition-colors">
            SCALECAREPROS
          </a>
        </p>
      </footer>

      <BottomNavBar activeTab={activeTab} setActiveTab={setActiveTab} unreadCount={unreadFeedCount} onProfileClick={() => setProfileOpen(true)} />

      {/* Modals & Overlays */}
      <LeadDetailsModal lead={selectedLead} isOpen={!!selectedLead} onClose={() => setSelectedLead(null)} onUpdateStatus={handleUpdateStatus} onStartCall={handleStartCall} />
      <AddLeadModal isOpen={isAddModalOpen} onClose={() => setIsAddModalOpen(false)} onAddLead={handleAddLead} />
      <CallOverlay activeCall={activeCall} onClose={handleHangUp} />
      <ToastContainer toasts={toasts} onDismiss={(id) => setToasts(prev => prev.filter(t => t.id !== id))} onTriggerCall={handleStartCall} />

      {/* Profile Popup */}
      {profileOpen && (
        <div className="fixed inset-0 z-[70] flex items-center justify-center p-4">
          <div className="fixed inset-0 bg-black/60 backdrop-blur-sm" onClick={() => setProfileOpen(false)} />
          <div className="bg-white rounded-2xl p-6 max-w-sm w-full border border-gray-200 shadow-lg z-10 text-center flex flex-col items-center gap-4 animate-fade-in relative">
            <button onClick={() => setProfileOpen(false)} className="absolute top-4 right-4 p-1 hover:bg-gray-100 rounded-full text-gray-400 hover:text-gray-700">
              <span className="material-symbols-outlined text-[20px]">close</span>
            </button>
            <div className="w-16 h-16 rounded-full bg-[#507CA9] border-2 border-[#C2E8FF] shadow-md flex items-center justify-center text-white text-[24px] font-bold uppercase">
              {authUser.username?.substring(0, 2)}
            </div>
            <div>
              <h3 className="text-[18px] font-bold text-[#000F22] capitalize">{authUser.username}</h3>
              <p className="text-[12px] text-[#507CA9] tracking-wide uppercase mt-0.5 font-medium capitalize">{authUser.role?.replace("_", " ")}</p>
              <p className="text-[12px] text-gray-400 mt-1 select-all font-mono">{authUser.email}</p>
            </div>
            <div className="grid grid-cols-2 gap-4 w-full bg-gray-50 p-4 rounded-xl border border-gray-200 my-1 text-[12px]">
              <div className="flex flex-col">
                <span className="text-[10px] uppercase font-bold tracking-wider text-gray-400">Leads Closed</span>
                <span className="text-[24px] font-extrabold text-[#042558]">142</span>
              </div>
              <div className="flex flex-col border-l border-gray-200 pl-4">
                <span className="text-[10px] uppercase font-bold tracking-wider text-gray-400">Conversion</span>
                <span className="text-[24px] font-extrabold text-[#042558]">38.4%</span>
              </div>
            </div>
            <button onClick={() => { setProfileOpen(false); onLogout(); }} className="w-full py-2 bg-red-600 text-white rounded-lg text-[14px] font-bold hover:bg-red-700 active:scale-95 transition-all shadow-sm mt-2">
              Log Out
            </button>
          </div>
        </div>
      )}
    </div>
  );
}
