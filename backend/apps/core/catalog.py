"""Read-only public club catalog queries for SPORTLINK.

The endpoint talks to the existing PostgreSQL schema directly. It never writes,
never uses ``SELECT *``, and never selects private club/user columns. All values
derived from the query string are passed to PostgreSQL as parameters.
"""

from __future__ import annotations

from dataclasses import dataclass
from typing import Any, Mapping, Sequence
import json
import re
import uuid

from django.db import connection

DEFAULT_CITY_SLUG = "mashhad"
DEFAULT_PAGE_SIZE = 12
MAX_PAGE_SIZE = 50
MAX_Q_LENGTH = 100
MAX_REFERENCE_LENGTH = 200
MAX_FACILITIES = 50
MAX_IDENTIFIER_LENGTH = MAX_REFERENCE_LENGTH
UUID_SHAPE = re.compile(
    r"^[0-9a-fA-F]{8}-[0-9a-fA-F]{4}-[0-9a-fA-F]{4}-[0-9a-fA-F]{4}-[0-9a-fA-F]{12}$"
)
UUID_COMPACT_SHAPE = re.compile(r"^[0-9a-fA-F]{32}$")

PRICE_CHOICES = ("all", "under_1m", "1m_2m", "over_2m", "inquiry_only")
SORT_CHOICES = ("relevant", "newest", "oldest", "alpha_asc", "alpha_desc")

SMALLINT_MIN = 1
SMALLINT_MAX = 32767


class InvalidQueryParameter(ValueError):
    """Raised when a query string value is not valid for the catalog API."""

    def __init__(self, parameter: str, message: str) -> None:
        super().__init__(message)
        self.parameter = parameter
        self.message = message


class InvalidIdentifier(ValueError):
    """Raised when a club detail identifier is empty or too long."""

    def __init__(self, parameter: str, message: str) -> None:
        super().__init__(message)
        self.parameter = parameter
        self.message = message


@dataclass(frozen=True)
class CatalogQuery:
    q: str
    city: str
    neighborhood: str | None
    sport: str | None
    type: str | None
    price: str
    facilities: tuple[str, ...]
    sort: str
    page: int
    page_size: int


def _parse_positive_int(raw: str | None, name: str, default: int) -> int:
    if raw is None or raw == "":
        return default
    try:
        value = int(raw)
    except (TypeError, ValueError) as exc:
        raise InvalidQueryParameter(name, "must be a positive integer") from exc
    if value < 1:
        raise InvalidQueryParameter(name, "must be a positive integer")
    return value


def _small_int(value: str, name: str) -> int:
    if not (value.isascii() and value.isdigit()):
        raise InvalidQueryParameter(name, "must be a positive integer")
    parsed = int(value)
    if not SMALLINT_MIN <= parsed <= SMALLINT_MAX:
        raise InvalidQueryParameter(name, "is out of range")
    return parsed


def parse_catalog_query(
    *,
    q: str | None,
    city: str | None,
    neighborhood: str | None,
    sport: str | None,
    type: str | None,
    price: str | None,
    fac: Sequence[str] | None,
    sort: str | None,
    page: str | None,
    page_size: str | None,
) -> CatalogQuery:
    """Validate and normalize query parameters without touching the database."""

    clean_q = (q or "").strip()
    if len(clean_q) > MAX_Q_LENGTH:
        raise InvalidQueryParameter("q", f"must be at most {MAX_Q_LENGTH} characters")

    clean_city = (city or "").strip() or DEFAULT_CITY_SLUG
    if len(clean_city) > MAX_REFERENCE_LENGTH:
        raise InvalidQueryParameter("city", f"must be at most {MAX_REFERENCE_LENGTH} characters")

    clean_neighborhood = (neighborhood or "").strip() or None
    clean_sport = (sport or "").strip() or None
    clean_type = (type or "").strip() or None

    for name, value in (
        ("neighborhood", clean_neighborhood),
        ("sport", clean_sport),
        ("type", clean_type),
    ):
        if value is not None and len(value) > MAX_REFERENCE_LENGTH:
            raise InvalidQueryParameter(name, f"must be at most {MAX_REFERENCE_LENGTH} characters")

    clean_price = (price or "all").strip().lower()
    if clean_price not in PRICE_CHOICES:
        raise InvalidQueryParameter("price", f"must be one of: {', '.join(PRICE_CHOICES)}")

    clean_sort = (sort or "relevant").strip().lower()
    if clean_sort not in SORT_CHOICES:
        raise InvalidQueryParameter("sort", f"must be one of: {', '.join(SORT_CHOICES)}")

    facilities: list[str] = []
    for chunk in fac or ():
        for part in chunk.split(","):
            facility_id = part.strip()
            if not facility_id:
                raise InvalidQueryParameter("fac", "contains an empty facility id")
            facilities.append(facility_id)
    facilities = tuple(dict.fromkeys(facilities))
    if len(facilities) > MAX_FACILITIES:
        raise InvalidQueryParameter("fac", f"must contain at most {MAX_FACILITIES} facilities")

    page_size = _parse_positive_int(
        page_size,
        "page_size",
        DEFAULT_PAGE_SIZE,
    )
    if page_size > MAX_PAGE_SIZE:
        raise InvalidQueryParameter("page_size", f"must be at most {MAX_PAGE_SIZE}")

    return CatalogQuery(
        q=clean_q,
        city=clean_city,
        neighborhood=clean_neighborhood,
        sport=clean_sport,
        type=clean_type,
        price=clean_price,
        facilities=facilities,
        sort=clean_sort,
        page=_parse_positive_int(page, "page", 1),
        page_size=page_size,
    )


