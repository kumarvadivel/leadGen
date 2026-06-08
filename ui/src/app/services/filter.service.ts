import { Injectable, signal } from '@angular/core';
import { FilterState, SavedFilter } from '../models/place.model';

@Injectable({ providedIn: 'root' })
export class FilterService {
  private readonly STORAGE_KEY = 'masterdata_saved_filters';

  filterMode = signal<'normal' | 'advanced'>('normal');

  // Normal filter values
  category = signal('');
  city = signal('');
  subCategory = signal('');
  state = signal('');
  search = signal('');

  // Advanced filter values (multi-select)
  categories = signal<string[]>([]);
  cities = signal<string[]>([]);
  subcategories = signal<string[]>([]);
  states = signal<string[]>([]);
  advancedSearch = signal('');

  getCurrentState(): FilterState {
    if (this.filterMode() === 'normal') {
      return {
        mode: 'normal',
        category: this.category(),
        city: this.city(),
        subCategory: this.subCategory(),
        state: this.state(),
        search: this.search(),
      };
    }
    return {
      mode: 'advanced',
      categories: [...this.categories()],
      cities: [...this.cities()],
      subcategories: [...this.subcategories()],
      states: [...this.states()],
      search: this.advancedSearch(),
    };
  }

  applyState(state: FilterState): void {
    this.filterMode.set(state.mode);
    if (state.mode === 'normal') {
      this.category.set(state.category || '');
      this.city.set(state.city || '');
      this.subCategory.set(state.subCategory || '');
      this.state.set(state.state || '');
      this.search.set(state.search || '');
    } else {
      this.categories.set(state.categories || []);
      this.cities.set(state.cities || []);
      this.subcategories.set(state.subcategories || []);
      this.states.set(state.states || []);
      this.advancedSearch.set(state.search || '');
    }
  }

  resetAll(): void {
    this.category.set('');
    this.city.set('');
    this.subCategory.set('');
    this.state.set('');
    this.search.set('');
    this.categories.set([]);
    this.cities.set([]);
    this.subcategories.set([]);
    this.states.set([]);
    this.advancedSearch.set('');
  }

  getSavedFilters(): SavedFilter[] {
    try { return JSON.parse(localStorage.getItem(this.STORAGE_KEY) || '[]'); }
    catch { return []; }
  }

  saveFilter(name: string): void {
    const filters = this.getSavedFilters();
    filters.push({ name, state: this.getCurrentState() });
    localStorage.setItem(this.STORAGE_KEY, JSON.stringify(filters));
  }

  deleteFilter(index: number): void {
    const filters = this.getSavedFilters();
    filters.splice(index, 1);
    localStorage.setItem(this.STORAGE_KEY, JSON.stringify(filters));
  }
}
