import { Component, OnInit, signal } from '@angular/core';
import { CommonModule } from '@angular/common';
import { FormsModule } from '@angular/forms';
import { Router } from '@angular/router';
import { MatButtonModule } from '@angular/material/button';
import { MatIconModule } from '@angular/material/icon';
import { MatTooltipModule } from '@angular/material/tooltip';
import { MatCheckboxModule } from '@angular/material/checkbox';
import { MatProgressSpinnerModule } from '@angular/material/progress-spinner';
import { MatProgressBarModule } from '@angular/material/progress-bar';
import { MatTabsModule } from '@angular/material/tabs';
import { MatFormFieldModule } from '@angular/material/form-field';
import { MatSelectModule } from '@angular/material/select';
import { MatDialog } from '@angular/material/dialog';
import { ApiService } from '../../services/api.service';
import { EditDialogComponent } from '../edit-dialog/edit-dialog.component';
import { Place, MasterSubCategory } from '../../models/place.model';

@Component({
  selector: 'app-data-cleaning',
  standalone: true,
  imports: [
    CommonModule, FormsModule, MatButtonModule, MatIconModule, MatTooltipModule,
    MatCheckboxModule, MatProgressSpinnerModule, MatProgressBarModule,
    MatTabsModule, MatFormFieldModule, MatSelectModule,
  ],
  templateUrl: './data-cleaning.component.html',
  styleUrls: ['./data-cleaning.component.scss']
})
export class DataCleaningComponent implements OnInit {

  activeTab = signal(0);

  // -------- Tab 1: Empty Names --------
  data = signal<Place[]>([]);
  total = signal(0);
  page = signal(1);
  pageSize = 50;
  totalPages = signal(0);
  loading = signal(true);

  selected = signal<Set<number>>(new Set());
  allSelected = signal(false);
  fixingIds = signal<Set<number>>(new Set());
  bulkFixing = signal(false);
  bulkProgress = signal(0);

  conflictRecord = signal<any>(null);
  conflictScrapedName = signal<string>('');
  currentRecordId = signal<number | null>(null);
  fixingConflict = signal(false);

  resultMessage = signal<string>('');

  // -------- Tab 2: Empty Sub-Categories --------
  subData = signal<Place[]>([]);
  subTotal = signal(0);
  subPage = signal(1);
  subTotalPages = signal(0);
  subLoading = signal(true);

  subSelected = signal<Set<number>>(new Set());
  subAllSelected = signal(false);
  subFixingIds = signal<Set<number>>(new Set());
  subBulkFixing = signal(false);

  subResultMessage = signal<string>('');

  masterSubCategories = signal<MasterSubCategory[]>([]);
  bulkSubCategory = '';

  constructor(private api: ApiService, public router: Router, private dialog: MatDialog) {}

  ngOnInit() {
    this.loadData();
    this.loadSubData();
    this.api.getMasterSubCategories().subscribe(data => this.masterSubCategories.set(data));
  }

  // ============ Tab 1: Empty Names ============

