import { Component, OnInit, signal, computed } from '@angular/core';
import { CommonModule } from '@angular/common';
import { ActivatedRoute, Router } from '@angular/router';
import { FormsModule } from '@angular/forms';
import { MatIconModule } from '@angular/material/icon';
import { MatButtonModule } from '@angular/material/button';
import { MatDialogModule, MatDialog } from '@angular/material/dialog';
import { MatFormFieldModule } from '@angular/material/form-field';
import { MatInputModule } from '@angular/material/input';
import { MatSelectModule } from '@angular/material/select';
import { MatTooltipModule } from '@angular/material/tooltip';
import { ApiService } from '../../services/api.service';
import { MasterCategory, MasterState, MasterCity, MasterSubCategory } from '../../models/place.model';
import { MasterDataDialogComponent, MasterDialogData } from './master-data-dialog.component';

type EntityType = 'categories' | 'states' | 'cities' | 'sub-categories';

interface TableRow {
  id: number;
  name: string;
  parentName?: string;
  placeCount: number;
  extraInfo?: string;
}

@Component({
  selector: 'app-master-data',
  standalone: true,
  imports: [
    CommonModule, FormsModule, MatIconModule, MatButtonModule,
    MatDialogModule, MatFormFieldModule, MatInputModule,
    MatSelectModule, MatTooltipModule,
  ],
  templateUrl: './master-data.component.html',
  styleUrls: ['./master-data.component.scss'],
})
export class MasterDataComponent implements OnInit {
  entityType = signal<EntityType>('categories');
  rows = signal<TableRow[]>([]);
  loading = signal(false);
  searchTerm = signal('');

  // Lookup data for parent selects
  allCategories = signal<MasterCategory[]>([]);
  allStates = signal<MasterState[]>([]);

  title = computed(() => {
    const map: Record<EntityType, string> = {
      'categories': 'Categories',
      'states': 'States',
      'cities': 'Cities',
      'sub-categories': 'Sub Categories',
    };
    return map[this.entityType()];
  });

  icon = computed(() => {
    const map: Record<EntityType, string> = {
      'categories': 'category',
      'states': 'map',
      'cities': 'location_city',
      'sub-categories': 'label',
    };
    return map[this.entityType()];
  });

  parentLabel = computed(() => {
    const type = this.entityType();
    if (type === 'cities') return 'State';
    if (type === 'sub-categories') return 'Category';
    return '';
  });

  filteredRows = computed(() => {
    const term = this.searchTerm().toLowerCase();
    if (!term) return this.rows();
    return this.rows().filter(r =>
      r.name.toLowerCase().includes(term) ||
      (r.parentName && r.parentName.toLowerCase().includes(term))
    );
  });

  constructor(
    private route: ActivatedRoute,
    private router: Router,
    private api: ApiService,
    private dialog: MatDialog,
  ) {}

  ngOnInit() {
    this.route.paramMap.subscribe(params => {
      const type = (params.get('type') || 'categories') as EntityType;
      this.entityType.set(type);
      this.searchTerm.set('');
      this.loadData();
    });
  }

  loadData() {
    this.loading.set(true);
    const type = this.entityType();

    if (type === 'categories') {
      this.api.getMasterCategories().subscribe(data => {
        this.rows.set(data.map(d => ({ id: d.id, name: d.name, placeCount: d.place_count })));
        this.loading.set(false);
      });
    } else if (type === 'states') {
      this.api.getMasterStates().subscribe(data => {
        this.rows.set(data.map(d => ({
          id: d.id, name: d.name, placeCount: d.place_count,
          extraInfo: `${d.city_count} cities`,
        })));
        this.loading.set(false);
      });
    } else if (type === 'cities') {
      this.api.getMasterStates().subscribe(states => this.allStates.set(states));
      this.api.getMasterCities().subscribe(data => {
        this.rows.set(data.map(d => ({
          id: d.id, name: d.name, parentName: d.state_name || '—',
          placeCount: d.place_count,
        })));
        this.loading.set(false);
      });
    } else if (type === 'sub-categories') {
      this.api.getMasterCategories().subscribe(cats => this.allCategories.set(cats));
      this.api.getMasterSubCategories().subscribe(data => {
        this.rows.set(data.map(d => ({
          id: d.id, name: d.name, parentName: d.category_name || '—',
          placeCount: d.place_count,
        })));
        this.loading.set(false);
      });
    }
  }

