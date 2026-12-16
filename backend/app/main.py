from pathlib import Path

from fastapi import APIRouter, FastAPI
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import FileResponse, HTMLResponse
from fastapi.staticfiles import StaticFiles

from backend.app.api import (
    admin,
    approvals,
    chat,
    library,
    recheck,
    console,
    compatibility,
    context,
    control,
    documents,
    evidence,
    evals,
    goals,
    health,
    knowledge_bases,
    models,
    notebooks,
    os,
    pair_lab,
    rag_debug,
    records,
    runs,
    skill_executions,
    skills,
    tools,
    trust,
    verifications,
    world,
    workbench,
)
from backend.app.core.config import settings


def _include_phase1(app: FastAPI) -> None:
    """Reuse the production handlers without enabling later connector or admin actions."""
    for module in (os, goals, records, evidence, rag_debug):
        app.include_router(module.router)
    selected = {
        health: (health.health, health.live),
        knowledge_bases: (knowledge_bases.create_knowledge_base, knowledge_bases.list_knowledge_bases,
                          knowledge_bases.list_knowledge_base_documents),
        documents: (documents.upload_document, documents.get_document, documents.get_document_chunks),
        runs: (runs.get_run, runs.get_run_records, runs.get_run_trace, runs.get_run_checkpoints),
        models: (models.list_model_providers, models.model_health_check),
        tools: (tools.list_tools, tools.invoke_tool, tools.get_tool_invocation_audit),
        context: (context.get_context_packet, context.list_context_packets_for_run, context.get_context_packet_by_id),
        world: (world.list_world_entities, world.list_world_relations, world.get_world_snapshot,
                world.get_run_world_graph, world.get_goal_world_graph),
        compatibility: (compatibility.list_compatibility_adapters,),
        evals: (evals.list_eval_cases, evals.get_eval_case, evals.list_eval_runs),
    }
    for module, endpoints in selected.items():
        app.include_router(APIRouter(routes=[r for r in module.router.routes if r.endpoint in endpoints]))


def create_app() -> FastAPI:
    console_dir = Path(__file__).parent / "static" / "console"
    console_assets_dir = console_dir / "assets"
    app = FastAPI(
        title="Wenda OS Kernel MVP",
        description=(
            "闻达提供本机文档对读、逐行引用、纠错复验和独立的模型实验。"
            "知识工作区里的资料不会自动用于模型实验。运行和导出需分别确认。"
        ),
        version=settings.version,
        docs_url="/api/docs",
        redoc_url="/api/redoc",
        openapi_url="/api/openapi.json",
    )
    if settings.phase1:
        _include_phase1(app)
        return app
    app.add_middleware(
        CORSMiddleware,
        allow_origins=["*"],
        allow_credentials=True,
        allow_methods=["*"],
        allow_headers=["*"],
    )
    if console_assets_dir.exists():
        app.mount(
            "/console/assets",
            StaticFiles(directory=str(console_assets_dir)),
            name="console-assets",
        )

    @app.get("/console", include_in_schema=False)
    @app.get("/console/", include_in_schema=False)
    async def console_index():
        # Fragments select existing lab views and never reach FastAPI.
        shell = (console_dir / "index.html").read_text(encoding="utf-8")
        return HTMLResponse(shell.replace("<head>", "<head><script>if(!location.hash && !location.search)"
                                          "location.replace('/console/knowledge')</script>", 1))

    @app.get("/console/chat", include_in_schema=False)
    async def local_chat():
        return FileResponse(console_dir / "chat.html")

    @app.get("/console/recheck", include_in_schema=False)
    async def recheck_workspace():
        return FileResponse(console_dir / "recheck.html")

    @app.get("/console/knowledge", include_in_schema=False)
    async def knowledge_workspace():
        return FileResponse(console_dir / "knowledge.html")

    @app.get("/console/lab", include_in_schema=False)
    @app.get("/console/pairs", include_in_schema=False)
    async def pair_workspace():
        return FileResponse(console_dir / "index.html")

    @app.get("/console/system", include_in_schema=False)
    async def system_console():
        return FileResponse(console_dir / "system.html")

    app.include_router(health.router)
    app.include_router(admin.router)
    app.include_router(os.router)
    app.include_router(approvals.router)
    app.include_router(control.router)
    app.include_router(goals.router)
    app.include_router(runs.router)
    app.include_router(skill_executions.router)
    app.include_router(skills.router)
    app.include_router(records.router)
    app.include_router(knowledge_bases.router)
    app.include_router(documents.router)
    app.include_router(evidence.router)
    app.include_router(rag_debug.router)
    app.include_router(models.router)
    app.include_router(chat.router)
    app.include_router(library.router)
    app.include_router(recheck.router)
    app.include_router(notebooks.router)
    app.include_router(verifications.router)
    app.add_middleware(verifications.BrowserBoundary)
    app.include_router(tools.router)
    app.include_router(trust.router)
    app.include_router(world.router)
    app.include_router(context.router)
    app.include_router(console.router)
    app.include_router(pair_lab.router)
    app.include_router(workbench.router)
    app.include_router(compatibility.router)
    app.include_router(evals.router)
    return app


app = create_app()
