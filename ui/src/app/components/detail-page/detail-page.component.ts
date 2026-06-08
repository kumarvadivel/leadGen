import { Component, OnInit, signal } from '@angular/core';
import { CommonModule } from '@angular/common';
import { ActivatedRoute, Router } from '@angular/router';
import { MatButtonModule } from '@angular/material/button';
import { MatIconModule } from '@angular/material/icon';
import { MatTabsModule } from '@angular/material/tabs';
import { MatDialog } from '@angular/material/dialog';
import { ApiService } from '../../services/api.service';
import { EditDialogComponent } from '../edit-dialog/edit-dialog.component';
import { Place, PlaceVersion, AuditLog } from '../../models/place.model';

@Component({
  selector: 'app-detail-page',
  standalone: true,
  imports: [CommonModule, MatButtonModule, MatIconModule, MatTabsModule],
  templateUrl: './detail-page.component.html',
  styleUrls: ['./detail-page.component.scss']
})
export class DetailPageComponent implements OnInit {
  placeId!: number;

  place = signal<Place | null>(null);
  versions = signal<PlaceVersion[]>([]);
  audits = signal<AuditLog[]>([]);
  loading = signal(true);

  constructor(
    private api: ApiService,
    private route: ActivatedRoute,
    private router: Router,
    private dialog: MatDialog,
  ) {}

  ngOnInit() {
    this.route.params.subscribe(params => {
      this.placeId = +params['id'];
      this.load();
    });
  }

  load() {
    this.loading.set(true);
    this.api.getPlace(this.placeId).subscribe(p => {
      this.place.set(p);
      this.loading.set(false);
    });
    this.api.getVersions(this.placeId).subscribe(v => this.versions.set(v));
    this.api.getAuditLogs(this.placeId).subscribe(a => this.audits.set(a));
  }

  goBack() {
    this.router.navigate(['/']);
  }

  openEdit() {
    const ref = this.dialog.open(EditDialogComponent, {
      width: '520px',
      maxWidth: '95vw',
      data: { id: this.placeId },
    });
    ref.afterClosed().subscribe(result => {
      if (result) this.load();
    });
  }
}
