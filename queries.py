RESULT_COLUMNS = """
    tconst,
    primaryTitle,
    COALESCE(NULLIF(startYear, '\\N'), 'N/A') AS startYear,
    COALESCE(NULLIF(genres, '\\N'), 'No Genre') AS genres,
    titleType,
    NULLIF(runtimeMinutes, '\\N') AS runtimeMinutes,
    averageRating,
    numVotes
"""

SORT_OPTIONS = {
    "Votes (Most Popular)": "TRY_CAST(numVotes AS BIGINT) DESC NULLS LAST",
    "Keep them Random": "random()",
    "Rating (High to Low)": "TRY_CAST(averageRating AS DOUBLE) DESC NULLS LAST",
    "Rating (Low to High)": "TRY_CAST(averageRating AS DOUBLE) ASC NULLS LAST",
    "Year (Newest)": "TRY_CAST(startYear AS INT) DESC NULLS LAST",
    "Year (Oldest)": "TRY_CAST(startYear AS INT) ASC NULLS LAST",
    "Runtime (Longest)": "TRY_CAST(runtimeMinutes AS INT) DESC NULLS LAST",
    "Runtime (Shortest)": "TRY_CAST(runtimeMinutes AS INT) ASC NULLS LAST",
    "Title (A-Z)": "primaryTitle ASC NULLS LAST",
}


def add_exclusions(where, params, watched_ids=None, excluded_ids=None):
    """Append safe, parameterized IMDb-ID exclusions to a WHERE clause."""
    clauses = [where]
    query_params = list(params)

    watched_ids = sorted(set(watched_ids or []))
    if watched_ids:
        clauses.append("tconst NOT IN (SELECT UNNEST(?))")
        query_params.append(watched_ids)

    excluded_ids = sorted(set(excluded_ids or []))
    if excluded_ids:
        placeholders = ", ".join("?" for _ in excluded_ids)
        clauses.append(f"tconst NOT IN ({placeholders})")
        query_params.extend(excluded_ids)

    return " AND ".join(f"({clause})" for clause in clauses), query_params


def build_selection_query(where, sort_by, num_picks):
    """Draw a random batch from the filtered pool and optionally sort that batch."""
    order_clause = SORT_OPTIONS[sort_by]

    if sort_by == "Keep them Random":
        return f"""
            SELECT {RESULT_COLUMNS}
            FROM movie_view
            WHERE {where}
            ORDER BY random()
            LIMIT ?
        """

    return f"""
        WITH random_batch AS (
            SELECT {RESULT_COLUMNS}
            FROM movie_view
            WHERE {where}
            ORDER BY random()
            LIMIT ?
        )
        SELECT *
        FROM random_batch
        ORDER BY {order_clause}
    """
