"""Server targets of the kit: which connection URLs name a shared server, and the reset between cases.

A case (or a recording) against an embedded target gets a fresh instance: an in-memory database or a fresh folder
(`{tmp}`, ADAPTER.md). A server is shared by every case of a run, so the kit takes an inventory of the server's objects
before the case and drops what the case created after it (collections and aliases on Qdrant; tables, views, text
search configurations and databases on PostgreSQL; databases, collections, aliases and snapshots on Milvus; indices,
aliases, data streams, index and component templates, ingest pipelines, snapshot repositories, snapshot lifecycle
policies and roles on Elasticsearch, never a system object whose name starts with "."; databases and their
collections on Chroma, in the tenant `default_tenant`; collections, aliases and the tenants of multi-tenant collections
on Weaviate; indices, aliases, index and component templates, ingest and search pipelines, snapshot repositories and
their snapshots, snapshot management policies and roles on OpenSearch, never a system object whose name starts with "."
and never a reserved, static or hidden role; query-engine indexes, their aliases, keys and ACL users on Redis, where the
keys are listed with SCAN before and after the case and only new keys are deleted, never with FLUSHALL or FLUSHDB;
databases, collections, views, ordinary and search indexes, users and roles on MongoDB, never in `admin`, `config`,
`local` or mongot's `__mdb_internal...` databases, where a database is dropped only when the case created it; and on Vespa the deployed application, compared by
its active session and its document count per type: when a case changed them on a node that had no application before,
the reset deletes the documents of every deployed type and removes the application, then waits until it is gone; a node
that runs an application that is not a vecDSL package is refused before the case); on Oracle the objects of the
connecting user's schema only (tables, views, indexes, vector and Oracle Text indexes included, sequences, Oracle Text
preferences, and the roles the user created, which `USER_ROLE_PRIVS` lists with the admin option), never another
schema and never a table or index Oracle creates for an index (`DR$...`, `VECTOR$...`, `SYS_...`, `ISEQ$$_...`, the
recycle bin); and on Pinecone the project's indexes, where only an index created after the inventory is deleted (and
the reset waits until it is gone), never one that existed.
Objects that existed before the case are left alone; a case that drops one of them is not repaired.
Credentials come from the environment variables the drivers read by default (`VECDSL_QDRANT_API_KEY`,
`VECDSL_PGVECTOR_PASSWORD`, `VECDSL_MILVUS_TOKEN`, `VECDSL_ELASTICSEARCH_API_KEY` or the password of user `elastic` in
`VECDSL_ELASTICSEARCH_PASSWORD`, `VECDSL_CHROMA_TOKEN`, `VECDSL_WEAVIATE_API_KEY`, the password of user `admin` (or of
`VECDSL_OPENSEARCH_USER`) in `VECDSL_OPENSEARCH_PASSWORD`, the password of the default user (or of `VECDSL_REDIS_USER`)
in `VECDSL_REDIS_PASSWORD`, the user in `VECDSL_MONGODB_USER` and its password in `VECDSL_MONGODB_PASSWORD`, a Vespa bearer
token in `VECDSL_VESPA_TOKEN`, the Oracle user in `VECDSL_ORACLEDB_USER` (default VECDSL) and its password in
`VECDSL_ORACLEDB_PASSWORD`, the Pinecone API key in `VECDSL_PINECONE_API_KEY`) and are never written to a report or a log. Vespa's config server is
`VECDSL_VESPA_CONFIG_URL`, default the URL's host with port 19071, as in the generated programs. Weaviate's gRPC port is `VECDSL_WEAVIATE_GRPC_PORT` (default 50051), as in the generated programs.

What a reset cannot reach: Chroma has no API that lists or deletes tenants (a tenant the case created stays; the
generated programs never create one), Weaviate none that deletes a backup (the kit's programs make none), and Redis none
that deletes a synonym group (FT.SYNUPDATE adds terms, nothing removes them; a group goes with its index, so only a group
added to an index that existed before the case stays; the samples create none). OpenSearch's ML Commons models and
model groups are not listed: no sample registers one.

Used by tools/python_adapter.py (between Execute cases) and tools/record_results.py (after a recording).
"""

from __future__ import annotations

import os
import time
from collections.abc import Iterator
from contextlib import contextmanager
from typing import Any

QDRANT_KEY = "VECDSL_QDRANT_API_KEY"
PG_PASSWORD = "VECDSL_PGVECTOR_PASSWORD"
MILVUS_TOKEN = "VECDSL_MILVUS_TOKEN"
ES_PASSWORD = "VECDSL_ELASTICSEARCH_PASSWORD"
ES_API_KEY = "VECDSL_ELASTICSEARCH_API_KEY"
ES_USER = "elastic"
CHROMA_TOKEN = "VECDSL_CHROMA_TOKEN"
CHROMA_TENANT = "default_tenant"
WEAVIATE_KEY = "VECDSL_WEAVIATE_API_KEY"
WEAVIATE_GRPC_PORT = "VECDSL_WEAVIATE_GRPC_PORT"
OS_PASSWORD = "VECDSL_OPENSEARCH_PASSWORD"
OS_USER_ENV = "VECDSL_OPENSEARCH_USER"
OS_USER = "admin"
REDIS_PASSWORD = "VECDSL_REDIS_PASSWORD"
REDIS_USER_ENV = "VECDSL_REDIS_USER"
MONGODB_USER_ENV = "VECDSL_MONGODB_USER"
MONGODB_PASSWORD = "VECDSL_MONGODB_PASSWORD"
MONGODB_SYSTEM = ("admin", "config", "local")
"""MongoDB databases the kit never lists, writes to or drops; also every `__mdb_internal...` database (MongoDB 9 keeps
mongot's search index catalog in `__mdb_internal_search`)."""
MONGODB_INTERNAL = "__mdb_internal"
MONGODB_GONE = (26, 27)
"""NamespaceNotFound and IndexNotFound: a drop of what is already gone (mongot drops search indexes asynchronously)."""
VESPA_CONFIG_URL = "VECDSL_VESPA_CONFIG_URL"
VESPA_TOKEN = "VECDSL_VESPA_TOKEN"
VESPA_GONE_SECONDS = 300.0
ORACLEDB_USER_ENV = "VECDSL_ORACLEDB_USER"
ORACLEDB_USER = "VECDSL"
ORACLEDB_PASSWORD = "VECDSL_ORACLEDB_PASSWORD"
ORACLEDB_GENERATED = ("DR$", "DR#", "VECTOR$", "SYS_", "ISEQ$$_", "BIN$", "MLOG$_", "RUPD$_")
"""Prefixes of objects Oracle creates itself (Oracle Text index tables, vector index auxiliary tables, system-named
constraints, LOB and identity objects, the recycle bin, materialized view logs): never in the inventory."""
PINECONE_API_KEY = "VECDSL_PINECONE_API_KEY"
PINECONE_GONE_SECONDS = 300.0
"""How long the reset waits until a removed Vespa application is gone."""


