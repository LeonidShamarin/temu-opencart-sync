"""Vercel entry point: runs the simulation live in two variants and compares them.

No keys and no real marketplace: Temu, OpenCart and SAP are the same mocks the tests use.
Inputs come from a small fixed set and results are cached, so the load is bounded.
"""

from functools import lru_cache
from pathlib import Path

from fastapi import FastAPI, Query
from fastapi.responses import FileResponse

from simulate import run
from sync import TECH_CUSTOMER

DAYS = 7
PAGE = Path(__file__).resolve().parent / "web" / "demo.html"
app = FastAPI(title="Temu sync demo", docs_url=None, redoc_url=None, openapi_url=None)


@lru_cache(maxsize=128)
def simulate_week(seed: int, naive: bool, safety: int) -> dict:
    by_day: list[int] = []
    summaries: list[dict] = []

    def on_day(day: int, oversold: int, shop) -> None:
        by_day.append(oversold)
        if day == DAYS:
            for o in shop.orders.values():
                if o.customer == TECH_CUSTOMER:
                    summaries.append(dict(o.lines))

    options = {"hold": False, "mode": "full"} if naive else {"mode": "diff", "safety": safety}
    r = run(seed=seed, days=DAYS, on_day=on_day, **options)
    return {"sold": r["temu_units_sold"], "oversold": r["oversold_units"], "mismatch": r["accounting_mismatch_units"],
            "summary_orders": r["summary_orders"], "crashes": r["crashes_recovered"],
            "oversold_by_day": by_day, "last_summary": summaries[-1] if summaries else {}}


@app.get("/")
def page() -> FileResponse:
    return FileResponse(PAGE, media_type="text/html")


@app.get("/health")
def health() -> dict:
    return {"status": "ok"}


@app.get("/api/run")
def compare(seed: int = Query(1, ge=1, le=20), safety: int = Query(0, ge=0, le=2)) -> dict:
    return {"days": DAYS, "naive": simulate_week(seed, True, 0), "sync": simulate_week(seed, False, safety)}
