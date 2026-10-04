import { CommonModule } from '@angular/common';
import { Component, ViewEncapsulation } from '@angular/core';
import { FormsModule } from '@angular/forms';
import { DatePickerModule } from 'primeng/datepicker';
import { SelectModule } from 'primeng/select';
import { TabComponentBase } from '../tab-component-base';

@Component({
  selector: 'app-activity-logs-tab',
  imports: [CommonModule, FormsModule, DatePickerModule, SelectModule],
  templateUrl: './activity-logs.html',
  styleUrl: './activity-logs.scss',
  encapsulation: ViewEncapsulation.None,
})
export class ActivityLogsTab extends TabComponentBase {}
