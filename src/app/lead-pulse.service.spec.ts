import { LeadPulseService, LeadSearchJobProgressEvent } from './lead-pulse.service';
import { AuthService } from './auth.service';

describe('LeadPulseService job progress', () => {
  it('should receive LeadSearchJobProgress and deduplicate repeated event IDs', () => {
    const service = new LeadPulseService({ accessToken: 'test-token' } as unknown as AuthService);
    const received: LeadSearchJobProgressEvent[] = [];
    service.jobProgress$.subscribe((event) => received.push(event));
    const event: LeadSearchJobProgressEvent = {
      eventId: 'progress-1', eventType: 'LeadSearchJobProgress',
      occurredAt: '2026-09-07T08:00:00Z', jobId: 'job-1', status: 'running',
      targetLeads: 20, verifiedLeads: 7, reservedLeads: 5, deliveredLeads: 4,
      serperRequests: 3, currentZip: '43215', totalZips: 3, exhaustedZips: 1,
      failureSummary: null,
    };
    const subject = service as unknown as {
      handleJobProgress(message: LeadSearchJobProgressEvent): void;
    };
    subject.handleJobProgress(event);
    subject.handleJobProgress(event);
    expect(received).toEqual([event]);
  });
});
