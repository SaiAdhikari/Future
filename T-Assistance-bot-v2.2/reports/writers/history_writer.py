from datetime import datetime
from pathlib import Path
import shutil


HISTORY_DIR = Path("output/history")


def archive_live_reports(live_files):
    HISTORY_DIR.mkdir(parents=True, exist_ok=True)
    timestamp = datetime.now().strftime("%Y%m%d_%H%M%S")

    archived = []
    for source in live_files:
        source = Path(source)
        if source.exists():
            destination = HISTORY_DIR / f"{source.stem}_{timestamp}{source.suffix}"
            shutil.copy2(source, destination)
            archived.append(destination)

    return archived
