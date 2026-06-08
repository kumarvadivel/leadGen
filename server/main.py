from fastapi import FastAPI, Query, HTTPException, Request
from fastapi.responses import StreamingResponse
from fastapi.middleware.cors import CORSMiddleware
from pydantic import BaseModel
import psycopg2
import psycopg2.extras
import psycopg2.errors
import httpx
import os
import io
import re
from typing import Optional, List
from reportlab.lib.pagesizes import A4
from reportlab.lib.units import cm
from reportlab.lib import colors
from reportlab.platypus import SimpleDocTemplate, Table, TableStyle, Paragraph, Spacer
from reportlab.lib.styles import getSampleStyleSheet, ParagraphStyle
from reportlab.lib.enums import TA_LEFT

app = FastAPI(title="Master Data API", version="1.0.0")

app.add_middleware(
    CORSMiddleware,
    allow_origins=["*"],
    allow_credentials=True,
    allow_methods=["*"],
    allow_headers=["*"],
)


@app.on_event("startup")
def ensure_schema():
    """Ensure all tables exist and migrate data for existing DBs."""
    try:
        conn = psycopg2.connect(**DB_CONFIG)
        cur = conn.cursor()

        # --- Legacy column migrations ---
        cur.execute("""
            CREATE TABLE IF NOT EXISTS place_versions (
                id SERIAL PRIMARY KEY,
                place_id INTEGER NOT NULL REFERENCES places(id) ON DELETE CASCADE,
                version INTEGER NOT NULL,
                name VARCHAR(500), address TEXT, phone VARCHAR(100),
                city VARCHAR(200), sub_category VARCHAR(100), star_rating INTEGER,
                google_maps_url TEXT, email VARCHAR(500), website TEXT,
                state VARCHAR(200), changed_at TIMESTAMP DEFAULT NOW()
            )
        """)
        cur.execute("CREATE INDEX IF NOT EXISTS idx_place_versions_place ON place_versions(place_id)")
        cur.execute("CREATE INDEX IF NOT EXISTS idx_place_versions_place_ver ON place_versions(place_id, version DESC)")
        cur.execute("""
            CREATE TABLE IF NOT EXISTS audit_logs (
                id SERIAL PRIMARY KEY,
                place_id INTEGER NOT NULL REFERENCES places(id) ON DELETE CASCADE,
                action VARCHAR(50) NOT NULL, field_name VARCHAR(100) NOT NULL,
                old_value TEXT, new_value TEXT, changed_at TIMESTAMP DEFAULT NOW()
            )
        """)
        cur.execute("CREATE INDEX IF NOT EXISTS idx_audit_logs_place ON audit_logs(place_id)")
        cur.execute("CREATE INDEX IF NOT EXISTS idx_audit_logs_changed ON audit_logs(changed_at DESC)")
        for col, coltype in [("email", "VARCHAR(500)"), ("website", "TEXT"), ("state", "VARCHAR(200)")]:
            for tbl in ("places", "place_versions"):
                cur.execute(f"DO $$ BEGIN ALTER TABLE {tbl} ADD COLUMN {col} {coltype}; EXCEPTION WHEN duplicate_column THEN NULL; END $$;")
        cur.execute("CREATE INDEX IF NOT EXISTS idx_places_state ON places(state)")
        cur.execute("DO $$ BEGIN ALTER TABLE places ADD COLUMN deleted_at TIMESTAMP; EXCEPTION WHEN duplicate_column THEN NULL; END $$;")

        # --- Master data tables ---
        cur.execute("""
            CREATE TABLE IF NOT EXISTS states (
                id SERIAL PRIMARY KEY,
                name VARCHAR(200) NOT NULL UNIQUE,
                created_at TIMESTAMP DEFAULT NOW()
            )
        """)
        cur.execute("""
            CREATE TABLE IF NOT EXISTS cities (
                id SERIAL PRIMARY KEY,
                name VARCHAR(200) NOT NULL,
                state_id INTEGER REFERENCES states(id) ON DELETE SET NULL,
                created_at TIMESTAMP DEFAULT NOW()
            )
        """)
        cur.execute("CREATE INDEX IF NOT EXISTS idx_cities_state ON cities(state_id)")
        cur.execute("""
            CREATE TABLE IF NOT EXISTS sub_categories (
                id SERIAL PRIMARY KEY,
                name VARCHAR(100) NOT NULL,
                category_id INTEGER REFERENCES categories(id) ON DELETE CASCADE,
                created_at TIMESTAMP DEFAULT NOW(),
                UNIQUE(name, category_id)
            )
        """)
        cur.execute("CREATE INDEX IF NOT EXISTS idx_sub_categories_category ON sub_categories(category_id)")

        # FK columns on places
        for col in ("city_id", "state_id", "sub_category_id"):
            ref = {"city_id": "cities", "state_id": "states", "sub_category_id": "sub_categories"}[col]
            cur.execute(f"DO $$ BEGIN ALTER TABLE places ADD COLUMN {col} INTEGER REFERENCES {ref}(id) ON DELETE SET NULL; EXCEPTION WHEN duplicate_column THEN NULL; END $$;")
            cur.execute(f"CREATE INDEX IF NOT EXISTS idx_places_{col} ON places({col})")

        conn.commit()

        # --- Migrate existing text data into master tables ---
        # States
        cur.execute("""
            INSERT INTO states (name)
            SELECT DISTINCT state FROM places
            WHERE state IS NOT NULL AND TRIM(state) != ''
            ON CONFLICT (name) DO NOTHING
        """)

        # --- Deduplicate existing cities before adding unique(name) constraint ---
        # For each city name with multiple rows, keep the one with the dominant state
        # (most places), re-point all places to it, delete the rest.
        cur.execute("""
            SELECT name FROM cities GROUP BY name HAVING COUNT(*) > 1
        """)
        dup_names = [r[0] for r in cur.fetchall()]
        for city_name in dup_names:
            # Find the best city row: prefer state-mapped, then most places
            cur.execute("""
                SELECT ci.id, ci.state_id,
                       COUNT(p.id) FILTER (WHERE p.deleted_at IS NULL) AS cnt
                FROM cities ci
                LEFT JOIN places p ON p.city_id = ci.id
                WHERE ci.name = %s
                GROUP BY ci.id
                ORDER BY (ci.state_id IS NOT NULL) DESC, cnt DESC
                LIMIT 1
            """, (city_name,))
            best = cur.fetchone()
            if not best:
                continue
            keep_id = best[0]
            # Re-point places from other city IDs to the keeper
            cur.execute("""
                UPDATE places SET city_id = %s
                WHERE city_id IN (SELECT id FROM cities WHERE name = %s AND id != %s)
            """, (keep_id, city_name, keep_id))
            # Delete the duplicate city rows
            cur.execute("DELETE FROM cities WHERE name = %s AND id != %s", (city_name, keep_id))

        conn.commit()

        # Now safely add unique(name) constraint if not present
        cur.execute("""
            DO $$ BEGIN
                ALTER TABLE cities DROP CONSTRAINT IF EXISTS cities_name_state_id_key;
            END $$;
        """)
        cur.execute("""
            DO $$ BEGIN
                ALTER TABLE cities ADD CONSTRAINT cities_name_key UNIQUE (name);
            EXCEPTION WHEN duplicate_table THEN NULL;
                      WHEN duplicate_object THEN NULL;
            END $$;
        """)
        conn.commit()

        # Cities: insert with the dominant state (most places per city-state combo)
        cur.execute("""
            INSERT INTO cities (name, state_id)
            SELECT city, state_id FROM (
                SELECT p.city, s.id AS state_id, COUNT(*) AS cnt,
                       ROW_NUMBER() OVER (PARTITION BY p.city ORDER BY COUNT(*) DESC) AS rn
                FROM places p
                JOIN states s ON s.name = p.state
                WHERE p.city IS NOT NULL AND TRIM(p.city) != ''
                  AND p.state IS NOT NULL AND TRIM(p.state) != ''
                GROUP BY p.city, s.id
            ) ranked WHERE rn = 1
            ON CONFLICT (name) DO UPDATE SET state_id = EXCLUDED.state_id
              WHERE cities.state_id IS NULL
        """)
        # Cities without any state mapping
        cur.execute("""
            INSERT INTO cities (name)
            SELECT DISTINCT p.city
            FROM places p
            WHERE p.city IS NOT NULL AND TRIM(p.city) != ''
            ON CONFLICT (name) DO NOTHING
        """)
        # Sub-categories
        cur.execute("""
            INSERT INTO sub_categories (name, category_id)
            SELECT DISTINCT p.sub_category, p.category_id
            FROM places p
            WHERE p.sub_category IS NOT NULL AND TRIM(p.sub_category) != ''
            ON CONFLICT (name, category_id) DO NOTHING
        """)

        # Back-fill FK columns on places
        cur.execute("""
            UPDATE places p SET state_id = s.id
            FROM states s WHERE s.name = p.state AND p.state_id IS NULL
        """)
        cur.execute("""
            UPDATE places p SET city_id = ci.id
            FROM cities ci
            WHERE ci.name = p.city AND p.city_id IS NULL
        """)
        cur.execute("""
            UPDATE places p SET sub_category_id = sc.id
            FROM sub_categories sc
            WHERE sc.name = p.sub_category AND sc.category_id = p.category_id
              AND p.sub_category_id IS NULL
        """)

        conn.commit()

        # --- Fill empty states on places using their city's mapped state ---
        cur.execute("""
            UPDATE places p
            SET state_id = ci.state_id,
                state = s.name
            FROM cities ci
            JOIN states s ON s.id = ci.state_id
            WHERE ci.id = p.city_id
              AND p.state_id IS NULL
              AND ci.state_id IS NOT NULL
        """)

        conn.commit()
        cur.close()
        conn.close()
    except Exception:
        pass


