import os
import requests
from datetime import datetime, timedelta
from typing import Optional , List , Dict , Any
from config import load_config
import json
from Structures.Structures import CompanyPolicy

config = load_config()

GIT_API_TOKEN = config["git"].get("api_token", "")

def load_company_policy(policy_file_path: str = "company_policy.json") -> CompanyPolicy:
    """Load company policies from a local JSON file"""
    try:
        with open(policy_file_path, 'r') as f:
            policy = json.load(f)
        return policy
    except FileNotFoundError:
        print(f"Policy file {policy_file_path} not found. Using default policies.")
        return {
            "style_guidelines": "Use 4 spaces for indentation. Maximum line length is 100 characters. Follow PEP 8 for Python code.",
            "security_requirements": "No hardcoded credentials. Use environment variables for secrets. Validate all user inputs.",
            "coding_standards": "Write unit tests for all functions. Use type hints in Python. Document public APIs."
        }

def debug_print(message, data=None, important=False, always_print=False):
    """Print debug information when DEBUG_MODE is enabled or always_print is True"""
    # if not DEBUG_MODE and not important and not always_print:
    #     return
        
    # Print with timestamp
    timestamp = datetime.now().strftime("%H:%M:%S.%f")[:-3]
    
    # Format based on importance
    if important:
        print(f"\n{'='*80}\n[{timestamp}] {message}\n{'='*80}")
    else:
        print(f"\n[{timestamp}] {message}")
        
    # Print optional data with indentation
    if data is not None:
        if isinstance(data, str):
            for line in data.split('\n'):
                print(f"    {line}")
        else:
            try:
                # Try to pretty print
                import json
                formatted = json.dumps(data, indent=4)
                for line in formatted.split('\n'):
                    print(f"    {line}")
            except:
                print(f"    {data}")
                         
def log_llm(agent_name, is_input, content, elapsed_time=None):
    """Log LLM input/output, always printing regardless of debug mode"""
    timestamp = datetime.now().strftime("%H:%M:%S.%f")[:-3]
    
    if is_input:
        header = f"🔄 LLM INPUT FROM {agent_name}"
        print(f"\n{'='*80}\n[{timestamp}] {header}\n{'='*80}")
        # Print just the first 1000 chars of the input for readability
        print(content[:1000] + "..." if len(content) > 100000000000 else content)
    else:
        time_info = f" (took {elapsed_time:.2f}s)" if elapsed_time is not None else ""
        header = f"🔄 LLM OUTPUT FROM {agent_name}{time_info}"
        print(f"\n{'='*80}\n[{timestamp}] {header}\n{'='*80}")
        # Print just the first 1000 chars of the output for readability
        print(content[:1000] + "..." if len(content) > 100000000000 else content)

def get_git_headers():
    """Get headers for Git API requests"""
    return {
        "Authorization": f"token {GIT_API_TOKEN}",
        "Accept": "application/json"
    }
    
def get_repo_content(org_name: str, repo_name: str, path: str = "") -> List[Dict[str, Any]]:
    """Get all files in a repository (recursively fetches directories)"""
    api_base =  "https://api.github.com"
    url = f"{api_base}/repos/{org_name}/{repo_name}/contents/{path}"
    response = requests.get(url, headers=get_git_headers())

    if response.status_code != 200:
        print(f"Error fetching repo content: {response.status_code}")
        print(response.text)
        return []

    items = response.json()
    all_files = []

    for item in items:
        if item["type"] == "file":
            all_files.append(item)  # Add file metadata
        elif item["type"] == "dir":
            # Recursively fetch directory contents
            sub_items = get_repo_content(org_name, repo_name, item["path"])
            all_files.extend(sub_items)

    return all_files

def get_file_content(file_url: str) -> Optional[str]:
    """Get content of a file from its URL"""
    try:
        response = requests.get(file_url, headers=get_git_headers())
        
        if response.status_code != 200:
            print(f"Error fetching file content: {response.status_code}")
            # Return empty string for 404 (file not found/empty) to avoid None errors
            if response.status_code == 404:
                print(f"File not found or empty (404). Returning empty string.")
                return ""
            return None
        
        return response.text
    except requests.exceptions.ConnectionError as e:
        print(f"Connection error while fetching file content: {e}")
        print(f"Site might be unreachable. Returning empty string.")
        return ""
    except Exception as e:
        print(f"Unexpected error while fetching file content: {e}")
        return None

def sample_repo_files(org_name: str, repo_name: str, max_files: int = 10) -> List[Dict[str, str]]:
    """Get a sample of files from a repository for analysis"""
    files_to_analyze = []
    
    # Get repository contents
    contents = get_repo_content(org_name, repo_name)
    
    # Process files and directories
    for item in contents:
        if len(files_to_analyze) >= max_files:
            break
            
        # Skip directories for now
        if item["type"] == "file":
            # Skip non-code files
            file_ext = os.path.splitext(item["name"])[1].lower()
            if file_ext not in ['.py', '.js', '.ts', '.jsx', '.tsx', '.java', '.c', '.cpp', '.cs', '.go', '.rb', '.php']:
                continue
                
            # Get file content
            content = get_file_content(item["download_url"])
            if content:
                files_to_analyze.append({item["path"]: content})
                
    # print(files_to_analyze)
    
    return files_to_analyze

# Helper function to create web URLs for repositories
def get_repo_web_url(org_name: str, repo_name: str) -> str:
    """Get the web URL for a repository"""

    return f"https://github.com/{org_name}/{repo_name}"
