export type HubPage = 'overview' | 'companies' | 'users' | 'mailboxes' | 'providers' | 'activity';
export type Health = 'healthy' | 'warning' | 'critical';

export interface Agency {
  id: string; name: string; slug: string; status: 'active' | 'suspended' | 'deactivated'; plan: string;
  users: number; mailboxes: number; emailsSent: number; emailLimit: number;
  leadsFound: number; leadLimit: number; health: Health; theme: string;
}
export interface HubUser { id: string; name: string; email: string; agency: string; role: 'Admin' | 'User'; status: 'Active' | 'Suspended'; lastLogin: string|null; }
export interface Mailbox { id: string; email: string; agency: string; provider: string; health: Health; sent: number; limit: number; lastSync: string|null; }
export interface ProviderConfig { id: string; agency: string; discovery: string; ai: string; model: string; googleKey: boolean; aiKey: boolean; lastChecked: string|null; health: Health; }
export interface AuditEvent { id: string|number; time: string; agency: string; actor: string; action: string; target: string; severity: 'info' | 'warning' | 'critical'; }
