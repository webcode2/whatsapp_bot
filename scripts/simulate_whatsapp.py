import os
import asyncio
import logging
from sqlalchemy.future import select
from langgraph.checkpoint.postgres.aio import AsyncPostgresSaver
from app.config import settings
from app.database import AsyncSessionLocal, init_db, engine
from app.models import User, MessageLog
from app.qdrant_client import init_qdrant, search_user_memory
from app.agent.graph import get_agent_graph, workflow
from app.worker import process_job
from scripts.ingest_documents import main as ingest_documents_main

# Setup Logging
logging.basicConfig(
    level=logging.INFO,
    format="%(asctime)s [%(levelname)s] %(name)s: %(message)s"
)
logger = logging.getLogger(__name__)

async def get_db_logs(phone_number: str):
    """Retrieves all message logs and user details from PostgreSQL."""
    async with AsyncSessionLocal() as session:
        # Check User
        res = await session.execute(select(User).filter_by(phone_number=phone_number))
        user = res.scalars().first()
        
        # Check Messages
        res = await session.execute(
            select(MessageLog)
            .filter_by(phone_number=phone_number)
            .order_by(MessageLog.created_at.asc())
        )
        messages = res.scalars().all()
        return user, messages

async def run_simulation():
    logger.info("=== STARTING END-TO-END INTEGRATION SIMULATION ===")
    
    # 1. Initialize DB & Qdrant Collections
    await init_db()
    await init_qdrant()
    
    # 2. Run Ingestion to load sample FAQ into Qdrant RAG
    logger.info("Step 1: Running document ingestion (RAG seeding)...")
    await ingest_documents_main()
    
    # Setup compiled graph with a mock AsyncPostgresSaver pool
    # We will pass the main engine's connection pool to the checkpointer
    # LangGraph's AsyncPostgresSaver setup requires standard connection pool or conn string
    conn_string = settings.DATABASE_SYNC_URL
    
    async with AsyncPostgresSaver.from_conn_string(conn_string) as saver:
        await saver.setup()
        compiled_graph = workflow.compile(checkpointer=saver)
        
        import random
        import uuid
        run_suffix = uuid.uuid4().hex[:8]
        test_phone = f"1234{random.randint(100000, 999999)}"
        test_name = "Alice Davidson"
        
        # 3. Simulate Turn 1: FAQ inquiry (Triggers RAG node)
        logger.info("\n=== SIMULATING TURN 1: FAQ RAG SEARCH ===")
        payload_1 = {
            "phone_number": test_phone,
            "message_id": f"wa_msg_{run_suffix}_001",
            "sender_name": test_name,
            "message_type": "text",
            "content": "Hi! Do you ship internationally? And what are the delivery costs?",
            "raw": {"object": "whatsapp", "entry": []}
        }
        
        await process_job(payload_1, compiled_graph)
        
        # Check database outcomes
        user, messages = await get_db_logs(test_phone)
        logger.info(f"Database Check: Registered User = {user}")
        logger.info("Turn 1 Message Logs in Postgres:")
        for m in messages:
            logger.info(f"  [{m.direction.upper()}] - {m.content}")
            
        # 4. Simulate Turn 2: Telling the bot a preference (Triggers Fact Extraction Memory Node)
        logger.info("\n=== SIMULATING TURN 2: STORING LONG-TERM FACT PREFERENCE ===")
        payload_2 = {
            "phone_number": test_phone,
            "message_id": f"wa_msg_{run_suffix}_002",
            "sender_name": test_name,
            "message_type": "text",
            "content": "Awesome. By the way, my name is Alice, I live in Seattle and I only prefer evening shipping.",
            "raw": {"object": "whatsapp", "entry": []}
        }
        
        await process_job(payload_2, compiled_graph)
        
        # Let's wait a brief moment for the memory consolidation async background task to finalize Qdrant upserts
        logger.info("Waiting for async memory consolidation worker...")
        await asyncio.sleep(3.0)
        
        # 5. Query Qdrant directly to prove facts were saved semantically
        logger.info("\n=== VERIFYING SEMANTIC MEMORY STORAGE IN QDRANT ===")
        # Generating a query vector to look up "Alice's location" in Qdrant user_memories
        # We can search user memory directly
        from app.agent.gemini import gemini_client
        mock_query_vec = await gemini_client.get_embedding("Where does Alice live?")
        memories = await search_user_memory(test_phone, mock_query_vec, limit=3)
        logger.info("Facts recovered from Qdrant 'user_memory' collection:")
        for mem in memories:
            logger.info(f"  - {mem['text']} (Score: {mem['score']:.4f})")
            
        # 6. Simulate Turn 3: Context Recall verification (Queries memory recall node)
        logger.info("\n=== SIMULATING TURN 3: VERIFYING RECALL FACT ON LATER TURN ===")
        payload_3 = {
            "phone_number": test_phone,
            "message_id": f"wa_msg_{run_suffix}_003",
            "sender_name": test_name,
            "message_type": "text",
            "content": "Hey, do you remember my name and where I live?",
            "raw": {"object": "whatsapp", "entry": []}
        }
        
        await process_job(payload_3, compiled_graph)
        
        # Final output
        _, final_messages = await get_db_logs(test_phone)
        logger.info("Complete Conversation Logs in Postgres:")
        for m in final_messages:
            logger.info(f"  [{m.direction.upper()}] - {m.content}")
            
    logger.info("\n=== SIMULATION COMPLETED SUCCESSFULLY ===")

if __name__ == "__main__":
    asyncio.run(run_simulation())
