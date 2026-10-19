import { CommonModule } from '@angular/common';
import { Component, ViewEncapsulation } from '@angular/core';
import { FormsModule } from '@angular/forms';
import { DatePickerModule } from 'primeng/datepicker';
import { SelectModule } from 'primeng/select';
import { TabComponentBase } from '../tab-component-base';
import { EcButtonDirective } from '../../shared/ui/button';
import { DndEmail } from '../../dnd-emails.service';

@Component({
  selector: 'app-dnd-emails-tab',
  imports: [CommonModule, FormsModule, DatePickerModule, SelectModule, EcButtonDirective],
  templateUrl: './dnd-emails.html',
  styleUrl: './dnd-emails.scss',
  encapsulation: ViewEncapsulation.None,
})
export class DndEmailsTab extends TabComponentBase {
  protected unsubscribeFeedback(item:DndEmail):string {
    const labels:Record<string,string>={too_many:'Too many emails',not_relevant:'Content was not relevant',never_signed_up:'Never signed up',not_interested:'No longer interested',other:'Other'};
    const label=item.feedbackCode?labels[item.feedbackCode]??item.feedbackCode:'No feedback';
    return item.feedbackText?`${label} — ${item.feedbackText}`:label;
  }
}
