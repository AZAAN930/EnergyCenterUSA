import { CommonModule } from '@angular/common';
import { A11yModule } from '@angular/cdk/a11y';
import { FormsModule } from '@angular/forms';
import { DatePickerModule } from 'primeng/datepicker';
import { SelectModule } from 'primeng/select';
import {
  AfterViewInit,
  DestroyRef,
  Component,
  ElementRef,
  Injector,
  ViewEncapsulation,
  effect,
  inject,
  input,
  signal,
  viewChild,
} from '@angular/core';
import * as Leaflet from 'leaflet';
import type { ProspectMapPoint } from '../../prospects.service';

import { TabComponentBase } from '../tab-component-base';
import { EcButtonDirective } from '../../shared/ui/button';

const leafletRuntime = { ...Leaflet } as typeof Leaflet;
(globalThis as typeof globalThis & { L: typeof Leaflet }).L = leafletRuntime;
const markerClusterReady = import('leaflet.markercluster');

@Component({
  selector: 'app-overview-tab',

  imports: [
    CommonModule,
    A11yModule,
    FormsModule,
    DatePickerModule,
    SelectModule,
    EcButtonDirective,
  ],

  templateUrl: './overview.html',
  styleUrl: './overview.scss',

  encapsulation: ViewEncapsulation.None,
})
export class OverviewTab extends TabComponentBase implements AfterViewInit {
  // Map points arrive while Leaflet is still booting. Keep this as a real input
  // instead of reading it through the tab proxy so the first value is retained.
  readonly overviewMapPoints = input<ProspectMapPoint[]>([]);
  readonly overviewRangeOptions = [
    { label: 'Last 7 days', value: '7' },
    { label: 'Last 30 days', value: '30' },
    { label: 'Last 90 days', value: '90' },
    { label: 'Custom range', value: 'custom' },
  ];
  protected readonly activityTooltipIndex = signal<number | null>(null);
  protected readonly expandedMapOpen = signal(false);

  private readonly injector = inject(Injector);
  private readonly destroyRef = inject(DestroyRef);
  private readonly mapElement = viewChild.required<ElementRef<HTMLElement>>('locationMap');
  private readonly expandedMapElement = viewChild<ElementRef<HTMLElement>>('expandedLocationMap');
  private readonly leaflet = leafletRuntime;
  private map?: Leaflet.Map;
  private clusters?: Leaflet.LayerGroup;
  private expandedMap?: Leaflet.Map;
  private expandedClusters?: Leaflet.LayerGroup;
  private initialBoundsFitted = false;
  private layoutFrame?: number;

  protected updateActivityTooltip(event: PointerEvent): void {
    const points = this.overviewActivity();
    const plot = event.currentTarget as HTMLElement | null;
    if (!plot || !points.length) return;

    const bounds = plot.getBoundingClientRect();
    const progress = Math.min(1, Math.max(0, (event.clientX - bounds.left) / bounds.width));
    this.activityTooltipIndex.set(Math.round(progress * (points.length - 1)));
  }

  protected showActivityTooltip(): void {
    if (this.activityTooltipIndex() !== null || !this.overviewActivity().length) return;
    this.activityTooltipIndex.set(0);
  }

  protected navigateActivityTooltip(event: KeyboardEvent): void {
    const points = this.overviewActivity();
    if (!points.length) return;

    const current = this.activityTooltipIndex() ?? 0;
    let next = current;

    if (event.key === 'ArrowRight') next = Math.min(points.length - 1, current + 1);
    else if (event.key === 'ArrowLeft') next = Math.max(0, current - 1);
    else if (event.key === 'Home') next = 0;
    else if (event.key === 'End') next = points.length - 1;
    else if (event.key === 'Escape') {
      this.hideActivityTooltip();
      return;
    } else return;

    event.preventDefault();
    this.activityTooltipIndex.set(next);
  }

  protected hideActivityTooltip(): void {
    this.activityTooltipIndex.set(null);
  }

  protected activityTooltipPoint() {
    const index = this.activityTooltipIndex();
    return index === null ? null : this.overviewActivity()[index] ?? null;
  }

  protected activityTooltipPosition(): number {
    const index = this.activityTooltipIndex();
    const total = this.overviewActivity().length;
    return index === null || total < 2 ? 50 : index / (total - 1) * 100;
  }

  protected activityTooltipSeriesPosition(series: 'prospects' | 'sent' | 'opened'): number {
    const point = this.activityTooltipPoint();
    const max = this.overviewActivityMax();
    return point && max > 0 ? 100 - point[series] / max * 100 : 100;
  }