def _escape_like(value: str) -> str:
    return value.replace("\\", "\\\\").replace("%", "\\%").replace("_", "\\_")


def _is_small_int(value: str) -> bool:
    return value.isascii() and value.isdigit()


def _build_where(
    query: CatalogQuery,
) -> tuple[str, tuple[Any, ...]]:
    clauses: list[str] = [
        "c.status = 'published'",
        "c.deleted_at IS NULL",
    ]
    params: list[Any] = []

    if _is_small_int(query.city):
        clauses.append("ci.id = %s")
        params.append(_small_int(query.city, "city"))
    else:
        clauses.append("ci.slug = %s")
        params.append(query.city)

    if query.q:
        pattern = f"%{_escape_like(query.q)}%"
        clauses.append(
            "(c.name ILIKE %s ESCAPE '\\' "
            "OR c.full_address ILIKE %s ESCAPE '\\' "
            "OR c.short_address ILIKE %s ESCAPE '\\' "
            "OR c.short_description ILIKE %s ESCAPE '\\' "
            "OR EXISTS ("
            "SELECT 1 FROM club_sports cs "
            "JOIN sports s ON s.id = cs.sport_id "
            "WHERE cs.club_id = c.id "
            "AND s.is_active = TRUE "
            "AND s.name ILIKE %s ESCAPE '\\'"
            "))"
        )
        params.extend([pattern] * 5)

    if query.sport:
        clauses.append(
            "EXISTS ("
            "SELECT 1 FROM club_sports cs "
            "JOIN sports s ON s.id = cs.sport_id "
            "WHERE cs.club_id = c.id AND s.is_active = TRUE AND (s.id = %s OR s.name = %s)"
            ")"
        )
        params.extend([query.sport, query.sport])

    if query.type:
        if _is_small_int(query.type):
            clauses.append("ct.id = %s")
            params.append(_small_int(query.type, "type"))
        else:
            clauses.append("(ct.slug = %s OR ct.name = %s)")
            params.extend([query.type, query.type])

    if query.neighborhood:
        if _is_small_int(query.neighborhood):
            clauses.append("n.id = %s")
            params.append(_small_int(query.neighborhood, "neighborhood"))
        else:
            clauses.append("(n.slug = %s OR n.name = %s)")
            params.extend([query.neighborhood, query.neighborhood])

    if query.facilities:
        clauses.append(
            "NOT EXISTS ("
            "SELECT 1 FROM unnest(%s::varchar[]) AS requested(facility_id) "
            "WHERE NOT EXISTS ("
            "SELECT 1 FROM club_facilities cf "
            "WHERE cf.club_id = c.id "
            "AND cf.facility_id = requested.facility_id"
            ")"
            ")"
        )
        params.append(list(query.facilities))

    if query.price == "under_1m":
        clauses.append("c.has_price AND c.price_min_toman <= %s")
        params.append(1_000_000)
    elif query.price == "1m_2m":
        clauses.append(
            "c.has_price "
            "AND c.price_min_toman <= %s "
            "AND COALESCE(c.price_max_toman, c.price_min_toman) >= %s"
        )
        params.extend([2_000_000, 1_000_000])
    elif query.price == "over_2m":
        clauses.append(
            "c.has_price "
            "AND COALESCE(c.price_max_toman, c.price_min_toman) > %s"
        )
        params.append(2_000_000)
    elif query.price == "inquiry_only":
        clauses.append("c.has_price = FALSE")

    return " AND ".join(clauses), tuple(params)


