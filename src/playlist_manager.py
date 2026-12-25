import lpl_codec
import os
from pathlib import Path
import hashlib
from safe_io import atomic_write_bytes

class PlaylistManager:
    def __init__(self, playlist_path):
        self.playlist_path = playlist_path
        self.items = []
        self.load()

    def load(self):
        """Loads the playlist from the file."""
        if not os.path.exists(self.playlist_path):
            raise FileNotFoundError(f"Playlist file not found: {self.playlist_path}")
        
        raw = Path(self.playlist_path).read_bytes()
        self.loaded_digest = hashlib.sha256(raw).hexdigest()
        self.data = lpl_codec.loads(raw)
        self.items = self.data['items']

    def save(self, output_path=None):
        """Saves the playlist to the file."""
        target_path = output_path if output_path else self.playlist_path
        # Update items in self.data before saving
        self.data['items'] = self.items
        
        same_file = Path(target_path).resolve() == Path(self.playlist_path).resolve()
        atomic_write_bytes(target_path, lpl_codec.dumps(self.data), self.loaded_digest if same_file else None)
        if same_file:
            self.loaded_digest = hashlib.sha256(Path(target_path).read_bytes()).hexdigest()

    def update_label(self, entry_index, new_label):
        """Updates the label of a specific entry."""
        if 0 <= entry_index < len(self.items):
            self.items[entry_index]['label'] = new_label

    def get_items(self):
        return self.items