DB_CONFIG = {
    "host": os.environ.get("DB_HOST", "localhost"),
    "port": int(os.environ.get("DB_PORT", 5432)),
    "dbname": os.environ.get("DB_NAME", "master_data"),
    "user": os.environ.get("DB_USER", "postgres"),
    "password": os.environ.get("DB_PASSWORD", "postgres"),
}


def get_conn():
    return psycopg2.connect(**DB_CONFIG)


ALLOWED_SORT_COLUMNS = {
    "name": "p.name",
    "category": "c.name",
    "sub_category": "p.sub_category",
    "city": "p.city",
    "address": "p.address",
    "phone": "p.phone",
    "email": "p.email",
    "website": "p.website",
    "state": "p.state",
}


def _build_order_clause(sort_by: Optional[str], sort_order: Optional[str]) -> str:
    """Build a safe ORDER BY clause from user-provided sort params."""
    if sort_by and sort_by in ALLOWED_SORT_COLUMNS:
        direction = "DESC" if sort_order == "desc" else "ASC"
        col = ALLOWED_SORT_COLUMNS[sort_by]
        return f"{col} {direction} NULLS LAST, p.name"
    return "p.city, p.star_rating DESC NULLS LAST, p.name"


@app.get("/api/categories")
def list_categories():
    conn = get_conn()
    cur = conn.cursor(cursor_factory=psycopg2.extras.RealDictCursor)
    cur.execute("SELECT id, name FROM categories ORDER BY name")
    rows = cur.fetchall()
    cur.close()
    conn.close()
    return rows


@app.get("/api/cities")
def list_cities(category: Optional[str] = None):
    conn = get_conn()
    cur = conn.cursor()
    if category:
        cur.execute(
            """SELECT DISTINCT p.city FROM places p
               JOIN categories c ON c.id = p.category_id
               WHERE c.name = %s AND p.deleted_at IS NULL ORDER BY p.city""",
            (category,),
        )
    else:
        cur.execute("SELECT DISTINCT city FROM places WHERE deleted_at IS NULL ORDER BY city")
    rows = [r[0] for r in cur.fetchall()]
    cur.close()
    conn.close()
    return rows


@app.get("/api/states")
def list_states(category: Optional[str] = None):
    conn = get_conn()
    cur = conn.cursor()
    if category:
        cur.execute(
            """SELECT DISTINCT p.state FROM places p
               JOIN categories c ON c.id = p.category_id
               WHERE c.name = %s AND p.state IS NOT NULL AND p.state != ''
               AND p.deleted_at IS NULL
               ORDER BY p.state""",
            (category,),
        )
    else:
        cur.execute("SELECT DISTINCT state FROM places WHERE state IS NOT NULL AND state != '' AND deleted_at IS NULL ORDER BY state")
    rows = [r[0] for r in cur.fetchall()]
    cur.close()
    conn.close()
    return rows


@app.get("/api/sub-categories")
def list_sub_categories(category: Optional[str] = None, city: Optional[str] = None):
    conn = get_conn()
    cur = conn.cursor()
    query = """SELECT DISTINCT p.sub_category FROM places p
               JOIN categories c ON c.id = p.category_id WHERE p.sub_category IS NOT NULL AND p.deleted_at IS NULL"""
    params = []
    if category:
        query += " AND c.name = %s"
        params.append(category)
    if city:
        query += " AND p.city = %s"
        params.append(city)
    query += " ORDER BY p.sub_category"
    cur.execute(query, params)
    rows = [r[0] for r in cur.fetchall()]
    cur.close()
    conn.close()
    return rows


@app.get("/api/star-ratings")
def list_star_ratings(category: Optional[str] = None, city: Optional[str] = None):
    conn = get_conn()
    cur = conn.cursor()
    query = """SELECT DISTINCT p.star_rating FROM places p
               JOIN categories c ON c.id = p.category_id WHERE p.deleted_at IS NULL"""
    params = []
    if category:
        query += " AND c.name = %s"
        params.append(category)
    if city:
        query += " AND p.city = %s"
        params.append(city)
    query += " AND p.star_rating IS NOT NULL ORDER BY p.star_rating DESC"
    cur.execute(query, params)
    rows = [r[0] for r in cur.fetchall()]
    cur.close()
    conn.close()
    return rows


@app.get("/api/places")
def list_places(
    request: Request,
    category: Optional[str] = None,
    city: Optional[str] = None,
    sub_category: Optional[str] = None,
    star_rating: Optional[int] = None,
    search: Optional[str] = None,
    sort_by: Optional[str] = None,
    sort_order: Optional[str] = Query(None, regex="^(asc|desc)$"),
    page: int = Query(1, ge=1),
    page_size: int = Query(50, ge=1, le=500),
):
    conn = get_conn()
    cur = conn.cursor(cursor_factory=psycopg2.extras.RealDictCursor)

    where_clauses = ["p.deleted_at IS NULL"]
    params = []
    cities_multi = request.query_params.get("cities", "")
    categories_multi = request.query_params.get("categories", "")
    sub_categories_multi = request.query_params.get("sub_categories", "")
    states_multi = request.query_params.get("states", "")
    state_single = request.query_params.get("state", "")

    if categories_multi:
        cats = [c.strip() for c in categories_multi.split(",") if c.strip()]
        if cats:
            placeholders = ",".join(["%s"] * len(cats))
            where_clauses.append(f"c.name IN ({placeholders})")
            params.extend(cats)
    elif category:
        where_clauses.append("c.name = %s")
        params.append(category)

    if cities_multi:
        city_list = [c.strip() for c in cities_multi.split(",") if c.strip()]
        if city_list:
            placeholders = ",".join(["%s"] * len(city_list))
            where_clauses.append(f"p.city IN ({placeholders})")
            params.extend(city_list)
    elif city:
        where_clauses.append("p.city = %s")
        params.append(city)

    if sub_categories_multi:
        subs = [s.strip() for s in sub_categories_multi.split(",") if s.strip()]
        if subs:
            placeholders = ",".join(["%s"] * len(subs))
            where_clauses.append(f"p.sub_category IN ({placeholders})")
            params.extend(subs)
    elif sub_category:
        where_clauses.append("p.sub_category = %s")
        params.append(sub_category)

    if states_multi:
        state_list = [s.strip() for s in states_multi.split(",") if s.strip()]
        if state_list:
            placeholders = ",".join(["%s"] * len(state_list))
            where_clauses.append(f"p.state IN ({placeholders})")
            params.extend(state_list)
    elif state_single:
        where_clauses.append("p.state = %s")
        params.append(state_single)

    if star_rating is not None:
        where_clauses.append("p.star_rating = %s")
        params.append(star_rating)
    if search:
        where_clauses.append("(p.name ILIKE %s OR p.address ILIKE %s)")
        params.extend([f"%{search}%", f"%{search}%"])

    where_sql = " AND ".join(where_clauses)

    # Count
    count_query = f"""SELECT COUNT(*) FROM places p
                      JOIN categories c ON c.id = p.category_id
                      WHERE {where_sql}"""
    cur.execute(count_query, params)
    total = cur.fetchone()["count"]

    # Data
    offset = (page - 1) * page_size
    data_query = f"""SELECT p.id, p.name, p.address, p.phone, p.city,
                            p.sub_category, p.star_rating, p.google_maps_url,
                            p.email, p.website, p.state,
                            c.name as category, p.scraped_at
                     FROM places p
                     JOIN categories c ON c.id = p.category_id
                     WHERE {where_sql}
                     ORDER BY {_build_order_clause(sort_by, sort_order)}
                     LIMIT %s OFFSET %s"""
    cur.execute(data_query, params + [page_size, offset])
    rows = cur.fetchall()

    cur.close()
    conn.close()

    return {
        "total": total,
        "page": page,
        "page_size": page_size,
        "total_pages": (total + page_size - 1) // page_size,
        "data": rows,
    }


