import { CommonModule } from '@angular/common';
import { Component, ViewEncapsulation } from '@angular/core';
import { FormsModule } from '@angular/forms';
import { DatePickerModule } from 'primeng/datepicker';
import { SelectModule } from 'primeng/select';
import { TabComponentBase } from '../../tab-component-base';

@Component({
  selector: 'app-scheduled-scraper-tab',
  imports: [CommonModule, FormsModule, DatePickerModule, SelectModule],
  templateUrl: './scheduled.html',
  styleUrl: './scheduled.scss',
  encapsulation: ViewEncapsulation.None,
})
export class ScheduledScraperTab extends TabComponentBase {}