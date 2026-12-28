"""A small in-memory model of the parts of PyMongo's `MongoClient` that the driver and the generated runtime use: database
commands (`ping`, `buildInfo`, `listCollections`, `listDatabases`, `create`, `drop`, `collMod`, `insert`, `update`, `delete`,
`createSearchIndexes`, `updateSearchIndex`, `dropSearchIndex`) and aggregations (`$listSearchIndexes`, `$match` with
`$count`, and the probes `$vectorSearch` and `$search` followed by `$count`).

mongot is modelled where visibility depends on it (D26): a search index answers a probe for a write only after
`lag` further polls, and an updated index keeps its old definition READY and queryable for `definition_lag` polls before
its `latestDefinitionVersion` advances (MongoDB's documented behaviour while a new definition builds). No MongoDB engine
is needed."""

from __future__ import annotations

import copy
from typing import Any

from pymongo import MongoClient
from pymongo.errors import OperationFailure

VERSION = "9.0.4"


def _failure(code: int, name: str, message: str) -> OperationFailure:
    return OperationFailure(message, code, {"ok": 0, "errmsg": message, "code": code, "codeName": name})


class FakeCollectionState:
    def __init__(self) -> None:
        self.documents: dict[Any, dict[str, Any]] = {}
        self.indexes: dict[str, dict[str, Any]] = {}
        self.seen: dict[str, set[Any]] = {}
        """Per search index: the keys mongot shows (it catches up `lag` polls after a write)."""
        self.pending: dict[str, int] = {}


class FakeMongoClient(MongoClient):  # type: ignore[misc]
    """Subclasses MongoClient so that `wrap`'s type check accepts it; nothing of MongoClient's own state is used."""

    def __init__(self, host: Any = None, **settings: Any) -> None:  # noqa: D107 - MongoClient's own init is not called
        self.host_given = host
        self.settings = settings
        self.closed = False
        self.databases: dict[str, dict[str, FakeCollectionState]] = {}
        self.commands: list[tuple[str, dict[str, Any]]] = []
        self.lag = 0
        self.definition_lag = 0
        self.polls = 0
        self.fail_with: OperationFailure | None = None

    # MongoClient's attributes the code under test reads
    def __getitem__(self, name: str) -> FakeDatabase:
        if self.closed:
            from pymongo.errors import InvalidOperation
            raise InvalidOperation("Cannot use MongoClient after close")
        return FakeDatabase(self, name)

    def __getattr__(self, name: str) -> Any:
        if name == "admin":
            return self["admin"]
        raise AttributeError(name)

    def close(self) -> None:
        self.closed = True

    def __repr__(self) -> str:
        return "FakeMongoClient()"

    def __del__(self) -> None:
        pass


class FakeDatabase:
    def __init__(self, client: FakeMongoClient, name: str) -> None:
        self.client = client
        self.name = name

    def __getitem__(self, name: str) -> FakeCollection:
        return FakeCollection(self, name)

    def _collections(self) -> dict[str, FakeCollectionState]:
        return self.client.databases.setdefault(self.name, {})

    def command(self, document: Any, session: Any = None, **_: Any) -> dict[str, Any]:
        client = self.client
        if isinstance(document, str):
            document = {document: 1}
        document = dict(document)
        verb = next(iter(document))
        client.commands.append((self.name, copy.deepcopy(document)))
        if client.fail_with is not None:
            raise client.fail_with
        collections = self._collections()
        name = document[verb]
        if verb == "ping":
            return {"ok": 1.0}
        if verb == "buildInfo":
            return {"version": VERSION, "ok": 1.0}
        if verb == "listDatabases":
            return {"databases": [{"name": n} for n in sorted(client.databases)], "ok": 1.0}
        if verb == "listCollections":
            wanted = (document.get("filter") or {}).get("name", {}).get("$eq")
            batch = [{"name": n, "type": "collection", "options": {}} for n in sorted(collections)
                     if wanted is None or n == wanted]
            return {"cursor": {"firstBatch": batch, "id": 0}, "ok": 1.0}
        if verb == "create":
            if name in collections:
                raise _failure(48, "NamespaceExists", f"Collection {self.name}.{name} already exists.")
            collections[name] = FakeCollectionState()
            return {"ok": 1.0}
        if verb == "drop":
            if name not in collections:
                return {"ok": 1.0}  # MongoDB 7 and later: dropping a missing collection succeeds
            del collections[name]
            return {"ok": 1.0}
        state = collections.get(name) if isinstance(name, str) else None
        if verb in ("collMod", "updateSearchIndex", "dropSearchIndex") and state is None:
            raise _failure(26, "NamespaceNotFound", f"ns does not exist: {self.name}.{name}")
        assert isinstance(name, str)
        state = collections.setdefault(name, FakeCollectionState())
        if verb == "collMod":
            return {"ok": 1.0}
        if verb == "createSearchIndexes":
            for index in document["indexes"]:
                state.indexes[index["name"]] = {"name": index["name"], "type": index.get("type", "search"),
                                                "status": "READY", "queryable": True,
                                                "latestDefinitionVersion": {"version": 0},
                                                "latestDefinition": index["definition"]}
                state.seen[index["name"]] = set(state.documents)
            return {"indexesCreated": [{"name": i["name"]} for i in document["indexes"]], "ok": 1.0}
        if verb == "updateSearchIndex":
            index = state.indexes[document["name"]]
            index["next"] = (index["latestDefinitionVersion"]["version"] + 1, document["definition"],
                             client.definition_lag)
            return {"ok": 1.0}
        if verb == "dropSearchIndex":
            state.indexes.pop(document["name"], None)
            return {"ok": 1.0}
        if verb == "insert":
            written = 0
            errors = []
            for position, item in enumerate(document["documents"]):
                if item["_id"] in state.documents:
                    errors.append({"index": position, "code": 11000, "errmsg": "E11000 duplicate key error"})
                    if document.get("ordered", True):
                        break
                    continue
                state.documents[item["_id"]] = dict(item)
                written += 1
            self._written(state)
            answer: dict[str, Any] = {"n": written, "ok": 1.0}
            if errors:
                answer["writeErrors"] = errors
            return answer
        if verb == "update":
            matched = 0
            for update in document["updates"]:
                keys = self._keys(state, update["q"])
                for key in keys:
                    change = update["u"]
                    if "$set" in change:
                        state.documents[key].update(change["$set"])
                    matched += 1
            self._written(state)
            return {"n": matched, "nModified": matched, "ok": 1.0}
        if verb == "delete":
            removed = 0
            for delete in document["deletes"]:
                for key in self._keys(state, delete["q"]):
                    del state.documents[key]
                    removed += 1
            self._written(state)
            return {"n": removed, "ok": 1.0}
        raise _failure(59, "CommandNotFound", f"no such command: '{verb}'")

    def _written(self, state: FakeCollectionState) -> None:
        for index in state.indexes:
            state.pending[index] = self.client.lag

    @staticmethod
    def _keys(state: FakeCollectionState, query: dict[str, Any]) -> list[Any]:
        if not query:
            return list(state.documents)
        wanted = query.get("_id", {})
        if isinstance(wanted, dict) and "$in" in wanted:
            return [key for key in wanted["$in"] if key in state.documents]
        if isinstance(wanted, dict) and "$eq" in wanted:
            return [wanted["$eq"]] if wanted["$eq"] in state.documents else []
        return [key for key, document in state.documents.items()
                if all(document.get(field) == value for field, value in query.items())]


