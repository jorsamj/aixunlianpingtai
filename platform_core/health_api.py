"""Read-only platform health endpoint; no business state or write access."""
from fastapi import APIRouter


def create_health_router(*, version, now_iso, base_dir, engines, ui):
    router = APIRouter()

    @router.get("/api/health")
    def health():
        return {
            "ok": True,
            "version": version,
            "time": now_iso(),
            "base_dir": str(base_dir),
            "engines": list(engines),
            "ui": ui,
        }

    return router
