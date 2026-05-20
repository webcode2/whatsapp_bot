from typing import TypedDict, Annotated, List, Dict, Any
from langgraph.graph.message import add_messages

class AgentState(TypedDict):
    # Conversational messages. add_messages appends new messages automatically.
    messages: Annotated[List[Dict[str, Any]], add_messages]
    
    # WhatsApp sender data
    phone_number: str
    sender_name: str
    
    # Long-Term User Memory
    user_memories: List[str]
    
    # RAG Context retrieved from Qdrant knowledge base
    rag_context: List[str]
    
    # Next node routing override (if needed)
    next_step: str


def get_message_content(msg: Any) -> str:
    """Safely extracts the string content of a message, handling dicts and LangChain Message objects."""
    if msg is None:
        return ""
    if hasattr(msg, "content"):
        return str(msg.content)
    if isinstance(msg, dict):
        return str(msg.get("content", ""))
    return str(msg)


def get_message_role(msg: Any) -> str:
    """Normalizes the message role to either 'user' or 'assistant' from dicts or LangChain Message objects."""
    if msg is None:
        return "user"
    if hasattr(msg, "type"):
        return "user" if msg.type == "human" else "assistant"
    if isinstance(msg, dict):
        role = msg.get("role", "user")
        return "user" if role == "user" else "assistant"
    return "user"

