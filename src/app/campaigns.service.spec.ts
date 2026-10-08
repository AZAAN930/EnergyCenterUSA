import { provideHttpClient } from '@angular/common/http';
import { HttpTestingController, provideHttpClientTesting } from '@angular/common/http/testing';
import { TestBed } from '@angular/core/testing';
import { API_BASE_URL } from './api.config';
import { AuthService } from './auth.service';
import { CampaignsService } from './campaigns.service';

describe('CampaignsService', () => {
  let service: CampaignsService;
  let controller: HttpTestingController;

  beforeEach(() => {
    TestBed.configureTestingModule({
      providers: [
        CampaignsService,
        provideHttpClient(),
        provideHttpClientTesting(),
        { provide: AuthService, useValue: { accessToken: 'test-token' } },
      ],
    });
    service = TestBed.inject(CampaignsService);
    controller = TestBed.inject(HttpTestingController);
  });

  afterEach(() => controller.verify());

  it('posts the selected campaign step to the test-email endpoint', async () => {
    const result = service.sendTest(42, 'recipient@example.com', 2);

    const request = controller.expectOne(`${API_BASE_URL}/campaigns/42/test`);
    expect(request.request.method).toBe('POST');
    expect(request.request.headers.get('Authorization')).toBe('Bearer test-token');
    expect(request.request.body).toEqual({
      email: 'recipient@example.com',
      stepPosition: 2,
    });
    request.flush(null);

    await expectAsync(result).toBeResolved();
  });
});
