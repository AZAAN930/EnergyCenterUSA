import { CommonModule } from '@angular/common';
import { Component, computed, inject, signal } from '@angular/core';
import { FormsModule } from '@angular/forms';
import { ControlHubApi } from './control-hub.api';
import { Agency, HubPage } from './control-hub.models';

@Component({
  selector: 'hub-root', standalone: true, imports: [CommonModule, FormsModule],
  templateUrl: './control-hub.app.html', styleUrl: './control-hub.app.scss'
})
export class ControlHubApp {
  readonly api = inject(ControlHubApi);
  readonly pages: { id: HubPage; label: string; icon: string }[] = [
    {id:'overview',label:'Overview',icon:'⌂'}, {id:'companies',label:'Companies',icon:'▦'},
    {id:'users',label:'User Management',icon:'♙'}, {id:'mailboxes',label:'Mailbox Health',icon:'✉'},
    {id:'providers',label:'Providers & API Keys',icon:'⌁'}, {id:'activity',label:'Agency Activity',icon:'◷'}
  ];
  readonly activePage = signal<HubPage>('overview');
  readonly user = signal<any>(this.api.restoreUser());
  readonly loginId = signal(''); readonly password = signal(''); readonly loginError = signal(''); readonly loginBusy = signal(false);
  readonly search = signal(''); readonly agencyFilter = signal('All agencies'); readonly healthFilter = signal('All health');
  readonly dark = signal(localStorage.getItem('control-hub-mode') !== 'light');
  readonly sidebarCollapsed = signal(false); readonly createOpen = signal(false); readonly selectedAgency = signal<Agency|null>(null);
  readonly agencies = signal(this.api.agencies()); readonly users = signal(this.api.users()); readonly mailboxes = signal(this.api.mailboxes());
  readonly providers = signal(this.api.providers()); readonly activity = signal(this.api.activity());
  readonly newAgency = { name:'', slug:'', plan:'Growth', emailLimit:5000, leadLimit:2500 };
  readonly agencyNames = computed(() => ['All agencies', ...this.agencies().map(x=>x.name)]);
  readonly filteredAgencies = computed(() => this.agencies().filter(x => this.match(x.name+' '+x.slug) && this.healthMatches(x.health)));
  readonly filteredUsers = computed(() => this.users().filter(x => this.agencyMatches(x.agency) && this.match(x.name+' '+x.email+' '+x.agency)));
  readonly filteredMailboxes = computed(() => this.mailboxes().filter(x => this.agencyMatches(x.agency) && this.healthMatches(x.health) && this.match(x.email+' '+x.agency)));
  readonly filteredProviders = computed(() => this.providers().filter(x => this.agencyMatches(x.agency) && this.healthMatches(x.health) && this.match(x.agency+' '+x.discovery+' '+x.ai)));
  readonly filteredActivity = computed(() => this.activity().filter(x => this.agencyMatches(x.agency) && this.match(x.actor+' '+x.action+' '+x.target+' '+x.agency)));
  readonly attentionActivity = computed(() => this.activity().filter(x => x.severity !== 'info').slice(0, 4));
  readonly activeAgencyCount = computed(() => this.agencies().filter(x => x.status === 'active').length);
  readonly suspendedAgencyCount = computed(() => this.agencies().filter(x => x.status === 'suspended').length);
  readonly totals = computed(() => ({
    companies:this.agencies().length, users:this.agencies().reduce((n,x)=>n+x.users,0), mailboxes:this.agencies().reduce((n,x)=>n+x.mailboxes,0),
    emails:this.agencies().reduce((n,x)=>n+x.emailsSent,0), leads:this.agencies().reduce((n,x)=>n+x.leadsFound,0),
    alerts:this.mailboxes().filter(x=>x.health!=='healthy').length+this.providers().filter(x=>x.health!=='healthy').length
  }));

  constructor() { document.documentElement.classList.toggle('light-hub', !this.dark()); }
  async login() { this.loginBusy.set(true); this.loginError.set(''); try { this.user.set((await this.api.login(this.loginId(),this.password())).user); } catch(e) { this.loginError.set(e instanceof Error?e.message:'Login failed.'); } finally { this.loginBusy.set(false); } }
  logout() { this.api.logout(); this.user.set(null); this.password.set(''); }
  navigate(page: HubPage) { this.activePage.set(page); this.search.set(''); }
  toggleMode() { this.dark.update(x=>!x); document.documentElement.classList.toggle('light-hub',!this.dark()); localStorage.setItem('control-hub-mode',this.dark()?'dark':'light'); }
  pageTitle() { return this.pages.find(x=>x.id===this.activePage())?.label ?? 'Control Hub'; }
  private match(value:string) { return !this.search().trim() || value.toLowerCase().includes(this.search().trim().toLowerCase()); }
  private agencyMatches(name:string) { return this.agencyFilter()==='All agencies'||this.agencyFilter()===name; }
  private healthMatches(health:string) { return this.healthFilter()==='All health'||this.healthFilter().toLowerCase()===health; }
  percent(value:number,total:number) { return total ? Math.min(100,Math.round(value/total*100)) : 0; }
  createAgency() {
    if(!this.newAgency.name.trim()) return;
    const agency:Agency={id:crypto.randomUUID(),name:this.newAgency.name.trim(),slug:this.newAgency.slug.trim()||this.newAgency.name.toLowerCase().replace(/[^a-z0-9]+/g,'-'),status:'active',plan:this.newAgency.plan,users:1,mailboxes:0,emailsSent:0,emailLimit:this.newAgency.emailLimit,leadsFound:0,leadLimit:this.newAgency.leadLimit,health:'healthy',theme:'Emerald'};
    this.agencies.update(items=>[agency,...items]); this.createOpen.set(false); this.selectedAgency.set(agency);
    Object.assign(this.newAgency,{name:'',slug:'',plan:'Growth',emailLimit:5000,leadLimit:2500});
  }
  saveAgency(agency:Agency) { this.agencies.update(items=>items.map(x=>x.id===agency.id?{...agency}:x)); this.selectedAgency.set(null); }
}