def vendor_part(url: str) -> tuple[str, str]:
    """`vecdsl:<vendor>:<part>` split into vendor and part ("" and the URL when it is not a VDBC URL)."""
    if url.startswith("vecdsl:") and url.count(":") >= 2:
        _, vendor, part = url.split(":", 2)
        return vendor, part
    return "", url


def is_server(url: str) -> bool:
    """True when the URL names a server shared by the cases of a run (Qdrant, Milvus, Elasticsearch, Chroma, Weaviate,
    OpenSearch and Vespa over HTTP or gRPC, PostgreSQL, Redis, MongoDB), false for an embedded instance (`:memory:`, a file, a folder, `{tmp}`,
    qdrant-client's local mode, Milvus Lite). Oracle (an Easy Connect string) and Pinecone (a project's control plane)
    are always servers."""
    vendor, part = vendor_part(url)
    if vendor in ("qdrant", "milvus", "elasticsearch", "chroma", "weaviate", "opensearch"):
        return part.startswith(("http://", "https://"))
    if vendor == "redis":
        return part.startswith(("redis://", "rediss://"))
    if vendor == "mongodb":
        return part.startswith(("mongodb://", "mongodb+srv://"))
    if vendor == "vespa":
        return part.startswith(("http://", "https://"))
    if vendor == "pgvector":
        return part.startswith(("postgresql://", "postgres://"))
    if vendor == "oracledb":
        return bool(part) and "://" not in part  # an Easy Connect string host:port/service: always a server
    if vendor == "pinecone":
        return part.startswith(("http://", "https://"))
    return False


def _qdrant(part: str) -> Any:
    from qdrant_client import QdrantClient

    return QdrantClient(url=part, api_key=os.environ.get(QDRANT_KEY) or None, timeout=60)


def _pg(part: str, database: str | None = None) -> Any:
    import psycopg
    from urllib.parse import urlparse, urlunparse

    if database is not None:
        parsed = urlparse(part)
        part = urlunparse(parsed._replace(path="/" + database))
    return psycopg.connect(part, password=os.environ.get(PG_PASSWORD), autocommit=True)


def _milvus(part: str, database: str | None = None) -> Any:
    from pymilvus import MilvusClient  # type: ignore[import-untyped]

    options: dict[str, Any] = {"uri": part, "timeout": 60}
    token = os.environ.get(MILVUS_TOKEN)
    if token:
        options["token"] = token
    if database:
        options["db_name"] = database
    return MilvusClient(**options)


def _es(part: str) -> Any:
    from elasticsearch import Elasticsearch

    options: dict[str, Any] = {"request_timeout": 60, "max_retries": 0}
    if os.environ.get(ES_API_KEY):
        options["api_key"] = os.environ[ES_API_KEY]
    elif os.environ.get(ES_PASSWORD) is not None:
        options["basic_auth"] = (ES_USER, os.environ[ES_PASSWORD])
    return Elasticsearch(part, **options)


def _chroma(part: str, database: str | None = None) -> Any:
    """A chromadb-client client of the server (`database` None: the admin client)."""
    import chromadb
    from chromadb.config import Settings
    from urllib.parse import urlsplit

    endpoint = urlsplit(part)
    ssl = endpoint.scheme == "https"
    port = endpoint.port or (443 if ssl else 8000)
    token = os.environ.get(CHROMA_TOKEN)
    headers = {"Authorization": f"Bearer {token}"} if token else None
    if database is None:
        return chromadb.AdminClient(Settings(chroma_api_impl="chromadb.api.fastapi.FastAPI",
                                             chroma_server_host=endpoint.hostname or "localhost",
                                             chroma_server_http_port=port, chroma_server_ssl_enabled=ssl,
                                             chroma_server_headers=headers))
    return chromadb.HttpClient(host=endpoint.hostname or "localhost", port=port, ssl=ssl, headers=headers,
                               tenant=CHROMA_TENANT, database=database)


def _chroma_inventory(part: str) -> dict[str, list[str]]:
    admin = _chroma(part)
    found = {"databases": sorted(d["name"] for d in admin.list_databases(tenant=CHROMA_TENANT))}
    for database in found["databases"]:
        client = _chroma(part, database)
        try:
            found[f"{database}/collections"] = sorted(c.name for c in client.list_collections())
        finally:
            client.close()
    return found


def _weaviate(part: str) -> Any:
    import weaviate
    from urllib.parse import urlsplit
    from weaviate.classes.init import AdditionalConfig, Auth, Timeout

    endpoint = urlsplit(part)
    secure = endpoint.scheme == "https"
    host = endpoint.hostname or "localhost"
    key = os.environ.get(WEAVIATE_KEY)
    return weaviate.connect_to_custom(http_host=host, http_port=endpoint.port or (443 if secure else 80),
                                      http_secure=secure, grpc_host=host,
                                      grpc_port=int(os.environ.get(WEAVIATE_GRPC_PORT) or 50051), grpc_secure=secure,
                                      auth_credentials=Auth.api_key(key) if key else None,
                                      # explicit timeouts as for the other vendors (60 s): the client's defaults (query
                                      # 30 s) are too short to delete a collection of 100000 objects on a busy server
                                      additional_config=AdditionalConfig(timeout=Timeout(init=30, query=120, insert=300)))


def _weaviate_retry(action: Any, exists: Any, attempts: int = 3) -> None:
    """Run an idempotent delete; after a timeout, run it again while the object still exists (a late success is fine)."""
    for attempt in range(1, attempts + 1):
        try:
            action()
            return
        except Exception as error:  # weaviate's timeout classes differ across 4.x releases: decide by name and message
            timed_out = "Timeout" in type(error).__name__ or "timed out" in str(error)
            if not timed_out:
                raise
            if not exists():
                return
            if attempt == attempts:
                raise
            time.sleep(2 * attempt)