def _order_by(sort: str) -> str:
    orders = {
        "relevant": (
            "c.is_featured DESC, c.display_order DESC, "
            "c.published_at DESC NULLS LAST, c.id"
        ),
        "newest": "c.published_at DESC NULLS LAST, c.id",
        "oldest": "c.published_at ASC NULLS LAST, c.id",
        "alpha_asc": "c.name ASC, c.id",
        "alpha_desc": "c.name DESC, c.id",
    }
    return orders[sort]


def _count_sql(where: str) -> str:
    return (
        "SELECT COUNT(*) "
        "FROM clubs c "
        "JOIN club_types ct ON ct.id = c.club_type_id "
        "JOIN cities ci ON ci.id = c.city_id "
        "JOIN neighborhoods n ON n.city_id = c.city_id AND n.id = c.neighborhood_id "
        f"WHERE {where}"
    )


def _club_select_sql() -> str:
    return """
        SELECT
          c.id,
          c.legacy_key,
          c.slug,
          c.name,
          ct.id AS club_type_id,
          ct.name AS club_type_name,
          ct.slug AS club_type_slug,
          ci.id AS city_id,
          ci.name AS city_name,
          ci.slug AS city_slug,
          n.id AS neighborhood_id,
          n.name AS neighborhood_name,
          n.slug AS neighborhood_slug,
          c.short_address,
          c.full_address,
          c.location_hint,
          c.short_description,
          c.description,
          c.has_price,
          c.price_min_toman,
          c.price_max_toman,
          c.price_label,
          c.phone,
          c.website_url,
          c.instagram_handle,
          c.telegram_handle,
          c.is_featured,
          c.display_order,
          c.views_count,
          c.search_impressions,
          c.phone_clicks,
          c.created_at,
          c.updated_at,
          c.published_at,
          COALESCE(sp.sports, '[]'::json) AS sports,
          COALESCE(fa.facilities, '[]'::json) AS facilities,
          COALESCE(im.images, '[]'::json) AS images,
          COALESCE(ho.hours, '[]'::json) AS hours
        FROM clubs c
        JOIN club_types ct ON ct.id = c.club_type_id
        JOIN cities ci ON ci.id = c.city_id
        JOIN neighborhoods n ON n.city_id = c.city_id AND n.id = c.neighborhood_id
        LEFT JOIN LATERAL (
          SELECT json_agg(
            json_build_object(
              'id', s.id,
              'name', s.name,
              'category_id', s.category_id
            )
            ORDER BY s.name, s.id
          ) AS sports
          FROM club_sports cs
          JOIN sports s ON s.id = cs.sport_id
          WHERE cs.club_id = c.id AND s.is_active = TRUE
        ) sp ON TRUE
        LEFT JOIN LATERAL (
          SELECT json_agg(
            json_build_object(
              'id', f.id,
              'name', f.name
            )
            ORDER BY f.name, f.id
          ) AS facilities
          FROM club_facilities cf
          JOIN facilities f ON f.id = cf.facility_id
          WHERE cf.club_id = c.id
        ) fa ON TRUE
        LEFT JOIN LATERAL (
          SELECT json_agg(
            json_build_object(
              'url', i.image_url,
              'alt_text', i.alt_text,
              'is_primary', i.is_primary,
              'sort_order', i.sort_order
            )
            ORDER BY i.sort_order, i.id
          ) AS images
          FROM club_images i
          WHERE i.club_id = c.id
        ) im ON TRUE
        LEFT JOIN LATERAL (
          SELECT json_agg(
            json_build_object(
              'day', h.day_of_week,
              'is_closed', h.is_closed,
              'open_time', TO_CHAR(h.open_time, 'HH24:MI'),
              'close_time', TO_CHAR(h.close_time, 'HH24:MI'),
              'note', h.note
            )
            ORDER BY CASE h.day_of_week
              WHEN 'sat' THEN 1
              WHEN 'sun' THEN 2
              WHEN 'mon' THEN 3
              WHEN 'tue' THEN 4
              WHEN 'wed' THEN 5
              WHEN 'thu' THEN 6
              WHEN 'fri' THEN 7
              ELSE 8
            END
          ) AS hours
          FROM club_operating_hours h
          WHERE h.club_id = c.id
        ) ho ON TRUE
    """.strip()


