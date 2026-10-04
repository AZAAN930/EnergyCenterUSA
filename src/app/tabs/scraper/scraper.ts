import { CommonModule } from '@angular/common';
import { Component, ViewEncapsulation } from '@angular/core';
import { FormsModule } from '@angular/forms';
import { DatePickerModule } from 'primeng/datepicker';
import { SelectModule } from 'primeng/select';
import { TabComponentBase } from '../tab-component-base';
import { SingleScraperTab } from './single/single';
import { BulkScraperTab } from './bulk/bulk';
import { ScheduledScraperTab } from './scheduled/scheduled';

@Component({
  selector: 'app-scraper-tab',
  imports: [CommonModule, FormsModule, DatePickerModule, SelectModule, SingleScraperTab, BulkScraperTab, ScheduledScraperTab],
  templateUrl: './scraper.html',
  styleUrl: './scraper.scss',
  encapsulation: ViewEncapsulation.None,
})
export class ScraperTabComponent extends TabComponentBase {}
