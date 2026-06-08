import { Component, Output, EventEmitter, OnInit, signal, computed } from '@angular/core';
import { CommonModule } from '@angular/common';
import { FormsModule } from '@angular/forms';
import { MatFormFieldModule } from '@angular/material/form-field';
import { MatSelectModule } from '@angular/material/select';
import { MatInputModule } from '@angular/material/input';
import { MatButtonModule } from '@angular/material/button';
import { MatIconModule } from '@angular/material/icon';
import { MultiSelectChipComponent } from '../multi-select-chip/multi-select-chip.component';
import { ApiService } from '../../services/api.service';
import { FilterService } from '../../services/filter.service';
import { Category } from '../../models/place.model';

@Component({
  selector: 'app-filter-bar',
  standalone: true,
  imports: [
    CommonModule, FormsModule,
    MatFormFieldModule, MatSelectModule, MatInputModule,
    MatButtonModule, MatIconModule,
    MultiSelectChipComponent,
  ],
  templateUrl: './filter-bar.component.html',
  styleUrls: ['./filter-bar.component.scss']
})
export class FilterBarComponent implements OnInit {
  @Output() filtersChanged = new EventEmitter<void>();
  @Output() saveFilter = new EventEmitter<void>();
  @Output() resetFilter = new EventEmitter<void>();
  @Output() downloadPdf = new EventEmitter<void>();

  categories = signal<Category[]>([]);
  cities = signal<string[]>([]);
  subCategories = signal<string[]>([]);
  states = signal<string[]>([]);
  categoryNames = computed(() => this.categories().map(c => c.name));

  private searchTimeout: ReturnType<typeof setTimeout> | undefined;

  constructor(
    private api: ApiService,
    public fs: FilterService,
  ) {}

  ngOnInit() {
    this.loadCategories();
    this.loadCities();
    this.loadSubCategories();
    this.loadStates();
  }

  loadCategories() {
    this.api.getCategories().subscribe(c => this.categories.set(c));
  }

  loadCities() {
    const cat = this.fs.filterMode() === 'normal' ? this.fs.category() : undefined;
    this.api.getCities(cat || undefined).subscribe(c => this.cities.set(c));
  }

  loadSubCategories() {
    const cat = this.fs.filterMode() === 'normal' ? this.fs.category() : undefined;
    const city = this.fs.filterMode() === 'normal' ? this.fs.city() : undefined;
    this.api.getSubCategories(cat || undefined, city || undefined).subscribe(s => this.subCategories.set(s));
  }

  loadStates() {
    const cat = this.fs.filterMode() === 'normal' ? this.fs.category() : undefined;
    this.api.getStates(cat || undefined).subscribe(s => this.states.set(s));
  }

  onModeChange(mode: 'normal' | 'advanced') {
    this.fs.filterMode.set(mode);
    this.filtersChanged.emit();
  }

  onCategoryChange(val: string) {
    this.fs.category.set(val);
    this.loadCities();
    this.loadSubCategories();
    this.loadStates();
    this.filtersChanged.emit();
  }

  onCityChange(val: string) {
    this.fs.city.set(val);
    this.loadSubCategories();
    this.filtersChanged.emit();
  }

  onSubCategoryChange(val: string) {
    this.fs.subCategory.set(val);
    this.filtersChanged.emit();
  }

  onStateChange(val: string) {
    this.fs.state.set(val);
    this.filtersChanged.emit();
  }

  onSearchInput(val: string) {
    this.fs.search.set(val);
    clearTimeout(this.searchTimeout);
    this.searchTimeout = setTimeout(() => this.filtersChanged.emit(), 400);
  }

  onAdvSearchInput(val: string) {
    this.fs.advancedSearch.set(val);
    clearTimeout(this.searchTimeout);
    this.searchTimeout = setTimeout(() => this.filtersChanged.emit(), 400);
  }

  onMultiCategoriesChange(values: string[]) {
    this.fs.categories.set(values);
    this.filtersChanged.emit();
  }

  onMultiCitiesChange(values: string[]) {
    this.fs.cities.set(values);
    this.filtersChanged.emit();
  }

  onMultiSubCategoriesChange(values: string[]) {
    this.fs.subcategories.set(values);
    this.filtersChanged.emit();
  }

  onMultiStatesChange(values: string[]) {
    this.fs.states.set(values);
    this.filtersChanged.emit();
  }
}
