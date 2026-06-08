import { Component, Inject } from '@angular/core';
import { CommonModule } from '@angular/common';
import { FormsModule } from '@angular/forms';
import { MatDialogRef, MAT_DIALOG_DATA, MatDialogModule } from '@angular/material/dialog';
import { MatFormFieldModule } from '@angular/material/form-field';
import { MatInputModule } from '@angular/material/input';
import { MatSelectModule } from '@angular/material/select';
import { MatButtonModule } from '@angular/material/button';

export interface MasterDialogData {
  mode: 'create' | 'edit';
  entityType: string;
  name: string;
  parentId: number | null;
  parentOptions: { id: number; name: string }[];
  parentLabel: string;
}

@Component({
  selector: 'app-master-data-dialog',
  standalone: true,
  imports: [
    CommonModule, FormsModule, MatDialogModule,
    MatFormFieldModule, MatInputModule, MatSelectModule, MatButtonModule,
  ],
  template: `
    <h2 mat-dialog-title>{{ data.mode === 'create' ? 'Create' : 'Edit' }} {{ entityLabel }}</h2>
    <mat-dialog-content>
      <mat-form-field appearance="outline" class="full-w">
        <mat-label>Name</mat-label>
        <input matInput [(ngModel)]="name" (keydown.enter)="save()">
      </mat-form-field>

      @if (data.parentLabel) {
        <mat-form-field appearance="outline" class="full-w">
          <mat-label>{{ data.parentLabel }}</mat-label>
          <mat-select [(ngModel)]="parentId">
            <mat-option [value]="null">— None —</mat-option>
            @for (opt of data.parentOptions; track opt.id) {
              <mat-option [value]="opt.id">{{ opt.name }}</mat-option>
            }
          </mat-select>
        </mat-form-field>
      }
    </mat-dialog-content>
    <mat-dialog-actions align="end">
      <button mat-button mat-dialog-close>Cancel</button>
      <button mat-flat-button color="primary" [disabled]="!name.trim()" (click)="save()">
        {{ data.mode === 'create' ? 'Create' : 'Save' }}
      </button>
    </mat-dialog-actions>
  `,
  styles: [`
    mat-dialog-content { display: flex; flex-direction: column; gap: 4px; min-width: 300px; }
    .full-w { width: 100%; }
  `],
})
export class MasterDataDialogComponent {
  name: string;
  parentId: number | null;
  entityLabel: string;

  constructor(
    private ref: MatDialogRef<MasterDataDialogComponent>,
    @Inject(MAT_DIALOG_DATA) public data: MasterDialogData,
  ) {
    this.name = data.name;
    this.parentId = data.parentId;
    const labels: Record<string, string> = {
      'categories': 'Category',
      'states': 'State',
      'cities': 'City',
      'sub-categories': 'Sub Category',
    };
    this.entityLabel = labels[data.entityType] || data.entityType;
  }

  save() {
    if (!this.name.trim()) return;
    this.ref.close({ name: this.name.trim(), parentId: this.parentId });
  }
}
