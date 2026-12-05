import gzip
import tempfile
import unittest
from pathlib import Path

import duckdb

from scripts.update_imdb import create_dataset


def write_gzip(path, content):
    with gzip.open(path, "wt", encoding="utf-8", newline="") as output:
        output.write(content)


class DatasetUpdateTests(unittest.TestCase):
    def test_basics_and_ratings_are_joined_without_aka_metadata(self):
        with tempfile.TemporaryDirectory() as temp_dir:
            directory = Path(temp_dir)
            basics = directory / "title.basics.tsv.gz"
            ratings = directory / "title.ratings.tsv.gz"
            parquet = directory / "imdb_cache.parquet"

            write_gzip(
                basics,
                "tconst\ttitleType\tprimaryTitle\toriginalTitle\tisAdult\t"
                "startYear\tendYear\truntimeMinutes\tgenres\n"
                "tt0000001\tmovie\tExample One\tExample One\t0\t2001\t"
                "\\N\t100\tDrama,Comedy\n"
                "tt0000002\ttvMovie\tExample Two\tExample Two\t0\t2002\t"
                "\\N\t90\tDrama\n",
            )
            write_gzip(
                ratings,
                "tconst\taverageRating\tnumVotes\n"
                "tt0000001\t8.2\t1200\n",
            )

            create_dataset(basics, ratings, parquet)

            con = duckdb.connect()
            try:
                rows = con.execute(
                    """
                    SELECT tconst, primaryTitle, averageRating, numVotes
                    FROM read_parquet(?)
                    ORDER BY tconst
                    """,
                    [str(parquet)],
                ).fetchall()
                columns = {
                    row[0] for row in con.execute(
                        "DESCRIBE SELECT * FROM read_parquet(?)",
                        [str(parquet)],
                    ).fetchall()
                }
            finally:
                con.close()

            self.assertEqual(
                rows,
                [
                    ("tt0000001", "Example One", "8.2", "1200"),
                    ("tt0000002", "Example Two", r"\\N", r"\\N"),
                ],
            )
            self.assertNotIn("originalTitleRegion", columns)
            self.assertNotIn("originalTitleLanguage", columns)


if __name__ == "__main__":
    unittest.main()
