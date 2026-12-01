"""API package router initialization."""
# Marks `app.api` as an importable Python package so FastAPI in `app.main` can mount each
# domain router module (auth, datasets, records, analysis, recommendations, scenarios, audit, student)
# independently while keeping package-level imports lightweight and free of circular dependencies.
