
import os
import json
import yaml
import time
from typing import Dict, List, Any, Union, Optional
from pathlib import Path
from langchain_core.messages import HumanMessage, AIMessage
from langgraph.graph import StateGraph, END
from langgraph.prebuilt import ToolNode
from langchain_openai import ChatOpenAI
import requests
from datetime import datetime, timedelta


from Structures.Structures import CompanyPolicy, RepoInfo, CommitInfo, Issue, AgentState
from utils.utils import debug_print , log_llm , sample_repo_files
from config import load_config 

from Llm.llm import call_hf_llm

config = load_config()

import re
import hashlib

# -----------------------------
# Helpers: light static analysis
# -----------------------------

SUSPICIOUS_SECRET_PATTERNS = [
    re.compile(r'(?i)(api[_-]?key|secret|token|passwd|password|aws[_-]?access[_-]?key|aws[_-]?secret) *[:=] *[\'"][A-Za-z0-9/\+=._-]{8,}[\'"]'),
    re.compile(r'(?i)(BEGIN [A-Z ]*PRIVATE KEY)'),
]
SUSPICIOUS_SECURITY_PATTERNS = [
    re.compile(r'\beval\s*\('),
    re.compile(r'\bexec\s*\('),
    re.compile(r'\bsubprocess\.\w+\s*\(.*shell\s*=\s*True'),
    re.compile(r'\brequests\.\w+\s*\(.*verify\s*=\s*False'),
    re.compile(r'\bcurl\b.*-k\b'),
    re.compile(r'(?i)\bSELECT\b.*\bFROM\b.*[fF]\s*["\'].*\{.*\}.*["\']'),  # f-string SQL
]
PERF_PATTERNS = [
    re.compile(r'for .*:\s*[\r\n]+(\s*for )'),  # nested loops (py)
    re.compile(r'for\s*\(.*\)\s*{\s*for\s*\(', re.S),  # nested loops (C/JS)
    re.compile(r'\.sort\(\)\.map\('),  # chained heavy ops example
]
DOC_STRING_PY = re.compile(r'^\s*"""[\s\S]*?"""', re.M)
FUNCTION_PY = re.compile(r'^\s*def\s+([A-Za-z_]\w*)\s*\(', re.M)
CLASS_PY = re.compile(r'^\s*class\s+([A-Za-z_]\w*)\s*\(', re.M)
JS_FUNCTION = re.compile(r'function\s+([A-Za-z_]\w*)\s*\(|([A-Za-z_]\w*)\s*=\s*\([^)]*\)\s*=>')
JSDOC = re.compile(r'/\*\*[\s\S]*?\*/\s*\n\s*(?:export\s+)?(?:async\s+)?(?:function|const|let|var|class)\s+[A-Za-z_]\w*')

def _infer_lang(path: str) -> str:
    ext = (path or '').split('.')[-1].lower()
    return {
        'py': 'python', 'js': 'javascript', 'ts': 'typescript', 'java': 'java',
        'cpp': 'cpp', 'cc': 'cpp', 'cxx': 'cpp', 'c': 'c', 'go': 'go',
        'rb': 'ruby', 'php': 'php', 'rs': 'rust', 'kt': 'kotlin'
    }.get(ext, 'text')

def _estimate_cyclomatic_complexity(content: str, lang: str) -> int:
    # ultra-light approximation
    keywords = [
        r'\bif\b', r'\belif\b', r'\belse if\b', r'\bfor\b', r'\bwhile\b',
        r'\bcase\b', r'\bcatch\b', r'\b&&\b', r'\b\|\|\b', r'\b\?\b', r'\bexcept\b'
    ]
    score = 1
    for kw in keywords:
        score += len(re.findall(kw, content))
    return score

def _detect_duplicates(content: str) -> Optional[Dict[str, Any]]:
    # normalize lines, hash 5-line windows; flag repeated windows
    lines = [ln.rstrip() for ln in content.splitlines()]
    norm = [re.sub(r'\s+', ' ', ln).strip() for ln in lines if ln.strip()]
    if len(norm) < 10:
        return None
    window = 5
    hashes = {}
    dups = []
    for i in range(len(norm) - window + 1):
        chunk = '\n'.join(norm[i:i+window])
        h = hashlib.sha1(chunk.encode()).hexdigest()[:12]
        if h in hashes:
            dups.append((hashes[h], i))
        else:
            hashes[h] = i
    if dups:
        return {"pairs": dups[:10], "count": len(dups)}
    return None

