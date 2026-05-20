import logging
from typing import Dict, Any, Literal
from langgraph.graph import StateGraph, START, END
from langgraph.checkpoint.postgres.aio import AsyncPostgresSaver
from app.agent.state import AgentState, get_message_content, get_message_role
from app.agent.gemini import gemini_client
from app.agent.memory import recall_memories, extract_and_save_facts
from app.agent.tools import search_knowledge_base

logger = logging.getLogger(__name__)

# --- Graph Nodes ---

async def recall_memories_node(state: AgentState) -> Dict[str, Any]:
    """Fetches user semantic history facts from Qdrant and populates state."""
    phone_number = state["phone_number"]
    messages = state.get("messages", [])
    
    if not messages:
        return {"user_memories": []}
        
    last_user_message = get_message_content(messages[-1])
    
    # Fetch long-term facts
    memories = await recall_memories(phone_number, last_user_message)
    return {"user_memories": memories}

async def retrieve_rag_node(state: AgentState) -> Dict[str, Any]:
    """Runs vector search on Qdrant knowledge_base and populates rag_context."""
    messages = state.get("messages", [])
    if not messages:
        return {"rag_context": []}
        
    last_user_message = get_message_content(messages[-1])
    
    # Query Qdrant FAQ / Document chunks
    chunks = await search_knowledge_base(last_user_message)
    return {"rag_context": chunks}

async def generate_reply_node(state: AgentState) -> Dict[str, Any]:
    """Fuses history, retrieved RAG text, and semantic user facts to answer."""
    messages = state.get("messages", [])
    sender_name = state.get("sender_name", "WhatsApp User")
    memories = state.get("user_memories", [])
    rag_context = state.get("rag_context", [])
    
    # Last user input
    last_user_message = get_message_content(messages[-1]) if messages else ""
    
    # Construct stateful context prompts
    system_instruction = (
        f"You are a highly capable, personal, and conversational WhatsApp Agent. "
        f"You are speaking to {sender_name}.\n\n"
    )
    
    if memories:
        system_instruction += "Here are stable facts you remember about this user from past chats:\n"
        for mem in memories:
            system_instruction += f"- {mem}\n"
        system_instruction += "\nUse these facts to personalize your answer without explicitly reciting them unless relevant.\n\n"
        
    if rag_context:
        system_instruction += "Here is relevant knowledge base context to answer their question:\n"
        for chunk in rag_context:
            system_instruction += f"{chunk}\n---\n"
        system_instruction += "\nBase your answer on the knowledge context. Be accurate and helpful. If context does not help, answer politely using general reasoning.\n\n"

    system_instruction += (
        "Keep your response warm, natural, and concise suitable for WhatsApp (limit text formatting, use emojis moderately, "
        "and avoid extremely long essays)."
    )
    
    # Context format dialogue
    dialogue_history = ""
    for msg in messages[:-1]:  # Format previous chat history
        role = "User" if get_message_role(msg) == "user" else "Agent"
        content = get_message_content(msg)
        dialogue_history += f"{role}: {content}\n"
        
    prompt = f"{dialogue_history}User ({sender_name}): {last_user_message}\nAgent:"
    
    reply = await gemini_client.generate_content(
        prompt=prompt,
        system_instruction=system_instruction
    )
    
    # Return appended reply
    new_message = {"role": "assistant", "content": reply}
    return {"messages": [new_message]}

async def consolidate_memory_node(state: AgentState) -> Dict[str, Any]:
    """Asynchronously extracts new facts from the latest turn and stores in Qdrant."""
    phone_number = state["phone_number"]
    messages = state.get("messages", [])
    
    if len(messages) >= 2:
        # Trigger fact extraction asynchronously in background
        import asyncio
        asyncio.create_task(extract_and_save_facts(phone_number, messages))
        
    return {}

# --- Routing Logic ---

async def route_query(state: AgentState) -> Literal["retrieve_rag", "generate_reply"]:
    """Classifies if the latest query requires semantic search retrieval (RAG)."""
    messages = state.get("messages", [])
    if not messages:
        return "generate_reply"
        
    last_user_message = get_message_content(messages[-1])
    
    system_instruction = (
        "You are a router. Your job is to classify if the user's latest query is asking for information, "
        "documentation, rules, support, or FAQs that require searching an external knowledge base.\n"
        "Return a JSON object in this format:\n"
        '{"needs_kb": true} or {"needs_kb": false}'
    )
    
    try:
        response = await gemini_client.generate_content(
            prompt=f"User Query: {last_user_message}",
            system_instruction=system_instruction,
            json_mode=True
        )
        import json
        data = json.loads(response)
        if data.get("needs_kb", False):
            logger.info("Router classified: Query needs Knowledge Base search (RAG).")
            return "retrieve_rag"
    except Exception as e:
        logger.error(f"Error in router edge classification: {e}")
        
    logger.info("Router classified: Query can be answered directly.")
    return "generate_reply"

# --- Graph Construction ---

workflow = StateGraph(AgentState)

# Add Nodes
workflow.add_node("recall_memories", recall_memories_node)
workflow.add_node("retrieve_rag", retrieve_rag_node)
workflow.add_node("generate_reply", generate_reply_node)
workflow.add_node("consolidate_memory", consolidate_memory_node)

# Set Flow
workflow.add_edge(START, "recall_memories")

# Router determines next node
workflow.add_conditional_edges(
    "recall_memories",
    route_query,
    {
        "retrieve_rag": "retrieve_rag",
        "generate_reply": "generate_reply"
    }
)

# Connect branches to generator
workflow.add_edge("retrieve_rag", "generate_reply")

# Connect generator to memory consolidation and end
workflow.add_edge("generate_reply", "consolidate_memory")
workflow.add_edge("consolidate_memory", END)

# Note: The compiled graph will be created at app startup when the DB connection is open
# to configure the Postgres saver correctly.
compiled_graph = None

async def get_agent_graph(pool) -> Any:
    """Returns the compiled agent graph with a Postgres Checkpointer Saver."""
    global compiled_graph
    if compiled_graph is None:
        logger.info("Compiling StateGraph with Postgres checkpointer...")
        # Setup PostgresSaver checkpointer
        memory = AsyncPostgresSaver(pool)
        # Ensure saver schema table is created
        await memory.setup()
        compiled_graph = workflow.compile(checkpointer=memory)
        logger.info("StateGraph successfully compiled.")
    return compiled_graph
