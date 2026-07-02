import pygame
import threading
from pathlib import Path

class MusicPlayer:
    def __init__(self, music_dir: Path, default_volume: float = 0.4, ducked_volume: float = 0.1):
        self.music_dir = music_dir
        self.default_volume = default_volume
        self.ducked_volume = ducked_volume
        self.current_volume = default_volume
        self.is_playing = False
        self.is_ducked = False
        self._lock = threading.Lock()
        
        try:
            pygame.mixer.init()
        except Exception as e:
            print(f"[Music] ⚠️  Failed to init pygame mixer: {e}")
    
    def play(self, mood: str = "lofi") -> str:
        with self._lock:
            try:
                mood = mood.lower().strip()
                music_file = self.music_dir / f"{mood}.mp3"
                
                if not music_file.exists():
                    return f"Music file not found: {mood}.mp3"
                
                pygame.mixer.music.load(str(music_file))
                pygame.mixer.music.set_volume(self.current_volume)
                pygame.mixer.music.play(-1)
                self.is_playing = True
                return f"Playing {mood} music."
            except Exception as e:
                return f"Error playing music: {str(e)}"
    
    def pause(self) -> str:
        with self._lock:
            try:
                if self.is_playing:
                    pygame.mixer.music.pause()
                    return "Music paused."
                return "No music playing."
            except Exception as e:
                return f"Error pausing music: {str(e)}"
    
    def resume(self) -> str:
        with self._lock:
            try:
                pygame.mixer.music.unpause()
                return "Music resumed."
            except Exception as e:
                return f"Error resuming music: {str(e)}"
    
    def stop(self) -> str:
        with self._lock:
            try:
                pygame.mixer.music.stop()
                self.is_playing = False
                self.is_ducked = False
                self.current_volume = self.default_volume
                return "Music stopped."
            except Exception as e:
                return f"Error stopping music: {str(e)}"
    
    def fadeout(self, duration_ms: int = 800) -> str:
        with self._lock:
            try:
                pygame.mixer.music.fadeout(duration_ms)
                self.is_playing = False
                self.is_ducked = False
                self.current_volume = self.default_volume
                return f"Music fading out over {duration_ms}ms."
            except Exception as e:
                return f"Error fading out music: {str(e)}"
    
    def duck(self) -> str:
        with self._lock:
            try:
                if self.is_playing and not self.is_ducked:
                    self.current_volume = self.ducked_volume
                    pygame.mixer.music.set_volume(self.ducked_volume)
                    self.is_ducked = True
                    return "Music ducked."
                return "Music already ducked or not playing."
            except Exception as e:
                return f"Error ducking music: {str(e)}"
    
    def unduck(self) -> str:
        with self._lock:
            try:
                if self.is_ducked:
                    self.current_volume = self.default_volume
                    pygame.mixer.music.set_volume(self.default_volume)
                    self.is_ducked = False
                    return "Music unducked."
                return "Music is not ducked."
            except Exception as e:
                return f"Error unducking music: {str(e)}"