@app.get("/api/places/download-pdf")
def download_pdf(
    request: Request,
    category: Optional[str] = None,
    city: Optional[str] = None,
    sub_category: Optional[str] = None,
    star_rating: Optional[int] = None,
    search: Optional[str] = None,
):
    """Generate a PDF with all filtered places in a 3-column card layout."""
    conn = get_conn()
    cur = conn.cursor(cursor_factory=psycopg2.extras.RealDictCursor)

    where_clauses = ["p.deleted_at IS NULL"]
    params = []
    cities_multi = request.query_params.get("cities", "")
    categories_multi = request.query_params.get("categories", "")
    sub_categories_multi = request.query_params.get("sub_categories", "")
    states_multi = request.query_params.get("states", "")
    state_single = request.query_params.get("state", "")

    if categories_multi:
        cats = [c.strip() for c in categories_multi.split(",") if c.strip()]
        if cats:
            placeholders = ",".join(["%s"] * len(cats))
            where_clauses.append(f"c.name IN ({placeholders})")
            params.extend(cats)
    elif category:
        where_clauses.append("c.name = %s")
        params.append(category)

    if cities_multi:
        city_list = [c.strip() for c in cities_multi.split(",") if c.strip()]
        if city_list:
            placeholders = ",".join(["%s"] * len(city_list))
            where_clauses.append(f"p.city IN ({placeholders})")
            params.extend(city_list)
    elif city:
        where_clauses.append("p.city = %s")
        params.append(city)

    if sub_categories_multi:
        subs = [s.strip() for s in sub_categories_multi.split(",") if s.strip()]
        if subs:
            placeholders = ",".join(["%s"] * len(subs))
            where_clauses.append(f"p.sub_category IN ({placeholders})")
            params.extend(subs)
    elif sub_category:
        where_clauses.append("p.sub_category = %s")
        params.append(sub_category)

    if states_multi:
        state_list = [s.strip() for s in states_multi.split(",") if s.strip()]
        if state_list:
            placeholders = ",".join(["%s"] * len(state_list))
            where_clauses.append(f"p.state IN ({placeholders})")
            params.extend(state_list)
    elif state_single:
        where_clauses.append("p.state = %s")
        params.append(state_single)

    if star_rating is not None:
        where_clauses.append("p.star_rating = %s")
        params.append(star_rating)
    if search:
        where_clauses.append("(p.name ILIKE %s OR p.address ILIKE %s)")
        params.extend([f"%{search}%", f"%{search}%"])

    where_sql = " AND ".join(where_clauses)
    query = f"""SELECT p.name, p.address, p.phone, p.city, p.sub_category,
                       p.star_rating, c.name as category
                FROM places p
                JOIN categories c ON c.id = p.category_id
                WHERE {where_sql}
                ORDER BY p.city, p.star_rating DESC NULLS LAST, p.name"""
    cur.execute(query, params)
    rows = cur.fetchall()
    cur.close()
    conn.close()

    # Build title from filters
    title_parts = []
    if sub_categories_multi:
        title_parts.append(sub_categories_multi)
    elif sub_category:
        title_parts.append(sub_category)
    elif categories_multi:
        title_parts.append(categories_multi)
    elif category:
        title_parts.append(category.title())
    else:
        title_parts.append("All Places")
    if cities_multi:
        title_parts.append(f"in {cities_multi}")
    elif city:
        title_parts.append(f"in {city}")
    title = " ".join(title_parts)

    buf = io.BytesIO()
    doc = SimpleDocTemplate(
        buf, pagesize=A4,
        topMargin=1 * cm, bottomMargin=1 * cm,
        leftMargin=1.5 * cm, rightMargin=1.5 * cm,
    )

    styles = getSampleStyleSheet()
    name_style = ParagraphStyle(
        "CardName", parent=styles["Normal"],
        fontSize=10, leading=12, fontName="Helvetica-Bold",
        textColor=colors.HexColor("#1a73e8"),
    )
    detail_style = ParagraphStyle(
        "CardDetail", parent=styles["Normal"],
        fontSize=9, leading=11, fontName="Helvetica",
    )
    title_style = ParagraphStyle(
        "PDFTitle", parent=styles["Title"],
        fontSize=16, leading=20, fontName="Helvetica-Bold",
        spaceAfter=12,
    )

    elements = []
    elements.append(Paragraph(title, title_style))
    elements.append(Spacer(1, 6))

    if not rows:
        elements.append(Paragraph("No records found.", styles["Normal"]))
    else:
        COLS = 3
        page_width = A4[0] - 3 * cm  # usable width
        col_width = page_width / COLS

        # Build rows of 3
        table_data = []
        for i in range(0, len(rows), COLS):
            row_cells = []
            for j in range(COLS):
                idx = i + j
                if idx < len(rows):
                    p = rows[idx]
                    cell_parts = [Paragraph(p["name"], name_style)]
                    if p.get("address"):
                        cell_parts.append(Spacer(1, 4))
                        cell_parts.append(Paragraph(p["address"], detail_style))
                    if p.get("phone"):
                        cell_parts.append(Spacer(1, 4))
                        cell_parts.append(Paragraph(f"\u260e {p['phone']}", detail_style))
                    row_cells.append(cell_parts)
                else:
                    row_cells.append([Paragraph("", detail_style)])
            table_data.append(row_cells)

        table = Table(table_data, colWidths=[col_width] * COLS)
        table.setStyle(TableStyle([
            ("GRID", (0, 0), (-1, -1), 0.5, colors.HexColor("#cccccc")),
            ("VALIGN", (0, 0), (-1, -1), "TOP"),
            ("TOPPADDING", (0, 0), (-1, -1), 6),
            ("BOTTOMPADDING", (0, 0), (-1, -1), 6),
            ("LEFTPADDING", (0, 0), (-1, -1), 6),
            ("RIGHTPADDING", (0, 0), (-1, -1), 6),
        ]))
        elements.append(table)

    doc.build(elements)
    buf.seek(0)

    filename = title.replace(" ", "_") + ".pdf"
    return StreamingResponse(
        buf,
        media_type="application/pdf",
        headers={"Content-Disposition": f'attachment; filename="{filename}"'},
    )


class PlaceUpdate(BaseModel):
    name: Optional[str] = None
    address: Optional[str] = None
    phone: Optional[str] = None
    city: Optional[str] = None
    sub_category: Optional[str] = None
    star_rating: Optional[int] = None
    google_maps_url: Optional[str] = None
    email: Optional[str] = None
    website: Optional[str] = None
    state: Optional[str] = None
    category: Optional[str] = None


@app.get("/api/places/{place_id}")
def get_place(place_id: int):
    conn = get_conn()
    cur = conn.cursor(cursor_factory=psycopg2.extras.RealDictCursor)
    cur.execute(
        """SELECT p.id, p.name, p.address, p.phone, p.city,
                  p.sub_category, p.star_rating, p.google_maps_url,
                  p.email, p.website, p.state,
                  c.name as category, p.scraped_at
           FROM places p
           JOIN categories c ON c.id = p.category_id
           WHERE p.id = %s AND p.deleted_at IS NULL""",
        (place_id,),
    )
    row = cur.fetchone()
    cur.close()
    conn.close()
    if not row:
        raise HTTPException(status_code=404, detail="Place not found")
    return row