def _page_sql(where: str, order_by: str) -> str:
    return (
        f"{_club_select_sql()} "
        f"WHERE {where} "
        f"ORDER BY {order_by} "
        "LIMIT %s OFFSET %s"
    )


def _detail_sql(where: str) -> str:
    return f"{_club_select_sql()} WHERE {where} ORDER BY c.id LIMIT 1"


def _parse_uuid_identifier(value: str) -> uuid.UUID | None:
    if not (UUID_SHAPE.match(value) or UUID_COMPACT_SHAPE.match(value)):
        return None
    try:
        return uuid.UUID(value)
    except ValueError as exc:
        raise InvalidIdentifier(
            "identifier",
            "must be a valid UUID, legacy_key, or slug",
        ) from exc


def _build_detail_query(identifier: str) -> tuple[str, tuple[Any, ...]]:
    clauses: list[str] = [
        "c.status = 'published'",
        "c.deleted_at IS NULL",
    ]
    params: list[Any] = []

    parsed_uuid = _parse_uuid_identifier(identifier)
    if parsed_uuid is not None:
        clauses.append("c.id = %s")
        params.append(parsed_uuid)
    else:
        clauses.append("(c.legacy_key = %s OR c.slug = %s)")
        params.extend([identifier, identifier])

    return " AND ".join(clauses), tuple(params)


def fetch_club(identifier: str) -> dict[str, Any] | None:
    """Return one published, non-deleted club by UUID, legacy_key, or slug.

    Returns ``None`` when the identifier is valid but the club is missing,
    unpublished, or deleted. Invalid/oversized identifiers raise
    :class:`InvalidIdentifier` before touching the database.
    """

    clean = (identifier or "").strip()
    if not clean:
        raise InvalidIdentifier("identifier", "identifier is required")
    if len(clean) > MAX_IDENTIFIER_LENGTH:
        raise InvalidIdentifier(
            "identifier",
            f"must be at most {MAX_IDENTIFIER_LENGTH} characters",
        )

    where, params = _build_detail_query(clean)
    sql = _detail_sql(where)

    with connection.cursor() as cursor:
        cursor.execute(sql, params)
        row = cursor.fetchone()
        if row is None:
            return None
        columns = [column[0] for column in cursor.description]
        return serialize_club(dict(zip(columns, row)))


def _json_list(value: Any) -> list[Any]:
    if value is None:
        return []
    if isinstance(value, str):
        parsed = json.loads(value)
        return parsed if isinstance(parsed, list) else []
    return value if isinstance(value, list) else []


def _optional_int(value: Any) -> int | None:
    return int(value) if value is not None else None


def _iso(value: Any) -> str | None:
    if value is None:
        return None
    if hasattr(value, "isoformat"):
        return value.isoformat()
    return str(value)


def serialize_club(row: Mapping[str, Any]) -> dict[str, Any]:
    return {
        "id": str(row["id"]),
        "legacy_key": row["legacy_key"],
        "slug": row["slug"],
        "name": row["name"],
        "type": {
            "id": row["club_type_id"],
            "name": row["club_type_name"],
            "slug": row["club_type_slug"],
        },
        "city": {
            "id": row["city_id"],
            "name": row["city_name"],
            "slug": row["city_slug"],
        },
        "neighborhood": {
            "id": row["neighborhood_id"],
            "name": row["neighborhood_name"],
            "slug": row["neighborhood_slug"],
        },
        "short_address": row["short_address"],
        "full_address": row["full_address"],
        "location_hint": row["location_hint"],
        "short_description": row["short_description"],
        "description": row["description"],
        "sports": _json_list(row["sports"]),
        "facilities": _json_list(row["facilities"]),
        "images": _json_list(row["images"]),
        "hours": _json_list(row["hours"]),
        "price": {
            "has_price": bool(row["has_price"]),
            "min_toman": _optional_int(row["price_min_toman"]),
            "max_toman": _optional_int(row["price_max_toman"]),
            "label": row["price_label"],
        },
        "phone": row["phone"],
        "website_url": row["website_url"],
        "instagram_handle": row["instagram_handle"],
        "telegram_handle": row["telegram_handle"],
        "is_featured": bool(row["is_featured"]),
        "display_order": row["display_order"],
        "views_count": row["views_count"],
        "search_impressions": row["search_impressions"],
        "phone_clicks": row["phone_clicks"],
        "created_at": _iso(row["created_at"]),
        "updated_at": _iso(row["updated_at"]),
        "published_at": _iso(row["published_at"]),
    }


