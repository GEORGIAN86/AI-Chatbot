# main.py
from pathlib import Path
from typing import Optional

from fastapi import FastAPI, APIRouter
from fastapi.middleware.cors import CORSMiddleware
from fastapi.staticfiles import StaticFiles
from pydantic import BaseModel
import subprocess
import sys
import os
sys.path.append(os.path.abspath(os.path.join(os.path.dirname(__file__), '..')))

from CodeQualityAgent.main import get_result

app = FastAPI()

# Allow dev origins (keep both localhost & 127.0.0.1 just in case)
app.add_middleware(
    CORSMiddleware,
    allow_origins=[
        "http://127.0.0.1:8000",
        "http://localhost:8000",
        "http://127.0.0.1:5500",
        "http://localhost:5500",
    ],
    allow_credentials=True,
    allow_methods=["*"],
    allow_headers=["*"],
)

api = APIRouter()

class SaveConfigReq(BaseModel):
    yaml_text: str
    rel_dir: Optional[str] = None
    filename: str = "config.yaml"

@api.get("/health")
def health():
    return {"ok": True}

@api.post("/save-config")
def save_config(req: SaveConfigReq):
    base = Path(r"C:\Atlan\AI\CodeQualityAgent")
    dest_dir = base / (req.rel_dir or "")
    dest_dir.mkdir(parents=True, exist_ok=True)
    dest = dest_dir / req.filename
    dest.write_text(req.yaml_text, encoding="utf-8")
    
    result = get_result()
    return result

# Mount API under /api to avoid conflicts with static files
app.include_router(api, prefix="/api")

# Serve your frontend (index.html, script.js, etc.) from current folder
app.mount("/", StaticFiles(directory=".", html=True), name="static")

# Optional: enable `python main.py` for quick runs
if __name__ == "__main__":
    import uvicorn
    uvicorn.run("main:app", host="127.0.0.1", port=8000, reload=True)