@app.put("/api/places/{place_id}")
def update_place(place_id: int, update: PlaceUpdate):
    conn = get_conn()
    cur = conn.cursor(cursor_factory=psycopg2.extras.RealDictCursor)

    # Snapshot current state before updating
    cur.execute(
        """SELECT p.name, p.address, p.phone, p.city, p.sub_category, p.star_rating,
                  p.google_maps_url, p.email, p.website, p.state, p.category_id,
                  c.name as category
           FROM places p JOIN categories c ON c.id = p.category_id
           WHERE p.id = %s AND p.deleted_at IS NULL""",
        (place_id,),
    )
    old = cur.fetchone()
    if not old:
        cur.close()
        conn.close()
        raise HTTPException(status_code=404, detail="Place not found")

    # Resolve category_id if category name changed
    category_id = old["category_id"]
    if update.category is not None:
        cur.execute("SELECT id FROM categories WHERE name = %s", (update.category,))
        cat_row = cur.fetchone()
        if not cat_row:
            cur.close(); conn.close()
            raise HTTPException(status_code=400, detail=f"Category '{update.category}' not found")
        category_id = cat_row["id"]

    # Check for unique constraint conflict before updating
    new_name = update.name if update.name is not None else old["name"]
    new_city = update.city if update.city is not None else old["city"]
    new_sub_category = update.sub_category if update.sub_category is not None else old["sub_category"]

    cur.execute(
        """SELECT p.id, p.name, p.address, p.phone, p.city,
                  p.sub_category, p.star_rating, p.google_maps_url,
                  p.email, p.website, p.state,
                  c.name as category
           FROM places p
           JOIN categories c ON c.id = p.category_id
           WHERE p.name = %s AND p.city = %s AND p.category_id = %s
                 AND COALESCE(p.sub_category, '') = COALESCE(%s, '')
                 AND p.id != %s AND p.deleted_at IS NULL""",
        (new_name, new_city, category_id, new_sub_category, place_id),
    )
    conflict = cur.fetchone()
    if conflict:
        cur.close()
        conn.close()
        return {
            "error": "duplicate_conflict",
            "message": "A record with the same name, city, category, and sub-category already exists.",
            "conflicting_record": dict(conflict),
            "current_record_id": place_id,
        }

    # Get next version number
    cur.execute("SELECT COALESCE(MAX(version), 0) + 1 AS next_ver FROM place_versions WHERE place_id = %s", (place_id,))
    next_version = cur.fetchone()["next_ver"]

    # Save old state as a version
    cur.execute(
        """INSERT INTO place_versions (place_id, version, name, address, phone, city, sub_category, star_rating, google_maps_url, email, website, state)
           VALUES (%s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s)""",
        (place_id, next_version, old["name"], old["address"], old["phone"],
         old["city"], old["sub_category"], old["star_rating"], old["google_maps_url"],
         old["email"], old["website"], old["state"]),
    )

    # Build dynamic SET clause from provided fields
    fields = {}
    for field_name in ["name", "address", "phone", "city", "sub_category", "star_rating", "google_maps_url", "email", "website", "state"]:
        value = getattr(update, field_name)
        if value is not None:
            fields[field_name] = value

    # Handle category change (maps to category_id column)
    if update.category is not None and category_id != old["category_id"]:
        fields["category_id"] = category_id

    # Resolve FK IDs for city, state, sub_category
    if "city" in fields:
        cur.execute("SELECT id FROM cities WHERE name = %s", (fields["city"],))
        row = cur.fetchone()
        fields["city_id"] = row["id"] if row else None
    if "state" in fields:
        cur.execute("SELECT id FROM states WHERE name = %s", (fields["state"],))
        row = cur.fetchone()
        fields["state_id"] = row["id"] if row else None
    if "sub_category" in fields:
        cur.execute("SELECT id FROM sub_categories WHERE name = %s AND category_id = %s",
                    (fields["sub_category"], category_id))
        row = cur.fetchone()
        fields["sub_category_id"] = row["id"] if row else None

    if not fields:
        conn.rollback()
        cur.close()
        conn.close()
        raise HTTPException(status_code=400, detail="No fields to update")

    set_parts = [f"{k} = %s" for k in fields]
    values = list(fields.values())
    values.append(place_id)

    cur.execute(
        f"UPDATE places SET {', '.join(set_parts)} WHERE id = %s RETURNING id",
        values,
    )
    try:
        conn.commit()
    except psycopg2.errors.UniqueViolation:
        conn.rollback()
        cur.close()
        conn.close()
        return {
            "error": "duplicate_conflict",
            "message": "A record with the same name, city, category, and sub-category already exists.",
            "conflicting_record": None,
            "current_record_id": place_id,
        }

    # Write audit log entries for each changed field
    audit_fields = ["name", "address", "phone", "city", "sub_category", "star_rating", "google_maps_url", "email", "website", "state"]
    for field_name in audit_fields:
        new_val = getattr(update, field_name)
        if new_val is not None:
            old_val = old.get(field_name)
            if str(old_val) != str(new_val):
                cur.execute(
                    """INSERT INTO audit_logs (place_id, action, field_name, old_value, new_value)
                       VALUES (%s, 'UPDATE', %s, %s, %s)""",
                    (place_id, field_name, str(old_val) if old_val is not None else None,
                     str(new_val) if new_val is not None else None),
                )
    # Audit category change by name
    if update.category is not None and update.category != old["category"]:
        cur.execute(
            """INSERT INTO audit_logs (place_id, action, field_name, old_value, new_value)
               VALUES (%s, 'UPDATE', %s, %s, %s)""",
            (place_id, "category", old["category"], update.category),
        )
    conn.commit()

    # Return updated record
    cur.execute(
        """SELECT p.id, p.name, p.address, p.phone, p.city,
                  p.sub_category, p.star_rating, p.google_maps_url,
                  p.email, p.website, p.state,
                  c.name as category, p.scraped_at
           FROM places p
           JOIN categories c ON c.id = p.category_id
           WHERE p.id = %s AND p.deleted_at IS NULL""",
        (place_id,),
    )
    row = cur.fetchone()
    cur.close()
    conn.close()
    return row


@app.delete("/api/places/{place_id}")
def soft_delete_place(place_id: int):
    """Soft delete a place by setting deleted_at timestamp."""
    conn = get_conn()
    cur = conn.cursor(cursor_factory=psycopg2.extras.RealDictCursor)
    cur.execute(
        "UPDATE places SET deleted_at = NOW() WHERE id = %s AND deleted_at IS NULL RETURNING id",
        (place_id,),
    )
    row = cur.fetchone()
    if not row:
        conn.rollback()
        cur.close()
        conn.close()
        raise HTTPException(status_code=404, detail="Place not found")
    # Audit log
    cur.execute(
        """INSERT INTO audit_logs (place_id, action, field_name, old_value, new_value)
           VALUES (%s, 'DELETE', 'deleted_at', NULL, NOW())""",
        (place_id,),
    )
    conn.commit()
    cur.close()
    conn.close()
    return {"message": "Record deleted successfully", "id": place_id}


@app.get("/api/places/{place_id}/versions")
def list_place_versions(place_id: int):
    conn = get_conn()
    cur = conn.cursor(cursor_factory=psycopg2.extras.RealDictCursor)

    # Verify place exists
    cur.execute("SELECT id FROM places WHERE id = %s AND deleted_at IS NULL", (place_id,))
    if not cur.fetchone():
        cur.close()
        conn.close()
        raise HTTPException(status_code=404, detail="Place not found")

    cur.execute(
        """SELECT id, version, name, address, phone, city, sub_category,
                  star_rating, google_maps_url, email, website, state, changed_at
           FROM place_versions
           WHERE place_id = %s
           ORDER BY version DESC""",
        (place_id,),
    )
    rows = cur.fetchall()
    cur.close()
    conn.close()
    return rows


@app.get("/api/places/{place_id}/audit-logs")
def list_audit_logs(place_id: int):
    conn = get_conn()
    cur = conn.cursor(cursor_factory=psycopg2.extras.RealDictCursor)

    cur.execute("SELECT id FROM places WHERE id = %s AND deleted_at IS NULL", (place_id,))
    if not cur.fetchone():
        cur.close()
        conn.close()
        raise HTTPException(status_code=404, detail="Place not found")

    cur.execute(
        """SELECT id, action, field_name, old_value, new_value, changed_at
           FROM audit_logs
           WHERE place_id = %s
           ORDER BY changed_at DESC, id DESC""",
        (place_id,),
    )
    rows = cur.fetchall()
    cur.close()
    conn.close()
    return rows


