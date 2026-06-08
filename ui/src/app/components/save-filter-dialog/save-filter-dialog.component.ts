import { Component } from '@angular/core';
import { FormsModule } from '@angular/forms';
import { MatDialogRef, MatDialogModule } from '@angular/material/dialog';
import { MatFormFieldModule } from '@angular/material/form-field';
import { MatInputModule } from '@angular/material/input';
import { MatButtonModule } from '@angular/material/button';
import { MatIconModule } from '@angular/material/icon';

@Component({
  selector: 'app-save-filter-dialog',
  standalone: true,
  imports: [FormsModule, MatDialogModule, MatFormFieldModule, MatInputModule, MatButtonModule, MatIconModule],
  template: `
    <h2 mat-dialog-title><mat-icon>save</mat-icon> Save Current Filter</h2>
    <mat-dialog-content>
      <mat-form-field appearance="outline" style="width:100%">
        <mat-label>Filter Name</mat-label>
        <input matInput [(ngModel)]="filterName" placeholder="e.g. Hotels in Chennai">
      </mat-form-field>
    </mat-dialog-content>
    <mat-dialog-actions align="end">
      <button mat-button mat-dialog-close>Cancel</button>
      <button mat-flat-button color="primary" [disabled]="!filterName.trim()" (click)="save()">Save</button>
    </mat-dialog-actions>
  `,
  styles: [`
    h2[mat-dialog-title] {
      display: flex;
      align-items: center;
      gap: 8px;
      mat-icon { color: var(--primary); }
    }
  `]
})
export class SaveFilterDialogComponent {
  filterName = '';

  constructor(private dialogRef: MatDialogRef<SaveFilterDialogComponent>) {}

  save() {
    if (this.filterName.trim()) this.dialogRef.close(this.filterName.trim());
  }
}