def fetch_clubs(query: CatalogQuery) -> tuple[int, list[dict[str, Any]]]:
    """Execute the two read-only queries (count and page) and serialize rows."""

    where, params = _build_where(query)
    order_by = _order_by(query.sort)
    count_sql = _count_sql(where)
    page_sql = _page_sql(where, order_by)

    with connection.cursor() as cursor:
        cursor.execute(count_sql, params)
        count_row = cursor.fetchone()
        total = int(count_row[0]) if count_row else 0

        total_pages = (total + query.page_size - 1) // query.page_size if total else 0
        if total == 0 or query.page > total_pages:
            return total, []

        offset = (query.page - 1) * query.page_size
        cursor.execute(page_sql, (*params, query.page_size, offset))
        columns = [column[0] for column in cursor.description]
        rows = [
            serialize_club(dict(zip(columns, row)))
            for row in cursor.fetchall()
        ]
        return total, rows


def _resolve_city_filter(city: str | None, *, alias: str = "ci") -> tuple[str, Any]:
    clean_city = (city or "").strip() or DEFAULT_CITY_SLUG
    if len(clean_city) > MAX_REFERENCE_LENGTH:
        raise InvalidQueryParameter("city", f"must be at most {MAX_REFERENCE_LENGTH} characters")
    if _is_small_int(clean_city):
        return f"{alias}.id = %s", _small_int(clean_city, "city")
    return f"{alias}.slug = %s", clean_city


def _categories_sql() -> str:
    return """
        SELECT
          sc.id,
          sc.name,
          sc.slug,
          sc.description,
          sc.image_url,
          sc.display_order,
          COUNT(s.id) AS sports_count
        FROM sports_categories sc
        LEFT JOIN sports s
          ON s.category_id = sc.id AND s.is_active = TRUE
        WHERE sc.is_active = TRUE
        GROUP BY sc.id, sc.name, sc.slug, sc.description, sc.image_url, sc.display_order
        ORDER BY sc.display_order ASC, sc.name ASC, sc.id ASC
    """.strip()


def serialize_category(row: Mapping[str, Any]) -> dict[str, Any]:
    return {
        "id": row["id"],
        "name": row["name"],
        "slug": row["slug"],
        "description": row["description"] or "",
        "image_url": row["image_url"] or "",
        "display_order": int(row["display_order"] or 0),
        "sports_count": int(row["sports_count"] or 0),
    }


def fetch_sports_categories() -> list[dict[str, Any]]:
    """Return active sports categories ordered by display_order with active sports count."""
    with connection.cursor() as cursor:
        cursor.execute(_categories_sql())
        columns = [column[0] for column in cursor.description]
        return [
            serialize_category(dict(zip(columns, row)))
            for row in cursor.fetchall()
        ]