  protected activityTooltipAriaLabel(): string {
    const point = this.activityTooltipPoint();
    return point
      ? `${point.label}: ${point.prospects} new prospects, ${point.sent} emails sent, ${point.opened} email opens.`
      : 'Prospecting activity chart. Focus and use the left and right arrow keys to inspect each date.';
  }

  protected activityTooltipAlignment(): 'start' | 'center' | 'end' {
    const position = this.activityTooltipPosition();
    if (position < 16) return 'start';
    if (position > 84) return 'end';
    return 'center';
  }

  async ngAfterViewInit(): Promise<void> {
    await markerClusterReady;
    if (this.destroyRef.destroyed) return;

    const continentalUsBounds = this.continentalUsBounds();

    effect(() => {
      const points = this.overviewMapPoints();
      this.darkMode();
      this.renderPoints(points);
      this.renderPoints(points, this.expandedMap, this.expandedClusters);
    }, { injector: this.injector });

    const mapElement = this.mapElement().nativeElement;
    const resizeObserver = new ResizeObserver(([entry]) => {
      if (!entry || entry.contentRect.width <= 0 || entry.contentRect.height <= 0) return;
      if (this.map) this.refreshMapLayout(continentalUsBounds);
      else this.initializeMap(continentalUsBounds);
    });
    resizeObserver.observe(mapElement);
    this.queueMapLayout(continentalUsBounds);
    this.destroyRef.onDestroy(() => {
      resizeObserver.disconnect();
      if (this.layoutFrame !== undefined) cancelAnimationFrame(this.layoutFrame);
      this.map?.remove();
      this.expandedMap?.remove();
    });
  }

  private queueMapLayout(bounds: Leaflet.LatLngBounds): void {
    if (this.destroyRef.destroyed) return;
    if (this.layoutFrame !== undefined) cancelAnimationFrame(this.layoutFrame);
    this.layoutFrame = requestAnimationFrame(() => {
      this.layoutFrame = undefined;
      if (this.map) this.refreshMapLayout(bounds);
      else this.initializeMap(bounds);
    });
  }

  private initializeMap(bounds: Leaflet.LatLngBounds): void {
    const element = this.mapElement().nativeElement;
    if (this.map || element.clientWidth <= 0 || element.clientHeight <= 0) return;

    this.map = this.createMap(element);
    this.addMapBase(this.map);
    this.clusters = this.createClusters(this.map);
    this.map.fitBounds(bounds, { padding: [22, 22], animate: false });
    this.initialBoundsFitted = true;
    this.renderPoints(this.overviewMapPoints());
  }

  private refreshMapLayout(bounds: Leaflet.LatLngBounds): void {
    const element = this.mapElement().nativeElement;
    if (!this.map || element.clientWidth <= 0 || element.clientHeight <= 0) return;

    this.map.invalidateSize({ animate: false });
    if (!this.initialBoundsFitted) {
      this.initialBoundsFitted = true;
      this.map.fitBounds(bounds, { padding: [22, 22], animate: false });
    }
    this.renderPoints(this.overviewMapPoints());
  }

  protected openExpandedMap(): void {
    this.expandedMapOpen.set(true);
    window.setTimeout(() => this.initializeExpandedMap());
  }

  protected closeExpandedMap(): void {
    this.expandedMap?.remove();
    this.expandedMap = undefined;
    this.expandedClusters = undefined;
    this.expandedMapOpen.set(false);
  }

  private initializeExpandedMap(): void {
    const element = this.expandedMapElement()?.nativeElement;
    if (!element || this.expandedMap) return;

    this.expandedMap = this.createMap(element);
    this.addMapBase(this.expandedMap);
    this.expandedClusters = this.createClusters(this.expandedMap);
    this.expandedMap.fitBounds(this.continentalUsBounds(), { padding: [34, 34], animate: false });
    this.renderPoints(this.overviewMapPoints(), this.expandedMap, this.expandedClusters);
  }

  private createMap(element: HTMLElement): Leaflet.Map {
    const L = this.leaflet;
    const map = L.map(element, {
      center: [38.8, -96.5],
      zoom: 4,
      minZoom: 3,
      maxZoom: 18,
      zoomControl: false,
      attributionControl: false,
      maxBounds: L.latLngBounds([20, -132], [53, -60]),
      maxBoundsViscosity: 0.8,
    });
    L.control.zoom({ position: 'bottomleft' }).addTo(map);
    L.control.attribution({ position: 'bottomright', prefix: false }).addTo(map);
    return map;
  }

  private continentalUsBounds(): Leaflet.LatLngBounds {
    return this.leaflet.latLngBounds([24.396308, -125], [49.384358, -66.93457]);
  }

