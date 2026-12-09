from __future__ import annotations

from fastapi import FastAPI

from app.api.router import router as grades_router

app = FastAPI(
    title="Grading Service API",
    version="0.1.0",
    description="Service de gestion des notes, barèmes, réclamations et relevés (CampusConnect).",
)

app.include_router(grades_router)


@app.get("/health")
def healthcheck() -> dict[str, str]:
    return {"status": "ok"}