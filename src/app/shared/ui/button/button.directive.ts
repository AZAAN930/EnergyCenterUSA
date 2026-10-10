import { booleanAttribute, Directive, HostListener, input } from '@angular/core';

export type EcButtonVariant =
  | 'primary'
  | 'secondary'
  | 'outline'
  | 'ghost'
  | 'tertiary'
  | 'destructive'
  | 'warning'
  | 'success'
  | 'link';

export type EcButtonSize = 'sm' | 'md' | 'lg';

@Directive({
  selector: 'button[ecButton], a[ecButton]',
  standalone: true,
  host: {
    class: 'ec-button',
    '[attr.data-ec-variant]': 'ecButton()',
    '[attr.data-ec-size]': 'buttonSize()',
    '[attr.data-ec-icon-only]': 'iconOnly() ? "" : null',
    '[attr.aria-busy]': 'buttonLoading() ? "true" : null',
    '[class.ec-button--loading]': 'buttonLoading()',
  },
})
export class EcButtonDirective {
  readonly ecButton = input<EcButtonVariant>('primary');
  readonly buttonSize = input<EcButtonSize>('md');
  readonly buttonLoading = input(false, { transform: booleanAttribute });
  readonly iconOnly = input(false, { transform: booleanAttribute });

  @HostListener('click', ['$event'])
  protected preventClickWhileLoading(event: Event): void {
    if (!this.buttonLoading()) return;
    event.preventDefault();
    event.stopImmediatePropagation();
  }
}
