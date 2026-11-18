import { HttpClient, HttpErrorResponse, HttpHeaders } from '@angular/common/http';
import { Injectable } from '@angular/core';
import { firstValueFrom, Observable } from 'rxjs';
import { Agency, AuditEvent, CampaignCapacity, DomainHealth, HubUser, Mailbox, MailboxTestDetails, MailboxTestSummary, ProviderConfig } from './control-hub.models';

const HOST = location.hostname.toLowerCase();
const IS_LOCAL = HOST === 'localhost' || HOST === '127.0.0.1';
const IS_QA = HOST === 'controlhubqa.scalecarepros.com' || HOST.startsWith('qa.');
const CONFIGURED_API = window.__PULSE_ENV__?.API_BASE_URL?.trim().replace(/\/$/, '');
const API = CONFIGURED_API || (IS_LOCAL
    ? 'http://localhost:5080/api'
    : IS_QA
      ? 'https://qa.ecusabackend.scalecarepros.com/api'
      : 'https://ecusabackend.scalecarepros.com/api');
const MANAGEABLE_MODULES = [
  'overview',
  'prospects',
  'campaigns',
  'dnd',
  'inbox',
  'scraper',
  'activity_logs',
  'settings',
  'settings_account',
  'settings_users',
  'settings_mailboxes',
  'settings_background_services',
];

function normalizedModules(role:string, modules:string[]):string[] {
  if (role === 'Admin') return [...MANAGEABLE_MODULES];
  const selected = MANAGEABLE_MODULES.filter(module => modules.includes(module));
  return selected;
}

export interface HubSession { accessToken: string; expiresAt?: string | null; user: { id: string; username: string; fullName: string; roles: string[] } }
export interface HubDashboard { agencies: Agency[]; users: HubUser[]; mailboxes: Mailbox[]; providers: ProviderConfig[]; activity: AuditEvent[]; domains:DomainHealth[]; campaignCapacity:CampaignCapacity[] }
export interface HubPasswordResult { dashboard:HubDashboard; temporaryPassword:string }

@Injectable({ providedIn: 'root' })
export class ControlHubApi {
  readonly integrationMode = 'Live platform management API';
  readonly environmentName = IS_LOCAL ? 'Local' : IS_QA ? 'QA' : 'Production';
  private token = sessionStorage.getItem('ecusa-control-hub-token');
  private refreshPromise?: Promise<void>;
  constructor(private http: HttpClient) {}
  private options() { return { headers: new HttpHeaders({ Authorization: `Bearer ${this.token}` }) }; }
  private saveSession(session:HubSession){
    this.token=session.accessToken;
    sessionStorage.setItem('ecusa-control-hub-token',session.accessToken);
    if(session.expiresAt)sessionStorage.setItem('ecusa-control-hub-token-expires-at',session.expiresAt);
    sessionStorage.setItem('ecusa-control-hub-user',JSON.stringify(session.user));
  }
  private refreshSession():Promise<void>{
    if(!this.refreshPromise)this.refreshPromise=this.refreshAccessToken().finally(()=>this.refreshPromise=undefined);
    return this.refreshPromise;
  }
  private async refreshAccessToken():Promise<void>{
    const session=await firstValueFrom(this.http.post<HubSession>(`${API}/auth/refresh`,{},{withCredentials:true}));
    if(!session.user.roles.includes('super_admin'))throw new Error('Only SaaS Super Admin accounts can access the Control Hub.');
    this.saveSession(session);
  }
  private tokenNeedsRefresh():boolean{
    const expires=Date.parse(sessionStorage.getItem('ecusa-control-hub-token-expires-at')??'');
    return !this.token||!Number.isFinite(expires)||expires-Date.now()<60_000;
  }
  private async request<T>(factory:()=>Observable<T>,refreshFirst=false):Promise<T>{
    try{
      if(refreshFirst||this.tokenNeedsRefresh())await this.refreshSession();
      return await firstValueFrom(factory());
    }catch(error){
      if(!(error instanceof HttpErrorResponse)||error.status!==401)throw error;
      try{await this.refreshSession();return await firstValueFrom(factory());}
      catch{this.logout();throw new Error('Your Control Hub session expired. Please sign in again.');}
    }
  }

