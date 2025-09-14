import os
from typing import Dict, List, Any, Union
from Structures.Structures import AgentState
from utils.utils import sample_repo_files
from config import load_config
from Llm.llm import call_hf_llm
from pinecone import Pinecone

# Load config and environment variables
config = load_config()

API_KEY = config.get("pinecone", {}).get("api_key") or os.getenv("PINECONE_API_KEY")
INDEX_NAME = config.get("pinecone", {}).get("index_name") or os.getenv("PINECONE_INDEX_NAME", "llama-text-embed-v2-index")
NAMESPACE = config.get("pinecone", {}).get("namespace") or os.getenv("PINECONE_NAMESPACE", "example-namespace")

pc = Pinecone(api_key="pcsk_6T8d8A_14kVvcAtkUYdYmatLEyUNfdK649o8XRpubftQypHaoMt5kNBcHBRF3qYYFSdK81")
index_name = "integrated-dense-py"


if not pc.has_index(index_name):
    pc.create_index_for_model(
        name=index_name,
        cloud="aws",
        region="us-east-1",
        embed={
            "model":"llama-text-embed-v2",
            "field_map":{"text": "chunk_text"}
        }
    )

index = pc.Index(index_name)

# -----------------------
# Utility functions
# -----------------------

def _chunk_text(text: str, chunk_size: int = 1200) -> List[str]:
    """Split text into smaller chunks for embedding."""
    text = text or ""
    return [text[i:i + chunk_size] for i in range(0, len(text), chunk_size)]


def upsert_repos(repositories: List[Any], batch_size: int = 1200) -> None:
    """Upsert all repo files as chunks into Pinecone with batching."""
    for repo_idx, repo in enumerate(repositories or []):
        for file_idx, f in enumerate(repo.get("files_to_analyze", [])):
            records_batch = []
            for path, content in f.items():
                chunks = _chunk_text(content.strip())
                for chunk_idx, chunk in enumerate(chunks):
                    chunk = chunk.strip()
                    if not chunk:
                        continue  # Skip empty chunks

                    record_id = f"{repo_idx}-{file_idx}-{chunk_idx}"  # unique ID
                    # Use top-level chunk_text to match field_map
                    records_batch.append({
                        "id": record_id,
                        "chunk_text": chunk
                    })

                    # Upsert in batches
                    if len(records_batch) >= batch_size:
                        index.upsert_records(namespace=NAMESPACE, records=records_batch)
                        records_batch = []

            # Upsert any remaining records
            if records_batch:
                index.upsert_records(namespace=NAMESPACE, records=records_batch)

def _get_query(state: AgentState) -> str:
    """Get the query string from the agent state."""
    return state.get("query", "Explain this repository.")


# -----------------------
# Main agent function
# -----------------------

def rag_agent(state: AgentState) -> Dict[str, Union[str, List[Any], int]]:
    # 1. Upsert repository files into Pinecone
    upsert_repos(state.get("repositories", []))

    # 2. Get query and embedding
    query = _get_query(state)
    top_k = int(state.get("top_k", 5))

    # 3. Query Pinecone for top-k relevant chunks
    results = index.search(
        namespace="example-namespace", 
        query={
            "inputs": {"text": query}, 
            "top_k": 2
        },
    )
    
    ctx = []
    matches = results.get("result", {}).get("hits", []) 
    for m in matches:
        t = m.get("fields", {}).get("chunk_text", "")
        if t:
            ctx.append(t)
    # 5. Build prompt for LLM
    messages = [
        {
            "role": "user",
            "content": (
                "Answer using only the context. If not found, say so.\n"
                f"Question:\n{query}\n\nContext:\n" + "\n\n".join(ctx) + "\n\nAnswer:"
            )
        }
    ]

    # 6. Generate answer
    answer = call_hf_llm(messages)
    
    print("OUTPUT OF RAG_AGENT", answer)
    print(80*"*")
    print()

    # 7. Return structured result
    return {
        "answer": answer,
        "query": query,
        "matches": matches,
        "used_context": ctx,
        "index_name": INDEX_NAME,
        "namespace": NAMESPACE,
    }