@app.get("/api/stats")
def get_stats():
    conn = get_conn()
    cur = conn.cursor(cursor_factory=psycopg2.extras.RealDictCursor)
    cur.execute("""
        SELECT c.name as category, COUNT(*) as count
        FROM places p JOIN categories c ON c.id = p.category_id
        WHERE p.deleted_at IS NULL
        GROUP BY c.name ORDER BY c.name
    """)
    by_category = cur.fetchall()

    cur.execute("""
        SELECT p.city, COUNT(*) as count
        FROM places p
        WHERE p.deleted_at IS NULL
        GROUP BY p.city ORDER BY count DESC
    """)
    by_city = cur.fetchall()

    cur.execute("SELECT COUNT(*) as total FROM places WHERE deleted_at IS NULL")
    total = cur.fetchone()["total"]

    cur.close()
    conn.close()
    return {"total": total, "by_category": by_category, "by_city": by_city}


# ---------- MASTER DATA CRUD ----------

class MasterDataCreate(BaseModel):
    name: str

class MasterDataUpdate(BaseModel):
    name: str

class CityCreate(BaseModel):
    name: str
    state_id: Optional[int] = None

class CityUpdate(BaseModel):
    name: str
    state_id: Optional[int] = None

class SubCategoryCreate(BaseModel):
    name: str
    category_id: int

class SubCategoryUpdate(BaseModel):
    name: str
    category_id: int


# --- Categories CRUD ---

@app.get("/api/master/categories")
def master_list_categories():
    conn = get_conn()
    cur = conn.cursor(cursor_factory=psycopg2.extras.RealDictCursor)
    cur.execute("""
        SELECT c.id, c.name, c.created_at,
               COUNT(p.id) FILTER (WHERE p.deleted_at IS NULL) as place_count
        FROM categories c
        LEFT JOIN places p ON p.category_id = c.id
        GROUP BY c.id ORDER BY c.name
    """)
    rows = cur.fetchall()
    cur.close()
    conn.close()
    return rows


@app.post("/api/master/categories")
def master_create_category(data: MasterDataCreate):
    conn = get_conn()
    cur = conn.cursor(cursor_factory=psycopg2.extras.RealDictCursor)
    try:
        cur.execute(
            "INSERT INTO categories (name) VALUES (%s) RETURNING id, name, created_at",
            (data.name.strip().lower(),),
        )
        row = cur.fetchone()
        conn.commit()
    except psycopg2.errors.UniqueViolation:
        conn.rollback()
        cur.close()
        conn.close()
        raise HTTPException(status_code=409, detail="Category already exists")
    cur.close()
    conn.close()
    return row


@app.put("/api/master/categories/{item_id}")
def master_update_category(item_id: int, data: MasterDataUpdate):
    conn = get_conn()
    cur = conn.cursor(cursor_factory=psycopg2.extras.RealDictCursor)
    try:
        cur.execute(
            "UPDATE categories SET name = %s WHERE id = %s RETURNING id, name, created_at",
            (data.name.strip().lower(), item_id),
        )
        row = cur.fetchone()
        if not row:
            cur.close()
            conn.close()
            raise HTTPException(status_code=404, detail="Category not found")
        conn.commit()
    except psycopg2.errors.UniqueViolation:
        conn.rollback()
        cur.close()
        conn.close()
        raise HTTPException(status_code=409, detail="Category name already exists")
    cur.close()
    conn.close()
    return row


@app.delete("/api/master/categories/{item_id}")
def master_delete_category(item_id: int):
    conn = get_conn()
    cur = conn.cursor()
    cur.execute("SELECT COUNT(*) FROM places WHERE category_id = %s AND deleted_at IS NULL", (item_id,))
    count = cur.fetchone()[0]
    if count > 0:
        cur.close()
        conn.close()
        raise HTTPException(status_code=409, detail=f"Cannot delete: {count} places use this category")
    cur.execute("DELETE FROM categories WHERE id = %s RETURNING id", (item_id,))
    row = cur.fetchone()
    if not row:
        cur.close()
        conn.close()
        raise HTTPException(status_code=404, detail="Category not found")
    conn.commit()
    cur.close()
    conn.close()
    return {"message": "Category deleted", "id": item_id}


# --- States CRUD ---

@app.get("/api/master/states")
def master_list_states():
    conn = get_conn()
    cur = conn.cursor(cursor_factory=psycopg2.extras.RealDictCursor)
    cur.execute("""
        SELECT s.id, s.name, s.created_at,
               (SELECT COUNT(*) FROM cities ci WHERE ci.state_id = s.id) as city_count,
               (SELECT COUNT(*) FROM places p WHERE p.state_id = s.id AND p.deleted_at IS NULL) as place_count
        FROM states s
        ORDER BY s.name
    """)
    rows = cur.fetchall()
    cur.close()
    conn.close()
    return rows


@app.post("/api/master/states")
def master_create_state(data: MasterDataCreate):
    conn = get_conn()
    cur = conn.cursor(cursor_factory=psycopg2.extras.RealDictCursor)
    try:
        cur.execute(
            "INSERT INTO states (name) VALUES (%s) RETURNING id, name, created_at",
            (data.name.strip(),),
        )
        row = cur.fetchone()
        conn.commit()
    except psycopg2.errors.UniqueViolation:
        conn.rollback()
        cur.close()
        conn.close()
        raise HTTPException(status_code=409, detail="State already exists")
    cur.close()
    conn.close()
    return row


@app.put("/api/master/states/{item_id}")
def master_update_state(item_id: int, data: MasterDataUpdate):
    conn = get_conn()
    cur = conn.cursor(cursor_factory=psycopg2.extras.RealDictCursor)
    try:
        cur.execute(
            "UPDATE states SET name = %s WHERE id = %s RETURNING id, name, created_at",
            (data.name.strip(), item_id),
        )
        row = cur.fetchone()
        if not row:
            cur.close()
            conn.close()
            raise HTTPException(status_code=404, detail="State not found")
        conn.commit()
    except psycopg2.errors.UniqueViolation:
        conn.rollback()
        cur.close()
        conn.close()
        raise HTTPException(status_code=409, detail="State name already exists")
    cur.close()
    conn.close()
    return row


@app.delete("/api/master/states/{item_id}")
def master_delete_state(item_id: int):
    conn = get_conn()
    cur = conn.cursor()
    cur.execute("SELECT COUNT(*) FROM places WHERE state_id = %s AND deleted_at IS NULL", (item_id,))
    count = cur.fetchone()[0]
    if count > 0:
        cur.close()
        conn.close()
        raise HTTPException(status_code=409, detail=f"Cannot delete: {count} places use this state")
    cur.execute("DELETE FROM states WHERE id = %s RETURNING id", (item_id,))
    row = cur.fetchone()
    if not row:
        cur.close()
        conn.close()
        raise HTTPException(status_code=404, detail="State not found")
    conn.commit()
    cur.close()
    conn.close()
    return {"message": "State deleted", "id": item_id}


# --- Cities CRUD ---

@app.get("/api/master/cities")
def master_list_cities():
    conn = get_conn()
    cur = conn.cursor(cursor_factory=psycopg2.extras.RealDictCursor)
    cur.execute("""
        SELECT ci.id, ci.name, ci.state_id, ci.created_at,
               s.name as state_name,
               COUNT(p.id) FILTER (WHERE p.deleted_at IS NULL) as place_count
        FROM cities ci
        LEFT JOIN states s ON s.id = ci.state_id
        LEFT JOIN places p ON p.city_id = ci.id
        GROUP BY ci.id, s.name ORDER BY ci.name
    """)
    rows = cur.fetchall()
    cur.close()
    conn.close()
    return rows


@app.post("/api/master/cities")
def master_create_city(data: CityCreate):
    conn = get_conn()
    cur = conn.cursor(cursor_factory=psycopg2.extras.RealDictCursor)
    try:
        cur.execute(
            "INSERT INTO cities (name, state_id) VALUES (%s, %s) RETURNING id, name, state_id, created_at",
            (data.name.strip(), data.state_id),
        )
        row = cur.fetchone()
        conn.commit()
    except psycopg2.errors.UniqueViolation:
        conn.rollback()
        cur.close()
        conn.close()
        raise HTTPException(status_code=409, detail="City with this name already exists")
    cur.close()
    conn.close()
    return row


