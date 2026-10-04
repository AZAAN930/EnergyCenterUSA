import { CommonModule } from '@angular/common';
import { CdkTrapFocus } from '@angular/cdk/a11y';
import { Component, ViewEncapsulation } from '@angular/core';
import { FormsModule } from '@angular/forms';
import { DatePickerModule } from 'primeng/datepicker';
import { SelectModule } from 'primeng/select';
import { TabComponentBase } from '../tab-component-base';

@Component({
  selector: 'app-prospects-tab',
  imports: [CommonModule, FormsModule, DatePickerModule, SelectModule, CdkTrapFocus],
  templateUrl: './prospects.html',
  styleUrl: './prospects.scss',
  encapsulation: ViewEncapsulation.None,
})
export class ProspectsTab extends TabComponentBase {}