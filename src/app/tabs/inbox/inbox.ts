import { CommonModule } from '@angular/common';
import { Component, ViewEncapsulation } from '@angular/core';
import { FormsModule } from '@angular/forms';
import { TabComponentBase } from '../tab-component-base';

@Component({
  selector: 'app-inbox-tab',
  imports: [CommonModule, FormsModule],
  templateUrl: './inbox.html',
  styleUrl: './inbox.scss',
  encapsulation: ViewEncapsulation.None,
})
export class InboxTab extends TabComponentBase {}
