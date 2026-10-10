import { CommonModule } from '@angular/common';
import { Component, ViewEncapsulation } from '@angular/core';
import { TabComponentBase } from '../../tab-component-base';

@Component({
  selector: 'app-mailboxes-settings-tab',
  imports: [CommonModule],
  templateUrl: './mailboxes.html',
  styleUrl: './mailboxes.scss',
  encapsulation: ViewEncapsulation.None,
})
export class MailboxesSettingsTab extends TabComponentBase {}
