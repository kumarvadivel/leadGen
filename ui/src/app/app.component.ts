import { Component, OnInit, signal, HostListener } from '@angular/core';
import { CommonModule } from '@angular/common';
import { Router, RouterModule, NavigationEnd } from '@angular/router';
import { filter } from 'rxjs/operators';
import { MatIconModule } from '@angular/material/icon';
import { MatButtonModule } from '@angular/material/button';
import { MatDialogModule } from '@angular/material/dialog';
import { MatChipsModule } from '@angular/material/chips';
import { MatSidenavModule } from '@angular/material/sidenav';
import { MatToolbarModule } from '@angular/material/toolbar';
import { MatListModule } from '@angular/material/list';
import { MatBadgeModule } from '@angular/material/badge';
import { MatTooltipModule } from '@angular/material/tooltip';
import { MatDividerModule } from '@angular/material/divider';
import { SaveFilterDialogComponent } from './components/save-filter-dialog/save-filter-dialog.component';
import { ApiService } from './services/api.service';
import { FilterService } from './services/filter.service';
import { Stats, SavedFilter } from './models/place.model';
import { MatDialog } from '@angular/material/dialog';

@Component({
  selector: 'app-root',
  standalone: true,
  imports: [
    CommonModule, RouterModule, MatIconModule, MatButtonModule, MatDialogModule, MatChipsModule,
    MatSidenavModule, MatToolbarModule, MatListModule, MatBadgeModule,
    MatTooltipModule, MatDividerModule,
  ],
  templateUrl: './app.component.html',
  styleUrls: ['./app.component.scss']
})
export class AppComponent implements OnInit {
  stats = signal<Stats | null>(null);
  currentRoute = signal<string>('/');
  savedFilters = signal<SavedFilter[]>([]);
  sidenavOpen = signal(true);
  isMobile = signal(false);

  constructor(
    private api: ApiService,
    public filterService: FilterService,
    private dialog: MatDialog,
    private router: Router,
  ) {}

  ngOnInit() {
    this.checkScreenSize();
    this.loadStats();
    this.refreshSavedFilters();
    this.router.events.pipe(
      filter((e): e is NavigationEnd => e instanceof NavigationEnd)
    ).subscribe(e => this.currentRoute.set(e.urlAfterRedirects));
    this.currentRoute.set(this.router.url);
  }

  @HostListener('window:resize')
  checkScreenSize() {
    const mobile = window.innerWidth < 992;
    this.isMobile.set(mobile);
    if (mobile) this.sidenavOpen.set(false);
    else this.sidenavOpen.set(true);
  }

  toggleSidenav() {
    this.sidenavOpen.update(v => !v);
  }

  loadStats() {
    this.api.getStats().subscribe(s => this.stats.set(s));
  }

  goToDashboard() {
    this.router.navigate(['/']);
    if (this.isMobile()) this.sidenavOpen.set(false);
  }

  goToDataCleaning() {
    this.router.navigate(['/cleaning']);
    if (this.isMobile()) this.sidenavOpen.set(false);
  }

  navigateTo(path: string) {
    this.router.navigateByUrl(path);
    if (this.isMobile()) this.sidenavOpen.set(false);
  }

  openSaveFilterDialog() {
    const ref = this.dialog.open(SaveFilterDialogComponent, {
      width: '380px',
      maxWidth: '95vw',
    });
    ref.afterClosed().subscribe(name => {
      if (name) {
        this.filterService.saveFilter(name);
        this.refreshSavedFilters();
      }
    });
  }

  applySavedFilter(filter: SavedFilter) {
    this.filterService.applyState(filter.state);
    this.router.navigate(['/']);
    if (this.isMobile()) this.sidenavOpen.set(false);
  }

  deleteSavedFilter(index: number) {
    this.filterService.deleteFilter(index);
    this.refreshSavedFilters();
  }

  refreshSavedFilters() {
    this.savedFilters.set(this.filterService.getSavedFilters());
  }

  isRoute(path: string): boolean {
    const url = this.currentRoute();
    if (path === '/') return url === '/';
    return url.startsWith(path);
  }
}
