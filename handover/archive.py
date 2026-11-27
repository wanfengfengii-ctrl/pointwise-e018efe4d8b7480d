import json
from dataclasses import dataclass

from protocol import canonical


@dataclass(frozen=True)
class ArchivedCollection:
    collection_id: str
    class_id: str
    items: list[dict]

    def to_wire(self):
        return {
            "status": "collected",
            "collection_id": self.collection_id,
            "class_id": self.class_id,
            "items": self.items,
        }


def ensure_archive_schema(database):
    database.executescript("""
        CREATE TABLE IF NOT EXISTS collections (
            collection_id TEXT PRIMARY KEY,
            class_id TEXT NOT NULL
        );
        CREATE TABLE IF NOT EXISTS collection_items (
            collection_id TEXT NOT NULL REFERENCES collections (collection_id),
            position INTEGER NOT NULL,
            product_id TEXT NOT NULL UNIQUE,
            item TEXT NOT NULL,
            PRIMARY KEY (collection_id, position)
        );
    """)


def store_archive(database, archive):
    database.execute("INSERT INTO collections VALUES (?, ?)", (archive.collection_id, archive.class_id))
    database.executemany("INSERT INTO collection_items VALUES (?, ?, ?, ?)", (
        (archive.collection_id, position, item["product_id"], canonical(item))
        for position, item in enumerate(archive.items)
    ))


def get_archive(database, collection_id):
    row = database.execute(
        "SELECT class_id FROM collections WHERE collection_id = ?", (collection_id,)
    ).fetchone()
    if row is None:
        return None
    items = database.execute("""
        SELECT item FROM collection_items WHERE collection_id = ? ORDER BY position
    """, (collection_id,))
    return ArchivedCollection(collection_id, row["class_id"], [json.loads(item["item"]) for item in items])


def find_collection_for_product(database, product_id):
    row = database.execute(
        "SELECT collection_id FROM collection_items WHERE product_id = ?", (product_id,)
    ).fetchone()
    return row["collection_id"] if row is not None else None
