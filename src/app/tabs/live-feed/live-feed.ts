import { CommonModule } from '@angular/common';
import { Component, ViewEncapsulation } from '@angular/core';
import { FormsModule } from '@angular/forms';
import { DatePickerModule } from 'primeng/datepicker';
import { SelectModule } from 'primeng/select';
import { TabComponentBase } from '../tab-component-base';

@Component({
  selector: 'app-live-feed-tab',
  imports: [CommonModule, FormsModule, DatePickerModule, SelectModule],
  templateUrl: './live-feed.html',
  styleUrl: './live-feed.scss',
  encapsulation: ViewEncapsulation.None,
})
export class LiveFeedTab extends TabComponentBase {}
