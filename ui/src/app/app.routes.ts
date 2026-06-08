import { Routes } from '@angular/router';
import { DashboardComponent } from './components/dashboard/dashboard.component';
import { DetailPageComponent } from './components/detail-page/detail-page.component';
import { DataCleaningComponent } from './components/data-cleaning/data-cleaning.component';
import { MasterDataComponent } from './components/master-data/master-data.component';

export const routes: Routes = [
  { path: '', component: DashboardComponent },
  { path: 'places/:id', component: DetailPageComponent },
  { path: 'cleaning', component: DataCleaningComponent },
  { path: 'master/:type', component: MasterDataComponent },
  { path: '**', redirectTo: '' },
];
