import { CommonModule } from '@angular/common';
import { Component, ViewEncapsulation } from '@angular/core';
import { FormsModule } from '@angular/forms';
import { DatePickerModule } from 'primeng/datepicker';
import { SelectModule } from 'primeng/select';
import { TabComponentBase } from '../../tab-component-base';
import { EcButtonDirective } from '../../../shared/ui/button';

@Component({
  selector: 'app-companies-settings-tab',
  imports: [CommonModule, FormsModule, DatePickerModule, SelectModule, EcButtonDirective],
  templateUrl: './companies.html',
  styleUrl: './companies.scss',
  encapsulation: ViewEncapsulation.None,
})
export class CompaniesSettingsTab extends TabComponentBase {}