@app.put("/api/master/cities/{item_id}")
def master_update_city(item_id: int, data: CityUpdate):
    conn = get_conn()
    cur = conn.cursor(cursor_factory=psycopg2.extras.RealDictCursor)
    try:
        cur.execute(
            "UPDATE cities SET name = %s, state_id = %s WHERE id = %s RETURNING id, name, state_id, created_at",
            (data.name.strip(), data.state_id, item_id),
        )
        row = cur.fetchone()
        if not row:
            cur.close()
            conn.close()
            raise HTTPException(status_code=404, detail="City not found")
        conn.commit()
    except psycopg2.errors.UniqueViolation:
        conn.rollback()
        cur.close()
        conn.close()
        raise HTTPException(status_code=409, detail="City with this name already exists")
    cur.close()
    conn.close()
    return row


@app.delete("/api/master/cities/{item_id}")
def master_delete_city(item_id: int):
    conn = get_conn()
    cur = conn.cursor()
    cur.execute("SELECT COUNT(*) FROM places WHERE city_id = %s AND deleted_at IS NULL", (item_id,))
    count = cur.fetchone()[0]
    if count > 0:
        cur.close()
        conn.close()
        raise HTTPException(status_code=409, detail=f"Cannot delete: {count} places use this city")
    cur.execute("DELETE FROM cities WHERE id = %s RETURNING id", (item_id,))
    row = cur.fetchone()
    if not row:
        cur.close()
        conn.close()
        raise HTTPException(status_code=404, detail="City not found")
    conn.commit()
    cur.close()
    conn.close()
    return {"message": "City deleted", "id": item_id}


# --- Sub-Categories CRUD ---

@app.get("/api/master/sub-categories")
def master_list_sub_categories():
    conn = get_conn()
    cur = conn.cursor(cursor_factory=psycopg2.extras.RealDictCursor)
    cur.execute("""
        SELECT sc.id, sc.name, sc.category_id, sc.created_at,
               c.name as category_name,
               COUNT(p.id) FILTER (WHERE p.deleted_at IS NULL) as place_count
        FROM sub_categories sc
        LEFT JOIN categories c ON c.id = sc.category_id
        LEFT JOIN places p ON p.sub_category_id = sc.id
        GROUP BY sc.id, c.name ORDER BY c.name, sc.name
    """)
    rows = cur.fetchall()
    cur.close()
    conn.close()
    return rows


@app.post("/api/master/sub-categories")
def master_create_sub_category(data: SubCategoryCreate):
    conn = get_conn()
    cur = conn.cursor(cursor_factory=psycopg2.extras.RealDictCursor)
    try:
        cur.execute(
            "INSERT INTO sub_categories (name, category_id) VALUES (%s, %s) RETURNING id, name, category_id, created_at",
            (data.name.strip(), data.category_id),
        )
        row = cur.fetchone()
        conn.commit()
    except psycopg2.errors.UniqueViolation:
        conn.rollback()
        cur.close()
        conn.close()
        raise HTTPException(status_code=409, detail="Sub-category already exists for this category")
    except psycopg2.errors.ForeignKeyViolation:
        conn.rollback()
        cur.close()
        conn.close()
        raise HTTPException(status_code=400, detail="Invalid category")
    cur.close()
    conn.close()
    return row


@app.put("/api/master/sub-categories/{item_id}")
def master_update_sub_category(item_id: int, data: SubCategoryUpdate):
    conn = get_conn()
    cur = conn.cursor(cursor_factory=psycopg2.extras.RealDictCursor)
    try:
        cur.execute(
            "UPDATE sub_categories SET name = %s, category_id = %s WHERE id = %s RETURNING id, name, category_id, created_at",
            (data.name.strip(), data.category_id, item_id),
        )
        row = cur.fetchone()
        if not row:
            cur.close()
            conn.close()
            raise HTTPException(status_code=404, detail="Sub-category not found")
        conn.commit()
    except psycopg2.errors.UniqueViolation:
        conn.rollback()
        cur.close()
        conn.close()
        raise HTTPException(status_code=409, detail="Sub-category already exists for this category")
    cur.close()
    conn.close()
    return row


@app.delete("/api/master/sub-categories/{item_id}")
def master_delete_sub_category(item_id: int):
    conn = get_conn()
    cur = conn.cursor()
    cur.execute("SELECT COUNT(*) FROM places WHERE sub_category_id = %s AND deleted_at IS NULL", (item_id,))
    count = cur.fetchone()[0]
    if count > 0:
        cur.close()
        conn.close()
        raise HTTPException(status_code=409, detail=f"Cannot delete: {count} places use this sub-category")
    cur.execute("DELETE FROM sub_categories WHERE id = %s RETURNING id", (item_id,))
    row = cur.fetchone()
    if not row:
        cur.close()
        conn.close()
        raise HTTPException(status_code=404, detail="Sub-category not found")
    conn.commit()
    cur.close()
    conn.close()
    return {"message": "Sub-category deleted", "id": item_id}


# ---------- DATA CLEANING ----------

from urllib.parse import unquote

SCRAPE_HEADERS = {
    "User-Agent": "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/131.0.0.0 Safari/537.36",
    "Accept": "text/html,application/xhtml+xml,application/xml;q=0.9,image/avif,image/webp,*/*;q=0.8",
    "Accept-Language": "en-US,en;q=0.9",
    "Accept-Encoding": "gzip, deflate, br",
    "Sec-Fetch-Dest": "document",
    "Sec-Fetch-Mode": "navigate",
    "Sec-Fetch-Site": "none",
    "Sec-Fetch-User": "?1",
    "Upgrade-Insecure-Requests": "1",
}


def _extract_name_from_url(url: str) -> Optional[str]:
    """Extract the place name from a Google Maps URL path."""
    m = re.search(r"/maps/place/([^/]+?)(?:/data=|/@|\?|$)", url)
    if m:
        raw = m.group(1)
        name = unquote(raw.replace("+", " ")).strip()
        if name and name.lower() != "google maps":
            return name
    return None


def _extract_name_from_html(html: str) -> Optional[str]:
    """Extract the place name from Google Maps HTML response."""
    # 1. Try <title>Place Name - Google Maps</title>
    title_match = re.search(r"<title>(.+?)\s*[-·]\s*Google\s+Maps</title>", html, re.IGNORECASE)
    if title_match:
        name = title_match.group(1).strip()
        if name and name.lower() != "google maps":
            return name

    # 2. Try <meta property="og:title" content="Place Name">
    og_match = re.search(r'<meta[^>]+property=["\']og:title["\'][^>]+content=["\']([^"\']+)["\']', html, re.IGNORECASE)
    if not og_match:
        og_match = re.search(r'<meta[^>]+content=["\']([^"\']+)["\'][^>]+property=["\']og:title["\']', html, re.IGNORECASE)
    if og_match:
        name = og_match.group(1).strip()
        if name and name.lower() != "google maps":
            return name

    # 3. Try embedded JSON: "Place Name" often appears as ["name","Place Name"]
    json_match = re.search(r'\["([^"]{2,120})"\],null,null,null,null,null,null,null,null,null,null,null,null,null,null,null,null,\[', html)
    if json_match:
        name = json_match.group(1).strip()
        if name and name.lower() != "google maps":
            return name

    # 4. Try aria-label on main div: <div aria-label="Place Name" ...
    aria_match = re.search(r'<div[^>]+aria-label=["\']([^"\']{2,200})["\'][^>]+role=["\']main["\']', html, re.IGNORECASE)
    if not aria_match:
        aria_match = re.search(r'<div[^>]+role=["\']main["\'][^>]+aria-label=["\']([^"\']{2,200})["\']', html, re.IGNORECASE)
    if aria_match:
        name = aria_match.group(1).strip()
        if name and name.lower() != "google maps":
            return name

    return None


def _scrape_place_name(url: str) -> Optional[str]:
    """Extract the place name from a Google Maps URL.
    1. Parse from URL path (/maps/place/{Name}/...).
    2. Fallback: fetch the page with httpx and parse HTML."""
    if not url:
        return None

    # Primary: extract from the URL path itself
    name = _extract_name_from_url(url)
    if name:
        return name

    # Fallback: fetch with httpx and parse HTML
    try:
        with httpx.Client(headers=SCRAPE_HEADERS, follow_redirects=True, timeout=15.0) as client:
            resp = client.get(url)
            if resp.status_code == 200:
                # Try HTML parsing
                html_name = _extract_name_from_html(resp.text)
                if html_name:
                    return html_name
                # Try the final redirected URL path
                final_name = _extract_name_from_url(str(resp.url))
                if final_name:
                    return final_name
    except Exception:
        pass

    return None


