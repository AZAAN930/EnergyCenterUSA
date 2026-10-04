import { signal } from '@angular/core';
import { TabComponentBase } from './tab-component-base';

class TestTab extends TabComponentBase {}

describe('TabComponentBase', () => {
  it('forwards writable signals without stripping their setters', () => {
    const context = {
      companyName: signal('Before'),
      readCompanyName() { return this.companyName(); },
    };
    const tab = new TestTab() as TestTab & typeof context;
    tab.app = context;

    tab.companyName.set('After');

    expect(tab.companyName()).toBe('After');
    expect(tab.readCompanyName()).toBe('After');
  });
});
