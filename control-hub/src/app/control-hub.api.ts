import { HttpClient, HttpErrorResponse, HttpHeaders } from '@angular/common/http';
import { Injectable } from '@angular/core';
import { firstValueFrom } from 'rxjs';
import { Agency, AuditEvent, HubUser, Mailbox, ProviderConfig } from './control-hub.models';

const QA_HOSTS = ['localhost', '127.0.0.1', 'controlhubqa.scalecarepros.com'];
const IS_QA = QA_HOSTS.includes(location.hostname.toLowerCase()) || location.hostname.toLowerCase().startsWith('qa.');
const API = IS_QA
    ? 'https://qa.ecusabackend.scalecarepros.com/api'
    : 'https://ecusabackend.scalecarepros.com/api';

export interface HubSession { accessToken: string; user: { id: string; username: string; fullName: string; roles: string[] } }
export interface HubDashboard { agencies: Agency[]; users: HubUser[]; mailboxes: Mailbox[]; providers: ProviderConfig[]; activity: AuditEvent[] }
export interface HubPasswordResult { dashboard:HubDashboard; temporaryPassword:string }

@Injectable({ providedIn: 'root' })
export class ControlHubApi {
  readonly integrationMode = 'Live platform management API';
  readonly environmentName = IS_QA ? 'QA' : 'Production';
  private token = sessionStorage.getItem('ecusa-control-hub-token');
  constructor(private http: HttpClient) {}
  private options() { return { headers: new HttpHeaders({ Authorization: `Bearer ${this.token}` }) }; }

  async login(identifier: string, password: string): Promise<HubSession> {
    try {
      const session = await firstValueFrom(this.http.post<HubSession>(`${API}/auth/login`, { identifier, password }, { withCredentials: true }));
      if (!session.user.roles.includes('super_admin')) throw new Error('Only SaaS Super Admin accounts can access the Control Hub.');
      this.token = session.accessToken;
      sessionStorage.setItem('ecusa-control-hub-token', session.accessToken);
      sessionStorage.setItem('ecusa-control-hub-user', JSON.stringify(session.user));
      return session;
    } catch (error) {
      if (error instanceof Error && error.message.startsWith('Only SaaS')) throw error;
      if (error instanceof HttpErrorResponse && error.status === 0) throw new Error('The authentication service is unavailable.');
      throw new Error('The credentials are invalid or this account is not a SaaS Super Admin.');
    }
  }
  restoreUser() { try { return JSON.parse(sessionStorage.getItem('ecusa-control-hub-user') ?? 'null'); } catch { return null; } }
  logout() { this.token = null; sessionStorage.removeItem('ecusa-control-hub-token'); sessionStorage.removeItem('ecusa-control-hub-user'); }
  dashboard() { return firstValueFrom(this.http.get<HubDashboard>(`${API}/control-hub/dashboard`, this.options())); }
  createCompany(request: {name:string;slug:string;plan:string;emailLimit:number;leadLimit:number}) { return firstValueFrom(this.http.post<HubDashboard>(`${API}/control-hub/companies`, request, this.options())); }
  updateCompany(agency: Agency) { return firstValueFrom(this.http.patch<HubDashboard>(`${API}/control-hub/companies/${agency.id}`, {name:agency.name,slug:agency.slug,status:agency.status,plan:agency.plan,emailLimit:agency.emailLimit,leadLimit:agency.leadLimit}, this.options())); }
  archiveCompany(id: string) { return firstValueFrom(this.http.delete<HubDashboard>(`${API}/control-hub/companies/${id}`, this.options())); }
  createUser(request:any){return firstValueFrom(this.http.post<HubPasswordResult>(`${API}/control-hub/users`,request,this.options()));}
  updateUser(user:HubUser){return firstValueFrom(this.http.patch<HubDashboard>(`${API}/control-hub/users/${user.id}`,{companyId:user.companyId,role:user.role,isActive:user.status==='Active',dailyLeadLimit:user.dailyLeadLimit,modules:user.modules},this.options()));}
  archiveUser(user:HubUser){return firstValueFrom(this.http.delete<HubDashboard>(`${API}/control-hub/users/${user.id}?companyId=${user.companyId}`,this.options()));}
  resetUserPassword(user:HubUser){return firstValueFrom(this.http.post<HubPasswordResult>(`${API}/control-hub/users/${user.id}/reset-password`,{},this.options()));}
  createMailbox(request:any){return firstValueFrom(this.http.post<HubDashboard>(`${API}/control-hub/mailboxes`,request,this.options()));}
  updateMailbox(mailbox:Mailbox){return firstValueFrom(this.http.patch<HubDashboard>(`${API}/control-hub/mailboxes/${mailbox.id}`,{dailySendingLimit:mailbox.limit,status:mailbox.status},this.options()));}
  archiveMailbox(mailbox:Mailbox){return firstValueFrom(this.http.delete<HubDashboard>(`${API}/control-hub/mailboxes/${mailbox.id}`,this.options()));}
  updateProvider(request:any){return firstValueFrom(this.http.put<HubDashboard>(`${API}/control-hub/provider`,request,this.options()));}
}