  private addMapBase(map: Leaflet.Map): void {
    const L = this.leaflet;
    L.tileLayer('https://tile.openstreetmap.org/{z}/{x}/{y}.png', {
      attribution:
        '&copy; <a href="https://www.openstreetmap.org/copyright" target="_blank" rel="noopener">OpenStreetMap contributors</a>',
      maxZoom: 19,
    }).addTo(map);
  }

  private createClusters(map: Leaflet.Map): Leaflet.LayerGroup {
    const L = this.leaflet;
    if (typeof L.markerClusterGroup !== 'function') return L.layerGroup().addTo(map);

    return L.markerClusterGroup({
      showCoverageOnHover: false,
      maxClusterRadius: 58,
      spiderfyOnMaxZoom: true,
      zoomToBoundsOnClick: true,
      removeOutsideVisibleBounds: true,
      animate: true,
      animateAddingMarkers: true,
      iconCreateFunction: cluster => {
        const count = cluster.getChildCount();
        const size = count >= 25 ? 58 : count >= 10 ? 52 : 46;
        return L.divIcon({
          className: 'prospect-cluster-wrap',
          html: `<span class="prospect-cluster" style="width:${size}px;height:${size}px">${count}</span>`,
          iconSize: [size, size],
          iconAnchor: [size / 2, size / 2],
        });
      },
    }).addTo(map);
  }

  private renderPoints(
    points: Array<Record<string, any>>,
    map = this.map,
    clusters = this.clusters,
  ): void {
    if (!map || !clusters) return;
    clusters.clearLayers();
    const L = this.leaflet;
    for (const point of points) {
      const position: Leaflet.LatLngExpression = [point.latitude, point.longitude];
      const content = this.tooltip(point);
      const marker = L.marker(position, {
        icon: L.divIcon({
          className: 'prospect-marker-wrap',
          html: '<span class="prospect-marker"><span></span></span>',
          iconSize: [28, 28],
          iconAnchor: [14, 14],
          tooltipAnchor: [0, -15],
        }),
        title: point.name,
      });
      marker.bindTooltip(content, {
        className: 'prospect-map-tooltip',
        direction: 'top',
        offset: [0, -12],
        opacity: 1,
        sticky: false,
      });
      marker.bindPopup(content, {
        className: 'prospect-map-popup',
        closeButton: true,
        offset: [0, -10],
        maxWidth: 280,
      });
      clusters.addLayer(marker);
    }
  }

  private tooltip(point: Record<string, any>): string {
    const escape = (value: unknown) => String(value ?? '').replace(/[&<>'"]/g, character => ({
      '&': '&amp;', '<': '&lt;', '>': '&gt;', "'": '&#39;', '"': '&quot;',
    })[character]!);
    const website = String(point.website ?? '').trim();
    const websiteUrl = /^https?:\/\//i.test(website) ? website : '';
    const websiteMarkup = websiteUrl
      ? `<a class="map-prospect-website" href="${escape(websiteUrl)}" target="_blank" rel="noopener noreferrer">${escape(websiteUrl.replace(/^https?:\/\//i, '').replace(/\/$/, ''))}</a>`
      : `<span>${escape(website || 'Website unavailable')}</span>`;
    return `
      <div class="map-prospect-card">
        <strong class="map-prospect-name">${escape(point.name)}</strong>
        <div class="map-prospect-detail">
          <span class="map-prospect-detail-icon">
            <svg viewBox="0 0 24 24" aria-hidden="true"><path d="M4 21V5a2 2 0 0 1 2-2h9a2 2 0 0 1 2 2v16M8 7h2M8 11h2M8 15h2M13 7h1M13 11h1M13 15h1M3 21h18"/></svg>
          </span>
          <span>${escape(point.type || 'Business prospect')}</span>
        </div>
        <div class="map-prospect-detail">
          <span class="map-prospect-detail-icon">
            <svg viewBox="0 0 24 24" aria-hidden="true"><path d="M20 10c0 5-8 11-8 11S4 15 4 10a8 8 0 1 1 16 0Z"/><circle cx="12" cy="10" r="2.5"/></svg>
          </span>
          <span>${escape(point.address || point.zipcode || 'Location unavailable')}</span>
        </div>
        <div class="map-prospect-detail map-prospect-website-row">
          <span class="map-prospect-detail-icon">
            <svg viewBox="0 0 24 24" aria-hidden="true"><circle cx="12" cy="12" r="9"/><path d="M3 12h18M12 3c2.2 2.5 3.3 5.5 3.3 9S14.2 18.5 12 21c-2.2-2.5-3.3-5.5-3.3-9S9.8 5.5 12 3Z"/></svg>
          </span>
          ${websiteMarkup}
        </div>
        <span class="map-prospect-status"><i></i>${escape(point.status)}</span>
      </div>`;
  }
}
