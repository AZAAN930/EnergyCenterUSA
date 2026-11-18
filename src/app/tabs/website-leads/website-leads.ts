import { CommonModule } from '@angular/common';
import { Component, OnDestroy, OnInit, inject, signal } from '@angular/core';
import { FormsModule } from '@angular/forms';
import { WebsiteLeadsService, WebsiteSetup, WebsiteSite, WebsiteResource, WebsiteLead, WebsiteAttempt } from '../../website-leads.service';

@Component({selector:'app-website-leads',standalone:true,imports:[CommonModule,FormsModule],templateUrl:'./website-leads.html',styleUrl:'./website-leads.scss'})
export class WebsiteLeadsTab implements OnInit,OnDestroy {
  protected api=inject(WebsiteLeadsService);
  protected view=signal<'leads'|'setup'>('leads');protected busy=signal(false);protected loading=signal(true);
  protected error=signal('');protected notice=signal('');protected setup=signal<WebsiteSetup>({sites:[],resources:[],mailboxes:[]});
  protected leads=signal<WebsiteLead[]>([]);protected total=signal(0);protected page=signal(1);protected search='';protected status='';
  protected selected=signal<WebsiteLead|null>(null);protected attempts=signal<WebsiteAttempt[]>([]);protected retryMailbox='';
  protected site:WebsiteSite=this.emptySite();protected resource:WebsiteResource=this.emptyResource();protected key=signal('');protected keys=signal<{id:string;createdAt:string;revokedAt?:string}[]>([]);
  private alive=true;
  ngOnInit(){void this.load();}
  ngOnDestroy(){this.alive=false;this.key.set('');}
  private emptySite():WebsiteSite{return {id:0,name:'',origin:'',mailboxId:'',enabled:false,version:''};}
  private emptyResource():WebsiteResource{return {id:0,siteId:0,code:'',title:'',downloadUrl:'',subject:'',body:'Here is the resource you requested.\n\n{{download_url}}\n\nYou received this email because you requested this resource. This does not subscribe you to a newsletter.',enabled:false,version:''};}
  protected async load(){
    this.loading.set(true);this.error.set('');
    try{
      const q=new URLSearchParams({page:String(this.page()),search:this.search,status:this.status});
      const [leads,setup]=await Promise.all([this.api.call<{items:WebsiteLead[];total:number}>('GET','/requests?'+q),this.api.canManage()?this.api.call<WebsiteSetup>('GET','/setup'):Promise.resolve(null)]);
      if(!this.alive)return;this.leads.set(leads.items);this.total.set(leads.total);if(setup)this.setup.set(setup);
    }catch(e){if(this.alive)this.error.set((e as Error).message);}finally{if(this.alive)this.loading.set(false);}
  }
  protected filter(){this.page.set(1);void this.load();}
  protected changePage(delta:number){this.page.update(p=>p+delta);void this.load();}
  protected async action(fn:()=>Promise<void>){
    if(this.busy())return;this.busy.set(true);this.error.set('');this.notice.set('');
    try{await fn();}catch(e){if(this.alive)this.error.set((e as Error).message);}finally{if(this.alive)this.busy.set(false);}
  }
  protected editSite(s?:WebsiteSite){this.site=s?{...s}:this.emptySite();this.key.set('');this.keys.set([]);if(s)void this.loadKeys(s.id);}
  private async loadKeys(id:number){try{const r=await this.api.call<{id:string;createdAt:string;revokedAt?:string}[]>('GET',`/sites/${id}/keys`);if(this.alive&&this.site.id===id)this.keys.set(r);}catch(e){this.error.set((e as Error).message);}}
  protected saveSite(){void this.action(async()=>{await this.api.call('PUT',`/sites/${this.site.id}`,this.site);await this.load();this.notice.set('Website saved.');this.editSite();});}
  protected editResource(r?:WebsiteResource){this.resource=r?{...r}:this.emptyResource();}
  protected saveResource(){void this.action(async()=>{await this.api.call('PUT',`/resources/${this.resource.id}`,this.resource);await this.load();this.notice.set('Resource saved.');this.editResource();});}
  protected rotate(){void this.action(async()=>{const r=await this.api.call<{key:string}>('POST',`/sites/${this.site.id}/key`);if(!this.alive)return;this.key.set(r.key);await this.loadKeys(this.site.id);this.notice.set('New connection key created. The previous key no longer works. Save this key privately; it is shown once.');});}
  protected revoke(){void this.action(async()=>{await this.api.call('DELETE',`/sites/${this.site.id}/key`);this.key.set('');await this.loadKeys(this.site.id);this.notice.set('Website connection key revoked. New submissions are blocked.');});}
  protected async details(lead:WebsiteLead){this.selected.set(lead);this.attempts.set([]);this.retryMailbox=lead.mailboxId;try{const a=await this.api.call<WebsiteAttempt[]>('GET',`/requests/${lead.id}/attempts`);if(this.alive&&this.selected()?.id===lead.id)this.attempts.set(a);}catch(e){this.error.set((e as Error).message);}}
  protected retry(){const lead=this.selected();if(!lead)return;void this.action(async()=>{await this.api.call('POST',`/requests/${lead.id}/retry`,{mailboxId:this.retryMailbox,version:lead.version});this.selected.set(null);await this.load();this.notice.set('Request queued. Sending limits will be checked again before delivery.');});}
  protected resolve(delivered:boolean){const lead=this.selected();if(!lead)return;void this.action(async()=>{await this.api.call('POST',`/requests/${lead.id}/resolve`,{delivered,version:lead.version});this.selected.set(null);await this.load();this.notice.set('Your delivery review was recorded. No additional email was sent.');});}
  protected label(status:string){return ({account_limit:'Account limit reached',needs_review:'Needs review',queued:'Queued',sending:'Sending',sent:'Sent',failed:'Failed',blocked:'Blocked',cancelled:'Cancelled'} as Record<string,string>)[status]??status;}
}
