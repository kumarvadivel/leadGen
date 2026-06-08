import { Component, Inject, OnInit, signal } from '@angular/core';
import { CommonModule } from '@angular/common';
import { FormsModule } from '@angular/forms';
import { MAT_DIALOG_DATA, MatDialogRef, MatDialogModule } from '@angular/material/dialog';
import { MatFormFieldModule } from '@angular/material/form-field';
import { MatInputModule } from '@angular/material/input';
import { MatSelectModule } from '@angular/material/select';
import { MatButtonModule } from '@angular/material/button';
import { MatIconModule } from '@angular/material/icon';
import { MatProgressSpinnerModule } from '@angular/material/progress-spinner';
import { forkJoin } from 'rxjs';
import { ApiService } from '../../services/api.service';
import { PlaceUpdate, MasterCategory, MasterSubCategory, MasterState, MasterCity } from '../../models/place.model';

@Component({
  selector: 'app-edit-dialog',
  standalone: true,
  imports: [
    CommonModule, FormsModule,
    MatDialogModule, MatFormFieldModule, MatInputModule,
    MatSelectModule, MatButtonModule, MatIconModule, MatProgressSpinnerModule,
  ],
  templateUrl: './edit-dialog.component.html',
  styleUrls: ['./edit-dialog.component.scss']
})
export class EditDialogComponent implements OnInit {
  name = '';
  address = '';
  phone = '';
  city = '';
  subCategory = '';
  email = '';
  website = '';
  state = '';
  category = '';
  starRating: number | null = null;
  mapsUrl = '';
  loading = signal(true);
  saving = signal(false);
  conflictRecord = signal<any>(null);
  currentRecordId = signal<number | null>(null);

  categories: MasterCategory[] = [];
  allSubCategories: MasterSubCategory[] = [];
  states: MasterState[] = [];
  allCities: MasterCity[] = [];

  get filteredSubCategories(): MasterSubCategory[] {
    if (!this.category) return this.allSubCategories;
    return this.allSubCategories.filter(sc => sc.category_name === this.category);
  }

  get filteredCities(): MasterCity[] {
    if (!this.state) return this.allCities;
    return this.allCities.filter(c => c.state_name === this.state);
  }

  starOptions = [
    { value: null, label: 'None' },
    { value: 5, label: '5 Star' },
    { value: 4, label: '4 Star' },
    { value: 3, label: '3 Star' },
    { value: 2, label: '2 Star' },
  ];

  constructor(
    private dialogRef: MatDialogRef<EditDialogComponent>,
    @Inject(MAT_DIALOG_DATA) public data: { id: number },
    private api: ApiService,
  ) {}

  ngOnInit() {
    forkJoin({
      place: this.api.getPlace(this.data.id),
      categories: this.api.getMasterCategories(),
      subCategories: this.api.getMasterSubCategories(),
      states: this.api.getMasterStates(),
      cities: this.api.getMasterCities(),
    }).subscribe({
      next: ({ place: p, categories, subCategories, states, cities }) => {
        this.categories = categories;
        this.allSubCategories = subCategories;
        this.states = states;
        this.allCities = cities;
        this.name = p.name || '';
        this.address = p.address || '';
        this.phone = p.phone || '';
        this.city = p.city || '';
        this.subCategory = p.sub_category || '';
        this.email = p.email || '';
        this.website = p.website || '';
        this.state = p.state || '';
        this.category = p.category || '';
        this.starRating = p.star_rating;
        this.mapsUrl = p.google_maps_url || '';
        this.loading.set(false);
      },
      error: () => this.dialogRef.close(),
    });
  }

  onCategoryChange() {
    if (this.subCategory && !this.filteredSubCategories.some(sc => sc.name === this.subCategory)) {
      this.subCategory = '';
    }
  }

  onStateChange() {
    if (this.city && !this.filteredCities.some(c => c.name === this.city)) {
      this.city = '';
    }
  }

  save() {
    this.saving.set(true);
    const body: PlaceUpdate = {
      name: this.name || null,
      address: this.address || null,
      phone: this.phone || null,
      city: this.city || null,
      sub_category: this.subCategory || null,
      email: this.email || null,
      website: this.website || null,
      state: this.state || null,
      category: this.category || null,
      star_rating: this.starRating,
      google_maps_url: this.mapsUrl || null,
    };
    this.api.updatePlace(this.data.id, body).subscribe({
      next: (res: any) => {
        if (res?.error === 'duplicate_conflict') {
          this.saving.set(false);
          this.conflictRecord.set(res.conflicting_record);
          this.currentRecordId.set(res.current_record_id);
        } else {
          this.dialogRef.close(true);
        }
      },
      error: () => {
        this.saving.set(false);
        alert('Failed to save changes');
      },
    });
  }

  cancelConflict() {
    this.conflictRecord.set(null);
    this.currentRecordId.set(null);
  }

  deleteCurrentRecord() {
    const id = this.currentRecordId();
    if (!id) return;
    this.saving.set(true);
    this.api.deletePlace(id).subscribe({
      next: () => this.dialogRef.close(true),
      error: () => {
        this.saving.set(false);
        alert('Failed to delete record');
      },
    });
  }
}