def _weaviate_inventory(part: str) -> dict[str, list[str]]:
    client = _weaviate(part)
    try:
        configs = client.collections.list_all(simple=False)
        found = {"collections": sorted(configs),
                 "aliases": sorted(f"{a.alias}@{a.collection}" for a in client.alias.list_all().values())}
        tenants: list[str] = []
        for name, config in configs.items():
            if config.multi_tenancy_config.enabled:
                tenants += [f"{tenant}@{name}" for tenant in client.collections.use(name).tenants.get()]
        found["tenants"] = sorted(tenants)
        return found
    finally:
        client.close()


def _es_get(client: Any, path: str) -> Any:
    """GET a path; None when the server has no such API or object (404)."""
    from elasticsearch import ApiError

    try:
        return client.perform_request("GET", path, headers={"accept": "application/json"}).body
    except ApiError as error:
        if error.meta.status in (400, 404):
            return None
        raise


def _visible(name: str) -> bool:
    """Elasticsearch system and hidden objects (a leading ".") are never the kit's."""
    return not name.startswith(".")


def _es_inventory(part: str) -> dict[str, list[str]]:
    client = _es(part)
    try:
        indices = _es_get(client, "/_cat/indices?format=json&expand_wildcards=open,closed&h=index") or []
        aliases = _es_get(client, "/_cat/aliases?format=json&h=alias,index") or []
        streams = (_es_get(client, "/_data_stream") or {}).get("data_streams", [])
        templates = (_es_get(client, "/_index_template") or {}).get("index_templates", [])
        components = (_es_get(client, "/_component_template") or {}).get("component_templates", [])
        pipelines = _es_get(client, "/_ingest/pipeline") or {}
        repositories = _es_get(client, "/_snapshot") or {}
        policies = _es_get(client, "/_slm/policy") or {}
        roles = _es_get(client, "/_security/role") or {}
        return {
            "indices": sorted(i["index"] for i in indices if _visible(i["index"])),
            "aliases": sorted(f"{a['alias']}@{a['index']}" for a in aliases if _visible(a["alias"])),
            "data streams": sorted(s["name"] for s in streams if _visible(s["name"])),
            "index templates": sorted(t["name"] for t in templates if _visible(t["name"])),
            "component templates": sorted(c["name"] for c in components if _visible(c["name"])),
            "ingest pipelines": sorted(n for n in pipelines if _visible(n)),
            "snapshot repositories": sorted(n for n in repositories if _visible(n)),
            "snapshot lifecycle policies": sorted(n for n in policies if _visible(n)),
            "roles": sorted(n for n, r in roles.items() if _visible(n) and not (r.get("metadata") or {}).get(
                "_reserved")),
        }
    finally:
        client.close()


_ES_DROP = (
    # what a name of each kind is dropped with, in this order: aliases before their indices, data streams before
    # their templates, policies before their repositories
    ("aliases", lambda name: "/" + name.split("@", 1)[1] + "/_alias/" + name.split("@", 1)[0]),
    ("snapshot lifecycle policies", lambda name: f"/_slm/policy/{name}"),
    ("data streams", lambda name: f"/_data_stream/{name}"),
    ("indices", lambda name: f"/{name}"),
    ("index templates", lambda name: f"/_index_template/{name}"),
    ("component templates", lambda name: f"/_component_template/{name}"),
    ("ingest pipelines", lambda name: f"/_ingest/pipeline/{name}"),
    ("snapshot repositories", lambda name: f"/_snapshot/{name}"),
    ("roles", lambda name: f"/_security/role/{name}"),
)


_ES_SINGULAR = {"aliases": "alias", "snapshot lifecycle policies": "snapshot lifecycle policy", "data streams": "data stream",
                "indices": "index", "index templates": "index template", "component templates": "component template",
                "ingest pipelines": "ingest pipeline", "snapshot repositories": "snapshot repository", "roles": "role"}


def _os(part: str) -> Any:
    from opensearchpy import OpenSearch

    options: dict[str, Any] = {"timeout": 60, "max_retries": 0}
    if os.environ.get(OS_PASSWORD) is not None:
        options["http_auth"] = (os.environ.get(OS_USER_ENV) or OS_USER, os.environ[OS_PASSWORD])
    return OpenSearch(hosts=[part], **options)


def _os_get(client: Any, path: str) -> Any:
    """GET a path; None when the server has no such API or object (400 or 404)."""
    from opensearchpy import TransportError

    try:
        return client.transport.perform_request("GET", path, headers={"accept": "application/json"})
    except TransportError as error:
        if error.status_code in (400, 404):
            return None
        raise


def _os_inventory(part: str) -> dict[str, list[str]]:
    client = _os(part)
    try:
        indices = _os_get(client, "/_cat/indices?format=json&expand_wildcards=open,closed&h=index") or []
        aliases = _os_get(client, "/_cat/aliases?format=json&h=alias,index") or []
        templates = (_os_get(client, "/_index_template") or {}).get("index_templates", [])
        components = (_os_get(client, "/_component_template") or {}).get("component_templates", [])
        ingest = _os_get(client, "/_ingest/pipeline") or {}
        search = _os_get(client, "/_search/pipeline") or {}
        repositories = _os_get(client, "/_snapshot") or {}
        snapshots: list[str] = []
        for repository in repositories:
            if _visible(repository):
                listed = (_os_get(client, f"/_snapshot/{repository}/_all") or {}).get("snapshots", [])
                snapshots += [f"{s['snapshot']}@{repository}" for s in listed if _visible(s["snapshot"])]
        policies = (_os_get(client, "/_plugins/_sm/policies") or {}).get("policies", [])
        roles = _os_get(client, "/_plugins/_security/api/roles") or {}
        return {
            "indices": sorted(i["index"] for i in indices if _visible(i["index"])),
            "aliases": sorted(f"{a['alias']}@{a['index']}" for a in aliases if _visible(a["alias"])),
            "index templates": sorted(t["name"] for t in templates if _visible(t["name"])),
            "component templates": sorted(c["name"] for c in components if _visible(c["name"])),
            "ingest pipelines": sorted(n for n in ingest if _visible(n)),
            "search pipelines": sorted(n for n in search if _visible(n)),
            "snapshot repositories": sorted(n for n in repositories if _visible(n)),
            "snapshots": sorted(snapshots),
            "snapshot management policies": sorted(str(p.get("_id")) for p in policies if _visible(str(p.get("_id")))),
            "roles": sorted(n for n, r in roles.items() if _visible(n) and isinstance(r, dict) and not (
                r.get("reserved") or r.get("static") or r.get("hidden"))),
        }
    finally:
        client.close()


