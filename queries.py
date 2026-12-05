import heapq
import random
from collections import Counter, defaultdict


RESULT_COLUMNS = """
    tconst,
    primaryTitle,
    COALESCE(NULLIF(startYear, '\\N'), 'N/A') AS startYear,
    COALESCE(NULLIF(genres, '\\N'), 'No Genre') AS genres,
    titleType,
    NULLIF(runtimeMinutes, '\\N') AS runtimeMinutes,
    averageRating,
    numVotes,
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

# These dimensions are intentionally weighted rather than combined into one
# giant Cartesian group. It lets a title contribute to several genres while
# still balancing years, rating, popularity and available origin metadata.
DIVERSITY_WEIGHTS = {
    "popularity": 1.0,
    "rating": 1.0,
    "decade": 1.2,
    "genre": 1.5,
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


def build_selection_query(where, sort_by, num_picks, generation_mode):
    """Build either a standard random query or a Discovery candidate-pool query."""
    order_clause = SORT_OPTIONS[sort_by]

    if generation_mode == "Discovery":
        # Randomize the filtered pool first, then calculate quartiles only over
        # the bounded candidate sample. Windowing the full IMDb dataset made
        # Discovery needlessly expensive.
        return f"""
            WITH random_candidates AS (
                SELECT {RESULT_COLUMNS}
                FROM movie_view
                WHERE {where}
                ORDER BY random()
                LIMIT ?
            )
            SELECT
                *,
                NTILE(4) OVER (
                    ORDER BY TRY_CAST(numVotes AS BIGINT) ASC NULLS FIRST
                ) AS popularity_band,
                NTILE(4) OVER (
                    ORDER BY TRY_CAST(averageRating AS DOUBLE) ASC NULLS LAST
                ) AS rating_band
            FROM random_candidates
        """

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


def _clean_category(value, fallback="Unknown"):
    if value is None:
        return fallback
    value = str(value).strip()
    if not value or value.casefold() in {"nan", "none", r"\n", "n/a", "no genre"}:
        return fallback
    return value


def _row_features(row):
    """Return the diversity categories represented by one IMDb title row."""
    year = _clean_category(row.get("startYear"))
    if year.isdigit() and len(year) == 4:
        decade = f"{(int(year) // 10) * 10}s"
    else:
        decade = "Unknown"

    raw_genres = _clean_category(row.get("genres"))
    if raw_genres == "Unknown":
        genres = ("Unknown",)
    else:
        genres = tuple(
            dict.fromkeys(
                genre.strip()
                for genre in raw_genres.split(",")
                if genre.strip()
            )
        ) or ("Unknown",)

    try:
        popularity = f"Q{int(row.get('popularity_band'))}"
    except (TypeError, ValueError):
        popularity = "Unknown"

    try:
        rating = f"Q{int(row.get('rating_band'))}"
    except (TypeError, ValueError):
        rating = "Unknown"

    return {
        "popularity": (popularity,),
        "rating": (rating,),
        "decade": (decade,),
        "genre": genres,
    }


def select_diverse_picks(candidates, num_picks, diversity_strength=80):
    """
    Greedily choose titles that cover underrepresented categories.

    A min-heap with lazy score updates avoids rescoring every remaining title
    after every pick. Category counts only increase, so a candidate's balance
    cost can never decrease; stale heap scores are therefore safe lower bounds.
    """
    remaining = [dict(row) for row in candidates]
    if not remaining or num_picks <= 0:
        return []

    strength = max(0.0, min(100.0, float(diversity_strength))) / 100.0
    feature_map = {
        index: _row_features(row) for index, row in enumerate(remaining)
    }
    random_priority = [random.random() for _ in remaining]
    selected = []
    counts = defaultdict(Counter)
    total_weight = sum(DIVERSITY_WEIGHTS.values())
    available_categories = {
        dimension: {
            category
            for features in feature_map.values()
            for category in features[dimension]
            if category != "Unknown"
        }
        for dimension in DIVERSITY_WEIGHTS
    }
    reason_labels = {
        "popularity": "popularity band",
        "rating": "rating band",
        "decade": "decade",
        "genre": "genre",
    }

    def balance_cost(features):
        weighted_cost = 0.0
        for dimension, weight in DIVERSITY_WEIGHTS.items():
            categories = features[dimension]
            weighted_cost += weight * min(
                counts[dimension][category] for category in categories
            )
        return weighted_cost / total_weight

    # Random priority provides reproducible ordering within equal diversity
    # scores and controls the amount of randomness when strength is below 100.
    heap = []
    for index, features in feature_map.items():
        score = (
            strength * balance_cost(features)
            + (1.0 - strength) * random_priority[index]
        )
        heapq.heappush(heap, (score, random_priority[index], index))

    while heap and len(selected) < num_picks:
        cached_score, tie_breaker, index = heapq.heappop(heap)
        features = feature_map[index]
        current_score = (
            strength * balance_cost(features)
            + (1.0 - strength) * random_priority[index]
        )

        # Counts only rise. Refresh candidates whose old score is now stale;
        # the first unchanged minimum is the true best current candidate.
        if current_score > cached_score + 1e-12:
            heapq.heappush(heap, (current_score, tie_breaker, index))
            continue

        chosen = remaining[index]
        if strength <= 0:
            chosen["_discovery_reason"] = "Random pick from the candidate pool."
        elif not selected:
            chosen["_discovery_reason"] = (
                "Starting point for this batch; there are no earlier picks to balance against."
            )
        else:
            contributions = []
            for dimension, weight in DIVERSITY_WEIGHTS.items():
                categories = [
                    category
                    for category in features[dimension]
                    if category != "Unknown"
                ]
                known_categories = available_categories[dimension]
                if not categories or not known_categories:
                    continue

                category_count = min(
                    counts[dimension][category] for category in categories
                )
                average_count = sum(
                    counts[dimension][category]
                    for category in known_categories
                ) / len(known_categories)
                if category_count < average_count:
                    contributions.append((weight, reason_labels[dimension]))

            contributions.sort(reverse=True)
            labels = [label for _, label in contributions[:2]]
            if len(labels) == 1:
                chosen["_discovery_reason"] = (
                    f"Adds an underrepresented {labels[0]} to this batch."
                )
            elif labels:
                chosen["_discovery_reason"] = (
                    f"Adds underrepresented {labels[0]} and {labels[1]} categories to this batch."
                )
            else:
                chosen["_discovery_reason"] = (
                    "Helps balance the mix of titles in this batch."
                )

        selected.append(chosen)
        for dimension, categories in features.items():
            for category in categories:
                counts[dimension][category] += 1

    return selected

def sort_picks(rows, sort_by):
    """Apply the UI sort option to an already selected Discovery batch."""
    rows = [dict(row) for row in rows]
    if sort_by == "Keep them Random":
        random.shuffle(rows)
        return rows

    numeric_columns = {
        "Votes (Most Popular)": ("numVotes", True),
        "Rating (High to Low)": ("averageRating", True),
        "Rating (Low to High)": ("averageRating", False),
        "Year (Newest)": ("startYear", True),
        "Year (Oldest)": ("startYear", False),
        "Runtime (Longest)": ("runtimeMinutes", True),
        "Runtime (Shortest)": ("runtimeMinutes", False),
    }

    if sort_by == "Title (A-Z)":
        return sorted(rows, key=lambda row: str(row.get("primaryTitle") or "").casefold())

    column, descending = numeric_columns.get(
        sort_by, ("numVotes", True)
    )

    def sort_key(row):
        try:
            value = float(row.get(column))
        except (TypeError, ValueError):
            return (1, 0.0)
        return (0, -value if descending else value)

    return sorted(rows, key=sort_key)
