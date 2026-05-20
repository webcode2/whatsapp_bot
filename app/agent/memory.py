import logging
import json
import uuid
from typing import List, Dict, Any
from app.agent.gemini import gemini_client
from app.qdrant_client import upsert_user_memory, search_user_memory
from app.agent.state import get_message_content, get_message_role

logger = logging.getLogger(__name__)

async def recall_memories(phone_number: str, query: str, limit: int = 3) -> List[str]:
    """
    Given a user query, generates its vector embedding, searches Qdrant
    for relevant past facts about this user, and returns them as plain text.
    """
    logger.info(f"Recalling memories for user {phone_number} on query: {query}")
    query_vector = await gemini_client.get_embedding(query)
    
    results = await search_user_memory(user_id=phone_number, query_vector=query_vector, limit=limit)
    
    # Filter by similarity score (e.g., only include matches with score > 0.65)
    memories = []
    for r in results:
        if r["score"] >= 0.65:
            memories.append(r["text"])
            
    logger.info(f"Retrieved {len(memories)} relevant semantic memories.")
    return memories

async def extract_and_save_facts(phone_number: str, messages: List[Dict[str, Any]]) -> None:
    """
    Analyzes recent messages, extracts new stable facts about the user,
    vectorizes them, and persists them into Qdrant.
    """
    logger.info(f"Analyzing recent chat logs to extract stable memories for {phone_number}...")
    
    # Format the recent dialogue for the model
    dialogue_str = ""
    for msg in messages[-6:]:  # Analyze last 6 messages
        role = "User" if get_message_role(msg) == "user" else "Agent"
        content = get_message_content(msg)
        dialogue_str += f"{role}: {content}\n"
        
    system_instruction = (
        "You are an advanced memory consolidation agent. Your task is to analyze the recent conversation dialogue "
        "and extract any permanent, stable facts or preferences about the User. "
        "Focus on facts like: their name, job, location, habits, time preferences, things they dislike, or custom rules "
        "they asked you to follow. "
        "Do NOT extract temporary statuses, greetings, or details about the current turn. "
        "You must respond with a JSON object in this exact format: "
        '{"facts": ["Fact 1", "Fact 2", ...]} '
        "If there are no new facts, return an empty list."
    )
    
    prompt = (
        f"Dialogue:\n{dialogue_str}\n"
        "Analyze the dialogue and extract new stable facts. Respond ONLY in valid JSON."
    )
    
    try:
        response_text = await gemini_client.generate_content(
            prompt=prompt,
            system_instruction=system_instruction,
            json_mode=True
        )
        
        # Clean response if necessary
        response_text = response_text.strip()
        if "```json" in response_text:
            response_text = response_text.split("```json")[1].split("```")[0].strip()
            
        data = json.loads(response_text)
        facts = data.get("facts", [])
        
        if not facts:
            logger.info("No new stable user facts extracted from recent messages.")
            return
            
        logger.info(f"Extracted {len(facts)} new facts for user {phone_number}: {facts}")
        
        for fact in facts:
            # Vectorize the fact
            fact_vector = await gemini_client.get_embedding(fact)
            fact_id = str(uuid.uuid4())
            
            # Save to Qdrant
            await upsert_user_memory(
                user_id=phone_number,
                memory_id=fact_id,
                text=fact,
                vector=fact_vector
            )
            logger.info(f"Successfully saved fact '{fact}' to Qdrant memory.")
            
    except Exception as e:
        logger.error(f"Error consolidating memory for user {phone_number}: {e}")
