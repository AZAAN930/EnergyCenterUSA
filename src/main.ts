import { bootstrapApplication } from '@angular/platform-browser';
import { appConfig } from './app/app.config';
import { App } from './app/app';

const companyId = sessionStorage.getItem('ecusa-company-id');
const cachedAgencyTheme = companyId
  ? sessionStorage.getItem(`ecusa-agency-theme:${companyId}`)
  : null;
if (cachedAgencyTheme && /^(emerald|ocean|royal|violet|rose|sunset|amber|slate|teal|crimson)$/.test(cachedAgencyTheme)) {
  document.documentElement.dataset['agencyTheme'] = cachedAgencyTheme;
}

bootstrapApplication(App, appConfig)
  .catch((err) => console.error(err));