  async login(identifier: string, password: string): Promise<HubSession> {
    try {
      const session = await firstValueFrom(this.http.post<HubSession>(`${API}/auth/login`, { identifier, password }, { withCredentials: true }));
      if (!session.user.roles.includes('super_admin')) throw new Error('Only SaaS Super Admin accounts can access the Control Hub.');
      this.saveSession(session);
      return session;
    } catch (error) {
      if (error instanceof Error && error.message.startsWith('Only SaaS')) throw error;
      if (error instanceof HttpErrorResponse && error.status === 0) throw new Error('The authentication service is unavailable.');
      throw new Error('The credentials are invalid or this account is not a SaaS Super Admin.');
    }
  }
  restoreUser() { try { return JSON.parse(sessionStorage.getItem('ecusa-control-hub-user') ?? 'null'); } catch { return null; } }
  logout() { this.token = null; sessionStorage.removeItem('ecusa-control-hub-token'); sessionStorage.removeItem('ecusa-control-hub-token-expires-at'); sessionStorage.removeItem('ecusa-control-hub-user'); }
  dashboard(){return this.request(()=>this.http.get<HubDashboard>(`${API}/control-hub/dashboard`,this.options()));}
  createCompany(request:{name:string;slug:string;plan:string;emailLimit:number;leadLimit:number}){return this.request(()=>this.http.post<HubDashboard>(`${API}/control-hub/companies`,request,this.options()));}
  updateCompany(agency:Agency){return this.request(()=>this.http.patch<HubDashboard>(`${API}/control-hub/companies/${agency.id}`,{name:agency.name,slug:agency.slug,status:agency.status,plan:agency.plan,emailLimit:agency.emailLimit,leadLimit:agency.leadLimit},this.options()));}
  archiveCompany(id:string){return this.request(()=>this.http.delete<HubDashboard>(`${API}/control-hub/companies/${id}`,this.options()));}
  websiteAccess(){return this.request(()=>this.http.get<{id:string;name:string;enabled:boolean}[]>(`${API}/control-hub/website-leads`,this.options()));}
  setWebsiteAccess(id:string,enabled:boolean){return this.request(()=>this.http.put(`${API}/control-hub/website-leads/${id}`,{enabled},this.options()));}
  createUser(request:any){return this.request(()=>this.http.post<HubPasswordResult>(`${API}/control-hub/users`,{...request,dailyLeadLimit:null,modules:normalizedModules(request.role,request.modules)},this.options()));}
  updateUser(user:HubUser){return this.request(()=>this.http.patch<HubDashboard>(`${API}/control-hub/users/${user.id}`,{companyId:user.companyId,role:user.role,isActive:user.status==='Active',dailyLeadLimit:null,modules:normalizedModules(user.role,user.modules)},this.options()),true);}
  archiveUser(user:HubUser){return this.request(()=>this.http.delete<HubDashboard>(`${API}/control-hub/users/${user.id}?companyId=${user.companyId}`,this.options()));}
  resetUserPassword(user:HubUser){return this.request(()=>this.http.post<HubPasswordResult>(`${API}/control-hub/users/${user.id}/reset-password`,{},this.options()));}
  createMailbox(request:any){return this.request(()=>this.http.post<HubDashboard>(`${API}/control-hub/mailboxes`,request,this.options()));}
  updateMailbox(mailbox:Mailbox){return this.request(()=>this.http.patch<HubDashboard>(`${API}/control-hub/mailboxes/${mailbox.id}`,{dailySendingLimit:mailbox.limit,status:mailbox.status},this.options()));}
  archiveMailbox(mailbox:Mailbox){return this.request(()=>this.http.delete<HubDashboard>(`${API}/control-hub/mailboxes/${mailbox.id}`,this.options()));}
  removeMailbox(mailbox:Mailbox){return this.request(()=>this.http.delete<HubDashboard>(`${API}/control-hub/mailboxes/${mailbox.id}/permanent`,this.options()));}
  createMailboxTest(mailbox:Mailbox,request:{recipients:string[];subject:string;body:string;trackedUrl:string|null;linkLabel:string|null}){return this.request(()=>this.http.post<MailboxTestDetails>(`${API}/control-hub/mailboxes/${mailbox.id}/tests`,request,this.options()));}
  mailboxTests(mailbox:Mailbox){return this.request(()=>this.http.get<MailboxTestSummary[]>(`${API}/control-hub/mailboxes/${mailbox.id}/tests`,this.options()));}
  mailboxTest(mailbox:Mailbox,id:number){return this.request(()=>this.http.get<MailboxTestDetails>(`${API}/control-hub/mailboxes/${mailbox.id}/tests/${id}`,this.options()));}
  updateProvider(request:any){return this.request(()=>this.http.put<HubDashboard>(`${API}/control-hub/provider`,request,this.options()));}
}
