import { CommonModule } from '@angular/common';
import { CdkTrapFocus } from '@angular/cdk/a11y';
import { Component, ViewEncapsulation } from '@angular/core';
import { FormsModule } from '@angular/forms';
import { DatePickerModule } from 'primeng/datepicker';
import { MultiSelectModule } from 'primeng/multiselect';
import { SelectModule } from 'primeng/select';
import { EcButtonDirective } from '../../shared/ui/button';
import { CampaignsTab } from '../campaigns/campaigns';

@Component({
  selector: 'app-prospects-tab',
  imports: [CommonModule, FormsModule, DatePickerModule, SelectModule, MultiSelectModule, CdkTrapFocus, EcButtonDirective],
  templateUrl: './prospects.html',
  encapsulation: ViewEncapsulation.None,
})
export class ProspectsTab extends CampaignsTab {
  protected override campaignsOnly = false;
}