_OS_DROP = (
    # what a name of each kind is dropped with, in this order: aliases before their indices, policies and snapshots
    # before their repositories
    ("aliases", lambda name: "/" + name.split("@", 1)[1] + "/_alias/" + name.split("@", 1)[0]),
    ("snapshot management policies", lambda name: f"/_plugins/_sm/policies/{name}"),
    ("snapshots", lambda name: f"/_snapshot/{name.split('@', 1)[1]}/{name.split('@', 1)[0]}"),
    ("indices", lambda name: f"/{name}"),
    ("index templates", lambda name: f"/_index_template/{name}"),
    ("component templates", lambda name: f"/_component_template/{name}"),
    ("ingest pipelines", lambda name: f"/_ingest/pipeline/{name}"),
    ("search pipelines", lambda name: f"/_search/pipeline/{name}"),
    ("snapshot repositories", lambda name: f"/_snapshot/{name}"),
    ("roles", lambda name: f"/_plugins/_security/api/roles/{name}"),
)


_OS_SINGULAR = {"aliases": "alias", "snapshot management policies": "snapshot management policy",
                "snapshots": "snapshot", "indices": "index", "index templates": "index template",
                "component templates": "component template", "ingest pipelines": "ingest pipeline",
                "search pipelines": "search pipeline", "snapshot repositories": "snapshot repository",
                "roles": "role"}


def _redis(part: str) -> Any:
    import redis
    from urllib.parse import urlsplit

    endpoint = urlsplit(part)
    return redis.Redis(host=endpoint.hostname or "127.0.0.1", port=endpoint.port or 6379, db=0,
                       username=os.environ.get(REDIS_USER_ENV) or None, password=os.environ.get(REDIS_PASSWORD),
                       ssl=endpoint.scheme == "rediss", decode_responses=True, protocol=2, socket_timeout=60)


def _redis_keys(client: Any) -> list[str]:
    """Every key of database 0 (SCAN, never KEYS)."""
    return sorted(set(client.scan_iter(count=1000)))


def _redis_inventory(part: str) -> dict[str, list[str]]:
    client = _redis(part)
    try:
        indexes = sorted(client.execute_command("FT._LIST"))
        aliases: list[str] = []
        synonyms: list[str] = []
        for index in indexes:
            aliases += [f"{alias}@{index}" for alias in client.execute_command("FT.ALIASLIST", index) or []]
            dump = client.execute_command("FT.SYNDUMP", index) or []
            groups = {group for groups in (dump[1::2] if isinstance(dump, list) else dump.values()) for group in groups}
            synonyms += [f"{group}@{index}" for group in groups]
        return {"indexes": indexes, "aliases": sorted(aliases), "synonym groups": sorted(synonyms),
                "keys": _redis_keys(client), "users": sorted(client.execute_command("ACL", "USERS"))}
    finally:
        client.close()


def _mongo(part: str) -> Any:
    """A PyMongo client of the server with the credentials the driver reads by default (authSource admin)."""
    from pymongo import MongoClient

    options: dict[str, Any] = {"serverSelectionTimeoutMS": 60000, "appname": "vecdsl-tck"}
    user = os.environ.get(MONGODB_USER_ENV)
    if user:
        options.update(username=user, password=os.environ.get(MONGODB_PASSWORD), authSource="admin")
    return MongoClient(part, **options)


def _mongo_inventory(part: str) -> dict[str, list[str]]:
    """Databases other than admin, config and local; per database its collections and views (never system.*), the
    ordinary indexes and search indexes of each collection (`index@collection`), and its users and roles."""
    client = _mongo(part)
    try:
        databases = sorted(name for name in client.list_database_names()
                           if name not in MONGODB_SYSTEM and not name.startswith(MONGODB_INTERNAL))
        found: dict[str, list[str]] = {"databases": databases}
        for database in databases:
            db = client[database]
            collections: list[str] = []
            views: list[str] = []
            for entry in db.list_collections():
                name = str(entry["name"])
                if name.startswith("system."):
                    continue
                (views if entry.get("type") == "view" else collections).append(name)
            indexes: list[str] = []
            search: list[str] = []
            for collection in collections:
                indexes += [f"{index['name']}@{collection}" for index in db[collection].list_indexes()
                            if index["name"] != "_id_"]
                try:
                    search += [f"{index['name']}@{collection}" for index in
                               db[collection].aggregate([{"$listSearchIndexes": {}}])]
                except Exception:  # noqa: BLE001 - a deployment without mongot has no search indexes to reset
                    pass
            found[f"{database}/collections"] = sorted(collections)
            found[f"{database}/views"] = sorted(views)
            found[f"{database}/indexes"] = sorted(indexes)
            found[f"{database}/search indexes"] = sorted(search)
            found[f"{database}/users"] = sorted(str(u["user"]) for u in db.command("usersInfo").get("users", []))
            found[f"{database}/roles"] = sorted(str(r["role"]) for r in db.command("rolesInfo").get("roles", []))
        return found
    finally:
        client.close()


def _vespa(part: str) -> Any:
    """The generated runtime's client of the node (the driver distribution ships the runtime)."""
    import vecdsl_vespa_runtime as runtime  # type: ignore[import-untyped]
    from urllib.parse import urlsplit

    endpoint = urlsplit(part)
    config = os.environ.get(VESPA_CONFIG_URL) or f"{endpoint.scheme}://{endpoint.hostname}:19071"
    return runtime.Client(part, config, os.environ.get(VESPA_TOKEN) or None, 60.0)


def _vespa_inventory(part: str) -> dict[str, list[str]]:
    """The active application (`session <id>`, or none) and the document count per deployed type (`<type>:<count>`).
    A node whose active application is not a vecDSL package (no content cluster vecdsl) is refused: the cases deploy
    whole packages, which would replace it."""
    import re

    import vecdsl_vespa_runtime as runtime

    client = _vespa(part)
    types = runtime._deployed(client)
    if types is None:
        return {"application": [], "documents": []}
    status, services = client.request("GET", client.config_url, runtime._INSTANCE + "/content/services.xml")
    if status != 200 or not isinstance(services, str) or not re.search(r"<content\b[^>]*\bid\s*=\s*[\"']vecdsl[\"']",
                                                                        services):
        raise RuntimeError("the Vespa node runs an application that is not a vecDSL package; the TCK needs a node of "
                           "its own (every case deploys whole application packages)")
    status, answer = client.request("GET", client.config_url, runtime._APPLICATION)
    generation = answer.get("generation") if status == 200 and isinstance(answer, dict) else None
    counts = [f"{name}:{runtime.count(client, {'yql': f'select * from {name} where true', 'hits': 0})}"
              for name in types]
    return {"application": [f"session {generation}"], "documents": sorted(counts)}


