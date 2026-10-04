import { CommonModule } from '@angular/common';
import { Component, ViewEncapsulation } from '@angular/core';
import { FormsModule } from '@angular/forms';
import { DatePickerModule } from 'primeng/datepicker';
import { SelectModule } from 'primeng/select';
import { TabComponentBase } from '../tab-component-base';

@Component({
  selector: 'app-dnd-emails-tab',
  imports: [CommonModule, FormsModule, DatePickerModule, SelectModule],
  templateUrl: './dnd-emails.html',
  styleUrl: './dnd-emails.scss',
  encapsulation: ViewEncapsulation.None,
})
export class DndEmailsTab extends TabComponentBase {}
