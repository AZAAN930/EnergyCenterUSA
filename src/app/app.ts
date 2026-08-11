import { CommonModule } from '@angular/common';
import { Component, computed, signal } from '@angular/core';
import { FormsModule } from '@angular/forms';

type ActivityType = 'email' | 'prospect' | 'system' | 'campaign';
type ActivityGroup = 'Today' | 'Yesterday';

interface Activity {
  id: number;
  type: ActivityType;
  title: string;
  description: string;
  actor: string;
  initials: string;
  time: string;
  group: ActivityGroup;
  status?: string;
}

@Component({
  selector: 'app-root',
  imports: [CommonModule, FormsModule],
  templateUrl: './app.html',
  styleUrl: './app.scss',
})
export class App {
  protected readonly activityGroups: ActivityGroup[] = ['Today', 'Yesterday'];
  protected readonly search = signal('');
  protected readonly activeType = signal<'all' | ActivityType>('all');
  protected readonly mobileMenuOpen = signal(false);
  protected readonly liveUpdates = signal(true);
  protected readonly toast = signal('');

  protected readonly activities: Activity[] = [
    { id: 1, type: 'email', title: 'Email opened', description: '“A smarter way to cut your energy costs” was opened by Olivia Martin.', actor: 'Olivia Martin', initials: 'OM', time: '2 min ago', group: 'Today', status: 'Opened' },
    { id: 2, type: 'prospect', title: 'New prospect added', description: 'Ethan Brooks from Northstar Manufacturing was added to Qualified Leads.', actor: 'Ethan Brooks', initials: 'EB', time: '18 min ago', group: 'Today', status: 'New lead' },
    { id: 3, type: 'campaign', title: 'Campaign launched', description: 'Q3 Commercial Solar Outreach was sent to 248 prospects.', actor: 'You', initials: 'JD', time: '45 min ago', group: 'Today', status: 'Sending' },
    { id: 4, type: 'email', title: 'Prospect replied', description: 'Sophia Chen replied: “I’d like to learn more about the installation timeline.”', actor: 'Sophia Chen', initials: 'SC', time: '1 hr ago', group: 'Today', status: 'Replied' },
    { id: 5, type: 'prospect', title: 'Prospect moved', description: 'Liam Carter moved from Contacted to Meeting Booked.', actor: 'Liam Carter', initials: 'LC', time: '2 hrs ago', group: 'Today', status: 'Updated' },
    { id: 6, type: 'system', title: 'List import completed', description: '96 of 100 contacts from commercial_leads_aug.csv imported successfully.', actor: 'System', initials: 'SY', time: '3 hrs ago', group: 'Today', status: 'Complete' },
    { id: 7, type: 'email', title: 'Email bounced', description: 'Delivery to alex@greenpeak.example failed due to an invalid address.', actor: 'Alex Morgan', initials: 'AM', time: 'Yesterday, 4:32 PM', group: 'Yesterday', status: 'Bounced' },
    { id: 8, type: 'campaign', title: 'Campaign paused', description: 'Midwest Energy Audit campaign was paused by you.', actor: 'You', initials: 'JD', time: 'Yesterday, 2:18 PM', group: 'Yesterday', status: 'Paused' },
  ];

  protected readonly filteredActivities = computed(() => {
    const query = this.search().trim().toLowerCase();
    const type = this.activeType();
    return this.activities.filter((activity) => {
      const matchesType = type === 'all' || activity.type === type;
      const matchesQuery = !query || `${activity.title} ${activity.description} ${activity.actor}`.toLowerCase().includes(query);
      return matchesType && matchesQuery;
    });
  });

  protected readonly groupedActivities = computed(() => ({
    Today: this.filteredActivities().filter((item) => item.group === 'Today'),
    Yesterday: this.filteredActivities().filter((item) => item.group === 'Yesterday'),
  }));

  protected setFilter(type: 'all' | ActivityType): void { this.activeType.set(type); }

  protected clearFilters(): void {
    this.search.set('');
    this.activeType.set('all');
  }

  protected exportLogs(): void {
    this.showToast(`${this.filteredActivities().length} activity logs exported`);
  }

  protected markAllRead(): void { this.showToast('All activity marked as read'); }

  private showToast(message: string): void {
    this.toast.set(message);
    window.setTimeout(() => this.toast.set(''), 2600);
  }
}