def _oracle(part: str) -> Any:
    """A python-oracledb connection (thin mode) as the user the driver connects as by default."""
    import oracledb

    return oracledb.connect(user=os.environ.get(ORACLEDB_USER_ENV) or ORACLEDB_USER,
                            password=os.environ.get(ORACLEDB_PASSWORD), dsn=part, tcp_connect_timeout=20)


def _oracle_own(name: str) -> bool:
    return not name.startswith(ORACLEDB_GENERATED)


_ORACLE_QUERIES = {
    "tables": "SELECT table_name FROM user_tables WHERE nested = 'NO' AND secondary = 'N' AND dropped = 'NO' AND "
              "iot_type IS NULL",
    "views": "SELECT view_name FROM user_views",
    "indexes": "SELECT index_name || '@' || table_name || ':' || index_type FROM user_indexes WHERE generated = 'N' AND "
               "index_type NOT IN ('LOB', 'IOT - TOP') AND secondary = 'N' AND dropped = 'NO'",
    "sequences": "SELECT sequence_name FROM user_sequences",
    "text preferences": "SELECT pre_name FROM ctx_user_preferences",
    "roles": "SELECT granted_role FROM user_role_privs WHERE admin_option = 'YES' AND username = USER",
}


def _oracle_inventory(part: str) -> dict[str, list[str]]:
    """The connecting user's own objects per kind (USER_* views only, so never another schema), without the objects
    Oracle creates for an index or a constraint (`ORACLEDB_GENERATED`)."""
    connection = _oracle(part)
    try:
        found: dict[str, list[str]] = {}
        with connection.cursor() as cursor:
            for kind, sql in _ORACLE_QUERIES.items():
                try:
                    cursor.execute(sql)
                    names = [str(row[0]) for row in cursor.fetchall()]
                except Exception:  # noqa: BLE001 - Oracle Text views need CTXAPP; without it there is nothing to list
                    if kind != "text preferences":
                        raise
                    names = []
                found[kind] = sorted(name for name in names if _oracle_own(name))
        return found
    finally:
        connection.close()


def _pinecone(part: str) -> Any:
    """The generated runtime's client of the project's control plane (the driver distribution ships the runtime)."""
    import vecdsl_pinecone_runtime as runtime  # type: ignore[import-untyped]

    return runtime.connect(part.rstrip("/"), os.environ.get(PINECONE_API_KEY) or "", timeout=60.0)


def _pinecone_inventory(part: str) -> dict[str, list[str]]:
    """The project's index names."""
    import vecdsl_pinecone_runtime as runtime

    client = _pinecone(part)
    try:
        listing = runtime._control(client, "GET", "/indexes") or {}
        return {"indexes": sorted(str(index["name"]) for index in listing.get("indexes", []))}
    finally:
        client.close()


def _milvus_inventory(part: str) -> dict[str, list[str]]:
    client = _milvus(part)
    found: dict[str, list[str]] = {}
    try:
        found["databases"] = sorted(client.list_databases())
    finally:
        client.close()
    for database in found["databases"]:
        client = _milvus(part, database)
        try:
            collections = sorted(client.list_collections())
            found[f"{database}/collections"] = collections
            found[f"{database}/aliases"] = sorted(
                f"{alias}@{name}" for name in collections for alias in client.list_aliases(name)["aliases"])
            snapshots: list[str] = []
            for name in collections:
                try:
                    snapshots += [f"{snapshot}@{name}" for snapshot in client.list_snapshots(collection_name=name)]
                except Exception:  # noqa: BLE001 - a server without snapshots has none to reset
                    pass
            found[f"{database}/snapshots"] = sorted(snapshots)
        finally:
            client.close()
    return found


def inventory(url: str) -> dict[str, list[str]]:
    """The server's objects the reset compares: names per kind."""
    vendor, part = vendor_part(url)
    if vendor == "milvus":
        return _milvus_inventory(part)
    if vendor == "chroma":
        return _chroma_inventory(part)
    if vendor == "weaviate":
        return _weaviate_inventory(part)
    if vendor == "elasticsearch":
        return _es_inventory(part)
    if vendor == "opensearch":
        return _os_inventory(part)
    if vendor == "redis":
        return _redis_inventory(part)
    if vendor == "mongodb":
        return _mongo_inventory(part)
    if vendor == "vespa":
        return _vespa_inventory(part)
    if vendor == "oracledb":
        return _oracle_inventory(part)
    if vendor == "pinecone":
        return _pinecone_inventory(part)
    if vendor == "qdrant":
        client = _qdrant(part)
        try:
            return {"collections": sorted(c.name for c in client.get_collections().collections),
                    "aliases": sorted(a.alias_name for a in client.get_aliases().aliases)}
        finally:
            client.close()
    if vendor == "pgvector":
        found: dict[str, list[str]] = {}
        with _pg(part) as connection:
            found["databases"] = sorted(r[0] for r in connection.execute(
                "SELECT datname FROM pg_database WHERE NOT datistemplate").fetchall())
            current = connection.execute("SELECT current_database()").fetchone()[0]
        for database in found["databases"]:
            try:
                with _pg(part, database) as connection:
                    for kind, sql in _PG_QUERIES.items():
                        found[f"{database}/{kind}"] = sorted(r[0] for r in connection.execute(sql).fetchall())
            except Exception:  # noqa: BLE001 - a database the user may not enter is not the kit's
                if database == current:
                    raise
        return found
    return {}