def _build_sports_query(
    *,
    category: str | None = None,
    q: str | None = None,
    city: str | None = None,
) -> tuple[str, tuple[Any, ...]]:
    city_clause, city_param = _resolve_city_filter(city, alias="ci")

    clauses: list[str] = ["s.is_active = TRUE", "sc.is_active = TRUE"]
    where_params: list[Any] = []

    clean_category = (category or "").strip() or None
    if clean_category is not None:
        if len(clean_category) > 50:
            raise InvalidQueryParameter("category", "must be at most 50 characters")
        clauses.append("(sc.id = %s OR sc.slug = %s)")
        where_params.extend([clean_category, clean_category])

    clean_q = (q or "").strip()
    if clean_q:
        if len(clean_q) > MAX_Q_LENGTH:
            raise InvalidQueryParameter("q", f"must be at most {MAX_Q_LENGTH} characters")
        pattern = f"%{_escape_like(clean_q)}%"
        clauses.append(
            "(s.name ILIKE %s ESCAPE '\\' OR s.short_summary ILIKE %s ESCAPE '\\')"
        )
        where_params.extend([pattern, pattern])

    sql = f"""
        SELECT
          s.id,
          s.category_id,
          sc.name AS category_name,
          sc.slug AS category_slug,
          sc.description AS category_description,
          s.name,
          s.short_summary,
          s.description,
          s.image_url,
          COALESCE(cc.clubs_count, 0) AS clubs_count
        FROM sports s
        JOIN sports_categories sc ON sc.id = s.category_id
        LEFT JOIN (
          SELECT cs.sport_id, COUNT(DISTINCT c.id) AS clubs_count
          FROM club_sports cs
          JOIN clubs c ON c.id = cs.club_id
          JOIN cities ci ON ci.id = c.city_id
          WHERE c.status = 'published' AND c.deleted_at IS NULL AND {city_clause}
          GROUP BY cs.sport_id
        ) cc ON cc.sport_id = s.id
        WHERE {" AND ".join(clauses)}
        ORDER BY sc.display_order ASC, s.name ASC, s.id ASC
    """.strip()
    return sql, tuple([city_param, *where_params])


def serialize_sport(row: Mapping[str, Any]) -> dict[str, Any]:
    return {
        "id": row["id"],
        "category_id": row["category_id"],
        "category_name": row["category_name"],
        "category_slug": row["category_slug"],
        "category_description": row["category_description"] or "",
        "name": row["name"],
        "short_summary": row["short_summary"] or "",
        "description": row["description"] or "",
        "image_url": row["image_url"] or "",
        "clubs_count": int(row["clubs_count"] or 0),
    }


def fetch_sports(
    *,
    category: str | None = None,
    q: str | None = None,
    city: str | None = None,
) -> list[dict[str, Any]]:
    """Return active sports optionally filtered by category and search query."""
    sql, params = _build_sports_query(category=category, q=q, city=city)
    with connection.cursor() as cursor:
        cursor.execute(sql, params)
        columns = [column[0] for column in cursor.description]
        return [
            serialize_sport(dict(zip(columns, row)))
            for row in cursor.fetchall()
        ]


def _build_sport_detail_query(
    identifier: str,
    *,
    city: str | None = None,
) -> tuple[str, tuple[Any, ...]]:
    clean = (identifier or "").strip()
    if not clean:
        raise InvalidIdentifier("identifier", "identifier is required")
    if len(clean) > 64:
        raise InvalidIdentifier("identifier", "must be at most 64 characters")

    city_clause, city_param = _resolve_city_filter(city, alias="ci")
    sql = f"""
        SELECT
          s.id,
          s.category_id,
          sc.name AS category_name,
          sc.slug AS category_slug,
          sc.description AS category_description,
          s.name,
          s.short_summary,
          s.description,
          s.image_url,
          COALESCE(cc.clubs_count, 0) AS clubs_count
        FROM sports s
        JOIN sports_categories sc ON sc.id = s.category_id
        LEFT JOIN (
          SELECT cs.sport_id, COUNT(DISTINCT c.id) AS clubs_count
          FROM club_sports cs
          JOIN clubs c ON c.id = cs.club_id
          JOIN cities ci ON ci.id = c.city_id
          WHERE c.status = 'published' AND c.deleted_at IS NULL AND {city_clause}
          GROUP BY cs.sport_id
        ) cc ON cc.sport_id = s.id
        WHERE s.is_active = TRUE AND sc.is_active = TRUE AND (s.id = %s OR s.name = %s)
        ORDER BY s.id ASC
        LIMIT 1
    """.strip()
    return sql, (city_param, clean, clean)


def fetch_sport(identifier: str, *, city: str | None = None) -> dict[str, Any] | None:
    """Return one active sport by id or name with published clubs count."""
    sql, params = _build_sport_detail_query(identifier, city=city)
    with connection.cursor() as cursor:
        cursor.execute(sql, params)
        row = cursor.fetchone()
        if row is None:
            return None
        columns = [column[0] for column in cursor.description]
        return serialize_sport(dict(zip(columns, row)))