class FakeCollection:
    def __init__(self, database: FakeDatabase, name: str) -> None:
        self.database = database
        self.name = name

    def aggregate(self, pipeline: list[dict[str, Any]], session: Any = None, **_: Any) -> list[dict[str, Any]]:
        client = self.database.client
        client.polls += 1
        state = self.database._collections().get(self.name)
        first = pipeline[0] if pipeline else {}
        if "$listSearchIndexes" in first:
            if state is None:
                return []
            wanted = first["$listSearchIndexes"].get("name")
            found = []
            for index in state.indexes.values():
                if "next" in index:
                    version, definition, left = index["next"]
                    if left <= 0:
                        index["latestDefinitionVersion"] = {"version": version}
                        index["latestDefinition"] = definition
                        del index["next"]
                    else:
                        index["next"] = (version, definition, left - 1)
                if wanted is None or index["name"] == wanted:
                    found.append({k: copy.deepcopy(v) for k, v in index.items() if k != "next"})
            return found
        if state is None:
            return []  # MongoDB: an aggregation on a missing collection returns no documents
        if "$vectorSearch" in first or "$search" in first:
            stage = first.get("$vectorSearch") or first.get("$search") or {}
            index = stage.get("index")
            if state.pending.get(index, 0) > 0:
                state.pending[index] -= 1
            else:
                state.seen[index] = set(state.documents)
            seen = state.seen.get(index, set())
            condition = stage.get("filter") or {}
            if "in" in stage:
                keys = set(stage["in"]["value"])
                n = len(keys & seen)
            elif "equals" in stage:
                n = sum(1 for key in seen if key in state.documents
                        and state.documents[key].get(stage["equals"]["path"]) == stage["equals"]["value"])
            elif "_id" in condition:
                n = len(set(condition["_id"]["$in"]) & seen)
            else:
                stamp = condition.get("vecdsl_stamp", {}).get("$eq")
                n = sum(1 for key in seen if key in state.documents and state.documents[key].get("vecdsl_stamp") == stamp)
            return [{"n": n}] if n else []
        documents = list(state.documents.values())
        for stage in pipeline:
            if "$match" in stage:
                condition = stage["$match"]
                documents = [d for d in documents if all(_matches(d, f, v) for f, v in condition.items())]
            elif "$count" in stage:
                return [{stage["$count"]: len(documents)}] if documents else []
        return documents


def _matches(document: dict[str, Any], field: str, value: Any) -> bool:
    present = document.get(field)
    if not isinstance(value, dict):
        return bool(present == value)
    if "$eq" in value:
        return bool(present == value["$eq"])
    if "$in" in value:
        return present in value["$in"]
    if "$type" in value:
        return isinstance(present, list)
    if "$exists" in value:
        return (field in document) == bool(value["$exists"])
    return bool(present == value)