_PG_QUERIES = {
    "relations": "SELECT format('%I.%I', n.nspname, c.relname) || ':' || c.relkind::text FROM pg_class c JOIN pg_namespace n "
                 "ON n.oid = c.relnamespace WHERE c.relkind IN ('r', 'p', 'v', 'm', 'f') AND n.nspname NOT IN "
                 "('pg_catalog', 'information_schema') AND n.nspname NOT LIKE 'pg_toast%' AND n.nspname NOT LIKE "
                 "'pg_temp%' AND c.relispartition = false AND NOT EXISTS (SELECT 1 FROM pg_depend d WHERE d.classid = "
                 "'pg_class'::regclass AND d.objid = c.oid AND d.deptype = 'e')",
    "extensions": "SELECT format('%I', extname) FROM pg_extension WHERE extname <> 'plpgsql'",
    "tsconfigs": "SELECT format('%I.%I', n.nspname, c.cfgname) FROM pg_ts_config c JOIN pg_namespace n ON n.oid = "
                 "c.cfgnamespace WHERE n.nspname NOT IN ('pg_catalog')",
    "schemas": "SELECT format('%I', nspname) FROM pg_namespace WHERE nspname NOT IN ('pg_catalog', "
               "'information_schema', 'public') AND nspname NOT LIKE 'pg_toast%' AND nspname NOT LIKE 'pg_temp%'",
}


