import { Directive, Input, isSignal } from '@angular/core';

@Directive()
export abstract class TabComponentBase {
  private context: any;
  [key: string]: any;

  @Input({ required: true })
  set app(value: any) {
    this.context = value;
  }

  protected get source(): any {
    return this.context;
  }

  constructor() {
    return new Proxy(this, {
      get: (target, key, receiver) => {
        if (Reflect.has(target, key)) return Reflect.get(target, key, receiver);
        const value = target.context?.[key];
        return typeof value === 'function' && !isSignal(value) ? value.bind(target.context) : value;
      },
    });
  }
}