def _check_duplicate(cur, name, city, category_id, sub_category, exclude_id):
    """Check if a record with the same unique key already exists."""
    cur.execute(
        """SELECT p.id, p.name, p.address, p.phone, p.city,
                  p.sub_category, p.star_rating, p.google_maps_url,
                  p.email, p.website, p.state,
                  c.name as category
           FROM places p
           JOIN categories c ON c.id = p.category_id
           WHERE p.name = %s AND p.city = %s AND p.category_id = %s
                 AND COALESCE(p.sub_category, '') = COALESCE(%s, '')
                 AND p.id != %s AND p.deleted_at IS NULL""",
        (name, city, category_id, sub_category, exclude_id),
    )
    return cur.fetchone()


@app.get("/api/data-cleaning/empty-names")
def list_empty_names(
    page: int = Query(1, ge=1),
    page_size: int = Query(50, ge=1, le=500),
):
    """List all records that have empty or null place names."""
    conn = get_conn()
    cur = conn.cursor(cursor_factory=psycopg2.extras.RealDictCursor)

    where = "p.deleted_at IS NULL AND (p.name IS NULL OR TRIM(p.name) = '')"

    cur.execute(f"SELECT COUNT(*) FROM places p WHERE {where}")
    total = cur.fetchone()["count"]

    offset = (page - 1) * page_size
    cur.execute(
        f"""SELECT p.id, p.name, p.address, p.phone, p.city,
                   p.sub_category, p.star_rating, p.google_maps_url,
                   p.email, p.website, p.state,
                   c.name as category, p.scraped_at
            FROM places p
            JOIN categories c ON c.id = p.category_id
            WHERE {where}
            ORDER BY p.city, p.id
            LIMIT %s OFFSET %s""",
        (page_size, offset),
    )
    rows = cur.fetchall()
    cur.close()
    conn.close()

    return {
        "total": total,
        "page": page,
        "page_size": page_size,
        "total_pages": (total + page_size - 1) // page_size if total > 0 else 0,
        "data": rows,
    }


@app.post("/api/data-cleaning/fix/{place_id}")
def fix_empty_name(place_id: int):
    """Scrape the google_maps_url for a place and update its name.
    Returns the updated record, or a duplicate_conflict response."""
    conn = get_conn()
    cur = conn.cursor(cursor_factory=psycopg2.extras.RealDictCursor)

    cur.execute(
        """SELECT id, name, address, phone, city, sub_category, star_rating,
                  google_maps_url, email, website, state, category_id
           FROM places WHERE id = %s AND deleted_at IS NULL""",
        (place_id,),
    )
    place = cur.fetchone()
    if not place:
        cur.close()
        conn.close()
        raise HTTPException(status_code=404, detail="Place not found")

    url = place["google_maps_url"]
    if not url:
        cur.close()
        conn.close()
        return {"error": "no_url", "message": "This record has no Google Maps URL to scrape."}

    scraped_name = _scrape_place_name(url)
    if not scraped_name:
        cur.close()
        conn.close()
        return {"error": "scrape_failed", "message": "Could not extract the place name from the URL."}

    # Check for duplicate conflict
    conflict = _check_duplicate(cur, scraped_name, place["city"], place["category_id"], place["sub_category"], place_id)
    if conflict:
        cur.close()
        conn.close()
        return {
            "error": "duplicate_conflict",
            "message": "A record with the scraped name already exists.",
            "scraped_name": scraped_name,
            "conflicting_record": dict(conflict),
            "current_record_id": place_id,
        }

    # Save version snapshot
    cur.execute("SELECT COALESCE(MAX(version), 0) + 1 AS next_ver FROM place_versions WHERE place_id = %s", (place_id,))
    next_ver = cur.fetchone()["next_ver"]
    cur.execute(
        """INSERT INTO place_versions (place_id, version, name, address, phone, city, sub_category, star_rating, google_maps_url, email, website, state)
           VALUES (%s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s)""",
        (place_id, next_ver, place["name"], place["address"], place["phone"],
         place["city"], place["sub_category"], place["star_rating"], place["google_maps_url"],
         place["email"], place["website"], place["state"]),
    )

    # Update the name
    cur.execute("UPDATE places SET name = %s WHERE id = %s", (scraped_name, place_id))
    cur.execute(
        """INSERT INTO audit_logs (place_id, action, field_name, old_value, new_value)
           VALUES (%s, 'FIX_NAME', 'name', %s, %s)""",
        (place_id, place["name"], scraped_name),
    )
    conn.commit()

    cur.execute(
        """SELECT p.id, p.name, p.address, p.phone, p.city,
                  p.sub_category, p.star_rating, p.google_maps_url,
                  p.email, p.website, p.state,
                  c.name as category, p.scraped_at
           FROM places p
           JOIN categories c ON c.id = p.category_id
           WHERE p.id = %s""",
        (place_id,),
    )
    updated = cur.fetchone()
    cur.close()
    conn.close()
    return {"success": True, "data": dict(updated)}


class BulkFixRequest(BaseModel):
    ids: List[int]


class BulkFixSubcategoryToRequest(BaseModel):
    ids: List[int]
    sub_category: str


@app.post("/api/data-cleaning/bulk-fix")
def bulk_fix_empty_names(req: BulkFixRequest):
    """Bulk fix records with empty names. For duplicates, auto-soft-deletes the current record."""
    conn = get_conn()
    cur = conn.cursor(cursor_factory=psycopg2.extras.RealDictCursor)

    results = {"fixed": 0, "deleted_duplicates": 0, "failed": 0, "no_url": 0, "details": []}

    for place_id in req.ids:
        cur.execute(
            """SELECT id, name, address, phone, city, sub_category, star_rating,
                      google_maps_url, email, website, state, category_id
               FROM places WHERE id = %s AND deleted_at IS NULL""",
            (place_id,),
        )
        place = cur.fetchone()
        if not place:
            results["failed"] += 1
            results["details"].append({"id": place_id, "status": "not_found"})
            continue

        url = place["google_maps_url"]
        if not url:
            results["no_url"] += 1
            results["details"].append({"id": place_id, "status": "no_url"})
            continue

        scraped_name = _scrape_place_name(url)
        if not scraped_name:
            results["failed"] += 1
            results["details"].append({"id": place_id, "status": "scrape_failed"})
            continue

        # Check duplicate
        conflict = _check_duplicate(cur, scraped_name, place["city"], place["category_id"], place["sub_category"], place_id)
        if conflict:
            # Auto soft-delete this record since a duplicate exists
            cur.execute("UPDATE places SET deleted_at = NOW() WHERE id = %s", (place_id,))
            cur.execute(
                """INSERT INTO audit_logs (place_id, action, field_name, old_value, new_value)
                   VALUES (%s, 'BULK_DELETE_DUPLICATE', 'deleted_at', NULL, 'duplicate of id=' || %s)""",
                (place_id, str(conflict["id"])),
            )
            conn.commit()
            results["deleted_duplicates"] += 1
            results["details"].append({"id": place_id, "status": "deleted_duplicate", "duplicate_of": conflict["id"]})
        else:
            # Save version snapshot
            cur.execute("SELECT COALESCE(MAX(version), 0) + 1 AS next_ver FROM place_versions WHERE place_id = %s", (place_id,))
            next_ver = cur.fetchone()["next_ver"]
            cur.execute(
                """INSERT INTO place_versions (place_id, version, name, address, phone, city, sub_category, star_rating, google_maps_url, email, website, state)
                   VALUES (%s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s)""",
                (place_id, next_ver, place["name"], place["address"], place["phone"],
                 place["city"], place["sub_category"], place["star_rating"], place["google_maps_url"],
                 place["email"], place["website"], place["state"]),
            )
            cur.execute("UPDATE places SET name = %s WHERE id = %s", (scraped_name, place_id))
            cur.execute(
                """INSERT INTO audit_logs (place_id, action, field_name, old_value, new_value)
                   VALUES (%s, 'BULK_FIX_NAME', 'name', %s, %s)""",
                (place_id, place["name"], scraped_name),
            )
            conn.commit()
            results["fixed"] += 1
            results["details"].append({"id": place_id, "status": "fixed", "new_name": scraped_name})

    cur.close()
    conn.close()
    return results


