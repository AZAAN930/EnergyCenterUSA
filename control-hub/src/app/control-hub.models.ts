export type HubPage = 'overview' | 'companies' | 'users' | 'mailboxes' | 'providers' | 'activity';
export type Health = 'healthy' | 'warning' | 'critical';

export interface Agency {
  id: string; name: string; slug: string; status: 'active' | 'suspended' | 'deactivated'; plan: string;
  users: number; mailboxes: number; emailsSent: number; emailLimit: number;
  leadsFound: number; leadLimit: number; health: Health; theme: string;
}
export interface HubUser { id: string; companyId:string; username:string; name: string; email: string; agency: string; role: 'Admin' | 'User'; status: 'Active' | 'Suspended'; mustChangePassword:boolean; dailyLeadLimit:number|null; lastLogin: string|null; modules:string[]; }
export interface Mailbox { id: string; companyId:string; email: string; agency: string; provider: string; health: Health; status:'connected'|'disabled'|'error'; sent: number; limit: number; lastSync: string|null; providerStatus?:string|null; warmupStatus?:string|null; deliverabilityScore?:number|null; }
export interface DomainHealth { domain:string; health:Health; status:string; spf:string; dkim:string; dmarc:string; deliverabilityScore:number|null; checkedAt:string; agencies:string[]; }
export interface ProviderConfig { id: string; agency: string; discovery: string; ai: string; model: string; googleKey: boolean; aiKey: boolean; lastChecked: string|null; health: Health; }
export interface AuditEvent { id: string|number; time: string; agency: string; actor: string; module: string; action: string; target: string; severity: 'info' | 'warning' | 'critical'; }
