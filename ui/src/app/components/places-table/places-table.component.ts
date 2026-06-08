import { Component, Output, EventEmitter, OnInit, signal } from '@angular/core';
import { CommonModule } from '@angular/common';
import { Router } from '@angular/router';
import { MatButtonModule } from '@angular/material/button';
import { MatIconModule } from '@angular/material/icon';
import { MatTooltipModule } from '@angular/material/tooltip';
import { ApiService } from '../../services/api.service';
import { FilterService } from '../../services/filter.service';
import { Place } from '../../models/place.model';

@Component({
  selector: 'app-places-table',
  standalone: true,
  imports: [CommonModule, MatButtonModule, MatIconModule, MatTooltipModule],
  templateUrl: './places-table.component.html',
  styleUrls: ['./places-table.component.scss']
})
export class PlacesTableComponent implements OnInit {
  @Output() editPlace = new EventEmitter<number>();

  data = signal<Place[]>([]);
  total = signal(0);
  page = signal(1);
  pageSize = 50;
  totalPages = signal(0);
  loading = signal(true);

  sortBy = signal<string>('');
  sortOrder = signal<'asc' | 'desc' | ''>('');

  constructor(
    private api: ApiService,
    private filterService: FilterService,
    public router: Router,
  ) {}

  ngOnInit() { this.loadPlaces(); }

  loadPlaces() {
    this.loading.set(true);
    const state = this.filterService.getCurrentState();
    const params: Record<string, string | number> = {
      page: this.page(),
      page_size: this.pageSize
    };

    if (state.mode === 'normal') {
      if (state.category) params['category'] = state.category;
      if (state.city) params['city'] = state.city;
      if (state.subCategory) params['sub_category'] = state.subCategory;
      if (state.state) params['state'] = state.state;
      if (state.search) params['search'] = state.search;
    } else {
      if (state.categories?.length) params['categories'] = state.categories.join(',');
      if (state.cities?.length) params['cities'] = state.cities.join(',');
      if (state.subcategories?.length) params['sub_categories'] = state.subcategories.join(',');
      if (state.states?.length) params['states'] = state.states.join(',');
      if (state.search) params['search'] = state.search;
    }

    if (this.sortBy()) {
      params['sort_by'] = this.sortBy();
      params['sort_order'] = this.sortOrder() || 'asc';
    }

    this.api.getPlaces(params).subscribe({
      next: (res) => {
        this.data.set(res.data);
        this.total.set(res.total);
        this.totalPages.set(res.total_pages);
        this.loading.set(false);
      },
      error: () => {
        this.data.set([]);
        this.total.set(0);
        this.totalPages.set(0);
        this.loading.set(false);
      }
    });
  }

  goPage(p: number) {
    this.page.set(p);
    this.loadPlaces();
  }

  rowNum(i: number): number {
    return (this.page() - 1) * this.pageSize + i + 1;
  }

  catClass(category: string): string {
    return 'cat-' + category.toLowerCase().replace(/\s+/g, '-');
  }

  toggleSort(column: string) {
    if (this.sortBy() === column) {
      if (this.sortOrder() === 'asc') {
        this.sortOrder.set('desc');
      } else {
        this.sortBy.set('');
        this.sortOrder.set('');
      }
    } else {
      this.sortBy.set(column);
      this.sortOrder.set('asc');
    }
    this.page.set(1);
    this.loadPlaces();
  }

  sortIcon(column: string): string {
    if (this.sortBy() !== column) return 'unfold_more';
    return this.sortOrder() === 'asc' ? 'arrow_upward' : 'arrow_downward';
  }
}
