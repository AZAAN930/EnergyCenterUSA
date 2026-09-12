"""Command-line entry point for the API process."""

import uvicorn


def main() -> None:
    """Run the FastAPI application with Uvicorn."""
    uvicorn.run("ecusa_lead_engine.api.app:app", host="0.0.0.0", port=8000)


if __name__ == "__main__":
    main()