def _static_scan_file(path: str, content: str, repo_name: str) -> List[Dict[str, str]]:
    issues = []
    lang = _infer_lang(path)
    text = content or ""

    # Security: secrets + risky APIs
    for pat in SUSPICIOUS_SECRET_PATTERNS:
        if pat.search(text):
            issues.append({
                "file_path": path,
                "description": "Possible hardcoded secret detected",
                "severity": "high",
                "type": "Security vulnerabilities"
            })
            break
    for pat in SUSPICIOUS_SECURITY_PATTERNS:
        if pat.search(text):
            issues.append({
                "file_path": path,
                "description": "Potential insecure API usage (eval/exec/shell=True/verify=False/SQL via f-string).",
                "severity": "high",
                "type": "Security vulnerabilities"
            })
            break

    # Performance: naive nested loops heuristic / suspicious chains
    for pat in PERF_PATTERNS:
        if pat.search(text):
            issues.append({
                "file_path": path,
                "description": "Potential performance hotspot (nested loops / heavy chained operations).",
                "severity": "medium",
                "type": "Performance bottlenecks"
            })
            break

    # Code duplication (within file)
    dup = _detect_duplicates(text)
    if dup:
        issues.append({
            "file_path": path,
            "description": f"Repeated code blocks detected (≈{dup['count']} duplicate windows). Consider extracting functions.",
            "severity": "low",
            "type": "Code duplication"
        })

    # Complexity
    cx = _estimate_cyclomatic_complexity(text, lang)
    if cx >= 25:
        sev = "high"
    elif cx >= 12:
        sev = "medium"
    else:
        sev = None
    if sev:
        issues.append({
            "file_path": path,
            "description": f"High estimated cyclomatic complexity (≈{cx}). Refactor into smaller units.",
            "severity": sev,
            "type": "Complexity issues"
        })

    # Testing gaps (heuristic): non-test file under src/app/pkg with functions/classes but not under tests
    p_lower = (path or "").lower()
    looks_like_source = any(x in p_lower for x in ["src/", "app/", "pkg/", "lib/", "server/", "services/", "controllers/"])
    is_test_file = any(x in p_lower for x in ["test/", "tests/", "/__tests__/", ".spec.", ".test."])
    has_units = (FUNCTION_PY.search(text) or CLASS_PY.search(text) or JS_FUNCTION.search(text))
    if looks_like_source and not is_test_file and has_units:
        issues.append({
            "file_path": path,
            "description": "Likely missing direct unit tests (source file with functions/classes has no nearby tests).",
            "severity": "medium",
            "type": "Testing gaps"
        })

    # Documentation issues (per-lang)
    if lang == "python":
        if not DOC_STRING_PY.search(text.splitlines()[0] if text else ""):
            # also check functions without docstrings (simple)
            fn_defs = FUNCTION_PY.findall(text)
            if fn_defs:
                issues.append({
                    "file_path": path,
                    "description": "Missing module/function docstrings.",
                    "severity": "low",
                    "type": "Documentation issues"
                })
    elif lang in ("javascript", "typescript"):
        if JS_FUNCTION.search(text) and not JSDOC.search(text):
            issues.append({
                "file_path": path,
                "description": "Missing JSDoc for exported functions/classes.",
                "severity": "low",
                "type": "Documentation issues"
            })

    return issues

def _to_issue_obj(file_path: str, description: str, severity: str, kind: str) -> Dict[str, str]:
    return {
        "file_path": file_path,
        "description": description,
        "severity": severity,
        "type": kind
    }

def _parse_llm_blocks(issues_text: str) -> (List[Dict[str, str]], bool, str):
    issues = []
    continue_analysis = False
    continue_reason = "No specific reason provided"

    if "NO_ISSUES_FOUND" in issues_text:
        return issues, continue_analysis, continue_reason

    # Robust block parsing
    for block in issues_text.split("ISSUE_START"):
        if "ISSUE_END" not in block:
            continue
        issue_content = block.split("ISSUE_END")[0].strip()
        file_line = re.search(r'^FILE:\s*(.+)$', issue_content, re.M)
        type_line = re.search(r'^ISSUE_TYPE:\s*(.+)$', issue_content, re.M)
        desc_line = re.search(r'^DESCRIPTION:\s*(.+)$', issue_content, re.M)
        sev_line  = re.search(r'^SEVERITY:\s*(.+)$', issue_content, re.M)
        if file_line and desc_line and sev_line:
            file_path = file_line.group(1).strip()
            description = desc_line.group(1).strip()
            sev_text = sev_line.group(1).strip().lower()
            severity = "high" if "high" in sev_text else "medium" if "medium" in sev_text else "low"
            kind = (type_line.group(1).strip() if type_line else "Uncategorized")
            issues.append(_to_issue_obj(file_path, description, severity, kind))

    # CONTINUE_ANALYSIS
    m = re.search(r'CONTINUE_ANALYSIS:\s*([^\r\n]+)', issues_text)
    if m and "yes" in m.group(1).strip().lower():
        continue_analysis = True
        r = re.search(r'REASON:\s*([^\r\n]+)', issues_text)
        if r:
            continue_reason = r.group(1).strip()

    return issues, continue_analysis, continue_reason

def _dedupe_issues(issues: List[Dict[str, str]]) -> List[Dict[str, str]]:
    seen = set()
    out = []
    for it in issues:
        key = (it.get("file_path",""), it.get("type",""), re.sub(r'\s+', ' ', it.get("description","")).strip().lower())
        if key not in seen:
            seen.add(key)
            out.append(it)
    return out

