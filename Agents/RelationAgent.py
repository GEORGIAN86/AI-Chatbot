import json
from typing import Dict, List, Any, Union
from datetime import datetime

from Structures.Structures import AgentState
from utils.utils import debug_print, log_llm, sample_repo_files
from config import load_config
from Llm.llm import call_hf_llm

config = load_config()


def _build_relation_prompt(repo_name: str, files_to_analyze: List[Any]) -> str:
    files_preview = files_to_analyze
    now = datetime.utcnow().isoformat() + "Z"
    return f"""
You are a senior code analysis agent. Infer relationships between parts of a codebase and produce a precise, programmatically consumable relations report.

Context:
- Time: {now}
- Repository: {repo_name}
- Input files (paths and brief snippets if present): {json.dumps(files_preview)[:8000]}

Goals:
1) Identify dependencies between files/classes/functions (imports, calls, inheritance, shared state reads/writes).
2) Describe module-level relationships and data/control flow.
3) Flag circular dependencies and tight coupling hotspots.
4) Output strict JSON with a nodes/edges graph and concise findings. Do not include UML or any diagram markup.

Constraints:
- If uncertain, set relation to "unknown" and include minimal evidence.
- Prefer file-level nodes; add class/function nodes only when strongly indicated.
- Keep "analyzed_files" to the exact subset inspected.

"""

def _parse_json_safely(text: str) -> Dict[str, Any]:
    text = text.strip()
    if text.startswith("```"):
        text = text.strip("`")
        if text.lower().startswith("json"):
            text = text[4:].lstrip()
    start = text.find("{")
    end = text.rfind("}")
    candidate = text[start:end+1] if start != -1 and end != -1 and end > start else text
    try:
        return json.loads(candidate)
    except Exception:
        return {}

def relation_agent(state: AgentState) -> Dict[str, Union[str, List[Any], Dict[str, Any]]]:
    repositories: List[Dict[str, Any]] = state.get("repositories", []) or []
    git_org = config["git"]["org"]

    if not repositories:
        return {"next": "developer_agent", "relation": {"error": "no_repositories"}}
    
    repo = repositories[0]
    repo_name = repo.get("name", "unknown-repo")
    files_to_analyze = sample_repo_files(git_org, repo_name)
    prompt = _build_relation_prompt(repo_name, files_to_analyze)
    messages = [{"role": "user", "content": prompt}]
    raw = call_hf_llm(messages)
    data = _parse_json_safely(raw if isinstance(raw, str) else str(raw))

    if not isinstance(data, dict) or "graph" not in data:
        data = {
            "repo": repo_name,
            "analyzed_files": [x if isinstance(x, str) else x.get("path", "") for x in files_to_analyze[:50]],
            "summary": "Relations could not be fully inferred. Returning a placeholder graph from sampled files.",
            "findings": {"dependencies": [], "hotspots": [], "cycles": []},
            "graph": {
                "nodes": [{"id": f if isinstance(f, str) else f.get("path", ""), "kind": "file"} for f in files_to_analyze[:50]],
                "edges": []
            },
            "raw": raw if isinstance(raw, str) else str(raw)
        }

    relation_payload = {
        "repo": data.get("repo", repo_name),
        "analyzed_files": data.get("analyzed_files", []),
        "summary": data.get("summary", ""),
        "findings": data.get("findings", {"dependencies": [], "hotspots": [], "cycles": []}),
        "graph": data.get("graph", {"nodes": [], "edges": []}),
    }
    relation_payload["raw"] = data if data else raw
    
    
    print("OUTPUT OF RELATION_AGENT", relation_payload)
    print(80*"*")
    print()

    return {"next": "code_review_agent", "relation": relation_payload}