def _facilities_sql() -> str:
    return """
        SELECT
          f.id,
          f.name,
          f.is_standard,
          f.display_order
        FROM facilities f
        WHERE f.is_active = TRUE
        ORDER BY f.display_order ASC, f.name ASC, f.id ASC
    """.strip()


def serialize_facility(row: Mapping[str, Any]) -> dict[str, Any]:
    return {
        "id": row["id"],
        "name": row["name"],
        "is_standard": bool(row["is_standard"]),
        "display_order": int(row["display_order"] or 0),
    }


def fetch_facilities() -> list[dict[str, Any]]:
    """Return active facilities ordered by display_order."""
    with connection.cursor() as cursor:
        cursor.execute(_facilities_sql())
        columns = [column[0] for column in cursor.description]
        return [
            serialize_facility(dict(zip(columns, row)))
            for row in cursor.fetchall()
        ]


def _build_neighborhoods_query(city: str | None = None) -> tuple[str, tuple[Any, ...]]:
    city_clause, city_param = _resolve_city_filter(city, alias="ci")
    sql = f"""
        SELECT
          n.id,
          n.city_id,
          ci.slug AS city_slug,
          ci.name AS city_name,
          n.name,
          n.slug,
          n.display_order,
          COUNT(c.id) AS clubs_count
        FROM neighborhoods n
        JOIN cities ci ON ci.id = n.city_id
        LEFT JOIN clubs c
          ON c.city_id = n.city_id
          AND c.neighborhood_id = n.id
          AND c.status = 'published'
          AND c.deleted_at IS NULL
        WHERE n.is_active = TRUE AND ci.is_active = TRUE AND {city_clause}
        GROUP BY n.id, n.city_id, ci.slug, ci.name, n.name, n.slug, n.display_order
        ORDER BY n.display_order ASC, n.name ASC, n.id ASC
    """.strip()
    return sql, (city_param,)


def serialize_neighborhood(row: Mapping[str, Any]) -> dict[str, Any]:
    return {
        "id": int(row["id"]),
        "city_id": int(row["city_id"]),
        "city_slug": row["city_slug"],
        "city_name": row["city_name"],
        "name": row["name"],
        "slug": row["slug"],
        "display_order": int(row["display_order"] or 0),
        "clubs_count": int(row["clubs_count"] or 0),
    }


def fetch_neighborhoods(*, city: str | None = None) -> list[dict[str, Any]]:
    """Return active neighborhoods for a city with published club counts."""
    sql, params = _build_neighborhoods_query(city=city)
    with connection.cursor() as cursor:
        cursor.execute(sql, params)
        columns = [column[0] for column in cursor.description]
        return [
            serialize_neighborhood(dict(zip(columns, row)))
            for row in cursor.fetchall()
        ]


def _build_club_types_query(city: str | None = None) -> tuple[str, tuple[Any, ...]]:
    city_clause, city_param = _resolve_city_filter(city, alias="ci")
    sql = f"""
        SELECT
          ct.id,
          ct.name,
          ct.slug,
          ct.display_order,
          COALESCE(cc.clubs_count, 0) AS clubs_count
        FROM club_types ct
        LEFT JOIN (
          SELECT c.club_type_id, COUNT(c.id) AS clubs_count
          FROM clubs c
          JOIN cities ci ON ci.id = c.city_id
          WHERE c.status = 'published' AND c.deleted_at IS NULL AND {city_clause}
          GROUP BY c.club_type_id
        ) cc ON cc.club_type_id = ct.id
        WHERE ct.is_active = TRUE
        ORDER BY ct.display_order ASC, ct.name ASC, ct.id ASC
    """.strip()
    return sql, (city_param,)


def serialize_club_type(row: Mapping[str, Any]) -> dict[str, Any]:
    return {
        "id": int(row["id"]),
        "name": row["name"],
        "slug": row["slug"],
        "display_order": int(row["display_order"] or 0),
        "clubs_count": int(row["clubs_count"] or 0),
    }


def fetch_club_types(*, city: str | None = None) -> list[dict[str, Any]]:
    """Return active club types with published club counts for the selected city."""
    sql, params = _build_club_types_query(city=city)
    with connection.cursor() as cursor:
        cursor.execute(sql, params)
        columns = [column[0] for column in cursor.description]
        return [
            serialize_club_type(dict(zip(columns, row)))
            for row in cursor.fetchall()
        ]