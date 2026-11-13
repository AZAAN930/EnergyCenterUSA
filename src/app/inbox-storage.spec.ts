import { signal } from '@angular/core';
import { TestBed } from '@angular/core/testing';
import { provideHttpClient } from '@angular/common/http';
import { HttpTestingController, provideHttpClientTesting } from '@angular/common/http/testing';
import { AuthService } from './auth.service';
import { TenantContextService } from './tenant-context.service';
import { ConnectedMailboxesService, MailboxMessage } from './mailboxes.service';
import { App } from './app';

describe('Database inbox caching and delivery', () => {
  let api:ConnectedMailboxesService;
  let http:HttpTestingController;
  const user=signal<any>({id:'user-a'});
  const current=signal<any>({companyId:'company-a',permissions:['read'],modules:['inbox']});
  const idleLocked=signal(false);
  const email:MailboxMessage={id:42,from:'lead@example.com',to:['owner@example.com'],cc:[],subject:'Re: Hello',
    body:'Interested',htmlBody:null,receivedAt:'2026-11-13T09:00:00Z',isRead:true,hasAttachments:false,
    isDeliveryFailure:false,failedRecipient:null,failureReason:null,isPermanentFailure:false};

  beforeEach(()=>{
    user.set({id:'user-a'});current.set({companyId:'company-a',permissions:['read'],modules:['inbox']});idleLocked.set(false);
    TestBed.configureTestingModule({providers:[provideHttpClient(),provideHttpClientTesting(),
      {provide:AuthService,useValue:{user,idleLocked,accessToken:'token'}},
      {provide:TenantContextService,useValue:{current}},
    ]});
    api=TestBed.inject(ConnectedMailboxesService);http=TestBed.inject(HttpTestingController);
  });
  afterEach(()=>http.verify());
  const enable=async()=>{
    const pending=api.workspace('all');
    http.expectOne(req=>req.url.endsWith('/inbox/stored')).flush({databaseEnabled:true,items:[],sync:[],hasMore:false});
    await pending;
  };

  it('caches each mailbox separately and discards data on company, permission, user, or lock changes',()=>{
    api.rememberMessage('mailbox-a',email);
    expect(api.cachedMessage('mailbox-a',42)).toEqual(email);
    expect(api.cachedMessage('mailbox-b',42)).toBeUndefined();
    current.set({...current(),companyId:'company-b'});
    expect(api.cachedMessage('mailbox-a',42)).toBeUndefined();
    api.rememberMessage('mailbox-a',email);current.set({...current(),permissions:[]});
    expect(api.cachedMessage('mailbox-a',42)).toBeUndefined();
    api.rememberMessage('mailbox-a',email);user.set({id:'user-b'});
    expect(api.cachedMessage('mailbox-a',42)).toBeUndefined();
    api.rememberMessage('mailbox-a',email);idleLocked.set(true);
    expect(api.cachedMessage('mailbox-a',42)).toBeUndefined();
  });

  it('rejects an old-company response instead of putting it in the new cache',async()=>{
    await enable();
    const pending=api.message('mailbox-a',42);
    const rejected=expectAsync(pending).toBeRejectedWithError(/workspace changed/);
    current.set({...current(),companyId:'company-b'});
    http.expectOne(req=>req.url.endsWith('/inbox/stored/mailbox-a/messages/42')).flush(email);
    await rejected;
    expect(api.cachedMessage('mailbox-a',42)).toBeUndefined();
  });

  it('reuses a send identifier after an uncertain response, including a realtime reconnect',async()=>{
    await enable();
    const request={to:['lead@example.com'],cc:[],subject:'Re: Hello',body:'Details',replyToMessageId:42};
    const first=api.sendMessage('mailbox-a',request);
    const posted=http.expectOne(req=>req.method==='POST');
    const id=posted.request.body.clientRequestId;
    posted.flush({id:80,deliveryStatus:'unknown'});await first;
    api.clearInboxCache();
    const retry=api.sendMessage('mailbox-a',request);
    const retried=http.expectOne(req=>req.method==='POST');
    expect(retried.request.body.clientRequestId).toBe(id);
    retried.flush({id:80,deliveryStatus:'unknown'});await retry;
  });

  it('renders an opened conversation from cache before its revalidation completes',async()=>{
    await enable();api.rememberMessage('mailbox-a',email);
    const context={inboxMessageRequestId:0,selectedInboxMailboxId:signal('mailbox-a'),
      selectedInboxMessage:signal<MailboxMessage|null>(null),inboxMessageLoading:signal(false),
      inboxError:signal(''),inboxMessages:signal<any[]>([]),mailboxesApi:api};
    const pending=(App.prototype as any).openInboxMessage.call(context,{id:42,mailboxId:'mailbox-a'});
    expect(context.selectedInboxMessage()?.body).toBe('Interested');
    expect(context.inboxMessageLoading()).toBeFalse();
    http.expectOne(req=>req.url.endsWith('/messages/42')).flush({...email,body:'Updated'});
    await pending;
    expect(context.selectedInboxMessage()?.body).toBe('Updated');
  });

  it('evicts old conversations and invalidates only the changed mailbox',()=>{
    api.rememberMessage('mailbox-b',email);
    for(let id=0;id<100;id++)api.rememberMessage('mailbox-a',{...email,id});
    expect(api.cachedMessage('mailbox-b',42)).toBeUndefined();
    api.rememberMessage('mailbox-b',email);api.invalidateMailbox('mailbox-a');
    expect(api.cachedMessage('mailbox-a',99)).toBeUndefined();
    expect(api.cachedMessage('mailbox-b',42)).toEqual(email);
  });
});
