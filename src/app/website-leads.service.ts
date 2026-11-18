import { HttpClient, HttpErrorResponse } from '@angular/common/http';
import { Injectable, inject, signal } from '@angular/core';
import { firstValueFrom, timeout } from 'rxjs';
import { AuthService } from './auth.service';
import { API_BASE_URL } from './api.config';

export interface WebsiteSite {id:number;name:string;origin:string;mailboxId:string;enabled:boolean;version:string}
export interface WebsiteResource {id:number;siteId:number;code:string;title:string;downloadUrl:string;subject:string;body:string;enabled:boolean;version:string}
export interface WebsiteMailbox {id:string;email:string;status:string;dailyLimit:number;usedToday:number}
export interface WebsiteLead {id:number;email:string;resource:string;status:string;errorCode?:string;senderEmail?:string;mailboxId:string;createdAt:string;sentAt?:string;source:string;version:string}
export interface WebsiteAttempt {number:number;mailboxId:string;result:string;errorCode?:string;startedAt:string;completedAt?:string}
export interface WebsiteSetup {sites:WebsiteSite[];resources:WebsiteResource[];mailboxes:WebsiteMailbox[]}

@Injectable({providedIn:'root'})
export class WebsiteLeadsService {
  private http=inject(HttpClient);private auth=inject(AuthService);
  private url=API_BASE_URL+'/website-leads';private generation=0;
  readonly enabled=signal(false);readonly canManage=signal(false);
  reset(){this.generation++;this.enabled.set(false);this.canManage.set(false);}
  async refreshCapability(){
    this.reset();const generation=this.generation;
    try{const r=await this.call<{enabled:boolean;canManage:boolean}>('GET','/capability');if(generation===this.generation){this.enabled.set(r.enabled);this.canManage.set(r.canManage);}}
    catch{/* An unavailable optional module must not prevent loading the existing workspace. */}
  }
  async call<T>(method:string,path:string,body?:unknown):Promise<T>{
    try{return await firstValueFrom(this.http.request<T>(method,this.url+path,{body,headers:{Authorization:`Bearer ${this.auth.accessToken}`}}).pipe(timeout(10000)));}
    catch(e){if(e instanceof HttpErrorResponse){if(e.status===403)this.reset();throw new Error(e.error?.message??(e.status===403?'Website Leads access is unavailable.':'The request could not be completed. Please try again.'));}throw e;}
  }
}
