import logging
from typing import List
from app.agent.gemini import gemini_client
from app.qdrant_client import search_knowledge

logger = logging.getLogger(__name__)

async def search_knowledge_base(query: str, limit: int = 3) -> List[str]:
    """
    Performs a semantic vector search on the Qdrant knowledge base.
    Vectorizes the search query and returns the matching document chunks.
    """
    logger.info(f"Performing knowledge base RAG search for: '{query}'")
    try:
        # Generate embedding vector
        query_vector = await gemini_client.get_embedding(query)
        
        # Query Qdrant
        results = await search_knowledge(query_vector=query_vector, limit=limit)
        
        # Format results (only include reasonable matches, e.g. score > 0.60)
        chunks = []
        for r in results:
            if r["score"] >= 0.60:
                chunks.append(r["text"])
                
        logger.info(f"RAG search returned {len(chunks)} relevant chunks.")
        return chunks
    except Exception as e:
        logger.error(f"Error during RAG search: {e}")
        return []
