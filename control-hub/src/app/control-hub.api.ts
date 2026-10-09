import { HttpClient, HttpErrorResponse } from '@angular/common/http';
import { Injectable } from '@angular/core';
import { firstValueFrom } from 'rxjs';
import { Agency, AuditEvent, HubUser, Mailbox, ProviderConfig } from './control-hub.models';

const API = ['localhost', '127.0.0.1'].includes(location.hostname)
  ? 'http://localhost:5080/api' : 'https://ecusabackend.scalecarepros.com/api';

export interface HubSession { accessToken: string; user: { id: string; username: string; fullName: string; roles: string[] } }

@Injectable({ providedIn: 'root' })
export class ControlHubApi {
  readonly integrationMode = 'Frontend preview — management endpoints will be wired next';
  private token = sessionStorage.getItem('ecusa-control-hub-token');
  constructor(private http: HttpClient) {}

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

  // These preview records define the frontend contracts. Replace each method with its corresponding
  // /api/control-hub endpoint when the management API is introduced.
  agencies(): Agency[] { return [
    { id:'ag-1',name:'Energy Center USA',slug:'energy-center-usa',status:'active',plan:'Scale',users:18,mailboxes:7,emailsSent:8240,emailLimit:12000,leadsFound:3280,leadLimit:5000,health:'healthy',theme:'Emerald' },
    { id:'ag-2',name:'Northstar Solar',slug:'northstar-solar',status:'active',plan:'Growth',users:9,mailboxes:4,emailsSent:3710,emailLimit:5000,leadsFound:1810,leadLimit:2500,health:'warning',theme:'Ocean' },
    { id:'ag-3',name:'Apex Roofing Group',slug:'apex-roofing',status:'active',plan:'Growth',users:6,mailboxes:3,emailsSent:1940,emailLimit:4000,leadsFound:940,leadLimit:1800,health:'healthy',theme:'Royal Blue' },
    { id:'ag-4',name:'BrightGrid Partners',slug:'brightgrid',status:'suspended',plan:'Starter',users:3,mailboxes:1,emailsSent:0,emailLimit:1000,leadsFound:0,leadLimit:500,health:'critical',theme:'Slate' }
  ]; }
  users(): HubUser[] { return [
    {id:'u1',name:'QA Administrator',email:'qa@ecusa.com',agency:'Energy Center USA',role:'Admin',status:'Active',lastLogin:'4 min ago'},
    {id:'u2',name:'Sarah Malik',email:'sarah@northstar.com',agency:'Northstar Solar',role:'Admin',status:'Active',lastLogin:'38 min ago'},
    {id:'u3',name:'Daniel Brooks',email:'daniel@apex.com',agency:'Apex Roofing Group',role:'User',status:'Active',lastLogin:'2 hours ago'},
    {id:'u4',name:'Amelia Stone',email:'amelia@brightgrid.com',agency:'BrightGrid Partners',role:'Admin',status:'Suspended',lastLogin:'12 days ago'}
  ]; }
  mailboxes(): Mailbox[] { return [
    {id:'m1',email:'outreach@energycenterusa.com',agency:'Energy Center USA',provider:'Google Workspace',health:'healthy',sent:812,limit:1200,lastSync:'1 min ago'},
    {id:'m2',email:'leads@northstarsolar.com',agency:'Northstar Solar',provider:'Microsoft 365',health:'warning',sent:474,limit:500,lastSync:'18 min ago'},
    {id:'m3',email:'sales@apexroofing.com',agency:'Apex Roofing Group',provider:'Google Workspace',health:'healthy',sent:216,limit:600,lastSync:'3 min ago'},
    {id:'m4',email:'hello@brightgrid.com',agency:'BrightGrid Partners',provider:'Custom SMTP',health:'critical',sent:0,limit:250,lastSync:'3 days ago'}
  ]; }
  providers(): ProviderConfig[] { return [
    {id:'p1',agency:'Energy Center USA',discovery:'Google Places',ai:'Groq',model:'openai/gpt-oss-120b',googleKey:true,aiKey:true,lastChecked:'2 min ago',health:'healthy'},
    {id:'p2',agency:'Northstar Solar',discovery:'Google Places',ai:'Groq',model:'openai/gpt-oss-20b',googleKey:true,aiKey:true,lastChecked:'14 min ago',health:'warning'},
    {id:'p3',agency:'Apex Roofing Group',discovery:'Google Places',ai:'Gemini',model:'gemini-2.5-flash',googleKey:true,aiKey:false,lastChecked:'1 hour ago',health:'critical'}
  ]; }
  activity(): AuditEvent[] { return [
    {id:'a1',time:'Today, 10:42',agency:'Energy Center USA',actor:'SaaS Super Admin',action:'Updated email limit',target:'12,000 emails/day',severity:'info'},
    {id:'a2',time:'Today, 10:18',agency:'Northstar Solar',actor:'System monitor',action:'Mailbox nearing limit',target:'leads@northstarsolar.com',severity:'warning'},
    {id:'a3',time:'Today, 09:31',agency:'Apex Roofing Group',actor:'Sarah Malik',action:'AI key validation failed',target:'Gemini provider',severity:'critical'},
    {id:'a4',time:'Yesterday, 18:05',agency:'BrightGrid Partners',actor:'SaaS Super Admin',action:'Suspended company',target:'BrightGrid Partners',severity:'warning'},
    {id:'a5',time:'Yesterday, 16:44',agency:'Energy Center USA',actor:'QA Administrator',action:'Connected mailbox',target:'outreach@energycenterusa.com',severity:'info'}
  ]; }
}
