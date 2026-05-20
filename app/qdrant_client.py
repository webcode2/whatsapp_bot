import logging
from typing import List, Dict, Any, Optional
from qdrant_client import QdrantClient
from qdrant_client.http.models import Distance, VectorParams, PointStruct
from app.config import settings

logger = logging.getLogger(__name__)

# Qdrant client instance
# We use the sync client for basic operations or wrap QdrantClient's async features.
# QdrantClient supports both async and sync.
qdrant_client = QdrantClient(url=settings.QDRANT_URL)

KNOWLEDGE_COLLECTION = "knowledge_base"
MEMORY_COLLECTION = "user_memory"

async def init_qdrant() -> None:
    """Initializes Qdrant collections if they do not exist."""
    logger.info("Initializing Qdrant collections...")
    
    # We use 768 dimensions for Gemini text-embedding-004
    vector_size = 768
    
    # Init RAG Knowledge Base
    if not qdrant_client.collection_exists(KNOWLEDGE_COLLECTION):
        qdrant_client.create_collection(
            collection_name=KNOWLEDGE_COLLECTION,
            vectors_config=VectorParams(size=vector_size, distance=Distance.COSINE),
        )
        logger.info(f"Created Qdrant collection: {KNOWLEDGE_COLLECTION}")
    else:
        logger.info(f"Collection {KNOWLEDGE_COLLECTION} already exists.")
        
    # Init Long-Term User Memory
    if not qdrant_client.collection_exists(MEMORY_COLLECTION):
        qdrant_client.create_collection(
            collection_name=MEMORY_COLLECTION,
            vectors_config=VectorParams(size=vector_size, distance=Distance.COSINE),
        )
        logger.info(f"Created Qdrant collection: {MEMORY_COLLECTION}")
    else:
        logger.info(f"Collection {MEMORY_COLLECTION} already exists.")

async def upsert_knowledge_chunks(points: List[PointStruct]) -> None:
    """Upserts document chunks into the knowledge_base collection."""
    qdrant_client.upsert(
        collection_name=KNOWLEDGE_COLLECTION,
        wait=True,
        points=points
    )

async def search_knowledge(query_vector: List[float], limit: int = 3) -> List[Dict[str, Any]]:
    """Searches the knowledge base using a query vector."""
    response = qdrant_client.query_points(
        collection_name=KNOWLEDGE_COLLECTION,
        query=query_vector,
        limit=limit
    )
    results = response.points
    return [
        {
            "id": r.id,
            "score": r.score,
            "text": r.payload.get("text", ""),
            "metadata": r.payload.get("metadata", {})
        }
        for r in results
    ]

async def upsert_user_memory(
    user_id: str,
    memory_id: str,
    text: str,
    vector: List[float],
    metadata: Optional[Dict[str, Any]] = None
) -> None:
    """Upserts a specific semantic fact about a user into the user_memory collection."""
    payload = {
        "user_id": user_id,
        "text": text,
        "metadata": metadata or {}
    }
    point = PointStruct(
        id=memory_id,
        vector=vector,
        payload=payload
    )
    qdrant_client.upsert(
        collection_name=MEMORY_COLLECTION,
        wait=True,
        points=[point]
    )

async def search_user_memory(
    user_id: str,
    query_vector: List[float],
    limit: int = 3
) -> List[Dict[str, Any]]:
    """Searches the long-term semantic memory of a specific user."""
    # Filter search by user_id to avoid cross-tenant contamination
    from qdrant_client.http.models import Filter, FieldCondition, MatchValue
    
    user_filter = Filter(
        must=[
            FieldCondition(
                key="user_id",
                match=MatchValue(value=user_id)
            )
        ]
    )
    
    response = qdrant_client.query_points(
        collection_name=MEMORY_COLLECTION,
        query=query_vector,
        query_filter=user_filter,
        limit=limit
    )
    results = response.points
    return [
        {
            "id": r.id,
            "score": r.score,
            "text": r.payload.get("text", ""),
            "metadata": r.payload.get("metadata", {})
        }
        for r in results
    ]
