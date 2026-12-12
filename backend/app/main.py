from contextlib import asynccontextmanager
import logging

from apscheduler.schedulers.asyncio import AsyncIOScheduler
from fastapi import FastAPI
from fastapi.middleware.cors import CORSMiddleware

from backend.app.agent.graph import close_agent_graph, init_agent_graph
from backend.app.api import (
    auth,
    c_client,
    chat,
    integrations,
    operations,
    org_admin,
    store_map,
    sys_monitor,
)
from backend.app.db.seed import init_db_and_seed
from backend.app.db.session import close_rw_engine
from backend.app.services.cache_service import close_redis_client, refresh_all_preaggregated_caches

logger = logging.getLogger("catering_ops.backend")


@asynccontextmanager
async def lifespan(app: FastAPI):
    """Initialize DB schema/seed, Redis pre-aggregation scheduler, and LangGraph AsyncRedisSaver."""
    scheduler = AsyncIOScheduler()
    try:
        await init_db_and_seed()
        await refresh_all_preaggregated_caches()
    except Exception as exc:
        logger.warning("Startup DB/Cache warm-up skipped or deferred: %s", exc)

    try:
        await init_agent_graph()
    except Exception as exc:
        logger.warning("Startup AsyncRedisSaver checkpointer deferred: %s", exc)

    scheduler.add_job(
        refresh_all_preaggregated_caches,
        trigger="interval",
        minutes=5,
        id="preaggregate_store_metrics",
        replace_existing=True,
    )
    scheduler.start()
    try:
        yield
    finally:
        scheduler.shutdown(wait=False)
        await close_agent_graph()
        await close_redis_client()
        await close_rw_engine()


def create_app() -> FastAPI:
    app = FastAPI(
        title="餐饮智脑 AI — 连锁餐饮门店运营智能系统",
        version="1.0.0",
        lifespan=lifespan,
    )
    app.add_middleware(
        CORSMiddleware,
        allow_origins=["*"],
        allow_credentials=True,
        allow_methods=["*"],
        allow_headers=["*"],
    )

    @app.get("/health", tags=["health"])
    async def health():
        return {"status": "ok", "service": "catering-ops-backend"}

    app.include_router(auth.router)
    app.include_router(chat.router)
    app.include_router(operations.router)
    app.include_router(c_client.router)
    app.include_router(integrations.router)
    app.include_router(org_admin.router)
    app.include_router(sys_monitor.router)
    app.include_router(store_map.router)
    return app


app = create_app()
