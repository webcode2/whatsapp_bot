import os
import uuid
import asyncio
import logging
from typing import List
from qdrant_client.http.models import PointStruct
from app.config import settings
from app.agent.gemini import gemini_client
from app.qdrant_client import init_qdrant, upsert_knowledge_chunks

# Setup Logging
logging.basicConfig(
    level=logging.INFO,
    format="%(asctime)s [%(levelname)s] %(name)s: %(message)s"
)
logger = logging.getLogger(__name__)

DOCUMENTS_DIR = "documents"

SAMPLE_FAQ_CONTENT = """# Company Delivery Policies FAQ

## Q: What are your shipping hours?
A: We process and ship orders Monday through Friday from 8:00 AM to 5:00 PM EST. Orders placed on weekends or holidays will begin processing the next business day.

## Q: How much does shipping cost?
A: Shipping costs vary based on weight and destination. Standard domestic shipping is free for all orders over $50. Express shipping is flat-rate $15.

## Q: Do you ship internationally?
A: Yes, we ship to over 50 countries globally. International shipping rates are calculated at checkout and standard delivery takes between 7 to 21 business days.

## Q: Can I change my delivery address after placing an order?
A: Yes! You can change your delivery address if the order has not been dispatched yet. Please contact support via WhatsApp or email immediately at support@example.com with your order number. Once shipped, address changes cannot be processed.
"""

def split_text_into_chunks(text: str, chunk_size: int = 500, overlap: int = 50) -> List[str]:
    """Splits a body of text into overlapping paragraph chunks for vector search."""
    paragraphs = text.split("\n\n")
    chunks = []
    current_chunk = ""
    
    for p in paragraphs:
        p = p.strip()
        if not p:
            continue
        if len(current_chunk) + len(p) <= chunk_size:
            current_chunk += p + "\n\n"
        else:
            if current_chunk:
                chunks.append(current_chunk.strip())
            # Handle paragraphs larger than chunk size
            if len(p) > chunk_size:
                # Force split
                words = p.split()
                sub_chunk = []
                sub_len = 0
                for w in words:
                    sub_chunk.append(w)
                    sub_len += len(w) + 1
                    if sub_len >= chunk_size - overlap:
                        chunks.append(" ".join(sub_chunk))
                        sub_chunk = sub_chunk[-5:]  # overlap last few words
                        sub_len = sum(len(x)+1 for x in sub_chunk)
                if sub_chunk:
                    current_chunk = " ".join(sub_chunk) + "\n\n"
            else:
                current_chunk = p + "\n\n"
                
    if current_chunk:
        chunks.append(current_chunk.strip())
        
    return chunks

async def ingest_file(file_path: str) -> int:
    """Reads a file, chunks it, generates embeddings, and uploads to Qdrant."""
    file_name = os.path.basename(file_path)
    logger.info(f"Ingesting file: {file_name}")
    
    with open(file_path, "r", encoding="utf-8") as f:
        text = f.read()
        
    chunks = split_text_into_chunks(text)
    logger.info(f"Split {file_name} into {len(chunks)} overlapping chunks.")
    
    points = []
    for index, chunk in enumerate(chunks):
        # Generate Vector Embedding
        logger.info(f"Vectorizing chunk {index + 1}/{len(chunks)} of {file_name}")
        vector = await gemini_client.get_embedding(chunk)
        
        point_id = str(uuid.uuid5(uuid.NAMESPACE_DNS, f"{file_name}_{index}"))
        payload = {
            "text": chunk,
            "metadata": {
                "source": file_name,
                "chunk_index": index
            }
        }
        
        point = PointStruct(
            id=point_id,
            vector=vector,
            payload=payload
        )
        points.append(point)
        
    if points:
        await upsert_knowledge_chunks(points)
        logger.info(f"Successfully uploaded {len(points)} chunks from {file_name} to Qdrant knowledge_base.")
        return len(points)
    return 0

async def main():
    logger.info("Initializing knowledge ingestion script...")
    
    # 1. Initialize Qdrant database structures
    await init_qdrant()
    
    # 2. Setup documents folder
    if not os.path.exists(DOCUMENTS_DIR):
        os.makedirs(DOCUMENTS_DIR)
        logger.info(f"Created directory: {DOCUMENTS_DIR}")
        
    # Seed default sample file if directory is empty
    files = [f for f in os.listdir(DOCUMENTS_DIR) if os.path.isfile(os.path.join(DOCUMENTS_DIR, f))]
    if not files:
        sample_path = os.path.join(DOCUMENTS_DIR, "delivery_policy_faq.md")
        with open(sample_path, "w", encoding="utf-8") as f:
            f.write(SAMPLE_FAQ_CONTENT)
        logger.info(f"Seeded sample knowledge FAQ at {sample_path}")
        files = ["delivery_policy_faq.md"]
        
    # 3. Process all files
    total_chunks = 0
    for file_name in files:
        if file_name.endswith((".md", ".txt")):
            file_path = os.path.join(DOCUMENTS_DIR, file_name)
            chunks_count = await ingest_file(file_path)
            total_chunks += chunks_count
            
    logger.info(f"Ingestion completed! Loaded {total_chunks} total knowledge base chunks.")

if __name__ == "__main__":
    asyncio.run(main())
