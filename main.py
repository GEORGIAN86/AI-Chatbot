import os
import requests
from typing import List, Dict, Any

from langgraph.graph import StateGraph, END
from langchain_openai import ChatOpenAI

from Structures.Structures import AgentState
from utils.utils import debug_print, load_company_policy
from Agents.RagAgent import rag_agent
from Agents.CodeReviewAgent import code_review_agent
from Agents.RelationAgent import relation_agent
from config import load_config


def get_git_headers(token: str):
    return {
        "Authorization": f"token {token}",
        "Accept": "application/json"
    }


def build_workflow():
    workflow = StateGraph(AgentState)
    
    workflow.add_node("relation_agent", relation_agent)
    workflow.add_node("code_review_agent", code_review_agent)
    workflow.add_node("rag_agent", rag_agent)
    
    workflow.add_edge("relation_agent","code_review_agent")
    workflow.add_edge("code_review_agent", "rag_agent")
    workflow.add_edge("rag_agent", END)
    
    workflow.set_entry_point("relation_agent")
    return workflow


def get_organization_repos(org_name: str, token: str, api_base: str) -> List[Dict[str, Any]]:
    repos_info = []
    page = 1
    api_base = api_base or "https://api.github.com"
    url_template = f"{api_base}/orgs/{org_name}/repos?page={{page}}&per_page=100"

    while True:
        url = url_template.format(page=page)
        response = requests.get(url, headers=get_git_headers(token))
        if response.status_code != 200:
            print(f"Error fetching repositories: {response.status_code}")
            print(response.text)
            break
        page_repos = response.json()
        if not page_repos:
            break
        for repo in page_repos:
            repos_info.append({
                "name": repo["name"],
                "description": repo.get("description", ""),
                "url": repo.get("html_url", ""),
                "last_checked": None,
                "issues": []
            })
        page += 1
    return repos_info


def run_workflow(config: dict):
    company_policy = load_company_policy()

    git_token = config["git"].get("api_token", "")
    git_org = config["git"]["org"]
    git_api_base = config["git"]["api_base_url"]

    if not git_token:
        raise ValueError("API token required for GitHub access")

    repositories = get_organization_repos(git_org, git_token, git_api_base)

    initial_state = {
        "company_policy": company_policy,
        "repositories": repositories,
        "selected_repo": None,
        "selected_issues": [],
        "commit_info": None,
        "fixed_files": [],
        "messages": [],
        "final_commit_message": "",
        "continue_analysis": {},
        "analysis_iterations": {}
    }

    workflow = build_workflow()
    app = workflow.compile()
    return app.invoke(initial_state)


def get_result():
    config = load_config()
    return run_workflow(config)


# Only run workflow automatically if this file is executed directly
if __name__ == "__main__":
    result = get_result()
    print(result)