def reset(url: str, before: dict[str, list[str]]) -> list[str]:
    """Drop what is on the server now and was not in `before`; return what was dropped (names, never values)."""
    vendor, part = vendor_part(url)
    now = inventory(url)
    dropped: list[str] = []

    def new(kind: str) -> list[str]:
        return [name for name in now.get(kind, []) if name not in set(before.get(kind, []))]

    if vendor == "milvus":
        databases = new("databases")
        for database in now.get("databases", []):
            aliases = new(f"{database}/aliases")
            snapshots = new(f"{database}/snapshots")
            collections = new(f"{database}/collections")
            if not (aliases or snapshots or collections or database in databases):
                continue
            client = _milvus(part, database)
            try:
                for item in aliases:
                    client.drop_alias(item.split("@", 1)[0])
                    dropped.append(f"{database}: alias {item.split('@', 1)[0]}")
                for item in snapshots:
                    snapshot, collection = item.split("@", 1)
                    client.drop_snapshot(snapshot, collection)
                    dropped.append(f"{database}: snapshot {snapshot} of {collection}")
                # a new database is dropped whole, so everything in it goes (its collections first)
                for collection in now.get(f"{database}/collections", []) if database in databases else collections:
                    client.drop_collection(collection)
                    dropped.append(f"{database}: collection {collection}")
            finally:
                client.close()
        if databases:
            client = _milvus(part)
            try:
                for database in databases:
                    client.drop_database(database)
                    dropped.append(f"database {database}")
            finally:
                client.close()
        return dropped
    if vendor == "chroma":
        databases = new("databases")
        for database in now.get("databases", []):
            collections = now.get(f"{database}/collections", []) if database in databases else new(
                f"{database}/collections")
            if not collections:
                continue
            client = _chroma(part, database)
            try:
                for collection in collections:  # a new database is emptied before it is dropped
                    client.delete_collection(collection)
                    dropped.append(f"{database}: collection {collection}")
            finally:
                client.close()
        if databases:
            admin = _chroma(part)
            for database in databases:
                admin.delete_database(database, tenant=CHROMA_TENANT)
                dropped.append(f"database {database}")
        return dropped
    if vendor == "weaviate":
        client = _weaviate(part)
        try:
            collections = new("collections")
            # aliases first: dropping a collection leaves its aliases (weaviate DECISIONS.md 24)
            for item in new("aliases"):
                alias = item.split("@", 1)[0]
                _weaviate_retry(lambda: client.alias.delete(alias_name=alias),
                                lambda: client.alias.get(alias_name=alias) is not None)
                dropped.append(f"alias {alias}")
            for item in new("tenants"):
                tenant, collection = item.split("@", 1)
                if collection not in collections:  # a new collection goes with its tenants
                    client.collections.use(collection).tenants.remove([tenant])
                    dropped.append(f"tenant {tenant} of {collection}")
            for collection in collections:
                _weaviate_retry(lambda: client.collections.delete(collection),
                                lambda: client.collections.exists(collection))
                dropped.append(f"collection {collection}")
        finally:
            client.close()
        return dropped
    if vendor == "elasticsearch":
        from elasticsearch import ApiError

        client = _es(part)
        try:
            for kind, path in _ES_DROP:
                for name in new(kind):
                    try:
                        client.perform_request("DELETE", path(name), headers={"accept": "application/json"})
                    except ApiError as error:
                        if error.meta.status != 404:  # gone with its index or data stream already
                            raise
                    dropped.append(f"{_ES_SINGULAR[kind]} {name.split('@', 1)[0]}")
        finally:
            client.close()
        return dropped
    if vendor == "opensearch":
        from opensearchpy import TransportError

        client = _os(part)
        try:
            for kind, path in _OS_DROP:
                for name in new(kind):
                    try:
                        client.transport.perform_request("DELETE", path(name), headers={"accept": "application/json"})
                    except TransportError as error:
                        if error.status_code != 404:  # gone with its index or repository already
                            raise
                    dropped.append(f"{_OS_SINGULAR[kind]} {name.split('@', 1)[0]}")
        finally:
            client.close()
        return dropped
    if vendor == "redis":
        client = _redis(part)
        try:
            indexes = new("indexes")
            for item in new("aliases"):
                alias, index = item.split("@", 1)
                if index not in indexes:  # a new index goes with its aliases
                    client.execute_command("FT.ALIASDEL", alias)
                    dropped.append(f"alias {alias}")
            for index in indexes:
                client.execute_command("FT.DROPINDEX", index)  # without DD: the keys are compared on their own
                dropped.append(f"index {index}")
            keys = new("keys")
            for start in range(0, len(keys), 500):
                client.unlink(*keys[start:start + 500])
            if keys:
                dropped.append(f"{len(keys)} keys ({', '.join(sorted({k.split(':', 1)[0] + ':' for k in keys})[:8])})")
            for user in new("users"):
                client.execute_command("ACL", "DELUSER", user)
                dropped.append(f"ACL user {user}")
        finally:
            client.close()
        return dropped
    if vendor == "mongodb":
        from pymongo.errors import OperationFailure

        def gone_ok(db: Any, command: dict[str, Any]) -> bool:
            try:
                db.command(command)
                return True
            except OperationFailure as error:
                if error.code in MONGODB_GONE:
                    return False
                raise

        client = _mongo(part)
        try:
            databases = new("databases")
            for database in now.get("databases", []):
                db = client[database]
                created = database in databases
                if not created:
                    new_collections = set(new(f"{database}/collections"))
                    # search indexes and ordinary indexes on kept collections, then views, then collections
                    for item in new(f"{database}/search indexes"):
                        index, collection = item.split("@", 1)
                        if collection not in new_collections:
                            if gone_ok(db, {"dropSearchIndex": collection, "name": index}):
                                dropped.append(f"{database}: search index {index} of {collection}")
                    for item in new(f"{database}/indexes"):
                        index, collection = item.split("@", 1)
                        if collection not in new_collections:
                            if gone_ok(db, {"dropIndexes": collection, "index": index}):
                                dropped.append(f"{database}: index {index} of {collection}")
                    for view in new(f"{database}/views"):
                        db.drop_collection(view)
                        dropped.append(f"{database}: view {view}")
                    for collection in sorted(new_collections):
                        db.drop_collection(collection)
                        dropped.append(f"{database}: collection {collection}")
                for user in (now.get(f"{database}/users", []) if created else new(f"{database}/users")):
                    if gone_ok(db, {"dropUser": user}):
                        dropped.append(f"{database}: user {user}")
                for role in (now.get(f"{database}/roles", []) if created else new(f"{database}/roles")):
                    if gone_ok(db, {"dropRole": role}):
                        dropped.append(f"{database}: role {role}")
            for database in databases:  # never one that existed before the case, never admin, config or local
                client.drop_database(database)
                dropped.append(f"database {database}")
        finally:
            client.close()
        return dropped
    if vendor == "vespa":
        import time

        import vecdsl_vespa_runtime as runtime

        if now == before:
            return dropped  # a case that changed nothing costs nothing
        if before.get("application"):
            dropped.append("the application existed before the case and was changed by it; not reset")
            return dropped
        client = _vespa(part)
        types = runtime._deployed(client) or []
        for name in types:
            runtime._delete_all(client, name)
            dropped.append(f"documents of {name}")
        runtime.deploy(client, {})  # no files: the application is removed
        deadline = time.monotonic() + VESPA_GONE_SECONDS
        while runtime._deployed(client) is not None:
            if time.monotonic() > deadline:
                raise TimeoutError(f"the Vespa application was not gone within {VESPA_GONE_SECONDS:.0f} s")
            time.sleep(2)
        dropped.append(f"application ({', '.join(types) or 'no document types'})")
        return dropped
    if vendor == "oracledb":
        if now == before:
            return dropped
        connection = _oracle(part)
        try:
            with connection.cursor() as cursor:
                tables = new("tables")
                # indexes of kept tables first (a dropped table takes its own indexes and Oracle Text tables with it)
                for item in new("indexes"):
                    index, rest = item.split("@", 1)
                    table = rest.split(":", 1)[0]
                    if table in tables:
                        continue
                    cursor.execute(f'DROP INDEX "{index}" FORCE' if rest.endswith(":DOMAIN") else f'DROP INDEX "{index}"')
                    dropped.append(f"index {index} of {table}")
                for view in new("views"):
                    cursor.execute(f'DROP VIEW "{view}"')
                    dropped.append(f"view {view}")
                for table in tables:
                    cursor.execute(f'DROP TABLE "{table}" CASCADE CONSTRAINTS PURGE')
                    dropped.append(f"table {table}")
                for sequence in new("sequences"):
                    cursor.execute(f'DROP SEQUENCE "{sequence}"')
                    dropped.append(f"sequence {sequence}")
                for preference in new("text preferences"):
                    cursor.callproc("CTX_DDL.DROP_PREFERENCE", [preference])
                    dropped.append(f"text preference {preference}")
                for role in new("roles"):
                    cursor.execute(f'DROP ROLE "{role}"')
                    dropped.append(f"role {role}")
        finally:
            connection.close()
        return dropped
    if vendor == "pinecone":
        import time

        import vecdsl_pinecone_runtime as runtime

        new_indexes = new("indexes")
        if not new_indexes:
            return dropped
        client = _pinecone(part)
        try:
            for name in new_indexes:  # never an index that existed before the case
                path = "/indexes/" + runtime._segment(name)
                try:
                    runtime._control(client, "DELETE", path)
                except runtime.PineconeError as error:
                    if error.status == 404:
                        pass
                    elif "protection" in str(error).lower():  # an index the case new_indexes with deletion protection
                        runtime._control(client, "PATCH", path, {"deletion_protection": "disabled"})
                        runtime._control(client, "DELETE", path)
                    else:
                        raise
                dropped.append(f"index {name}")
            deadline = time.monotonic() + PINECONE_GONE_SECONDS
            while set(new_indexes) & set(_pinecone_inventory(part)["indexes"]):
                if time.monotonic() > deadline:
                    raise TimeoutError(f"the Pinecone indexes {new_indexes} were not gone within {PINECONE_GONE_SECONDS:.0f} s")
                time.sleep(2)
        finally:
            client.close()
        return dropped
    if vendor == "qdrant":
        client = _qdrant(part)
        try:
            from qdrant_client import models

            for alias in new("aliases"):
                client.update_collection_aliases(change_aliases_operations=[
                    models.DeleteAliasOperation(delete_alias=models.DeleteAlias(alias_name=alias))])
                dropped.append(f"alias {alias}")
            for collection in new("collections"):
                client.delete_collection(collection)
                dropped.append(f"collection {collection}")
        finally:
            client.close()
        return dropped
    if vendor == "pgvector":
        databases = new("databases")
        for database in [d for d in now.get("databases", []) if d not in databases]:
            relations = new(f"{database}/relations")
            configs = new(f"{database}/tsconfigs")
            schemas = new(f"{database}/schemas")
            extensions = new(f"{database}/extensions")
            if not (relations or configs or schemas or extensions):
                continue
            with _pg(part, database) as connection:
                for item in relations:
                    name, kind = item.rsplit(":", 1)
                    what = {"v": "VIEW", "m": "MATERIALIZED VIEW", "f": "FOREIGN TABLE"}.get(kind, "TABLE")
                    connection.execute(f"DROP {what} IF EXISTS {name} CASCADE")
                    dropped.append(f"{database}: {what.lower()} {name}")
                for extension in extensions:
                    # after the tables: an extension a program created (pg_buffercache for `release`) owns its views
                    connection.execute(f"DROP EXTENSION IF EXISTS {extension} CASCADE")
                    dropped.append(f"{database}: extension {extension}")
                for config in configs:
                    connection.execute(f"DROP TEXT SEARCH CONFIGURATION IF EXISTS {config} CASCADE")
                    dropped.append(f"{database}: text search configuration {config}")
                for schema in schemas:
                    connection.execute(f"DROP SCHEMA IF EXISTS {schema} CASCADE")
                    dropped.append(f"{database}: schema {schema}")
        if databases:
            with _pg(part) as connection:
                for database in databases:
                    connection.execute(f'DROP DATABASE IF EXISTS "{database}" WITH (FORCE)')
                    dropped.append(f"database {database}")
        return dropped
    return dropped


