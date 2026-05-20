import logging
import asyncio
from datetime import datetime, timezone
from sqlalchemy.future import select
from langgraph.checkpoint.postgres.aio import AsyncPostgresSaver
from app.config import settings
from app.database import AsyncSessionLocal
from app.models import User, MessageLog
from app.redis_client import dequeue_message, acquire_user_lock, release_user_lock, enqueue_message
from app.whatsapp import whatsapp_client
from app.agent.graph import workflow  # import raw workflow to compile with our saver
from app.agent.state import get_message_content, get_message_role

# Setup Logging
logging.basicConfig(
    level=logging.INFO,
    format="%(asctime)s [%(levelname)s] %(name)s: %(message)s"
)
logger = logging.getLogger(__name__)

async def get_or_create_user(session, phone_number: str, sender_name: str) -> User:
    """Helper to fetch or create a User entry in PostgreSQL."""
    result = await session.execute(select(User).filter_by(phone_number=phone_number))
    user = result.scalars().first()
    if not user:
        logger.info(f"Creating new User model for phone_number: {phone_number}")
        user = User(
            phone_number=phone_number,
            name=sender_name,
            metadata_json={}
        )
        session.add(user)
        await session.commit()
        await session.refresh(user)
    return user

async def log_message(
    session,
    phone_number: str,
    direction: str,
    content: str,
    message_type: str,
    message_id: str,
    raw_payload: dict,
    status: str
) -> MessageLog:
    """Helper to append a message record to PostgreSQL MessageLog."""
    log = MessageLog(
        whatsapp_message_id=message_id,
        phone_number=phone_number,
        direction=direction,
        message_type=message_type,
        content=content,
        raw_payload=raw_payload,
        status=status,
        created_at=datetime.now(timezone.utc)
    )
    session.add(log)
    await session.commit()
    await session.refresh(log)
    return log

async def process_job(payload: dict, compiled_graph) -> None:
    """Processes a single WhatsApp webhook message job inside the worker lock."""
    phone_number = payload["phone_number"]
    content = payload["content"]
    sender_name = payload["sender_name"]
    message_id = payload["message_id"]
    message_type = payload["message_type"]
    recipient_phone_number_id = payload.get("recipient_phone_number_id")
    raw_payload = payload["raw"]
    
    # 1. Acquire distributed lock for this user
    # Ensures we process rapid-fire messages sequentially
    lock_acquired = await acquire_user_lock(phone_number)
    if not lock_acquired:
        logger.warning(f"User {phone_number} is currently locked. Re-enqueueing message for safety.")
        # Delay processing a bit and put it back in queue to avoid concurrency racing
        await asyncio.sleep(1.0)
        await enqueue_message(payload)
        return
        
    try:
        # 2. Open DB Session
        async with AsyncSessionLocal() as session:
            # 3. Create User if not exists
            user = await get_or_create_user(session, phone_number, sender_name)
            
            # 4. Log incoming WhatsApp message
            await log_message(
                session=session,
                phone_number=phone_number,
                direction="incoming",
                content=content,
                message_type=message_type,
                message_id=message_id,
                raw_payload=raw_payload,
                status="received"
            )
            
            # 5. Run LangGraph Engine
            config = {"configurable": {"thread_id": phone_number}}
            inputs = {
                "messages": [{"role": "user", "content": content}],
                "phone_number": phone_number,
                "sender_name": sender_name,
                "user_memories": [],
                "rag_context": [],
                "next_step": ""
            }
            
            logger.info(f"Invoking LangGraph workflow for user {phone_number}")
            state_output = await compiled_graph.ainvoke(inputs, config)
            
            # Extract last assistant reply
            reply_messages = state_output.get("messages", [])
            reply_content = "I'm sorry, I encountered an internal error. Please try again."
            if reply_messages:
                last_reply = reply_messages[-1]
                if get_message_role(last_reply) == "assistant":
                    reply_content = get_message_content(last_reply)
            
            # 6. Send Reply via WhatsApp Cloud API
            logger.info(f"Sending reply to {phone_number}: {reply_content}")
            whatsapp_response = None
            error_msg = None
            try:
                whatsapp_response = await whatsapp_client.send_text_message(
                    phone_number,
                    reply_content,
                    from_phone_number_id=recipient_phone_number_id
                )
                outgoing_status = "sent"
                outgoing_msg_id = whatsapp_response.get("messages", [{}])[0].get("id", None)
            except Exception as ex:
                logger.error(f"Failed to transmit WhatsApp reply: {ex}")
                outgoing_status = "failed"
                import uuid
                outgoing_msg_id = f"failed_out_{uuid.uuid4().hex[:8]}"
                error_msg = str(ex)
                
            # 7. Log outgoing reply message
            await log_message(
                session=session,
                phone_number=phone_number,
                direction="outgoing",
                content=reply_content,
                message_type="text",
                message_id=outgoing_msg_id,
                raw_payload=whatsapp_response if outgoing_status == "sent" else {"error": error_msg},
                status=outgoing_status
            )
            
    except Exception as e:
        logger.critical(f"Unhandled error in worker job execution loop: {e}", exc_info=True)
    finally:
        # 8. Always release distributed user lock
        await release_user_lock(phone_number)

async def main():
    logger.info("Starting up background processing worker...")
    
    # Initialize the Postgres checkpointer saver for LangGraph
    # We use standard connection string for AsyncPostgresSaver
    # using psycopg connection style
    conn_string = settings.DATABASE_SYNC_URL
    
    logger.info(f"Connecting checkpointer to database sync URL...")
    async with AsyncPostgresSaver.from_conn_string(conn_string) as saver:
        # Auto-create LangGraph saver tables
        await saver.setup()
        
        # Compile Graph with Postgres Saver
        compiled_graph = workflow.compile(checkpointer=saver)
        logger.info("LangGraph workflow compiled with saver checkpointer.")
        
        logger.info("Worker loop is actively listening for jobs...")
        
        while True:
            try:
                # Poll message queue (blocks up to 5s)
                payload = await dequeue_message(timeout=5)
                if payload:
                    logger.info(f"Worker dequeued WhatsApp message job.")
                    # Process message
                    await process_job(payload, compiled_graph)
            except asyncio.CancelledError:
                logger.info("Worker loop cancelled.")
                break
            except Exception as e:
                logger.error(f"Error in main worker polling loop: {e}")
                await asyncio.sleep(2.0)  # Cool down before retrying

if __name__ == "__main__":
    try:
        asyncio.run(main())
    except KeyboardInterrupt:
        logger.info("Worker gracefully terminated by keyboard interrupt.")
