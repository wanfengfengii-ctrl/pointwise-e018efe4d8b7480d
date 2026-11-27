from handover.archive import get_archive
from protocol import Problem


def lookup_collection(database, collection_id):
    archive = get_archive(database, collection_id)
    if archive is None:
        raise Problem(404, "collection_not_found", f"no archive for collection {collection_id}")
    return archive.to_wire()
