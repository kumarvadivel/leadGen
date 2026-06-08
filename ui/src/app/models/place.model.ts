export interface Place {
  id: number;
  name: string;
  category: string;
  sub_category: string | null;
  city: string;
  address: string | null;
  phone: string | null;
  star_rating: number | null;
  google_maps_url: string | null;
  email: string | null;
  website: string | null;
  state: string | null;
  scraped_at: string | null;
}

export interface PlaceUpdate {
  name?: string | null;
  address?: string | null;
  phone?: string | null;
  city?: string | null;
  sub_category?: string | null;
  star_rating?: number | null;
  google_maps_url?: string | null;
  email?: string | null;
  website?: string | null;
  state?: string | null;
  category?: string | null;
}

export interface PlacesResponse {
  data: Place[];
  total: number;
  page: number;
  page_size: number;
  total_pages: number;
}

export interface Category {
  name: string;
  count: number;
}

export interface Stats {
  total: number;
  by_category: { category: string; count: number }[];
  by_city: { city: string; count: number }[];
}

export interface PlaceVersion {
  id: number;
  place_id: number;
  version: number;
  name: string | null;
  address: string | null;
  phone: string | null;
  city: string | null;
  sub_category: string | null;
  star_rating: number | null;
  email: string | null;
  website: string | null;
  state: string | null;
  changed_at: string | null;
}

export interface AuditLog {
  id: number;
  place_id: number;
  action: string;
  field_name: string;
  old_value: string | null;
  new_value: string | null;
  changed_at: string | null;
}

export interface SavedFilter {
  name: string;
  state: FilterState;
}

export interface FilterState {
  mode: 'normal' | 'advanced';
  category?: string;
  city?: string;
  subCategory?: string;
  state?: string;
  search?: string;
  categories?: string[];
  cities?: string[];
  subcategories?: string[];
  states?: string[];
}

// Master data interfaces
export interface MasterCategory {
  id: number;
  name: string;
  created_at: string;
  place_count: number;
}

export interface MasterState {
  id: number;
  name: string;
  created_at: string;
  city_count: number;
  place_count: number;
}

export interface MasterCity {
  id: number;
  name: string;
  state_id: number | null;
  state_name: string | null;
  created_at: string;
  place_count: number;
}

export interface MasterSubCategory {
  id: number;
  name: string;
  category_id: number;
  category_name: string | null;
  created_at: string;
  place_count: number;
}
