# actions/news_briefing.py

import webbrowser
from urllib.parse import quote_plus


def news_briefing(
    parameters: dict,
    player=None,
    session_memory=None
):
    """
    News briefing action.
    Opens a Google news search and provides a spoken confirmation.
    """

    topic = parameters.get("topic")
    if not topic or not isinstance(topic, str):
        msg = "Sir, the topic is missing for the news briefing."
        _speak_and_log(msg, player)
        return msg

    topic = topic.strip()
    search_query = f"news about {topic}"
    encoded_query = quote_plus(search_query)
    url = f"https://www.google.com/search?q={encoded_query}&tbm=nws"

    try:
        webbrowser.open(url)
    except Exception:
        msg = f"Sir, I couldn't open the browser for the news briefing."
        _speak_and_log(msg, player)
        return msg

    msg = f"Showing news about {topic}, sir."
    _speak_and_log(msg, player)

    if session_memory:
        try:
            session_memory.set_last_search(
                query=search_query,
                response=msg
            )
        except Exception:
            pass

    return msg


def _speak_and_log(message: str, player=None):
    if player:
        try:
            player.write_log(f"JARVIS: {message}")
        except Exception:
            pass
