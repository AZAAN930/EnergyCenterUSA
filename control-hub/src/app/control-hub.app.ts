import { CommonModule } from '@angular/common';
import { Component, computed, inject, signal } from '@angular/core';
import { FormsModule } from '@angular/forms';
import { ControlHubApi, HubDashboard } from './control-hub.api';
import { Agency, AuditEvent, CampaignCapacity, DomainHealth, Health, HubPage, HubUser, Mailbox, MailboxTestDetails, MailboxTestRecipient, MailboxTestSummary, ProviderConfig } from './control-hub.models';
import { HubIconComponent } from './hub-icon.component';
import { parseMailboxCredentials } from '../../../src/app/shared/mailbox-credentials';

@Component({selector:'hub-root',standalone:true,imports:[CommonModule,FormsModule,HubIconComponent],templateUrl:'./control-hub.app.html',styleUrl:'./control-hub.app.scss'})
export class ControlHubApp {
  readonly api=inject(ControlHubApi);
  readonly pages:{id:HubPage;label:string;icon:string}[]=[
    {id:'overview',label:'Overview',icon:'overview'},{id:'companies',label:'Companies',icon:'companies'},
    {id:'users',label:'User Management',icon:'users'},{id:'mailboxes',label:'Email Health',icon:'mailboxes'},{id:'capacity',label:'Sending Capacity',icon:'activity'},
    {id:'providers',label:'Providers & API Keys',icon:'providers'},{id:'activity',label:'Agency Activity',icon:'activity'}];
  readonly activePage=signal<HubPage>('overview');readonly user=signal<any>(this.api.restoreUser());
  readonly loginId=signal('');readonly password=signal('');readonly passwordVisible=signal(false);readonly loginError=signal('');readonly loginBusy=signal(false);
  readonly search=signal('');readonly agencyFilter=signal('All agencies');readonly healthFilter=signal('All health');
  readonly activityModule=signal('All modules');readonly activityFrom=signal('');readonly activityTo=signal('');
  readonly dark=signal(localStorage.getItem('control-hub-mode')!=='light');readonly sidebarCollapsed=signal(false);
  readonly createOpen=signal(false);readonly selectedAgency=signal<Agency|null>(null);readonly dataError=signal('');
  readonly confirmation=signal<{title:string;message:string;confirmLabel:string;danger:boolean;resolve:(confirmed:boolean)=>void}|null>(null);
  readonly userEditorOpen=signal(false);readonly selectedUser=signal<HubUser|null>(null);readonly selectedMailbox=signal<Mailbox|null>(null);readonly providerEditorOpen=signal(false);readonly temporaryPassword=signal('');
  readonly mailboxCreateOpen=signal(false);readonly mailboxSaving=signal(false);readonly reconnectingMailboxId=signal<string|null>(null);
  readonly mailboxCredentialPaste=signal('');readonly mailboxCredentialPasteStatus=signal<{kind:'success'|'error';message:string}|null>(null);
  readonly reassigningMailbox=signal(false);
  readonly mailboxTestOpen=signal(false);readonly mailboxTestMailbox=signal<Mailbox|null>(null);readonly mailboxTestBusy=signal(false);readonly mailboxTestError=signal('');readonly mailboxTestHistory=signal<MailboxTestSummary[]>([]);readonly mailboxTestDetails=signal<MailboxTestDetails|null>(null);readonly mailboxTestFilter=signal<'audience'|'sent'|'opened'|'replied'|'mailboxes'|'bounced'|'unsubscribed'|'completed'|'clicked'>('audience');
  readonly agencies=signal<Agency[]>([]);readonly users=signal<HubUser[]>([]);readonly mailboxes=signal<Mailbox[]>([]);readonly campaignCapacity=signal<CampaignCapacity[]>([]);
  readonly domains=signal<DomainHealth[]>([]);readonly providers=signal<ProviderConfig[]>([]);readonly activity=signal<AuditEvent[]>([]);
  readonly newAgency={name:'',slug:'',plan:'Growth',emailLimit:5000,leadLimit:2500};
  readonly permissionOptions=[
    {code:'overview',label:'Overview'},
    {code:'prospects',label:'Prospects'},
    {code:'campaigns',label:'Campaigns'},
    {code:'dnd',label:'DND'},
    {code:'inbox',label:'Inbox'},
    {code:'scraper',label:'Prospect Finder'},
    {code:'activity_logs',label:'Activity Logs'},
    {code:'settings',label:'Settings'},
    {code:'settings_account',label:'Settings: Agency Setup'},
    {code:'settings_users',label:'Settings: User Management'},
    {code:'settings_mailboxes',label:'Settings: Connected Mailboxes'},
    {code:'settings_background_services',label:'Settings: Background Services'},
  ];
  readonly newUser={companyId:'',email:'',username:'',fullName:'',role:'User',dailyLeadLimit:null as number|null,modules:['overview','prospects','campaigns','dnd','inbox','scraper','settings','settings_account']};
  readonly providerForm={discoveryProvider:'google_only',intentProvider:'groq',primaryModel:'',googlePlacesApiKey:'',primaryApiKey:''};
  readonly newMailbox={companyId:'',emailAddress:'',senderName:'',imapHost:'',imapPort:993,imapSecurity:'ssl_tls',imapUsername:'',imapPassword:'',smtpHost:'',smtpPort:587,smtpSecurity:'starttls',useImapCredentials:true,smtpUsername:'',smtpPassword:'',dailySendingLimit:100};
  readonly newMailboxTest={recipients:'',subject:'Mailbox delivery test',body:'This is a delivery test from the Pulse Control Hub.',trackedUrl:'',linkLabel:'Open test link'};
  readonly agencyNames=computed(()=>['All agencies',...this.agencies().filter(x=>x.status!=='deactivated').map(x=>x.name)]);
  readonly activityModules=computed(()=>['All modules',...Array.from(new Set(this.activity().map(x=>x.module))).sort()]);
  readonly filteredAgencies=computed(()=>this.agencies().filter(x=>x.status!=='deactivated'&&this.match(x.name+' '+x.slug)&&this.healthMatches(x.health)));
  readonly filteredUsers=computed(()=>this.users().filter(x=>this.agencyMatches(x.agency)&&this.match(x.name+' '+x.email+' '+x.agency)));
  readonly filteredMailboxes=computed(()=>this.mailboxes().filter(x=>this.agencyMatches(x.agency)&&this.healthMatches(x.health)&&this.match(x.email+' '+x.agency)));
  readonly filteredCapacity=computed(()=>this.campaignCapacity().filter(x=>this.agencyMatches(x.agency)&&this.match(x.name+' '+x.agency+' '+x.status+' '+x.mailboxes.map(mailbox=>mailbox.email).join(' '))));
  readonly capacityWaiting=computed(()=>this.filteredCapacity().reduce((total,campaign)=>total+campaign.waitingProspects,0));
  readonly filteredDomains=computed(()=>this.domains().filter(x=>(this.agencyFilter()==='All agencies'||x.agencies.includes(this.agencyFilter()))&&this.healthMatches(x.health)&&this.match(x.domain+' '+x.agencies.join(' '))));
  readonly filteredProviders=computed(()=>this.providers().filter(x=>this.agencyMatches(x.agency)&&this.healthMatches(x.health)&&this.match(x.agency+' '+x.discovery+' '+x.ai)));
  readonly filteredMailboxTestRecipients=computed<MailboxTestRecipient[]>(()=>{const recipients=this.mailboxTestDetails()?.recipients??[];switch(this.mailboxTestFilter()){case'sent':return recipients.filter(x=>!!x.sentAt);case'opened':return recipients.filter(x=>x.opened);case'clicked':return recipients.filter(x=>x.clicked);case'replied':return recipients.filter(x=>!!x.repliedAt);case'bounced':return recipients.filter(x=>!!x.bouncedAt);case'unsubscribed':return recipients.filter(x=>!!x.unsubscribedAt);case'completed':return recipients.filter(x=>!['pending','processing'].includes(x.status));default:return recipients;}});
  readonly filteredActivity=computed(()=>this.activity().filter(x=>{
    const time=new Date(x.time).getTime();const from=this.activityFrom()?new Date(this.activityFrom()+'T00:00:00').getTime():null;const to=this.activityTo()?new Date(this.activityTo()+'T23:59:59.999').getTime():null;
    return this.agencyMatches(x.agency)&&(this.activityModule()==='All modules'||x.module===this.activityModule())&&(!from||time>=from)&&(!to||time<=to)&&this.match(x.actor+' '+x.module+' '+x.action+' '+x.target+' '+x.agency);
  }));
  readonly attentionActivity=computed(()=>this.activity().filter(x=>x.severity!=='info').slice(0,4));
  readonly activeAgencyCount=computed(()=>this.agencies().filter(x=>x.status==='active').length);
  readonly suspendedAgencyCount=computed(()=>this.agencies().filter(x=>x.status==='suspended').length);
  readonly totals=computed(()=>({companies:this.agencies().filter(x=>x.status!=='deactivated').length,users:this.agencies().reduce((n,x)=>n+x.users,0),mailboxes:this.agencies().reduce((n,x)=>n+x.mailboxes,0),emails:this.agencies().reduce((n,x)=>n+x.emailsSent,0),leads:this.agencies().reduce((n,x)=>n+x.leadsFound,0),alerts:this.mailboxes().filter(x=>x.health!=='healthy').length+this.domains().filter(x=>x.health!=='healthy').length+this.providers().filter(x=>x.health!=='healthy').length}));
  readonly websiteAccess=signal<{id:string;name:string;enabled:boolean}[]>([]);readonly websiteAccessBusy=signal(false);readonly websiteAccessError=signal('');
  async openAgency(a:Agency){this.selectedAgency.set(a);this.websiteAccess.set([]);this.websiteAccessError.set('');try{this.websiteAccess.set(await this.api.websiteAccess());}catch{this.websiteAccessError.set('Access could not be loaded. Close this panel and try again.');}}
  websiteEnabled(id:string){return this.websiteAccess().find(x=>x.id===id)?.enabled??false;}
  async toggleWebsiteAccess(id:string){if(this.websiteAccessBusy())return;this.websiteAccessBusy.set(true);this.websiteAccessError.set('');try{await this.api.setWebsiteAccess(id,!this.websiteEnabled(id));this.websiteAccess.set(await this.api.websiteAccess());}catch{this.websiteAccessError.set('Could not confirm the change. Refresh and try again.');}finally{this.websiteAccessBusy.set(false);}}
  constructor(){document.documentElement.classList.toggle('light-hub',!this.dark());if(this.user())void this.loadDashboard();}
  private applyDashboard(data:HubDashboard){this.agencies.set(data.agencies);this.users.set(data.users);this.mailboxes.set(data.mailboxes);this.campaignCapacity.set(data.campaignCapacity??[]);this.domains.set(data.domains??[]);this.providers.set(data.providers);this.activity.set(data.activity);}
  private requestConfirmation(title:string,message:string,confirmLabel:string,danger=true):Promise<boolean>{return new Promise(resolve=>this.confirmation.set({title,message,confirmLabel,danger,resolve}));}
  resolveConfirmation(confirmed:boolean){const request=this.confirmation();if(!request)return;this.confirmation.set(null);request.resolve(confirmed);}  async loadDashboard(){this.dataError.set('');try{this.applyDashboard(await this.api.dashboard());}catch(error){if(error instanceof Error&&error.message.includes('session expired')){this.logout();this.loginError.set(error.message);return;}this.dataError.set('Control Hub data could not be loaded. Please try again.');}}
  async login(){this.loginBusy.set(true);this.loginError.set('');try{this.user.set((await this.api.login(this.loginId(),this.password())).user);await this.loadDashboard();}catch(e){this.loginError.set(e instanceof Error?e.message:'Login failed.');}finally{this.loginBusy.set(false);}}
  logout(){this.api.logout();this.user.set(null);this.password.set('');}navigate(page:HubPage){this.activePage.set(page);this.search.set('');}
  toggleMode(){this.dark.update(x=>!x);document.documentElement.classList.toggle('light-hub',!this.dark());localStorage.setItem('control-hub-mode',this.dark()?'dark':'light');}
  pageTitle(){return this.pages.find(x=>x.id===this.activePage())?.label??'Control Hub';}private match(v:string){return !this.search().trim()||v.toLowerCase().includes(this.search().trim().toLowerCase());}
  private agencyMatches(v:string){return this.agencyFilter()==='All agencies'||this.agencyFilter()===v;}private healthMatches(v:string){return this.healthFilter()==='All health'||this.healthFilter().toLowerCase()===v;}
  percent(value:number,total:number){return total?Math.min(100,Math.round(value/total*100)):0;}formatDate(value:string|null){if(!value)return'Never';const d=new Date(value);return Number.isNaN(d.valueOf())?'Unknown':new Intl.DateTimeFormat(undefined,{dateStyle:'medium',timeStyle:'short'}).format(d);}
  capacityState(c:CampaignCapacity){if(c.status==='paused')return'Paused';if(c.waitingProspects)return'Waiting for mailbox';if(c.companySentToday>=c.companyLimit)return'Company capped';if(c.sentToday>=c.limit)return'Campaign capped';const selected=c.mailboxes.filter(mailbox=>mailbox.selected);if(!selected.some(mailbox=>mailbox.status==='connected'))return'No connected mailbox';if(selected.every(mailbox=>mailbox.sentToday>=mailbox.limit))return'Mailboxes capped';return'Sending';}
  capacityHealth(c:CampaignCapacity):Health{return ['Waiting for mailbox','No connected mailbox'].includes(this.capacityState(c))?'critical':this.capacityState(c)==='Sending'?'healthy':'warning';}
  mailboxCapacity(companyId:string){return this.mailboxes().filter(mailbox=>mailbox.companyId===companyId&&mailbox.status==='connected').reduce((total,mailbox)=>total+mailbox.limit,0);}
  effectiveCompanyEmailLimit(agency:Agency){return Math.min(agency.emailLimit,this.mailboxCapacity(agency.id));}
  async createAgency(){if(!this.newAgency.name.trim())return;try{this.applyDashboard(await this.api.createCompany({...this.newAgency,slug:this.newAgency.slug.trim()||this.newAgency.name.toLowerCase().replace(/[^a-z0-9]+/g,'-')}));this.createOpen.set(false);Object.assign(this.newAgency,{name:'',slug:'',plan:'Growth',emailLimit:5000,leadLimit:2500});}catch{this.dataError.set('Company could not be created. Check the slug and limits.');}}
  async saveAgency(a:Agency){try{this.applyDashboard(await this.api.updateCompany(a));this.selectedAgency.set(null);}catch{this.dataError.set('Company settings could not be saved.');}}
  async toggleAgency(a:Agency){a.status=a.status==='active'?'suspended':'active';await this.saveAgency(a);}
  async archiveAgency(a:Agency){if(!await this.requestConfirmation('Archive company?',` will be disabled, but its data will be retained.`,'Archive company'))return;try{this.applyDashboard(await this.api.archiveCompany(a.id));this.selectedAgency.set(null);}catch{this.dataError.set('Company could not be archived.');}}
  enterWorkspace(a:Agency){if(a.status!=='active'){this.dataError.set('Activate this company before entering its workspace.');return;}window.open(location.hostname==='localhost'?'http://localhost:4200':'https://qa.ecusa.scalecarepros.com','_blank','noopener');}
  openCompanySection(a:Agency,page:HubPage){this.navigate(page);this.agencyFilter.set(a.name);this.selectedAgency.set(null);}
  openNewUser(){this.selectedUser.set(null);this.temporaryPassword.set('');this.newUser.companyId=this.agencies().find(x=>x.status==='active')?.id??'';this.userEditorOpen.set(true);}
  manageUsers(){const first=this.filteredUsers()[0];if(first)this.editUser(first);else this.openNewUser();}
  editUser(u:HubUser){this.selectedUser.set({...u});this.temporaryPassword.set('');this.userEditorOpen.set(true);}
  togglePermission(user:{modules:string[]},code:string,enabled:boolean){
    const modules=enabled?[...new Set([...user.modules,code])]:user.modules.filter(x=>x!==code);
    user.modules=modules;
    const selected=this.selectedUser();
    if(selected===user)this.selectedUser.set({...selected,modules});
  }
  async saveUser(){this.dataError.set('');try{const editing=this.selectedUser();if(editing)this.applyDashboard(await this.api.updateUser(editing));else{const result=await this.api.createUser(this.newUser);this.applyDashboard(result.dashboard);this.temporaryPassword.set(result.temporaryPassword);return;}this.userEditorOpen.set(false);}catch(error){this.dataError.set(this.apiError(error,'User could not be saved. Check all fields and uniqueness.'));}}
  async archiveUser(u:HubUser){if(!await this.requestConfirmation('Suspend user?',`${u.name} will lose access until reactivated.`,'Suspend user'))return;try{this.applyDashboard(await this.api.archiveUser(u));this.userEditorOpen.set(false);}catch{this.dataError.set('User could not be suspended.');}}
  async resetUserPassword(u:HubUser){if(!await this.requestConfirmation('Reset password?',`Generate a new temporary password for ${u.name}.`,'Reset password',false))return;try{const result=await this.api.resetUserPassword(u);this.applyDashboard(result.dashboard);this.temporaryPassword.set(result.temporaryPassword);}catch{this.dataError.set('Password reset failed.');}}
  private resetMailboxForm(){Object.assign(this.newMailbox,{companyId:'',emailAddress:'',senderName:'',imapHost:'',imapPort:993,imapSecurity:'ssl_tls',imapUsername:'',imapPassword:'',smtpHost:'',smtpPort:587,smtpSecurity:'starttls',useImapCredentials:true,smtpUsername:'',smtpPassword:'',dailySendingLimit:100});this.mailboxCredentialPaste.set('');this.mailboxCredentialPasteStatus.set(null);this.reconnectingMailboxId.set(null);this.reassigningMailbox.set(false);}
  openNewMailbox(){this.resetMailboxForm();this.newMailbox.companyId=this.agencies().find(x=>x.status==='active'&&(this.agencyFilter()==='All agencies'||x.name===this.agencyFilter()))?.id??'';this.mailboxCreateOpen.set(true);}
  reconnectMailbox(m:Mailbox){Object.assign(this.newMailbox,{companyId:m.companyId,emailAddress:m.email,senderName:m.senderName,imapHost:m.imapHost,imapPort:m.imapPort,imapSecurity:m.imapSecurity,imapUsername:m.imapUsername,imapPassword:'',smtpHost:m.smtpHost,smtpPort:m.smtpPort,smtpSecurity:m.smtpSecurity,useImapCredentials:m.useImapCredentials,smtpUsername:m.smtpUsername??'',smtpPassword:'',dailySendingLimit:m.limit});this.reconnectingMailboxId.set(m.id);this.reassigningMailbox.set(m.status==='disabled');this.selectedMailbox.set(null);this.mailboxCreateOpen.set(true);}
  importMailboxCredentialPaste(raw=this.mailboxCredentialPaste()){
    const parsed=parseMailboxCredentials(raw);
    if(!parsed.ok){this.mailboxCredentialPasteStatus.set({kind:'error',message:parsed.message});return;}
    const currentEmail=this.newMailbox.emailAddress;
    Object.assign(this.newMailbox,parsed.credentials);
    if(this.reconnectingMailboxId())this.newMailbox.emailAddress=currentEmail;
    const assignment=this.mailboxAssignment();
    const transfer=assignment&&assignment.companyId!==this.newMailbox.companyId?` This mailbox is currently assigned to ${assignment.agency}; connecting it will move it to the selected company after an active-campaign safety check.`:'';
    this.mailboxCredentialPasteStatus.set({kind:'success',message:`SMTP and IMAP settings filled${!this.reconnectingMailboxId()&&parsed.credentials.emailAddress?' with the mailbox email':''}. Review the fields below.${transfer}`});
  }
  onMailboxCredentialPaste(event:ClipboardEvent){const raw=event.clipboardData?.getData('text/plain');if(!raw)return;event.preventDefault();this.mailboxCredentialPaste.set(raw);this.importMailboxCredentialPaste(raw);}
  closeMailboxForm(){if(this.mailboxSaving())return;this.mailboxCreateOpen.set(false);this.resetMailboxForm();}
  private mailboxAssignment(){const email=this.newMailbox.emailAddress.trim().toLowerCase();return email?this.mailboxes().find(mailbox=>mailbox.email.trim().toLowerCase()===email):undefined;}
  async createMailbox(){
    const assignment=this.mailboxAssignment();
    const destination=this.agencies().find(agency=>agency.id===this.newMailbox.companyId);
    if(assignment&&assignment.companyId!==this.newMailbox.companyId&&!await this.requestConfirmation('Move mailbox?',`${assignment.email} is assigned to ${assignment.agency}. It will move to ${destination?.name??'the selected company'} only if no active campaign uses it; completed campaign history will remain with ${assignment.agency}.`,'Test and move mailbox'))return;
    this.mailboxSaving.set(true);this.dataError.set('');
    try{this.applyDashboard(await this.api.createMailbox(this.newMailbox));this.mailboxCreateOpen.set(false);this.resetMailboxForm();}
    catch(error){const fallback=assignment&&assignment.companyId!==this.newMailbox.companyId?'Mailbox could not be moved. Verify the destination, credentials, and campaign status.':this.reassigningMailbox()?'Mailbox could not be reassigned. Verify the company, credentials, and mailbox history.':this.reconnectingMailboxId()?'Mailbox could not be reconnected. Verify the credentials and server settings.':'Mailbox could not be connected. Verify the company, server settings, credentials, and encryption configuration.';this.dataError.set(this.apiError(error,fallback));}
    finally{this.mailboxSaving.set(false);}
  }
  editMailbox(m:Mailbox){this.selectedMailbox.set({...m});}
  private apiError(error:unknown,fallback:string){const message=(error as {error?:{message?:unknown}})?.error?.message;return typeof message==='string'&&message.trim()?message:fallback;}
  async saveMailbox(m:Mailbox){try{this.applyDashboard(await this.api.updateMailbox(m));this.selectedMailbox.set(null);}catch(error){this.dataError.set(this.apiError(error,'Mailbox settings could not be saved.'));}}
  async archiveMailbox(m:Mailbox){const impact=m.affectedProspects?` ${m.affectedProspects} prospect${m.affectedProspects===1?'':'s'} across ${m.affectedCampaigns} campaign${m.affectedCampaigns===1?'':'s'} will wait; existing conversations will keep this sender.`:' Existing history will be retained.';if(!await this.requestConfirmation('Disconnect mailbox?',` will stop sending for .`,'Disconnect mailbox'))return;try{this.applyDashboard(await this.api.archiveMailbox(m));this.selectedMailbox.set(null);}catch(error){this.dataError.set(this.apiError(error,'Mailbox could not be disconnected.'));}}
  async removeMailbox(m:Mailbox){
    const impact=m.affectedProspects?` It is referenced by ${m.affectedCampaigns} campaign${m.affectedCampaigns===1?'':'s'} and may need to be disconnected instead.`:'';
    if(!await this.requestConfirmation('Remove mailbox permanently?',` will be removed from . This cannot be undone.`,'Remove mailbox'))return;
    try{this.applyDashboard(await this.api.removeMailbox(m));this.selectedMailbox.set(null);}
    catch(error){this.dataError.set(this.apiError(error,'Mailbox could not be removed. Disconnect it if campaign history still references it.'));}
  }
  async openMailboxTest(m:Mailbox){this.mailboxTestMailbox.set(m);this.mailboxTestOpen.set(true);this.mailboxTestError.set('');this.mailboxTestDetails.set(null);this.mailboxTestFilter.set('audience');this.mailboxTestBusy.set(true);try{const history=await this.api.mailboxTests(m);this.mailboxTestHistory.set(history);if(history[0])this.mailboxTestDetails.set(await this.api.mailboxTest(m,history[0].id));}catch(error){this.mailboxTestError.set(this.apiError(error,'Mailbox test history could not be loaded.'));}finally{this.mailboxTestBusy.set(false);}}
  closeMailboxTest(){this.mailboxTestOpen.set(false);this.mailboxTestMailbox.set(null);this.mailboxTestDetails.set(null);this.mailboxTestHistory.set([]);this.mailboxTestError.set('');}
  async createMailboxTest(){const mailbox=this.mailboxTestMailbox();if(!mailbox||this.mailboxTestBusy())return;const recipients=this.newMailboxTest.recipients.split(/[\n,;]+/).map(x=>x.trim()).filter(Boolean);this.mailboxTestBusy.set(true);this.mailboxTestError.set('');try{const details=await this.api.createMailboxTest(mailbox,{recipients,subject:this.newMailboxTest.subject,body:this.newMailboxTest.body,trackedUrl:this.newMailboxTest.trackedUrl.trim()||null,linkLabel:this.newMailboxTest.trackedUrl.trim()?(this.newMailboxTest.linkLabel.trim()||null):null});this.mailboxTestDetails.set(details);this.mailboxTestFilter.set('audience');this.mailboxTestHistory.set(await this.api.mailboxTests(mailbox));void this.pollMailboxTest(mailbox,details.summary.id,0);}catch(error){this.mailboxTestError.set(this.apiError(error,'The mailbox test could not be started. Check the recipients and mailbox connection.'));}finally{this.mailboxTestBusy.set(false);}}
  async selectMailboxTest(id:number){const mailbox=this.mailboxTestMailbox();if(!mailbox)return;this.mailboxTestBusy.set(true);this.mailboxTestError.set('');try{this.mailboxTestDetails.set(await this.api.mailboxTest(mailbox,id));this.mailboxTestFilter.set('audience');}catch(error){this.mailboxTestError.set(this.apiError(error,'The mailbox test results could not be loaded.'));}finally{this.mailboxTestBusy.set(false);}}
  async refreshMailboxTest(){const details=this.mailboxTestDetails();if(details)await this.selectMailboxTest(details.summary.id);}
  mailboxTestRate(value:number,total:number){return total?`${(value/total*100).toFixed(1)}%`:'0.0%';}
  mailboxTestStatus(recipient:MailboxTestRecipient){if(recipient.bouncedAt)return'Bounced';if(recipient.unsubscribedAt)return'Unsubscribed';if(recipient.repliedAt)return'Replied';if(recipient.clicked)return'Clicked';if(recipient.opened)return'Opened';if(recipient.sentAt)return'Sent';return recipient.status==='failed'?'Failed':'Pending';}
  mailboxTestFeedback(recipient:MailboxTestRecipient){const labels:Record<string,string>={too_many:'Too many emails',not_relevant:'Content was not relevant',never_signed_up:'Never signed up',not_interested:'No longer interested',other:'Other'};const label=recipient.unsubscribeFeedbackCode?labels[recipient.unsubscribeFeedbackCode]??recipient.unsubscribeFeedbackCode:'No feedback';return recipient.unsubscribeFeedbackText?`${label} — ${recipient.unsubscribeFeedbackText}`:label;}
  private async pollMailboxTest(mailbox:Mailbox,id:number,attempt:number){if(!this.mailboxTestOpen()||this.mailboxTestMailbox()?.id!==mailbox.id||attempt>=20)return;await new Promise(resolve=>setTimeout(resolve,1500));try{const details=await this.api.mailboxTest(mailbox,id);if(!this.mailboxTestOpen()||this.mailboxTestMailbox()?.id!==mailbox.id)return;this.mailboxTestDetails.set(details);if(details.summary.status!=='completed')void this.pollMailboxTest(mailbox,id,attempt+1);else this.mailboxTestHistory.set(await this.api.mailboxTests(mailbox));}catch{/* Manual refresh remains available after a transient poll failure. */}}
  manageMailboxes(){const first=this.filteredMailboxes()[0];if(first)this.selectedMailbox.set({...first});else this.dataError.set('No mailbox is assigned to the selected company. Connect one from Control Hub.');}
  openProvider(){const p=this.providers()[0];if(p){this.providerForm.discoveryProvider=p.discovery.toLowerCase().includes('serper')?'serper_google':'google_only';this.providerForm.intentProvider=p.ai.toLowerCase();this.providerForm.primaryModel=p.model;}this.providerForm.googlePlacesApiKey='';this.providerForm.primaryApiKey='';this.providerEditorOpen.set(true);}
  async saveProvider(){try{this.applyDashboard(await this.api.updateProvider(this.providerForm));this.providerEditorOpen.set(false);}catch{this.dataError.set('Provider configuration could not be saved.');}}
  exportActivity(){const rows=[['Time','Agency','Actor','Module','Action','Details'],...this.filteredActivity().map(x=>[x.time,x.agency,x.actor,x.module,x.action,x.target])];const csv=rows.map(row=>row.map(v=>`"${String(v).replaceAll('"','""')}"`).join(',')).join('\r\n');const url=URL.createObjectURL(new Blob([csv],{type:'text/csv'}));const a=document.createElement('a');a.href=url;a.download='pulse-control-hub-activity.csv';a.click();URL.revokeObjectURL(url);}
}
