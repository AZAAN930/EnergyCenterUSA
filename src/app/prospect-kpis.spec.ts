import { signal } from '@angular/core';
import { TestBed } from '@angular/core/testing';
import { provideHttpClient } from '@angular/common/http';
import { HttpTestingController, provideHttpClientTesting } from '@angular/common/http/testing';
import { App } from './app';
import { AuthService } from './auth.service';
import { ProspectsService } from './prospects.service';

describe('Prospect KPI selection',()=>{
  it('selects Replied, resets pagination, and clears it on a second selection',()=>{
    const context={activeProspectKpi:signal<string|null>(null),prospectCurrentPage:signal(4),loadProspects:jasmine.createSpy()};
    (App.prototype as any).toggleProspectKpi.call(context,'replied');
    expect(context.activeProspectKpi()).toBe('replied');expect(context.prospectCurrentPage()).toBe(1);
    (App.prototype as any).toggleProspectKpi.call(context,'replied');
    expect(context.activeProspectKpi()).toBeNull();expect(context.loadProspects).toHaveBeenCalledTimes(2);
  });

  it('preserves search, owner, and dates when selecting or exporting Replied',()=>{
    const context={overviewDateBounds:()=>({fromKey:'2026-11-01',toKey:'2026-11-13'}),
      prospectSearchField:()=> 'email',prospectSearchTerm:()=> ' person@example.com ',
      activeProspectKpi:()=> 'replied',selectedOwnerUserId:()=> 'owner-a'};
    expect((App.prototype as any).currentProspectFilters.call(context)).toEqual({
      createdFrom:'2026-11-01',createdTo:'2026-11-13',searchField:'email',search:'person@example.com',kpi:'replied',ownerUserId:'owner-a',
    });
    expect((App.prototype as any).prospectKpiLabel('replied')).toBe('Replied');
    expect((App.prototype as any).prospectKpiLabel('queued')).toBe('Queued');
    expect((App.prototype as any).prospectKpiLabel('sent')).toBe('Emails Sent');
    expect((App.prototype as any).prospectKpiLabel('opened')).toBe('Opened');
  });

  it('uses server totals rather than counting the visible page',async()=>{
    const context:any={auth:{user:()=>({id:'user'})},prospectLoadSequence:0,
      prospectsLoading:signal(false),prospectsError:signal(''),prospectCurrentPage:()=>1,prospectPageSize:()=>20,
      currentProspectFilters:()=>({kpi:'replied'}),prospectRows:signal([]),prospectCustomFieldColumns:signal([]),
      prospectTotalCount:signal(0),prospectAvailableTotalCount:signal(0),prospectFollowUpNeededCount:signal(0),
      prospectNoResponseCount:signal(0),prospectEngagedOpenedCount:signal(0),prospectRepliesToHandleCount:signal(0),
      prospectsApi:{getPage:async()=>({items:[],totalCount:0,availableTotalCount:1416,
        followUpNeededCount:169,noResponseCount:1247,engagedOpenedCount:284,repliesToHandleCount:7})}};
    await (App.prototype as any).loadProspects.call(context);
    expect(context.prospectRepliesToHandleCount()).toBe(7);
    expect(context.prospectFollowUpNeededCount()).toBe(169);
    expect(context.prospectNoResponseCount()).toBe(1247);
    expect(context.prospectEngagedOpenedCount()).toBe(284);
  });

  it('sends the Replied filter through the existing prospects API',async()=>{
    TestBed.configureTestingModule({providers:[provideHttpClient(),provideHttpClientTesting(),
      {provide:AuthService,useValue:{accessToken:'test'}}]});
    const service=TestBed.inject(ProspectsService);const http=TestBed.inject(HttpTestingController);
    const pending=service.getPage(1,20,{kpi:'replied'});
    const request=http.expectOne(req=>req.url.endsWith('/prospects'));
    expect(request.request.params.get('kpi')).toBe('replied');
    request.flush({items:[],totalCount:0,availableTotalCount:0,page:1,pageSize:20,
      followUpNeededCount:0,noResponseCount:0,engagedOpenedCount:0,repliesToHandleCount:0});
    await pending;http.verify();
  });
});
