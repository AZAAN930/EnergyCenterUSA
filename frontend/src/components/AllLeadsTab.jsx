import React, { useState, useEffect } from "react";

export default function AllLeadsTab({ leads, onViewLead, onTriggerScrape }) {
  const [searchTerm, setSearchTerm] = useState("");
  const [statusFilter, setStatusFilter] = useState("");
  const [sortField, setSortField] = useState(null);
  const [sortDirection, setSortDirection] = useState("asc");
  const [visibleCount, setVisibleCount] = useState(25);

  useEffect(() => {
    setVisibleCount(25);
  }, [searchTerm, statusFilter]);


  // Filtered Leads logic
  const filteredLeads = leads.filter((lead) => {
    const matchSearch =
      lead.name.toLowerCase().includes(searchTerm.toLowerCase()) ||
      lead.email.toLowerCase().includes(searchTerm.toLowerCase()) ||
      lead.zip.includes(searchTerm);

    const matchStatus = statusFilter === "" || lead.status.toLowerCase() === statusFilter.toLowerCase();

    return matchSearch && matchStatus;
  });

  const handleSort = (field) => {
    if (sortField === field) {
      if (sortDirection === "asc") setSortDirection("desc");
      else setSortField(null);
    } else {
      setSortField(field);
      setSortDirection("asc");
    }
  };

  const sortedLeads = [...filteredLeads].sort((a, b) => {
    if (!sortField) return 0;
    const aValue = String(a[sortField]).toLowerCase();
    const bValue = String(b[sortField]).toLowerCase();
    if (aValue < bValue) return sortDirection === "asc" ? -1 : 1;
    if (aValue > bValue) return sortDirection === "asc" ? 1 : -1;
    return 0;
  });

  const displayedLeads = sortedLeads.slice(0, visibleCount);

  // Type Badge Colors
  const getTypeColor = (type) => {
    return "border-brand-600 text-brand-800 bg-brand-100/30";
  };

  // Status Dot & Text Colors
  const getStatusStyle = (status) => {
    const s = status.toLowerCase();
    if (s === "new") return { dot: "#507CA9", text: "#042558" };
    if (s === "contacted") return { dot: "#D97706", text: "#B45309" };
    if (s === "qualified") return { dot: "#16A34A", text: "#15803D" };
    if (s === "closed") return { dot: "#7E9FC8", text: "#7E9FC8" };
    return { dot: "#7E9FC8", text: "#7E9FC8" };
  };

    const renderSortableHeader = (label, field, className = "") => (
      <th 
        className={`px-3 py-2 font-semibold text-[13px] text-brand-800 whitespace-nowrap cursor-pointer hover:bg-brand-100 transition-colors select-none border-b-2 border-r border-t border-brand-200 bg-[#f4f7f9] sticky top-0 z-30 ${className}`}
        onClick={() => handleSort(field)}
      >
        <div className="flex items-center gap-1">
          {label}
          {sortField === field ? (
            <span className="material-symbols-outlined text-[14px]">
              {sortDirection === 'asc' ? 'arrow_upward' : 'arrow_downward'}
            </span>
          ) : (
            <span className="material-symbols-outlined text-[14px] opacity-0 group-hover:opacity-100 transition-opacity">
              sort
            </span>
          )}
        </div>
      </th>
    );

    return (
      <div className="w-full h-full flex flex-col p-2 md:p-4 pb-20 animate-fade-in flex-1">
        {/* Search and Filters Toolbar */}
        <div className="bg-[#f4f7f9] border border-b-0 border-brand-200 p-2 flex flex-col md:flex-row md:items-center justify-between gap-2 shadow-sm z-20 relative">
          
          {/* Search Input */}
          <div className="relative w-full md:max-w-sm flex items-center">
            <span className="material-symbols-outlined absolute left-2 text-brand-400 text-[16px] pointer-events-none">
              search
            </span>
            <input
              type="text"
              value={searchTerm}
              onChange={(e) => setSearchTerm(e.target.value)}
              placeholder="Search prospects..."
              className="w-full pl-8 pr-2 py-1 bg-white border border-brand-200 rounded-sm outline-none focus:border-brand-600 text-[13px] text-brand-900 placeholder-brand-400 transition-shadow"
            />
          </div>

          {/* Filters Dropdown & Reset */}
          <div className="flex items-center justify-between md:justify-end gap-2 w-full md:w-auto">
            {(searchTerm !== "" || statusFilter !== "") && (
              <button
                onClick={() => { setStatusFilter(""); setSearchTerm(""); }}
                className="flex items-center gap-1 text-brand-600 hover:text-brand-900 px-2 py-1 bg-white border border-brand-200 rounded-sm transition-colors text-[11px] uppercase font-bold active:scale-95 cursor-pointer"
              >
                <span className="material-symbols-outlined text-[14px]">restart_alt</span>
                Reset
              </button>
            )}

            <div className="relative w-full md:w-auto flex items-center">
              <select
                value={statusFilter}
                onChange={(e) => setStatusFilter(e.target.value)}
                className="appearance-none bg-white border border-brand-200 rounded-sm pl-2 pr-6 py-1 text-[13px] text-brand-800 outline-none focus:border-brand-600 transition-shadow cursor-pointer w-full min-w-[120px]"
              >
                <option value="">All Statuses</option>
                <option value="new">New</option>
                <option value="contacted">Contacted</option>
                <option value="qualified">Qualified</option>
                <option value="closed">Closed</option>
              </select>
              <span className="material-symbols-outlined absolute right-1.5 text-brand-400 text-[16px] pointer-events-none">
                expand_more
              </span>
            </div>
          </div>
        </div>

        {/* Leads Table Container */}
        <div className="bg-white rounded-none border border-brand-200 overflow-hidden transition-all duration-150 relative w-full flex-1 flex flex-col shadow-sm">
          <div className="overflow-auto flex-1">
            <table className="w-full text-left border-collapse min-w-[700px]">
              <thead className="sticky top-0 z-40">
                <tr className="h-[32px]">
                  <th className="px-3 py-2 font-semibold text-[13px] text-brand-800 whitespace-nowrap w-[40px] text-center sticky top-0 left-0 bg-[#f4f7f9] z-50 md:relative md:left-auto border-b-2 border-r border-t border-l border-brand-200">#</th>
                  {renderSortableHeader("Name", "name", "sticky left-[40px] bg-[#f4f7f9] z-50 shadow-[2px_0_8px_rgba(0,0,0,0.06)] md:relative md:left-auto md:shadow-none")}
                  {renderSortableHeader("Zipcode", "zip")}
                  {renderSortableHeader("Type", "businessType")}
                  {renderSortableHeader("Phone", "phone")}
                  {renderSortableHeader("Email", "email")}
                  {renderSortableHeader("Status", "status")}
                  {renderSortableHeader("Date", "dateAdded")}
                  <th className="px-3 py-2 font-semibold text-[13px] text-brand-800 whitespace-nowrap text-center bg-[#f4f7f9] sticky top-0 z-30 border-b-2 border-r border-t border-brand-200">Action</th>
                </tr>
              </thead>
              <tbody className="bg-white">
                {sortedLeads.length > 0 ? (
                  displayedLeads.map((lead, index) => {
                    const statusStyle = getStatusStyle(lead.status);
                    return (
                      <tr key={lead.id} className="h-[32px] hover:bg-brand-50 transition-colors duration-75 group">
                        {/* Numbering */}
                        <td className="px-3 py-1.5 text-[13px] text-brand-800 text-center sticky left-0 bg-white group-hover:bg-brand-50 md:group-hover:bg-transparent transition-colors z-10 w-[40px] md:relative md:left-auto md:bg-transparent border border-brand-200">
                          {index + 1}
                        </td>

                        {/* Name */}
                        <td className="px-3 py-1.5 text-[13px] font-semibold text-brand-900 sticky left-[40px] bg-white group-hover:bg-brand-50 md:bg-transparent transition-colors z-10 shadow-[2px_0_8px_rgba(0,0,0,0.06)] md:relative md:left-auto md:shadow-none whitespace-nowrap truncate max-w-[140px] md:max-w-none border border-brand-200">
                          {lead.name}
                        </td>

                        {/* Zip */}
                        <td className="px-3 py-1.5 text-[13px] text-brand-800 whitespace-nowrap border border-brand-200">
                          {lead.zip}
                        </td>

                        {/* Business type */}
                        <td className="px-3 py-1.5 whitespace-nowrap border border-brand-200">
                          <span className={`inline-flex items-center px-2 py-0.5 rounded text-[11px] font-medium whitespace-nowrap ${getTypeColor(lead.businessType)}`}>
                            {lead.businessType}
                          </span>
                        </td>

                        {/* Phone */}
                        <td className="px-3 py-1.5 text-[13px] text-brand-800 whitespace-nowrap border border-brand-200">
                          {lead.phone}
                        </td>

                        {/* Email */}
                        <td className="px-3 py-1.5 text-[13px] text-brand-800 whitespace-nowrap truncate max-w-[180px] border border-brand-200" title={lead.email}>
                          {lead.email}
                        </td>

                        {/* Status */}
                        <td className="px-3 py-1.5 whitespace-nowrap border border-brand-200">
                          <div className="flex items-center gap-1.5">
                            <span className="w-1.5 h-1.5 rounded-full" style={{ backgroundColor: statusStyle.dot }}></span>
                            <span className="text-[13px] capitalize font-medium" style={{ color: statusStyle.text }}>{lead.status}</span>
                          </div>
                        </td>

                        {/* Date added */}
                        <td className="px-3 py-1.5 text-[13px] text-brand-800 whitespace-nowrap border border-brand-200">
                          {lead.dateAdded}
                        </td>

                        {/* View Action Link */}
                        <td className="px-3 py-1.5 text-center whitespace-nowrap border border-brand-200">
                          <div className="flex justify-center">
                            <button
                              onClick={() => onViewLead(lead)}
                              className="w-[24px] h-[24px] rounded-sm text-brand-600 hover:bg-brand-200 hover:text-brand-900 flex items-center justify-center transition-all duration-150 cursor-pointer"
                              title="View Prospect"
                            >
                              <span className="material-symbols-outlined text-[16px]">visibility</span>
                            </button>
                          </div>
                        </td>
                      </tr>
                    );
                  })
                ) : (
                  <tr>
                    <td colSpan={9} className="py-20 text-center">
                      <div className="flex flex-col items-center justify-center px-4">
                        <span className="material-symbols-outlined text-[48px] text-brand-400 mb-4">search_off</span>
                        <h3 className="text-md font-medium text-brand-900 mb-1">No prospects found</h3>
                        <p className="text-md text-brand-800">Try adjusting your search or filters</p>
                      </div>
                    </td>
                  </tr>
                )}
              </tbody>
            </table>
          </div>

          {/* Load More Button In Panel */}
          {sortedLeads.length > visibleCount && (
            <div className="bg-[#f4f7f9] border-t border-brand-200 p-2 flex justify-end shrink-0 z-30">
              <button
                onClick={() => setVisibleCount(prev => prev + 25)}
                className="bg-[#042558] text-[#C2E8FF] hover:bg-[#34618d] border border-[#507CA9]/30 rounded-sm px-3 py-1 text-[11px] font-bold uppercase tracking-wider transition-all active:scale-95 cursor-pointer flex items-center gap-1.5"
              >
                <span className="material-symbols-outlined text-[14px]">expand_content</span>
                Load More
              </button>
            </div>
          )}
        </div>
      </div>
    );
}
