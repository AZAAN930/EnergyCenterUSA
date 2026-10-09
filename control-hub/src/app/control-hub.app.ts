import { CommonModule } from '@angular/common';
import { Component, computed, inject, signal } from '@angular/core';
import { FormsModule } from '@angular/forms';
import { ControlHubApi, HubDashboard } from './control-hub.api';
import { Agency, AuditEvent, HubPage, HubUser, Mailbox, ProviderConfig } from './control-hub.models';
import { HubIconComponent } from './hub-icon.component';

@Component({selector:'hub-root',standalone:true,imports:[CommonModule,FormsModule,HubIconComponent],templateUrl:'./control-hub.app.html',styleUrl:'./control-hub.app.scss'})
export class ControlHubApp {
  readonly api=inject(ControlHubApi);
  readonly pages:{id:HubPage;label:string;icon:string}[]=[
    {id:'overview',label:'Overview',icon:'overview'},{id:'companies',label:'Companies',icon:'companies'},
    {id:'users',label:'User Management',icon:'users'},{id:'mailboxes',label:'Mailbox Health',icon:'mailboxes'},
    {id:'providers',label:'Providers & API Keys',icon:'providers'},{id:'activity',label:'Agency Activity',icon:'activity'}];
  readonly activePage=signal<HubPage>('overview');readonly user=signal<any>(this.api.restoreUser());
  readonly loginId=signal('');readonly password=signal('');readonly loginError=signal('');readonly loginBusy=signal(false);
  readonly search=signal('');readonly agencyFilter=signal('All agencies');readonly healthFilter=signal('All health');
  readonly dark=signal(localStorage.getItem('control-hub-mode')!=='light');readonly sidebarCollapsed=signal(false);
  readonly createOpen=signal(false);readonly selectedAgency=signal<Agency|null>(null);readonly dataError=signal('');
  readonly agencies=signal<Agency[]>([]);readonly users=signal<HubUser[]>([]);readonly mailboxes=signal<Mailbox[]>([]);
  readonly providers=signal<ProviderConfig[]>([]);readonly activity=signal<AuditEvent[]>([]);
  readonly newAgency={name:'',slug:'',plan:'Growth',emailLimit:5000,leadLimit:2500};
  readonly agencyNames=computed(()=>['All agencies',...this.agencies().filter(x=>x.status!=='deactivated').map(x=>x.name)]);
  readonly filteredAgencies=computed(()=>this.agencies().filter(x=>x.status!=='deactivated'&&this.match(x.name+' '+x.slug)&&this.healthMatches(x.health)));
  readonly filteredUsers=computed(()=>this.users().filter(x=>this.agencyMatches(x.agency)&&this.match(x.name+' '+x.email+' '+x.agency)));
  readonly filteredMailboxes=computed(()=>this.mailboxes().filter(x=>this.agencyMatches(x.agency)&&this.healthMatches(x.health)&&this.match(x.email+' '+x.agency)));
  readonly filteredProviders=computed(()=>this.providers().filter(x=>this.agencyMatches(x.agency)&&this.healthMatches(x.health)&&this.match(x.agency+' '+x.discovery+' '+x.ai)));
  readonly filteredActivity=computed(()=>this.activity().filter(x=>this.agencyMatches(x.agency)&&this.match(x.actor+' '+x.action+' '+x.target+' '+x.agency)));
  readonly attentionActivity=computed(()=>this.activity().filter(x=>x.severity!=='info').slice(0,4));
  readonly activeAgencyCount=computed(()=>this.agencies().filter(x=>x.status==='active').length);
  readonly suspendedAgencyCount=computed(()=>this.agencies().filter(x=>x.status==='suspended').length);
  readonly totals=computed(()=>({companies:this.agencies().filter(x=>x.status!=='deactivated').length,users:this.agencies().reduce((n,x)=>n+x.users,0),mailboxes:this.agencies().reduce((n,x)=>n+x.mailboxes,0),emails:this.agencies().reduce((n,x)=>n+x.emailsSent,0),leads:this.agencies().reduce((n,x)=>n+x.leadsFound,0),alerts:this.mailboxes().filter(x=>x.health!=='healthy').length+this.providers().filter(x=>x.health!=='healthy').length}));
  constructor(){document.documentElement.classList.toggle('light-hub',!this.dark());if(this.user())void this.loadDashboard();}
  private applyDashboard(data:HubDashboard){this.agencies.set(data.agencies);this.users.set(data.users);this.mailboxes.set(data.mailboxes);this.providers.set(data.providers);this.activity.set(data.activity);}
  async loadDashboard(){this.dataError.set('');try{this.applyDashboard(await this.api.dashboard());}catch{this.dataError.set('Control Hub data could not be loaded. Please sign in again.');}}
  async login(){this.loginBusy.set(true);this.loginError.set('');try{this.user.set((await this.api.login(this.loginId(),this.password())).user);await this.loadDashboard();}catch(e){this.loginError.set(e instanceof Error?e.message:'Login failed.');}finally{this.loginBusy.set(false);}}
  logout(){this.api.logout();this.user.set(null);this.password.set('');}navigate(page:HubPage){this.activePage.set(page);this.search.set('');}
  toggleMode(){this.dark.update(x=>!x);document.documentElement.classList.toggle('light-hub',!this.dark());localStorage.setItem('control-hub-mode',this.dark()?'dark':'light');}
  pageTitle(){return this.pages.find(x=>x.id===this.activePage())?.label??'Control Hub';}private match(v:string){return !this.search().trim()||v.toLowerCase().includes(this.search().trim().toLowerCase());}
  private agencyMatches(v:string){return this.agencyFilter()==='All agencies'||this.agencyFilter()===v;}private healthMatches(v:string){return this.healthFilter()==='All health'||this.healthFilter().toLowerCase()===v;}
  percent(value:number,total:number){return total?Math.min(100,Math.round(value/total*100)):0;}formatDate(value:string|null){if(!value)return'Never';const d=new Date(value);return Number.isNaN(d.valueOf())?'Unknown':new Intl.DateTimeFormat(undefined,{dateStyle:'medium',timeStyle:'short'}).format(d);}
  async createAgency(){if(!this.newAgency.name.trim())return;try{this.applyDashboard(await this.api.createCompany({...this.newAgency,slug:this.newAgency.slug.trim()||this.newAgency.name.toLowerCase().replace(/[^a-z0-9]+/g,'-')}));this.createOpen.set(false);Object.assign(this.newAgency,{name:'',slug:'',plan:'Growth',emailLimit:5000,leadLimit:2500});}catch{this.dataError.set('Company could not be created. Check the slug and limits.');}}
  async saveAgency(a:Agency){try{this.applyDashboard(await this.api.updateCompany(a));this.selectedAgency.set(null);}catch{this.dataError.set('Company settings could not be saved.');}}
  async toggleAgency(a:Agency){a.status=a.status==='active'?'suspended':'active';await this.saveAgency(a);}
  async archiveAgency(a:Agency){if(!confirm(`Archive ${a.name}? Its data will be retained, but the workspace will be disabled.`))return;try{this.applyDashboard(await this.api.archiveCompany(a.id));this.selectedAgency.set(null);}catch{this.dataError.set('Company could not be archived.');}}
  enterWorkspace(a:Agency){if(a.status!=='active'){this.dataError.set('Activate this company before entering its workspace.');return;}window.open(location.hostname==='localhost'?'http://localhost:4200':'https://qa.ecusa.scalecarepros.com','_blank','noopener');}
  openCompanySection(a:Agency,page:HubPage){this.navigate(page);this.agencyFilter.set(a.name);this.selectedAgency.set(null);}
}