  openCreateDialog() {
    const type = this.entityType();
    const ref = this.dialog.open(MasterDataDialogComponent, {
      width: '420px',
      maxWidth: '95vw',
      data: {
        mode: 'create',
        entityType: type,
        name: '',
        parentId: null,
        parentOptions: type === 'cities' ? this.allStates() : type === 'sub-categories' ? this.allCategories() : [],
        parentLabel: this.parentLabel(),
      } as MasterDialogData,
    });

    ref.afterClosed().subscribe(result => {
      if (!result) return;
      this.performCreate(result);
    });
  }

  openEditDialog(row: TableRow) {
    const type = this.entityType();
    let parentId: number | null = null;

    // Find the parent ID from original data
    if (type === 'cities') {
      const state = this.allStates().find(s => s.name === row.parentName);
      parentId = state?.id ?? null;
    } else if (type === 'sub-categories') {
      const cat = this.allCategories().find(c => c.name === row.parentName);
      parentId = cat?.id ?? null;
    }

    const ref = this.dialog.open(MasterDataDialogComponent, {
      width: '420px',
      maxWidth: '95vw',
      data: {
        mode: 'edit',
        entityType: type,
        name: row.name,
        parentId,
        parentOptions: type === 'cities' ? this.allStates() : type === 'sub-categories' ? this.allCategories() : [],
        parentLabel: this.parentLabel(),
      } as MasterDialogData,
    });

    ref.afterClosed().subscribe(result => {
      if (!result) return;
      this.performUpdate(row.id, result);
    });
  }

  confirmDelete(row: TableRow) {
    if (row.placeCount > 0) {
      alert(`Cannot delete "${row.name}": ${row.placeCount} places are using it.`);
      return;
    }
    if (!confirm(`Delete "${row.name}"?`)) return;
    this.performDelete(row.id);
  }

  private performCreate(result: { name: string; parentId?: number | null }) {
    const type = this.entityType();
    let obs;
    if (type === 'categories') obs = this.api.createMasterCategory(result.name);
    else if (type === 'states') obs = this.api.createMasterState(result.name);
    else if (type === 'cities') obs = this.api.createMasterCity(result.name, result.parentId ?? null);
    else obs = this.api.createMasterSubCategory(result.name, result.parentId!);

    obs.subscribe({
      next: () => this.loadData(),
      error: (err: any) => alert(err.error?.detail || 'Failed to create'),
    });
  }

  private performUpdate(id: number, result: { name: string; parentId?: number | null }) {
    const type = this.entityType();
    let obs;
    if (type === 'categories') obs = this.api.updateMasterCategory(id, result.name);
    else if (type === 'states') obs = this.api.updateMasterState(id, result.name);
    else if (type === 'cities') obs = this.api.updateMasterCity(id, result.name, result.parentId ?? null);
    else obs = this.api.updateMasterSubCategory(id, result.name, result.parentId!);

    obs.subscribe({
      next: () => this.loadData(),
      error: (err: any) => alert(err.error?.detail || 'Failed to update'),
    });
  }

  private performDelete(id: number) {
    const type = this.entityType();
    let obs;
    if (type === 'categories') obs = this.api.deleteMasterCategory(id);
    else if (type === 'states') obs = this.api.deleteMasterState(id);
    else if (type === 'cities') obs = this.api.deleteMasterCity(id);
    else obs = this.api.deleteMasterSubCategory(id);

    obs.subscribe({
      next: () => this.loadData(),
      error: (err: any) => alert(err.error?.detail || 'Failed to delete'),
    });
  }
}
