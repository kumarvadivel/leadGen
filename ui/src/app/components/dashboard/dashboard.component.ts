import { Component, ViewChild } from '@angular/core';
import { CommonModule } from '@angular/common';
import { MatDialog } from '@angular/material/dialog';
import { FilterBarComponent } from '../filter-bar/filter-bar.component';
import { PlacesTableComponent } from '../places-table/places-table.component';
import { EditDialogComponent } from '../edit-dialog/edit-dialog.component';
import { SaveFilterDialogComponent } from '../save-filter-dialog/save-filter-dialog.component';
import { FilterService } from '../../services/filter.service';
import { ApiService } from '../../services/api.service';

@Component({
  selector: 'app-dashboard',
  standalone: true,
  imports: [CommonModule, FilterBarComponent, PlacesTableComponent],
  template: `
    <div class="content-wrapper">
      <app-filter-bar
        (filtersChanged)="onFiltersChanged()"
        (saveFilter)="openSaveFilterDialog()"
        (resetFilter)="resetFilters()"
        (downloadPdf)="downloadPdf()">
      </app-filter-bar>
      <app-places-table
        (editPlace)="openEditDialog($event)">
      </app-places-table>
    </div>
  `,
})
export class DashboardComponent {
  @ViewChild(PlacesTableComponent) placesTable!: PlacesTableComponent;

  constructor(
    private dialog: MatDialog,
    private filterService: FilterService,
    private api: ApiService,
  ) {}

  onFiltersChanged() {
    this.placesTable?.loadPlaces();
  }

  openEditDialog(id: number) {
    const ref = this.dialog.open(EditDialogComponent, {
      width: '520px',
      maxWidth: '95vw',
      data: { id },
    });
    ref.afterClosed().subscribe((result: any) => {
      if (result) {
        this.placesTable?.loadPlaces();
      }
    });
  }

  openSaveFilterDialog() {
    const ref = this.dialog.open(SaveFilterDialogComponent, {
      width: '380px',
      maxWidth: '95vw',
    });
    ref.afterClosed().subscribe((name: any) => {
      if (name) {
        this.filterService.saveFilter(name);
      }
    });
  }

  resetFilters() {
    this.filterService.resetAll();
    this.onFiltersChanged();
  }

  downloadPdf() {
    const state = this.filterService.getCurrentState();
    const params: Record<string, string> = {};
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
    this.api.downloadPdf(params).subscribe({
      next: (blob: Blob) => {
        const a = document.createElement('a');
        a.href = URL.createObjectURL(blob);
        a.download = 'places.pdf';
        document.body.appendChild(a);
        a.click();
        a.remove();
        URL.revokeObjectURL(a.href);
      },
      error: () => alert('Failed to download PDF'),
    });
  }
}
