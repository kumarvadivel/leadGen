-- Master data scraper database schema
-- Designed to support hotels, schools, colleges, hospitals, banks, etc.

-- ─── Master Data Tables ───

CREATE TABLE IF NOT EXISTS categories (
    id SERIAL PRIMARY KEY,
    name VARCHAR(100) NOT NULL UNIQUE,
    created_at TIMESTAMP DEFAULT NOW()
);

CREATE TABLE IF NOT EXISTS states (
    id SERIAL PRIMARY KEY,
    name VARCHAR(200) NOT NULL UNIQUE,
    created_at TIMESTAMP DEFAULT NOW()
);

CREATE TABLE IF NOT EXISTS cities (
    id SERIAL PRIMARY KEY,
    name VARCHAR(200) NOT NULL UNIQUE,
    state_id INTEGER REFERENCES states(id) ON DELETE SET NULL,
    created_at TIMESTAMP DEFAULT NOW()
);

CREATE TABLE IF NOT EXISTS sub_categories (
    id SERIAL PRIMARY KEY,
    name VARCHAR(100) NOT NULL,
    category_id INTEGER REFERENCES categories(id) ON DELETE CASCADE,
    created_at TIMESTAMP DEFAULT NOW(),
    UNIQUE(name, category_id)
);

CREATE INDEX IF NOT EXISTS idx_cities_state ON cities(state_id);
CREATE INDEX IF NOT EXISTS idx_sub_categories_category ON sub_categories(category_id);

-- ─── Places Table ───

CREATE TABLE IF NOT EXISTS places (
    id SERIAL PRIMARY KEY,
    category_id INTEGER NOT NULL REFERENCES categories(id),
    name VARCHAR(500) NOT NULL,
    address TEXT,
    phone VARCHAR(100),
    city VARCHAR(200) NOT NULL,
    sub_category VARCHAR(100),
    star_rating INTEGER,
    google_maps_url TEXT,
    email VARCHAR(500),
    website TEXT,
    state VARCHAR(200),
    city_id INTEGER REFERENCES cities(id) ON DELETE SET NULL,
    state_id INTEGER REFERENCES states(id) ON DELETE SET NULL,
    sub_category_id INTEGER REFERENCES sub_categories(id) ON DELETE SET NULL,
    scraped_at TIMESTAMP DEFAULT NOW(),
    deleted_at TIMESTAMP
);

-- Unique index treating NULL sub_category as empty string
CREATE UNIQUE INDEX IF NOT EXISTS places_name_city_cat_subcat_key
  ON places (name, city, category_id, COALESCE(sub_category, ''));

-- Indexes for fast filtering
CREATE INDEX IF NOT EXISTS idx_places_city ON places(city);
CREATE INDEX IF NOT EXISTS idx_places_category ON places(category_id);
CREATE INDEX IF NOT EXISTS idx_places_star ON places(star_rating);
CREATE INDEX IF NOT EXISTS idx_places_sub_cat ON places(sub_category);
CREATE INDEX IF NOT EXISTS idx_places_city_cat ON places(city, category_id);
CREATE INDEX IF NOT EXISTS idx_places_state ON places(state);
CREATE INDEX IF NOT EXISTS idx_places_city_id ON places(city_id);
CREATE INDEX IF NOT EXISTS idx_places_state_id ON places(state_id);
CREATE INDEX IF NOT EXISTS idx_places_sub_category_id ON places(sub_category_id);

-- ─── Version History ───

CREATE TABLE IF NOT EXISTS place_versions (
    id SERIAL PRIMARY KEY,
    place_id INTEGER NOT NULL REFERENCES places(id) ON DELETE CASCADE,
    version INTEGER NOT NULL,
    name VARCHAR(500),
    address TEXT,
    phone VARCHAR(100),
    city VARCHAR(200),
    sub_category VARCHAR(100),
    star_rating INTEGER,
    google_maps_url TEXT,
    email VARCHAR(500),
    website TEXT,
    state VARCHAR(200),
    changed_at TIMESTAMP DEFAULT NOW()
);

CREATE INDEX IF NOT EXISTS idx_place_versions_place ON place_versions(place_id);
CREATE INDEX IF NOT EXISTS idx_place_versions_place_ver ON place_versions(place_id, version DESC);

-- ─── Audit Log ───

CREATE TABLE IF NOT EXISTS audit_logs (
    id SERIAL PRIMARY KEY,
    place_id INTEGER NOT NULL REFERENCES places(id) ON DELETE CASCADE,
    action VARCHAR(50) NOT NULL,
    field_name VARCHAR(100) NOT NULL,
    old_value TEXT,
    new_value TEXT,
    changed_at TIMESTAMP DEFAULT NOW()
);

CREATE INDEX IF NOT EXISTS idx_audit_logs_place ON audit_logs(place_id);
CREATE INDEX IF NOT EXISTS idx_audit_logs_changed ON audit_logs(changed_at DESC);

-- ─── Seed Categories ───

INSERT INTO categories (name) VALUES
    ('hotels'),
    ('schools'),
    ('colleges'),
    ('hospitals'),
    ('banks')
ON CONFLICT (name) DO NOTHING;
