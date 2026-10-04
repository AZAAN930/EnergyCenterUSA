import { CommonModule } from '@angular/common';
import { Component, ViewEncapsulation } from '@angular/core';
import { FormsModule } from '@angular/forms';
import { DatePickerModule } from 'primeng/datepicker';
import { SelectModule } from 'primeng/select';
import { TabComponentBase } from '../tab-component-base';
import { GeneralSettingsTab } from './general/general';
import { NotificationsSettingsTab } from './notifications/notifications';
import { AccountSettingsTab } from './account/account';
import { CompaniesSettingsTab } from './companies/companies';
import { UsersSettingsTab } from './users/users';
import { MailboxesSettingsTab } from './mailboxes/mailboxes';
import { BackgroundServicesSettingsTab } from './background-services/background-services';

@Component({
  selector: 'app-settings-tab',
  imports: [CommonModule, FormsModule, DatePickerModule, SelectModule, GeneralSettingsTab, NotificationsSettingsTab, AccountSettingsTab, CompaniesSettingsTab, UsersSettingsTab, MailboxesSettingsTab, BackgroundServicesSettingsTab],
  templateUrl: './settings.html',
  styleUrl: './settings.scss',
  encapsulation: ViewEncapsulation.None,
})
export class SettingsTab extends TabComponentBase {}
