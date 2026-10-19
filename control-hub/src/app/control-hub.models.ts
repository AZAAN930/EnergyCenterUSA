export type HubPage = 'overview' | 'companies' | 'users' | 'mailboxes' | 'capacity' | 'providers' | 'activity';
export type Health = 'healthy' | 'warning' | 'critical';

export interface Agency {
  id: string; name: string; slug: string; status: 'active' | 'suspended' | 'deactivated'; plan: string;
  users: number; mailboxes: number; emailsSent: number; emailLimit: number;
  leadsFound: number; leadLimit: number; health: Health; theme: string;
}
export interface HubUser { id: string; companyId:string; username:string; name: string; email: string; agency: string; role: 'Admin' | 'User'; status: 'Active' | 'Suspended'; mustChangePassword:boolean; dailyLeadLimit:number|null; lastLogin: string|null; modules:string[]; }
export interface Mailbox { id: string; companyId:string; email: string; agency: string; provider: string; health: Health; status:'connected'|'disabled'|'error'; sent: number; limit: number; lastSync: string|null; providerStatus?:string|null; warmupStatus?:string|null; deliverabilityScore?:number|null; senderName:string; imapHost:string; imapPort:number; imapSecurity:'ssl_tls'|'starttls'; imapUsername:string; smtpHost:string; smtpPort:number; smtpSecurity:'ssl_tls'|'starttls'; useImapCredentials:boolean; smtpUsername:string|null; affectedCampaigns:number; affectedProspects:number; }
export interface MailboxTestSummary { id:number; mailboxId:string|null; mailboxEmail:string; status:'queued'|'running'|'completed'; createdAt:string; completedAt:string|null; audienceCount:number; sentCount:number; openCount:number; replyCount:number; bounceCount:number; unsubscribeCount:number; completedCount:number; clickCount:number; totalClicks:number; automatedCount:number; uncertainCount:number; }
export interface MailboxTestRecipient { id:number; email:string; status:string; sentAt:string|null; opened:boolean; clicked:boolean; repliedAt:string|null; bouncedAt:string|null; unsubscribedAt:string|null; errorMessage:string|null; unsubscribeFeedbackCode:string|null; unsubscribeFeedbackText:string|null; unsubscribeFeedbackAt:string|null; }
export interface MailboxTestDetails { summary:MailboxTestSummary; subject:string; body:string; trackedUrl:string|null; linkLabel:string|null; recipients:MailboxTestRecipient[]; }
export interface CampaignMailboxCapacity { id:string; email:string; status:string; selected:boolean; sentToday:number; limit:number; campaignSentToday:number; assignedProspects:number; waitingProspects:number; }
export interface CampaignCapacity { id:number; companyId:string; agency:string; name:string; status:string; sentToday:number; limit:number; companySentToday:number; companyLimit:number; waitingProspects:number; mailboxes:CampaignMailboxCapacity[]; }
export interface DomainHealth { domain:string; health:Health; status:string; spf:string; dkim:string; dmarc:string; deliverabilityScore:number|null; checkedAt:string; agencies:string[]; }
export interface ProviderConfig { id: string; agency: string; discovery: string; ai: string; model: string; googleKey: boolean; aiKey: boolean; lastChecked: string|null; health: Health; }
export interface AuditEvent { id: string|number; time: string; agency: string; actor: string; module: string; action: string; target: string; severity: 'info' | 'warning' | 'critical'; }
