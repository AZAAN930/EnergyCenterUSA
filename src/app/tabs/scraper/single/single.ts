import { CommonModule } from '@angular/common';
import { Component, ViewEncapsulation } from '@angular/core';
import { FormsModule } from '@angular/forms';
import { DatePickerModule } from 'primeng/datepicker';
import { SelectModule } from 'primeng/select';
import { TabComponentBase } from '../../tab-component-base';
import { EcButtonDirective } from '../../../shared/ui/button';

@Component({
  selector: 'app-single-scraper-tab',
  imports: [CommonModule, FormsModule, DatePickerModule, SelectModule, EcButtonDirective],
  templateUrl: './single.html',
  styleUrl: './single.scss',
  encapsulation: ViewEncapsulation.None,
})
export class SingleScraperTab extends TabComponentBase {}
