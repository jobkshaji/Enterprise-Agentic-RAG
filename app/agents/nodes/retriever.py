import logfire
from app.agents.state import AgentState
from app.services.retrieval.vector_store import search_enterprise_knowledge
from app.services.retrieval.ranking_service import rerank_documents


def _clean_text(text: str) -> str:
    """Stored chunks keep literal '\\n' and '\\t' escapes. Turn them into real text."""
    if not isinstance(text, str):
        return str(text)
    return (
        text.replace("\\r\\n", "\n")
        .replace("\\n", "\n")
        .replace("\\t", " ")
        .strip()
    )

def retrieve_node(state: AgentState):
    """
    Performs vector search and semantic reranking for technical queries.
    """
    query = state["current_query"]

    with logfire.span(" Knowledge Retrieval"):
        logfire.info(f"Searching Qdrant for: {query}")
        raw_results = search_enterprise_knowledge(query, limit=15)
        logfire.info(f"Retrieved {len(raw_results)} candidates from Vector DB")

        doc_contents = [doc['content'] for doc in raw_results]

        with logfire.span("Semantic Reranking"):
            reranked_contents = rerank_documents(query, doc_contents, top_n=5)
            logfire.info("Reranking complete. Kept top 5 most relevant chunks.")

        formatted_docs = [
            f"CONTENT: {_clean_text(doc)}" for doc in reranked_contents
        ]

    return {
        "documents": formatted_docs,
        "status": "Found technical context.",
        "plan": state["plan"] + ["Context Retrieved"]
    }