# -----------------------------------------
# Drop-in replacement for code_review_agent
# -----------------------------------------

def code_review_agent(state: AgentState) -> Dict[str, Union[str, List[Any]]]:
    """
    Agent that analyzes all repositories for policy violations.
    Now performs per-file static scans for:
      - Security vulnerabilities
      - Performance bottlenecks
      - Code duplication
      - Complexity issues
      - Testing gaps
      - Documentation issues
    and merges them with the LLM analysis using your policies.
    """
    repositories = state["repositories"]
    company_policy = state["company_policy"]
    messages = state.get("messages", [])

    GIT_ORG = config["git"]["org"]

    for i, repo in enumerate(repositories):
        repo_name = repo["name"]
        debug_print(f"Analyzing repository: {repo_name} ({i+1}/{len(repositories)})")

        # Get sample files (should include path + content/snippet)
        files_to_analyze = sample_repo_files(GIT_ORG, repo_name)

        if not files_to_analyze:
            debug_print(f"No suitable files found in repository {repo_name}")
            repositories[i]["issues"] = []
            repositories[i]["last_checked"] = datetime.now().isoformat()
            continue

        # Normalize files list: [{'path': str, 'content': str}] best-effort
        norm_files = []
        for f in files_to_analyze:
            if isinstance(f, dict):
                p = f.get("path") or f.get("file") or f.get("name") or f.get("url") or ""
                c = f.get("content") or f.get("snippet") or f.get("text") or ""
            elif isinstance(f, (str, Path)):
                p, c = str(f), ""
            else:
                p, c = "", ""
            norm_files.append({"path": p, "content": c})

        # 1) Static scan per file
        static_issues = []
        for f in norm_files:
            static_issues.extend(_static_scan_file(f["path"], f["content"], repo_name))

        # 2) LLM pass, with explicit, structured prompt that enforces the 6 concern types
        files_preview = [
            {
                "path": f["path"],
                "lang": _infer_lang(f["path"]),
                "content_sample": (f["content"][:4000] + "...") if f["content"] and len(f["content"]) > 4000 else f["content"]
            }
            for f in norm_files
        ]

        policy_slice = {
            "style_guidelines": company_policy["style_guidelines"][:1200],
            "security_requirements": company_policy["security_requirements"][:1200],
            "coding_standards": company_policy["coding_standards"][:1200],
        }

        prompt = f"""
                    You are a senior code review agent. Analyze EACH file independently for the following concerns:
                    1) Security vulnerabilities
                    2) Performance bottlenecks
                    3) Code duplication
                    4) Complexity issues
                    5) Testing gaps
                    6) Documentation issues

                    Context:
                    - Organization: {GIT_ORG}
                    - Repository: {repo_name}
                    - Policies (summarized): {json.dumps(policy_slice)}
                    - Files (path, lang, content samples): {json.dumps(files_preview)[:12000]}

                    Rules:
                    - Only report concrete, file-specific issues with evidence from the provided content.
                    - Use the EXACT structured format below for every issue:

                    ISSUE_START
                    FILE: <relative/path>
                    ISSUE_TYPE: <Security vulnerabilities|Performance bottlenecks|Code duplication|Complexity issues|Testing gaps|Documentation issues>
                    DESCRIPTION: <one-sentence description with minimal inline `code` or snippet reference>
                    SEVERITY: <high|medium|low>
                    Produce a detailed report about the codebase.
                    Explain why something is an issue.
                    Suggest how to fix it.
                    Prioritize issues based on severity and impact.

                    ISSUE_END

                    After all issues, add:
                    CONTINUE_ANALYSIS: YES|NO
                    REASON: <short why additional passes may find more issues, or 'No further signals'>

                    If a file has no issues, do not fabricate — simply skip it.
                    If the entire repository has no issues, respond with NO_ISSUES_FOUND.
                    """

        repo_messages = [{"role": "user", "content": prompt}]
        log_llm(f"CODE_REVIEW_AGENT_{repo_name}", True, prompt)

        start_time = time.time()
        response_text = call_hf_llm(repo_messages)
        # response_text = "yoooooo"
        elapsed_time = time.time() - start_time
        log_llm(f"CODE_REVIEW_AGENT_{repo_name}", False, response_text, elapsed_time)
        print(80*"*")

        llm_issues, continue_analysis, continue_reason = _parse_llm_blocks(response_text or "")

        # Merge & dedupe (static + LLM)
        merged = _dedupe_issues(static_issues + llm_issues)

        # print(f"Found {len(merged)} issues in repository {repo_name}")
        repositories[i]["issues"] = merged
        repositories[i]["last_checked"] = datetime.now().isoformat()
        repositories[i]["files_to_analyze"] = files_to_analyze

    next_state = "rag_agent" 

    return {
        "next": next_state,
        "repositories": repositories,
        "code_review": response_text
    }


