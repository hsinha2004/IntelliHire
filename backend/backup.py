"""Writes a backup to stdout: every collection as mongorestore-compatible .bson plus the uploaded PDFs, in one tar.gz.

Server (see ops/backup.sh):  docker compose exec -T backend python backup.py > backup.tar.gz
Restore:  tar xzf backup.tar.gz && mongorestore --uri "$MONGO_URI" dump/  (and copy uploads/ back into the volume)
"""
import io
import os
import sys
import tarfile

from bson import encode
from dotenv import load_dotenv
from pymongo import MongoClient

load_dotenv()
db_name = os.getenv("MONGO_DB", "intellihire")
db = MongoClient(os.getenv("MONGO_URI") or "mongodb://localhost:27017").get_database(db_name)

with tarfile.open(fileobj=sys.stdout.buffer, mode="w|gz") as tar:
    for name in db.list_collection_names():
        # shortcut: holds one collection in memory; stream per document once a collection passes a few hundred MB.
        data = b"".join(encode(doc) for doc in db[name].find())
        info = tarfile.TarInfo(f"dump/{db_name}/{name}.bson")
        info.size = len(data)
        tar.addfile(info, io.BytesIO(data))
    for pdf in sorted(os.listdir("uploads")) if os.path.isdir("uploads") else ():
        try:
            tar.add(f"uploads/{pdf}")
        except FileNotFoundError:  # deleted since the list was made; the rest still needs its backup
            pass
