# IMDb Picker

A Streamlit app for exploring IMDb titles with configurable filters and controlled randomness. It queries a Parquet copy of IMDb's public non-commercial datasets using DuckDB.

## Features

- Filter by title type, genre, decade, exact year, IMDb rating, vote count, runtime and title text.
- Choose whether multiple included genres mean **Any** (OR) or **All** (AND).
- Use **Standard Random** to draw a random batch from the filtered pool.
- Use **Discovery** to build a more varied batch across popularity, rating, release decade and genre.
- Sort the generated batch by rating, votes, year, runtime or title.
- Import an IMDb watched-list CSV and exclude those titles.
- Replace one pick without regenerating the rest of the batch.
- Keep titles in a shortlist, mark titles as watched, and export picks, shortlist and watched IMDb IDs to CSV.

## Run locally

```bash
git clone https://github.com/avrvideo32/imdb-picker.git
cd imdb-picker
python -m pip install -r requirements.txt
streamlit run app.py
```

The app reads `imdb_cache.parquet` from the Hugging Face dataset configured in `app.py`.

## Watched-list import

Export a list from IMDb as CSV and upload it in the sidebar under **Watched titles**. The file must include a column containing IMDb title IDs; IMDb's own export names this column `Const`. Common alternative ID-column names such as `tconst` and `imdb_id` are also accepted.

Only title IDs are imported. The CSV is transmitted to the Streamlit app server so the IDs can be parsed; the application code does not write the original CSV to disk or forward it to IMDb, Trakt or another third party. Only upload lists to an app instance you trust or control. Watched IDs marked manually during the current app session can be downloaded as a CSV and imported again later.

## How Discovery works

Discovery first applies all active filters, including watched-title exclusions. It then draws a bounded random candidate sample: at least 1,000 titles and at most 10,000, scaled to the requested batch size. Popularity and rating quartiles are calculated over this candidate sample, not the entire eligible database. A greedy selector then chooses titles that help fill underrepresented categories across four dimensions:

- IMDb vote-count quartile, from fewer votes to more votes.
- IMDb rating quartile, from lower to higher ratings.
- Release decade.
- IMDb genre tags. A title with multiple genres can help represent more than one genre.

The **Diversity strength** slider controls the trade-off. At 0, picks are random from the candidate sample. At 100, the selector prioritizes categories not yet well represented in the current batch. Intermediate values mix both approaches. Discovery is intentionally a varied sampler, not a way to find the globally highest-rated titles or guarantee coverage of every category in the full database. A new generation draws a fresh candidate sample.

The sort dropdown is applied after the batch is selected. It changes the order, not the selection criteria.

Country and language labels are not shown or used for Discovery. IMDb's `title.akas` file describes alternate title records; its region and language fields are not dependable labels for a title's production country or original language. The dataset updater therefore no longer downloads that large file.

## Refresh the IMDb dataset

The weekly GitHub Actions workflow runs `scripts/update_imdb.py`. Configure these repository secrets:

- `HF_TOKEN`: a Hugging Face token with permission to write to the dataset repository.
- `HF_REPO_ID`: the target dataset repository ID, in the format `<your-username>/<dataset-name>`.

The updater downloads IMDb's `title.basics` and `title.ratings` files with retries and timeouts, builds a temporary Parquet file, validates the schema and unique title IDs, and only then uploads it. A failed download or validation does not publish a partial dataset. The **Weekly IMDb Dataset Update** workflow can also be run manually from GitHub Actions.

## Notes

- `user_defaults.json` is stored on the app server. On a shared deployment, saved defaults are shared by visitors; they are not private per-user preferences.
- IMDb datasets are provided for personal and non-commercial use. Review IMDb's dataset terms before redistributing or using the data commercially.