# ---------- DATA CLEANING: EMPTY SUB-CATEGORIES ----------


@app.get("/api/data-cleaning/empty-subcategories")
def list_empty_subcategories(
    page: int = Query(1, ge=1),
    page_size: int = Query(50, ge=1, le=500),
):
    """List all records that have empty or null sub_category."""
    conn = get_conn()
    cur = conn.cursor(cursor_factory=psycopg2.extras.RealDictCursor)

    where = "p.deleted_at IS NULL AND (p.sub_category IS NULL OR TRIM(p.sub_category) = '')"

    cur.execute(f"SELECT COUNT(*) FROM places p WHERE {where}")
    total = cur.fetchone()["count"]

    offset = (page - 1) * page_size
    cur.execute(
        f"""SELECT p.id, p.name, p.address, p.phone, p.city,
                   p.sub_category, p.star_rating, p.google_maps_url,
                   p.email, p.website, p.state,
                   c.name as category, p.scraped_at
            FROM places p
            JOIN categories c ON c.id = p.category_id
            WHERE {where}
            ORDER BY p.city, p.id
            LIMIT %s OFFSET %s""",
        (page_size, offset),
    )
    rows = cur.fetchall()
    cur.close()
    conn.close()

    return {
        "total": total,
        "page": page,
        "page_size": page_size,
        "total_pages": (total + page_size - 1) // page_size if total > 0 else 0,
        "data": rows,
    }


@app.post("/api/data-cleaning/fix-subcategory/{place_id}")
def fix_empty_subcategory(place_id: int):
    """Set sub_category to 'Others' for a record with empty sub_category."""
    conn = get_conn()
    cur = conn.cursor(cursor_factory=psycopg2.extras.RealDictCursor)

    cur.execute(
        """SELECT id, name, address, phone, city, sub_category, star_rating,
                  google_maps_url, email, website, state
           FROM places WHERE id = %s AND deleted_at IS NULL""",
        (place_id,),
    )
    place = cur.fetchone()
    if not place:
        cur.close()
        conn.close()
        raise HTTPException(status_code=404, detail="Place not found")

    # Save version snapshot
    cur.execute("SELECT COALESCE(MAX(version), 0) + 1 AS next_ver FROM place_versions WHERE place_id = %s", (place_id,))
    next_ver = cur.fetchone()["next_ver"]
    cur.execute(
        """INSERT INTO place_versions (place_id, version, name, address, phone, city, sub_category, star_rating, google_maps_url, email, website, state)
           VALUES (%s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s)""",
        (place_id, next_ver, place["name"], place["address"], place["phone"],
         place["city"], place["sub_category"], place["star_rating"], place["google_maps_url"],
         place["email"], place["website"], place["state"]),
    )

    cur.execute("UPDATE places SET sub_category = 'Others' WHERE id = %s", (place_id,))
    cur.execute(
        """INSERT INTO audit_logs (place_id, action, field_name, old_value, new_value)
           VALUES (%s, 'FIX_SUBCATEGORY', 'sub_category', %s, 'Others')""",
        (place_id, place["sub_category"]),
    )
    try:
        conn.commit()
    except psycopg2.errors.UniqueViolation:
        conn.rollback()
        cur.close()
        conn.close()
        return {"error": "duplicate", "message": "Cannot set sub_category: a record with the same name, city, category and sub-category already exists."}

    cur.execute(
        """SELECT p.id, p.name, p.address, p.phone, p.city,
                  p.sub_category, p.star_rating, p.google_maps_url,
                  p.email, p.website, p.state,
                  c.name as category, p.scraped_at
           FROM places p
           JOIN categories c ON c.id = p.category_id
           WHERE p.id = %s""",
        (place_id,),
    )
    updated = cur.fetchone()
    cur.close()
    conn.close()
    return {"success": True, "data": dict(updated)}


@app.post("/api/data-cleaning/bulk-fix-subcategory")
def bulk_fix_empty_subcategories(req: BulkFixRequest):
    """Bulk set sub_category to 'Others' for records with empty sub_category."""
    conn = get_conn()
    cur = conn.cursor(cursor_factory=psycopg2.extras.RealDictCursor)

    results = {"fixed": 0, "failed": 0, "details": []}

    for place_id in req.ids:
        cur.execute(
            """SELECT id, name, address, phone, city, sub_category, star_rating,
                      google_maps_url, email, website, state
               FROM places WHERE id = %s AND deleted_at IS NULL""",
            (place_id,),
        )
        place = cur.fetchone()
        if not place:
            results["failed"] += 1
            results["details"].append({"id": place_id, "status": "not_found"})
            continue

        # Save version snapshot
        cur.execute("SELECT COALESCE(MAX(version), 0) + 1 AS next_ver FROM place_versions WHERE place_id = %s", (place_id,))
        next_ver = cur.fetchone()["next_ver"]
        cur.execute(
            """INSERT INTO place_versions (place_id, version, name, address, phone, city, sub_category, star_rating, google_maps_url, email, website, state)
               VALUES (%s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s)""",
            (place_id, next_ver, place["name"], place["address"], place["phone"],
             place["city"], place["sub_category"], place["star_rating"], place["google_maps_url"],
             place["email"], place["website"], place["state"]),
        )

        cur.execute("UPDATE places SET sub_category = 'Others' WHERE id = %s", (place_id,))
        cur.execute(
            """INSERT INTO audit_logs (place_id, action, field_name, old_value, new_value)
               VALUES (%s, 'BULK_FIX_SUBCATEGORY', 'sub_category', %s, 'Others')""",
            (place_id, place["sub_category"]),
        )
        try:
            conn.commit()
        except psycopg2.errors.UniqueViolation:
            conn.rollback()
            results["failed"] += 1
            results["details"].append({"id": place_id, "status": "duplicate"})
            continue
        results["fixed"] += 1
        results["details"].append({"id": place_id, "status": "fixed"})

    cur.close()
    conn.close()
    return results


@app.post("/api/data-cleaning/bulk-fix-subcategory-to")
def bulk_fix_subcategory_to(req: BulkFixSubcategoryToRequest):
    """Bulk set sub_category to a user-chosen value for selected records."""
    conn = get_conn()
    cur = conn.cursor(cursor_factory=psycopg2.extras.RealDictCursor)

    results = {"fixed": 0, "failed": 0, "details": []}

    for place_id in req.ids:
        cur.execute(
            """SELECT id, name, address, phone, city, sub_category, star_rating,
                      google_maps_url, email, website, state, category_id
               FROM places WHERE id = %s AND deleted_at IS NULL""",
            (place_id,),
        )
        place = cur.fetchone()
        if not place:
            results["failed"] += 1
            results["details"].append({"id": place_id, "status": "not_found"})
            continue

        # Save version snapshot
        cur.execute("SELECT COALESCE(MAX(version), 0) + 1 AS next_ver FROM place_versions WHERE place_id = %s", (place_id,))
        next_ver = cur.fetchone()["next_ver"]
        cur.execute(
            """INSERT INTO place_versions (place_id, version, name, address, phone, city, sub_category, star_rating, google_maps_url, email, website, state)
               VALUES (%s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s)""",
            (place_id, next_ver, place["name"], place["address"], place["phone"],
             place["city"], place["sub_category"], place["star_rating"], place["google_maps_url"],
             place["email"], place["website"], place["state"]),
        )

        # Resolve FK
        cur.execute(
            "SELECT id FROM sub_categories WHERE name = %s AND category_id = %s",
            (req.sub_category, place["category_id"]),
        )
        sc_row = cur.fetchone()
        sc_id = sc_row["id"] if sc_row else None

        cur.execute(
            "UPDATE places SET sub_category = %s, sub_category_id = %s WHERE id = %s",
            (req.sub_category, sc_id, place_id),
        )
        cur.execute(
            """INSERT INTO audit_logs (place_id, action, field_name, old_value, new_value)
               VALUES (%s, 'BULK_FIX_SUBCATEGORY', 'sub_category', %s, %s)""",
            (place_id, place["sub_category"], req.sub_category),
        )
        try:
            conn.commit()
        except psycopg2.errors.UniqueViolation:
            conn.rollback()
            results["failed"] += 1
            results["details"].append({"id": place_id, "status": "duplicate"})
            continue
        results["fixed"] += 1
        results["details"].append({"id": place_id, "status": "fixed"})

    cur.close()
    conn.close()
    return results
