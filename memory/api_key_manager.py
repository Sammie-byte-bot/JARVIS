"""
api_key_manager.py
─────────────────────────────────────────────────────────────────────────────
Centralized API key manager that loads from .env file and distributes
unique keys to different processes.

Key Distribution:
  • Key 1: JarvisLive, Memory Manager
  • Key 2: Agents (Executor, Planner, Error Handler)
  • Key 3: Actions (auto_reply, daily_briefing, goal_planner, etc.)
  • Key 4: Real-time tasks (web_builder, code_helper, social_caption_ai)
─────────────────────────────────────────────────────────────────────────────
"""

import json
from pathlib import Path
from typing import Optional

BASE_DIR = Path(__file__).resolve().parent.parent
ENV_FILE = BASE_DIR / ".env"
API_CONFIG_FILE = BASE_DIR / "config" / "api_keys.json"

# Cache for loaded keys
_KEYS_CACHE = None


def _load_env_keys() -> dict:
    """Load API keys from .env file (JSON format)."""
    global _KEYS_CACHE
    
    if _KEYS_CACHE is not None:
        return _KEYS_CACHE
    
    try:
        if ENV_FILE.exists():
            data = json.loads(ENV_FILE.read_text(encoding='utf-8'))
            _KEYS_CACHE = data
            return data
    except Exception as e:
        print(f"⚠️  Failed to load .env keys: {e}")
    
    return {}


def get_api_key(service: str) -> str:
    """
    Get the appropriate API key for a service.
    
    Args:
        service: One of 'core', 'agents', 'actions', 'realtime'
    
    Returns:
        The API key string
    """
    keys = _load_env_keys()
    
    service_map = {
        'core': 'api_key_1',           # JarvisLive, Memory
        'agents': 'api_key_2',         # Agent executor, planner, error handler
        'actions': 'api_key_3',        # Automated actions
        'realtime': 'api_key_4',       # Web builder, code helper, etc.
    }
    
    key_name = service_map.get(service, 'api_key_1')
    key = keys.get(key_name, '')
    
    if not key:
        # Fallback to legacy gemini_api_key
        key = keys.get('gemini_api_key', '')
    
    if not key:
        print(f"⚠️  Warning: API key not found for service '{service}'")
    
    return key


def get_jarvislive_key() -> str:
    """Get API key for JarvisLive (Key 1 - Core)."""
    keys = _load_env_keys()
    # Prioritize gemini_api_key for JarvisLive
    if 'gemini_api_key' in keys:
        return keys['gemini_api_key']
    return get_api_key('core')


def get_agent_key() -> str:
    """Get API key for Agents (Key 2)."""
    return get_api_key('agents')


def get_action_key() -> str:
    """Get API key for Actions (Key 3)."""
    return get_api_key('actions')


def get_realtime_key() -> str:
    """Get API key for Real-time tasks (Key 4)."""
    return get_api_key('realtime')


def get_all_keys() -> dict:
    """Get all configured API keys."""
    return _load_env_keys()
