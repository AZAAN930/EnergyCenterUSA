import React, { useState, useEffect } from "react";
import { UserPlus, Trash2, Shield, Mail, Key, User, Loader2, AlertCircle } from "lucide-react";

const API_BASE = import.meta.env.VITE_API_URL || "http://localhost:8000";

export default function UserManagementTab({ token, currentUser }) {
  const [users, setUsers] = useState([]);
  const [loading, setLoading] = useState(true);
  const [error, setError] = useState("");
  
  // Add User Form State
  const [newUsername, setNewUsername] = useState("");
  const [newEmail, setNewEmail] = useState("");
  const [newPassword, setNewPassword] = useState("");
  const [newRole, setNewRole] = useState("sales_rep");
  const [submitting, setSubmitting] = useState(false);
  const [formError, setFormError] = useState("");
  const [showAddForm, setShowAddForm] = useState(false);

  const fetchUsers = async () => {
    setLoading(true);
    try {
      const res = await fetch(`${API_BASE}/users`, {
        headers: { "Authorization": `Bearer ${token}` }
      });
      if (!res.ok) throw new Error("Failed to load users list.");
      const data = await res.json();
      setUsers(data);
    } catch (err) {
      setError(err.message);
    } finally {
      setLoading(false);
    }
  };

  useEffect(() => {
    fetchUsers();
  }, [token]);

  const handleCreateUser = async (e) => {
    e.preventDefault();
    setSubmitting(true);
    setFormError("");

    try {
      const res = await fetch(`${API_BASE}/users`, {
        method: "POST",
        headers: {
          "Content-Type": "application/json",
          "Authorization": `Bearer ${token}`
        },
        body: JSON.stringify({
          username: newUsername,
          password: newPassword,
          email: newEmail,
          role: newRole
        })
      });

      if (!res.ok) {
        const data = await res.json().catch(() => ({}));
        throw new Error(data.detail || "Failed to create user.");
      }

      // Reset form
      setNewUsername("");
      setNewEmail("");
      setNewPassword("");
      setNewRole("sales_rep");
      setShowAddForm(false);
      
      // Refresh list
      fetchUsers();
    } catch (err) {
      setFormError(err.message);
    } finally {
      setSubmitting(false);
    }
  };

  const handleDeleteUser = async (userId) => {
    if (userId === currentUser.id) {
      alert("You cannot delete your own account.");
      return;
    }

    if (!confirm("Are you sure you want to delete this user?")) return;

    try {
      const res = await fetch(`${API_BASE}/users/${userId}`, {
        method: "DELETE",
        headers: { "Authorization": `Bearer ${token}` }
      });

      if (!res.ok) {
        const data = await res.json().catch(() => ({}));
        throw new Error(data.detail || "Failed to delete user.");
      }

      // Refresh list
      fetchUsers();
    } catch (err) {
      alert(err.message);
    }
  };

  const getRoleLabel = (role) => {
    if (role === "admin") return { label: "Admin", style: "bg-red-50 text-red-700 border-red-200" };
    if (role === "manager") return { label: "Manager", style: "bg-amber-50 text-amber-700 border-amber-200" };
    return { label: "Sales Rep", style: "bg-blue-50 text-blue-700 border-blue-200" };
  };

  return (
    <div className="w-full h-full flex flex-col p-2 md:p-4 pb-20 animate-fade-in flex-1">
      
      {/* Top Header/Action Bar */}
      <div className="bg-[#f4f7f9] border border-b-0 border-brand-200 p-3 flex items-center justify-between shadow-sm z-20 relative">
        <div>
          <h2 className="text-md font-bold text-brand-800">User Management</h2>
          <p className="text-[11px] text-brand-500">Manage your Energy Center USA CRM roles</p>
        </div>
        <button
          onClick={() => setShowAddForm(!showAddForm)}
          className="flex items-center gap-1.5 bg-[#042558] hover:bg-[#34618d] text-[#C2E8FF] border border-[#507CA9]/30 rounded-sm px-3.5 py-1.5 text-[11px] font-bold uppercase tracking-wider transition-all active:scale-95 cursor-pointer"
        >
          <UserPlus className="w-3.5 h-3.5" />
          {showAddForm ? "Cancel" : "Add User"}
        </button>
      </div>

      <div className="flex flex-col lg:flex-row gap-4 flex-1">
        
        {/* Main User List Section */}
        <div className="bg-white border border-brand-200 overflow-hidden relative flex-1 flex flex-col shadow-sm">
          <div className="overflow-auto flex-1">
            {loading ? (
              <div className="flex flex-col items-center justify-center py-20 gap-2">
                <Loader2 className="w-8 h-8 animate-spin text-brand-600" />
                <span className="text-[12px] text-brand-500 font-medium">Loading user accounts...</span>
              </div>
            ) : error ? (
              <div className="flex flex-col items-center justify-center py-20 text-red-500 gap-2">
                <AlertCircle className="w-10 h-10" />
                <span>{error}</span>
              </div>
            ) : (
              <table className="w-full text-left border-collapse min-w-[500px]">
                <thead>
                  <tr className="h-[32px] bg-[#f4f7f9]">
                    <th className="px-4 py-2 font-semibold text-[13px] text-brand-800 border-b-2 border-r border-brand-200">#</th>
                    <th className="px-4 py-2 font-semibold text-[13px] text-brand-800 border-b-2 border-r border-brand-200">Username</th>
                    <th className="px-4 py-2 font-semibold text-[13px] text-brand-800 border-b-2 border-r border-brand-200">Email Address</th>
                    <th className="px-4 py-2 font-semibold text-[13px] text-brand-800 border-b-2 border-r border-brand-200">Role</th>
                    <th className="px-4 py-2 font-semibold text-[13px] text-brand-800 border-b-2 border-r border-brand-200">Created At</th>
                    <th className="px-4 py-2 font-semibold text-[13px] text-brand-800 border-b-2 text-center">Actions</th>
                  </tr>
                </thead>
                <tbody className="bg-white">
                  {users.map((u, index) => {
                    const roleCfg = getRoleLabel(u.role);
                    const isSelf = u.id === currentUser.id;
                    return (
                      <tr key={u.id} className="h-[36px] hover:bg-brand-50 transition-colors border-b border-brand-100">
                        <td className="px-4 py-2 text-[13px] text-brand-800 border-r border-brand-100">{index + 1}</td>
                        <td className="px-4 py-2 text-[13px] font-semibold text-brand-900 border-r border-brand-100">
                          <div className="flex items-center gap-1.5">
                            {u.username}
                            {isSelf && (
                              <span className="text-[10px] bg-brand-100 text-brand-800 px-1.5 py-0.5 rounded font-bold uppercase tracking-wider scale-90">
                                You
                              </span>
                            )}
                          </div>
                        </td>
                        <td className="px-4 py-2 text-[13px] text-brand-800 border-r border-brand-100">{u.email}</td>
                        <td className="px-4 py-2 border-r border-brand-100">
                          <span className={`inline-flex items-center px-2 py-0.5 border rounded text-[11px] font-medium uppercase tracking-wide ${roleCfg.style}`}>
                            {roleCfg.label}
                          </span>
                        </td>
                        <td className="px-4 py-2 text-[13px] text-brand-800 border-r border-brand-100">
                          {new Date(u.created_at).toLocaleDateString("en-US", { month: "short", day: "numeric", year: "numeric" })}
                        </td>
                        <td className="px-4 py-2 text-center">
                          <button
                            onClick={() => handleDeleteUser(u.id)}
                            disabled={isSelf}
                            title={isSelf ? "Cannot delete yourself" : "Delete User"}
                            className="p-1.5 rounded text-red-500 hover:bg-red-50 disabled:opacity-30 disabled:hover:bg-transparent transition-all active:scale-95 cursor-pointer inline-flex items-center justify-center"
                          >
                            <Trash2 className="w-3.5 h-3.5" />
                          </button>
                        </td>
                      </tr>
                    );
                  })}
                </tbody>
              </table>
            )}
          </div>
        </div>

        {/* Add User Sidebar panel */}
        {showAddForm && (
          <div className="w-full lg:max-w-[340px] bg-white border border-brand-200 p-5 shadow-sm animate-fade-in flex flex-col shrink-0">
            <h3 className="text-md font-bold text-brand-800 mb-4 flex items-center gap-1.5 border-b border-brand-100 pb-2">
              <UserPlus className="w-4 h-4 text-brand-600" />
              Add CRM User
            </h3>

            {formError && (
              <div className="mb-4 p-3 bg-red-50 border border-red-200 rounded-lg text-red-700 text-[12px] flex items-start gap-1.5">
                <AlertCircle className="w-4 h-4 shrink-0 mt-0.5" />
                <span>{formError}</span>
              </div>
            )}

            <form onSubmit={handleCreateUser} className="space-y-4">
              <div>
                <label className="block text-[11px] font-bold text-brand-700 uppercase tracking-wider mb-1.5">
                  Username
                </label>
                <div className="relative">
                  <User className="absolute left-2.5 top-2.5 w-4 h-4 text-brand-400" />
                  <input
                    type="text"
                    required
                    placeholder="Enter username"
                    value={newUsername}
                    onChange={(e) => setNewUsername(e.target.value)}
                    className="w-full pl-9 pr-3 py-1.5 bg-white border border-brand-200 rounded-sm outline-none focus:border-brand-600 text-[13px] text-brand-900"
                  />
                </div>
              </div>

              <div>
                <label className="block text-[11px] font-bold text-brand-700 uppercase tracking-wider mb-1.5">
                  Email Address
                </label>
                <div className="relative">
                  <Mail className="absolute left-2.5 top-2.5 w-4 h-4 text-brand-400" />
                  <input
                    type="email"
                    required
                    placeholder="Enter email address"
                    value={newEmail}
                    onChange={(e) => setNewEmail(e.target.value)}
                    className="w-full pl-9 pr-3 py-1.5 bg-white border border-brand-200 rounded-sm outline-none focus:border-brand-600 text-[13px] text-brand-900"
                  />
                </div>
              </div>

              <div>
                <label className="block text-[11px] font-bold text-brand-700 uppercase tracking-wider mb-1.5">
                  Temporary Password
                </label>
                <div className="relative">
                  <Key className="absolute left-2.5 top-2.5 w-4 h-4 text-brand-400" />
                  <input
                    type="password"
                    required
                    placeholder="Enter password"
                    value={newPassword}
                    onChange={(e) => setNewPassword(e.target.value)}
                    className="w-full pl-9 pr-3 py-1.5 bg-white border border-brand-200 rounded-sm outline-none focus:border-brand-600 text-[13px] text-brand-900"
                  />
                </div>
              </div>

              <div>
                <label className="block text-[11px] font-bold text-brand-700 uppercase tracking-wider mb-1.5">
                  User Role
                </label>
                <div className="relative">
                  <Shield className="absolute left-2.5 top-2.5 w-4 h-4 text-brand-400" />
                  <select
                    value={newRole}
                    onChange={(e) => setNewRole(e.target.value)}
                    className="w-full pl-9 pr-3 py-1.5 bg-white border border-brand-200 rounded-sm outline-none focus:border-brand-600 text-[13px] text-brand-800 cursor-pointer appearance-none"
                  >
                    <option value="sales_rep">Sales Rep</option>
                    <option value="manager">Manager</option>
                    <option value="admin">Admin</option>
                  </select>
                </div>
              </div>

              <div className="pt-2">
                <button
                  type="submit"
                  disabled={submitting}
                  className="w-full py-2 bg-[#042558] hover:bg-[#34618d] text-white font-bold text-[12px] uppercase tracking-wider rounded-sm active:scale-[0.98] transition-all flex items-center justify-center gap-1.5 disabled:opacity-50 cursor-pointer"
                >
                  {submitting ? (
                    <>
                      <Loader2 className="w-3.5 h-3.5 animate-spin" />
                      Saving User...
                    </>
                  ) : (
                    "Create Account"
                  )}
                </button>
              </div>
            </form>
          </div>
        )}

      </div>
    </div>
  );
}
