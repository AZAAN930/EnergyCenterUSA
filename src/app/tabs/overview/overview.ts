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
import type * as Leaflet from 'leaflet';
import type { ProspectMapPoint } from '../../prospects.service';

import { TabComponentBase } from '../tab-component-base';

@Component({
  selector: 'app-overview-tab',

  imports: [
    CommonModule,
    A11yModule,
    FormsModule,
    DatePickerModule,
    SelectModule,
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
    { label: 'Custom range…', value: 'custom' },
  ];
  protected readonly activityTooltipIndex = signal<number | null>(null);
  protected readonly expandedMapOpen = signal(false);

  private readonly injector = inject(Injector);
  private readonly destroyRef = inject(DestroyRef);
  private readonly mapElement = viewChild.required<ElementRef<HTMLElement>>('locationMap');
  private readonly expandedMapElement = viewChild<ElementRef<HTMLElement>>('expandedLocationMap');
  private leaflet?: typeof Leaflet;
  private map?: Leaflet.Map;
  private clusters?: Leaflet.MarkerClusterGroup;
  private expandedMap?: Leaflet.Map;
  private expandedClusters?: Leaflet.MarkerClusterGroup;

  protected updateActivityTooltip(event: PointerEvent): void {
    const points = this.overviewActivity();
    const plot = event.currentTarget as HTMLElement | null;
    if (!plot || !points.length) return;

    const bounds = plot.getBoundingClientRect();
    const progress = Math.min(1, Math.max(0, (event.clientX - bounds.left) / bounds.width));
    this.activityTooltipIndex.set(Math.round(progress * (points.length - 1)));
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

  protected activityTooltipAlignment(): 'start' | 'center' | 'end' {
    const position = this.activityTooltipPosition();
    if (position < 16) return 'start';
    if (position > 84) return 'end';
    return 'center';
  }

  async ngAfterViewInit(): Promise<void> {
    const L = await import('leaflet');
    await import('leaflet.markercluster');
    this.leaflet = L;

    const continentalUsBounds = this.continentalUsBounds();
    this.map = this.createMap(this.mapElement().nativeElement);
    this.clusters = this.createClusters(this.map);
    await this.addMapBase(this.map);
    this.map.fitBounds(continentalUsBounds, { padding: [22, 22] });

    effect(() => {
      const points = this.overviewMapPoints();
      this.darkMode();
      this.renderPoints(points);
      this.renderPoints(points, this.expandedMap, this.expandedClusters);
    }, { injector: this.injector });

    const mapElement = this.mapElement().nativeElement;
    let firstLayout = true;
    const resizeObserver = new ResizeObserver(() => {
      // Keep Leaflet's moveend event: markercluster uses it to restore layers
      // that were pruned while the container had zero/partial dimensions.
      this.map?.invalidateSize();
      if (firstLayout) {
        firstLayout = false;
        this.map?.fitBounds(continentalUsBounds, { padding: [22, 22], animate: false });
      }
      this.renderPoints(this.overviewMapPoints());
    });
    resizeObserver.observe(mapElement);
    this.destroyRef.onDestroy(() => resizeObserver.disconnect());
    this.destroyRef.onDestroy(() => this.expandedMap?.remove());
  }

  protected openExpandedMap(event?: Event): void {
    const target = event?.target as HTMLElement | null;
    if (target?.closest('.leaflet-control')) return;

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
    if (!element || !this.leaflet || this.expandedMap) return;

    this.expandedMap = this.createMap(element);
    this.expandedClusters = this.createClusters(this.expandedMap);
    void this.addMapBase(this.expandedMap);
    this.expandedMap.fitBounds(this.continentalUsBounds(), { padding: [34, 34], animate: false });
    this.renderPoints(this.overviewMapPoints(), this.expandedMap, this.expandedClusters);
  }

  private createMap(element: HTMLElement): Leaflet.Map {
    const L = this.leaflet!;
    const map = L.map(element, {
      center: [38.8, -96.5],
      zoom: 4,
      minZoom: 3,
      maxZoom: 12,
      zoomControl: false,
      attributionControl: false,
      maxBounds: L.latLngBounds([20, -132], [53, -60]),
      maxBoundsViscosity: 0.8,
    });
    L.control.zoom({ position: 'bottomleft' }).addTo(map);
    return map;
  }

  private continentalUsBounds(): Leaflet.LatLngBounds {
    return this.leaflet!.latLngBounds([24.396308, -125], [49.384358, -66.93457]);
  }

  private async addMapBase(map: Leaflet.Map): Promise<void> {
    const L = this.leaflet!;
    try {
      const response = await fetch('/us-states.geojson');
      if (!response.ok) throw new Error('US map data could not be loaded.');
      const usa = await response.json();
      L.geoJSON({
        ...usa,
        features: usa.features.filter(
          (feature: any) => !['Alaska', 'Hawaii', 'Puerto Rico'].includes(feature?.properties?.name),
        ),
      }, {
        style: { color: '#91b5c5', weight: 1.15, opacity: 1, fillColor: '#e7f1f5', fillOpacity: 1 },
        interactive: false,
      }).addTo(map);
    } catch (error) {
      console.error('Unable to load US vector map.', error);
    }
  }

  private createClusters(map: Leaflet.Map): Leaflet.MarkerClusterGroup {
    const L = this.leaflet!;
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
    if (!L) return;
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
        <span class="map-prospect-status"><i></i>${escape(point.status)}</span>
      </div>`;
  }
}
