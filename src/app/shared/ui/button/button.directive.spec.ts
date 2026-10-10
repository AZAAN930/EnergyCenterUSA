import { Component } from '@angular/core';
import { ComponentFixture, TestBed } from '@angular/core/testing';
import { By } from '@angular/platform-browser';
import { EcButtonDirective } from './button.directive';

@Component({
  imports: [EcButtonDirective],
  template: `
    <button ecButton="destructive" buttonSize="lg" [buttonLoading]="loading" (click)="clicks++">
      Delete
    </button>
  `,
})
class ButtonHost {
  loading = false;
  clicks = 0;
}

describe('EcButtonDirective', () => {
  let fixture: ComponentFixture<ButtonHost>;
  let button: HTMLButtonElement;

  beforeEach(async () => {
    await TestBed.configureTestingModule({ imports: [ButtonHost] }).compileComponents();
    fixture = TestBed.createComponent(ButtonHost);
    fixture.detectChanges();
    button = fixture.debugElement.query(By.css('button')).nativeElement;
  });

  it('applies the requested variant and size without replacing the native button', () => {
    expect(button.classList).toContain('ec-button');
    expect(button.dataset['ecVariant']).toBe('destructive');
    expect(button.dataset['ecSize']).toBe('lg');
  });

  it('exposes loading state and blocks duplicate clicks', () => {
    fixture.componentInstance.loading = true;
    fixture.detectChanges();
    button.click();

    expect(button.getAttribute('aria-busy')).toBe('true');
    expect(fixture.componentInstance.clicks).toBe(0);
  });
});