# The resets of OpenSearch, Redis, MongoDB and Vespa get explicit timeouts and a
# retry after a timeout, as 2f121c2 gave Weaviate's. A reset is idempotent as a whole: it takes the inventory again and
# drops only what is still new since `before`, so the retry is of the whole reset, never of one delete: a delete that
# timed out and then succeeded is not sent twice (a second FT.DROPINDEX or dropSearchIndex would fail on the missing
# object), and one that did not happen is sent by the next attempt. The clients' own retries are off where they would
# repeat a single delete blindly (redis-py 8 retries a timed-out command three times by default). The inventory before a
# case is retried the same way. Other vendors are unchanged.
RESET_RETRY_VENDORS = ("opensearch", "redis", "mongodb", "vespa")
RESET_ATTEMPTS = 3
RESET_PAUSE_SECONDS = 2.0  # 2 s, then 4 s
_TRANSIENT_NAMES = ("Timeout", "AutoReconnect", "ConnectionError", "ConnectionReset", "ConnectionAborted")
_TRANSIENT_TEXTS = ("timed out", "timeout", "connection reset", "connection aborted", "broken pipe")


def _transient(error: BaseException) -> bool:
    """A timeout or a dropped connection (any client's class: decided by the class names and the message, as
    _weaviate_retry does), never an answer of the server such as a missing object or a refused command."""
    for kind in type(error).__mro__:
        if any(name in kind.__name__ for name in _TRANSIENT_NAMES):
            return True
    text = str(error).lower()
    return isinstance(error, OSError) or any(word in text for word in _TRANSIENT_TEXTS) and not (
        "unknown index" in text or "not found" in text or "does not exist" in text)


_RETRYING = [False]  # an inventory inside a reset that is being retried is not retried again


def _again(action: Any, what: str, attempts: int | None = None, pause: float | None = None) -> Any:
    """Run an idempotent action (an inventory, a whole reset); after a transient error run it again, at most
    RESET_ATTEMPTS times; the last error is raised with what was tried."""
    if _RETRYING[0]:
        return action()
    attempts = attempts or RESET_ATTEMPTS
    pause = RESET_PAUSE_SECONDS if pause is None else pause
    _RETRYING[0] = True
    try:
        for attempt in range(1, attempts + 1):
            try:
                return action()
            except Exception as error:  # noqa: BLE001 - decided by _transient
                if attempt == attempts or not _transient(error):
                    if attempt > 1:
                        try:
                            error.args = (*error.args, f"({what}: attempt {attempt} of {attempts})")
                        except (AttributeError, TypeError):
                            pass
                    raise
                time.sleep(pause * attempt)
    finally:
        _RETRYING[0] = False
    raise AssertionError("unreachable")


def _redis(part: str) -> Any:  # type: ignore[no-redef]  # explicit connect timeout, redis-py's own retry off
    import redis
    from urllib.parse import urlsplit
    from redis.backoff import NoBackoff
    from redis.retry import Retry

    endpoint = urlsplit(part)
    return redis.Redis(host=endpoint.hostname or "127.0.0.1", port=endpoint.port or 6379, db=0,
                       username=os.environ.get(REDIS_USER_ENV) or None, password=os.environ.get(REDIS_PASSWORD),
                       ssl=endpoint.scheme == "rediss", decode_responses=True, protocol=2, socket_timeout=60,
                       socket_connect_timeout=30, retry=Retry(NoBackoff(), 0))


def _mongo(part: str) -> Any:  # type: ignore[no-redef]  # explicit socket and connect timeouts, no retried writes
    """A PyMongo client of the server with the credentials the driver reads by default (authSource admin)."""
    from pymongo import MongoClient

    options: dict[str, Any] = {"serverSelectionTimeoutMS": 60000, "connectTimeoutMS": 30000, "socketTimeoutMS": 120000,
                               "retryWrites": False, "retryReads": False, "appname": "vecdsl-tck"}
    user = os.environ.get(MONGODB_USER_ENV)
    if user:
        options.update(username=user, password=os.environ.get(MONGODB_PASSWORD), authSource="admin")
    return MongoClient(part, **options)


_inventory_once = inventory
_reset_once = reset


def inventory(url: str) -> dict[str, list[str]]:  # type: ignore[no-redef]
    """The server's objects the reset compares (retried after a timeout for RESET_RETRY_VENDORS)."""
    vendor, _part = vendor_part(url)
    if vendor not in RESET_RETRY_VENDORS:
        return _inventory_once(url)
    found: dict[str, list[str]] = _again(lambda: _inventory_once(url), f"the inventory of {vendor}")
    return found


def reset(url: str, before: dict[str, list[str]]) -> list[str]:  # type: ignore[no-redef]
    """Drop what is on the server now and was not in `before` (the whole reset again after a timeout for
    RESET_RETRY_VENDORS: it lists the server again, so nothing is dropped twice)."""
    vendor, _part = vendor_part(url)
    if vendor not in RESET_RETRY_VENDORS:
        return _reset_once(url, before)
    failures: list[str] = []

    def once() -> list[str]:
        try:
            return _reset_once(url, before)
        except Exception as error:  # noqa: BLE001 - recorded, then raised again for _again to decide
            failures.append(type(error).__name__)
            raise

    dropped: list[str] = _again(once, f"the reset of {vendor}")
    if failures:
        dropped.append(f"(the reset ran again after {', '.join(failures)})")
    return dropped


@contextmanager
def clean(url: str) -> Iterator[list[str]]:
    """Inventory before, reset after: the list it yields is filled with what the reset dropped. Embedded URLs pass
    through untouched."""
    dropped: list[str] = []
    if not is_server(url):
        yield dropped
        return
    before = inventory(url)
    try:
        yield dropped
    finally:
        dropped.extend(reset(url, before))
