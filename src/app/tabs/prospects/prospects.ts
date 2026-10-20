import { CommonModule } from '@angular/common';
import { CdkTrapFocus } from '@angular/cdk/a11y';
import { Component, computed, signal, ViewEncapsulation } from '@angular/core';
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
  protected readonly allProspectColumns = computed<{ id: string; label: string }[]>(() => {
    if (this.source?.allProspectColumns) {
      return this.source.allProspectColumns();
    }
    return [
      ...this.prospectColumns,
      ...this.prospectCustomFieldColumns().map((label: string) => ({ id: `custom:${label}`, label })),
    ];
  });
  protected readonly prospectColumnMenuOpen = signal(false);
  protected readonly selectedProspectColumns = signal<Set<string>>(this.loadProspectColumns());

  protected prospectColumnVisible(column: string): boolean {
    if (this.source?.prospectColumnVisible) {
      return this.source.prospectColumnVisible(column);
    }
    return !this.isSaasSuperAdmin()
      || this.selectedProspectColumns().has(column)
      || column.startsWith('custom:') && !this.knownProspectColumns().has(column);
  }

  protected toggleProspectColumnMenu(): void {
    if (this.source?.toggleProspectColumnMenu) {
      this.source.toggleProspectColumnMenu();
      return;
    }
    this.prospectColumnMenuOpen.update((value) => !value);
  }

  protected toggleProspectColumn(column: string): void {
    if (this.source?.toggleProspectColumn) {
      this.source.toggleProspectColumn(column);
      return;
    }
    if (!this.isSaasSuperAdmin()) return;
    this.selectedProspectColumns.update((current) => {
      const next = new Set(current);
      const known = new Set(this.knownProspectColumns());
      const currentlyVisible = this.prospectColumnVisible(column);
      if (currentlyVisible) { if (this.prospectVisibleColumnCount() > 2) next.delete(column); }
      else next.add(column);
      known.add(column);
      localStorage.setItem('pulse.prospects.visible-columns', JSON.stringify([...next]));
      localStorage.setItem('pulse.prospects.known-columns', JSON.stringify([...known]));
      this.knownProspectColumns.set(known);
      return next;
    });
  }

  protected prospectVisibleColumnCount(): number {
    if (this.source?.prospectVisibleColumnCount) {
      return this.source.prospectVisibleColumnCount();
    }
    return this.allProspectColumns().filter((column: { id: string }) => this.prospectColumnVisible(column.id)).length + 1;
  }

  protected prospectCustomFieldValue(prospect: { customFields: Record<string,string> }, label: string): string {
    return prospect.customFields[label] ?? '—';
  }

  private readonly knownProspectColumns = signal<Set<string>>(this.loadKnownProspectColumns());

  private loadProspectColumns(): Set<string> {
    const all: string[] = this.prospectColumns.map((column) => column.id);
    try {
      const saved: unknown = JSON.parse(localStorage.getItem('pulse.prospects.visible-columns') ?? '[]');
      const valid = Array.isArray(saved) ? saved.filter((column): column is string => typeof column === 'string' && all.includes(column)) : [];
      return new Set(valid.length ? valid : all);
    } catch { return new Set(all); }
  }

  private loadKnownProspectColumns(): Set<string> {
    const standard = this.prospectColumns.map((column) => column.id);
    try {
      const saved: unknown = JSON.parse(localStorage.getItem('pulse.prospects.known-columns') ?? '[]');
      return new Set(Array.isArray(saved) ? [...standard, ...saved.filter((column): column is string => typeof column === 'string')] : standard);
    } catch { return new Set(standard); }
  }
}
