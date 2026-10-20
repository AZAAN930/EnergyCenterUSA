import { CommonModule } from '@angular/common';
import { CdkTrapFocus } from '@angular/cdk/a11y';
import { Component, signal, ViewEncapsulation } from '@angular/core';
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
  protected readonly prospectColumns = [
    { id: 'prospect', label: 'Prospect' }, { id: 'type', label: 'Type' },
    { id: 'email', label: 'Email' }, { id: 'phone', label: 'Phone #' },
    { id: 'website', label: 'Website' }, { id: 'location', label: 'Location' },
    { id: 'status', label: 'Status' },
  ] as const;
  protected readonly prospectColumnMenuOpen = signal(false);
  protected readonly selectedProspectColumns = signal<Set<string>>(this.loadProspectColumns());

  protected prospectColumnVisible(column: string): boolean {
    return !this.isSaasSuperAdmin() || this.selectedProspectColumns().has(column);
  }

  protected toggleProspectColumnMenu(): void {
    this.prospectColumnMenuOpen.update((value) => !value);
  }

  protected toggleProspectColumn(column: string): void {
    if (!this.isSaasSuperAdmin()) return;
    this.selectedProspectColumns.update((current) => {
      const next = new Set(current);
      if (next.has(column)) { if (next.size > 1) next.delete(column); }
      else next.add(column);
      localStorage.setItem('pulse.prospects.visible-columns', JSON.stringify([...next]));
      return next;
    });
  }

  protected prospectVisibleColumnCount(): number {
    return this.prospectColumns.filter((column) => this.prospectColumnVisible(column.id)).length + 1;
  }

  private loadProspectColumns(): Set<string> {
    const all: string[] = this.prospectColumns.map((column) => column.id);
    try {
      const saved: unknown = JSON.parse(localStorage.getItem('pulse.prospects.visible-columns') ?? '[]');
      const valid = Array.isArray(saved) ? saved.filter((column): column is string => typeof column === 'string' && all.includes(column)) : [];
      return new Set(valid.length ? valid : all);
    } catch { return new Set(all); }
  }
}
