import { CommonModule } from '@angular/common';
import { Component, ViewEncapsulation } from '@angular/core';
import { FormsModule } from '@angular/forms';
import { DatePickerModule } from 'primeng/datepicker';
import { SelectModule } from 'primeng/select';
import { TabComponentBase } from '../../tab-component-base';

@Component({
  selector: 'app-background-services-settings-tab',
  imports: [CommonModule, FormsModule, DatePickerModule, SelectModule],
  templateUrl: './background-services.html',
  styleUrl: './background-services.scss',
  encapsulation: ViewEncapsulation.None,
})
export class BackgroundServicesSettingsTab extends TabComponentBase {}