  loadData() {
    this.loading.set(true);
    this.selected.set(new Set());
    this.allSelected.set(false);
    this.api.getEmptyNames(this.page(), this.pageSize).subscribe({
      next: (res: any) => {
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

  goPage(p: number) { this.page.set(p); this.loadData(); }
  rowNum(i: number): number { return (this.page() - 1) * this.pageSize + i + 1; }

  toggleSelect(id: number) {
    const s = new Set(this.selected());
    if (s.has(id)) s.delete(id); else s.add(id);
    this.selected.set(s);
    this.allSelected.set(s.size === this.data().length);
  }

  toggleSelectAll() {
    if (this.allSelected()) {
      this.selected.set(new Set());
      this.allSelected.set(false);
    } else {
      this.selected.set(new Set(this.data().map((p: any) => p.id)));
      this.allSelected.set(true);
    }
  }

  isSelected(id: number): boolean { return this.selected().has(id); }

  fixSingle(id: number) {
    const fixing = new Set(this.fixingIds());
    fixing.add(id);
    this.fixingIds.set(fixing);
    this.resultMessage.set('');

    this.api.fixEmptyName(id).subscribe({
      next: (res: any) => {
        const f = new Set(this.fixingIds());
        f.delete(id);
        this.fixingIds.set(f);

        if (res?.error === 'duplicate_conflict') {
          this.conflictRecord.set(res.conflicting_record);
          this.conflictScrapedName.set(res.scraped_name);
          this.currentRecordId.set(res.current_record_id);
        } else if (res?.error === 'no_url') {
          this.resultMessage.set(`Record #${id}: No Google Maps URL available.`);
        } else if (res?.error === 'scrape_failed') {
          this.resultMessage.set(`Record #${id}: Could not extract name from URL.`);
        } else if (res?.success) {
          this.resultMessage.set(`Fixed: "${res.data.name}"`);
          this.loadData();
        }
      },
      error: () => {
        const f = new Set(this.fixingIds());
        f.delete(id);
        this.fixingIds.set(f);
        this.resultMessage.set(`Record #${id}: Fix failed.`);
      }
    });
  }

  cancelConflict() {
    this.conflictRecord.set(null);
    this.conflictScrapedName.set('');
    this.currentRecordId.set(null);
  }

  deleteCurrentRecord() {
    const id = this.currentRecordId();
    if (!id) return;
    this.fixingConflict.set(true);
    this.api.deletePlace(id).subscribe({
      next: () => {
        this.fixingConflict.set(false);
        this.cancelConflict();
        this.resultMessage.set(`Record #${id} deleted (duplicate).`);
        this.loadData();
      },
      error: () => {
        this.fixingConflict.set(false);
        this.resultMessage.set(`Failed to delete record #${id}.`);
      }
    });
  }

  bulkFix() {
    const ids = Array.from(this.selected()) as number[];
    if (ids.length === 0) return;

    this.bulkFixing.set(true);
    this.bulkProgress.set(0);
    this.resultMessage.set('');

    this.api.bulkFixEmptyNames(ids).subscribe({
      next: (res: any) => {
        this.bulkFixing.set(false);
        this.bulkProgress.set(100);
        const parts: string[] = [];
        if (res.fixed > 0) parts.push(`${res.fixed} fixed`);
        if (res.deleted_duplicates > 0) parts.push(`${res.deleted_duplicates} duplicates deleted`);
        if (res.failed > 0) parts.push(`${res.failed} failed`);
        if (res.no_url > 0) parts.push(`${res.no_url} no URL`);
        this.resultMessage.set(`Bulk fix complete: ${parts.join(', ')}.`);
        this.loadData();
      },
      error: () => {
        this.bulkFixing.set(false);
        this.resultMessage.set('Bulk fix failed.');
      }
    });
  }

  isFixing(id: number): boolean { return this.fixingIds().has(id); }

  // ============ Tab 2: Empty Sub-Categories ============

  loadSubData() {
    this.subLoading.set(true);
    this.subSelected.set(new Set());
    this.subAllSelected.set(false);
    this.api.getEmptySubcategories(this.subPage(), this.pageSize).subscribe({
      next: (res: any) => {
        this.subData.set(res.data);
        this.subTotal.set(res.total);
        this.subTotalPages.set(res.total_pages);
        this.subLoading.set(false);
      },
      error: () => {
        this.subData.set([]);
        this.subTotal.set(0);
        this.subTotalPages.set(0);
        this.subLoading.set(false);
      }
    });
  }

  subGoPage(p: number) { this.subPage.set(p); this.loadSubData(); }
  subRowNum(i: number): number { return (this.subPage() - 1) * this.pageSize + i + 1; }

  subToggleSelect(id: number) {
    const s = new Set(this.subSelected());
    if (s.has(id)) s.delete(id); else s.add(id);
    this.subSelected.set(s);
    this.subAllSelected.set(s.size === this.subData().length);
  }

  subToggleSelectAll() {
    if (this.subAllSelected()) {
      this.subSelected.set(new Set());
      this.subAllSelected.set(false);
    } else {
      this.subSelected.set(new Set(this.subData().map((p: any) => p.id)));
      this.subAllSelected.set(true);
    }
  }

  subIsSelected(id: number): boolean { return this.subSelected().has(id); }

  subFixSingle(id: number) {
    const fixing = new Set(this.subFixingIds());
    fixing.add(id);
    this.subFixingIds.set(fixing);
    this.subResultMessage.set('');

    this.api.fixEmptySubcategory(id).subscribe({
      next: (res: any) => {
        const f = new Set(this.subFixingIds());
        f.delete(id);
        this.subFixingIds.set(f);
        if (res?.error === 'duplicate') {
          this.subResultMessage.set(`Record #${id}: ${res.message}`);
        } else if (res?.success) {
          this.subResultMessage.set(`Fixed: sub_category set to "Others" for "${res.data.name}"`);
          this.loadSubData();
        }
      },
      error: () => {
        const f = new Set(this.subFixingIds());
        f.delete(id);
        this.subFixingIds.set(f);
        this.subResultMessage.set(`Record #${id}: Fix failed.`);
      }
    });
  }

  subIsFixing(id: number): boolean { return this.subFixingIds().has(id); }

  subEditRecord(id: number) {
    const ref = this.dialog.open(EditDialogComponent, {
      width: '520px',
      maxWidth: '95vw',
      data: { id },
    });
    ref.afterClosed().subscribe((result: any) => {
      if (result) this.loadSubData();
    });
  }

  subBulkFix() {
    const ids = Array.from(this.subSelected()) as number[];
    if (ids.length === 0) return;

    this.subBulkFixing.set(true);
    this.subResultMessage.set('');

    this.api.bulkFixEmptySubcategories(ids).subscribe({
      next: (res: any) => {
        this.subBulkFixing.set(false);
        const parts: string[] = [];
        if (res.fixed > 0) parts.push(`${res.fixed} fixed`);
        if (res.failed > 0) parts.push(`${res.failed} failed`);
        this.subResultMessage.set(`Bulk fix complete: ${parts.join(', ')}.`);
        this.loadSubData();
      },
      error: () => {
        this.subBulkFixing.set(false);
        this.subResultMessage.set('Bulk fix failed.');
      }
    });
  }

  subBulkFixToCategory() {
    const ids = Array.from(this.subSelected()) as number[];
    if (ids.length === 0 || !this.bulkSubCategory) return;

    this.subBulkFixing.set(true);
    this.subResultMessage.set('');

    this.api.bulkFixSubcategoryTo(ids, this.bulkSubCategory).subscribe({
      next: (res: any) => {
        this.subBulkFixing.set(false);
        const parts: string[] = [];
        if (res.fixed > 0) parts.push(`${res.fixed} fixed`);
        if (res.failed > 0) parts.push(`${res.failed} failed`);
        this.subResultMessage.set(`Bulk fix complete: ${parts.join(', ')}. Set to "${this.bulkSubCategory}".`);
        this.loadSubData();
      },
      error: () => {
        this.subBulkFixing.set(false);
        this.subResultMessage.set('Bulk fix failed.');
      }
    });
  }

  onTabChange(index: number) {
    this.activeTab.set(index);
  }

  catClass(category: string): string { return 'cat-' + category.toLowerCase().replace(/\s+/g, '-'); }
}
