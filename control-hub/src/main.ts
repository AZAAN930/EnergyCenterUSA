import { bootstrapApplication } from '@angular/platform-browser';
import { provideHttpClient } from '@angular/common/http';
import { ControlHubApp } from './app/control-hub.app';

bootstrapApplication(ControlHubApp, { providers: [provideHttpClient()] }).catch(console.error);
