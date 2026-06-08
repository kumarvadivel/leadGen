import { Injectable } from '@angular/core';
import { HttpClient, HttpParams } from '@angular/common/http';
import { Observable } from 'rxjs';
import { Place, PlacesResponse, Category, Stats, PlaceVersion, AuditLog, PlaceUpdate, MasterCategory, MasterState, MasterCity, MasterSubCategory } from '../models/place.model';

@Injectable({ providedIn: 'root' })
export class ApiService {
  private baseUrl = `http://${window.location.hostname}:8000`;

  constructor(private http: HttpClient) {}

  getCategories(): Observable<Category[]> {
    return this.http.get<Category[]>(`${this.baseUrl}/api/categories`);
  }

  getCities(category?: string): Observable<string[]> {
    let params = new HttpParams();
    if (category) params = params.set('category', category);
    return this.http.get<string[]>(`${this.baseUrl}/api/cities`, { params });
  }

  getSubCategories(category?: string, city?: string): Observable<string[]> {
    let params = new HttpParams();
    if (category) params = params.set('category', category);
    if (city) params = params.set('city', city);
    return this.http.get<string[]>(`${this.baseUrl}/api/sub-categories`, { params });
  }

  getStates(category?: string): Observable<string[]> {
    let params = new HttpParams();
    if (category) params = params.set('category', category);
    return this.http.get<string[]>(`${this.baseUrl}/api/states`, { params });
  }

  getPlaces(options: Record<string, string | number>): Observable<PlacesResponse> {
    let params = new HttpParams();
    Object.entries(options).forEach(([key, value]) => {
      if (value != null && value !== '') params = params.set(key, String(value));
    });
    return this.http.get<PlacesResponse>(`${this.baseUrl}/api/places`, { params });
  }

  getPlace(id: number): Observable<Place> {
    return this.http.get<Place>(`${this.baseUrl}/api/places/${id}`);
  }

  updatePlace(id: number, data: PlaceUpdate): Observable<Place> {
    return this.http.put<Place>(`${this.baseUrl}/api/places/${id}`, data);
  }

  deletePlace(id: number): Observable<any> {
    return this.http.delete(`${this.baseUrl}/api/places/${id}`);
  }

  getVersions(id: number): Observable<PlaceVersion[]> {
    return this.http.get<PlaceVersion[]>(`${this.baseUrl}/api/places/${id}/versions`);
  }

  getAuditLogs(id: number): Observable<AuditLog[]> {
    return this.http.get<AuditLog[]>(`${this.baseUrl}/api/places/${id}/audit-logs`);
  }

  getStats(): Observable<Stats> {
    return this.http.get<Stats>(`${this.baseUrl}/api/stats`);
  }

  downloadPdf(params: Record<string, string>): Observable<Blob> {
    let httpParams = new HttpParams();
    Object.entries(params).forEach(([key, value]) => {
      if (value != null && value !== '') httpParams = httpParams.set(key, String(value));
    });
    return this.http.get(`${this.baseUrl}/api/places/download-pdf`, {
      params: httpParams,
      responseType: 'blob'
    });
  }

  getEmptyNames(page: number = 1, pageSize: number = 50): Observable<PlacesResponse> {
    return this.http.get<PlacesResponse>(`${this.baseUrl}/api/data-cleaning/empty-names`, {
      params: new HttpParams().set('page', page).set('page_size', pageSize)
    });
  }

  fixEmptyName(id: number): Observable<any> {
    return this.http.post(`${this.baseUrl}/api/data-cleaning/fix/${id}`, {});
  }

  bulkFixEmptyNames(ids: number[]): Observable<any> {
    return this.http.post(`${this.baseUrl}/api/data-cleaning/bulk-fix`, { ids });
  }

  getEmptySubcategories(page: number = 1, pageSize: number = 50): Observable<PlacesResponse> {
    return this.http.get<PlacesResponse>(`${this.baseUrl}/api/data-cleaning/empty-subcategories`, {
      params: new HttpParams().set('page', page).set('page_size', pageSize)
    });
  }

  fixEmptySubcategory(id: number): Observable<any> {
    return this.http.post(`${this.baseUrl}/api/data-cleaning/fix-subcategory/${id}`, {});
  }

  bulkFixEmptySubcategories(ids: number[]): Observable<any> {
    return this.http.post(`${this.baseUrl}/api/data-cleaning/bulk-fix-subcategory`, { ids });
  }

  bulkFixSubcategoryTo(ids: number[], subCategory: string): Observable<any> {
    return this.http.post(`${this.baseUrl}/api/data-cleaning/bulk-fix-subcategory-to`, { ids, sub_category: subCategory });
  }

  // ─── Master Data ───

  getMasterCategories(): Observable<MasterCategory[]> {
    return this.http.get<MasterCategory[]>(`${this.baseUrl}/api/master/categories`);
  }
  createMasterCategory(name: string): Observable<MasterCategory> {
    return this.http.post<MasterCategory>(`${this.baseUrl}/api/master/categories`, { name });
  }
  updateMasterCategory(id: number, name: string): Observable<MasterCategory> {
    return this.http.put<MasterCategory>(`${this.baseUrl}/api/master/categories/${id}`, { name });
  }
  deleteMasterCategory(id: number): Observable<any> {
    return this.http.delete(`${this.baseUrl}/api/master/categories/${id}`);
  }

  getMasterStates(): Observable<MasterState[]> {
    return this.http.get<MasterState[]>(`${this.baseUrl}/api/master/states`);
  }
  createMasterState(name: string): Observable<MasterState> {
    return this.http.post<MasterState>(`${this.baseUrl}/api/master/states`, { name });
  }
  updateMasterState(id: number, name: string): Observable<MasterState> {
    return this.http.put<MasterState>(`${this.baseUrl}/api/master/states/${id}`, { name });
  }
  deleteMasterState(id: number): Observable<any> {
    return this.http.delete(`${this.baseUrl}/api/master/states/${id}`);
  }

  getMasterCities(): Observable<MasterCity[]> {
    return this.http.get<MasterCity[]>(`${this.baseUrl}/api/master/cities`);
  }
  createMasterCity(name: string, stateId: number | null): Observable<MasterCity> {
    return this.http.post<MasterCity>(`${this.baseUrl}/api/master/cities`, { name, state_id: stateId });
  }
  updateMasterCity(id: number, name: string, stateId: number | null): Observable<MasterCity> {
    return this.http.put<MasterCity>(`${this.baseUrl}/api/master/cities/${id}`, { name, state_id: stateId });
  }
  deleteMasterCity(id: number): Observable<any> {
    return this.http.delete(`${this.baseUrl}/api/master/cities/${id}`);
  }

  getMasterSubCategories(): Observable<MasterSubCategory[]> {
    return this.http.get<MasterSubCategory[]>(`${this.baseUrl}/api/master/sub-categories`);
  }
  createMasterSubCategory(name: string, categoryId: number): Observable<MasterSubCategory> {
    return this.http.post<MasterSubCategory>(`${this.baseUrl}/api/master/sub-categories`, { name, category_id: categoryId });
  }
  updateMasterSubCategory(id: number, name: string, categoryId: number): Observable<MasterSubCategory> {
    return this.http.put<MasterSubCategory>(`${this.baseUrl}/api/master/sub-categories/${id}`, { name, category_id: categoryId });
  }
  deleteMasterSubCategory(id: number): Observable<any> {
    return this.http.delete(`${this.baseUrl}/api/master/sub-categories/${id}`);
  }
}
