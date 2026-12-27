import json
from functools import lru_cache

from fastapi import Depends, FastAPI, HTTPException
from fastapi.exceptions import RequestValidationError
from fastapi.responses import FileResponse, JSONResponse
from fastapi.staticfiles import StaticFiles

from .config import ROOT, Settings
from .models import CheckRequest, Report
from .pipeline import run_check

app = FastAPI(title="RAG Citation Checker", version="0.1.0")
UI = ROOT / "frontend"


@lru_cache
def settings():
    return Settings()


@app.exception_handler(RequestValidationError)
async def invalid_request(request, exc):
    # 不在错误响应中回显原文和请求体
    return JSONResponse(
        status_code=422,
        content={"detail": [{"loc": e["loc"], "msg": e["msg"]} for e in exc.errors()]},
    )


@app.get("/health")
def health(cfg: Settings = Depends(settings)):  # noqa: B008
    return {
        "status": "ok",
        "mode": cfg.judge_mode,
        "external_llm": cfg.judge_mode in {"llm", "hybrid"},
    }


@app.post("/api/check", response_model=Report)
def check(data: CheckRequest, cfg: Settings = Depends(settings)):  # noqa: B008
    try:
        return run_check(data, cfg)
    except ValueError as exc:
        raise HTTPException(status_code=422, detail=str(exc)) from exc


@app.get("/api/examples")
def examples():
    def read(name):
        return json.loads((ROOT / "examples" / name).read_text(encoding="utf-8"))

    return [{"name": "综合示例", "input": read("mixed.json")}] + [
        {"name": row["name"], "input": row["input"]} for row in read("cases.json")
    ]


@app.get("/", include_in_schema=False)
def index():
    return FileResponse(UI / "index.html")


@app.get("/vue.js", include_in_schema=False)
def vue():
    path = UI / "node_modules/vue/dist/vue.global.prod.js"
    if not path.is_file():
        raise HTTPException(503, "请在 frontend 目录运行 npm ci")
    return FileResponse(path, media_type="application/javascript")


app.mount("/static", StaticFiles(directory=UI / "static"), name="static")
