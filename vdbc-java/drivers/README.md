# Java drivers

One driver per engine. [vdbc-java/README.md](../README.md) shows how to build them and has a first program. To build one
driver, name it:

```bash
bash vdbc-java/drivers/check.sh qdrant
```

The script says which libraries of the engine it needs and where it looks for them.

## Addresses and options

Passwords and keys are read from environment variables. An option can name another variable, but never the secret itself.

| engine | address | password or key | other options |
|---|---|---|---|
| Chroma | `vecdsl:chroma:http://<host>:8000` | none; tokens are not supported in Java | `tenant`, `database` |
| DuckDB | `vecdsl:duckdb::memory:`, `vecdsl:duckdb:<file>` | none | `readOnly`, `extensionDirectory`, `extensionDirectoryEnv` |
| Elasticsearch | `vecdsl:elasticsearch:http://<host>:9200` | `VECDSL_ELASTICSEARCH_PASSWORD` or `VECDSL_ELASTICSEARCH_API_KEY` | `user`, `passwordEnv`, `apiKeyEnv`, `timeoutSeconds` |
| LanceDB | `vecdsl:lancedb:<folder>` | none | [platforms](lancedb/README.md) |
| Milvus | `vecdsl:milvus:http://<host>:19530` | `VECDSL_MILVUS_TOKEN`, if the server needs one | `tokenEnv`, `database`, `timeoutSeconds` |
| MongoDB | `vecdsl:mongodb:mongodb://<host>:27017/?directConnection=true` | `VECDSL_MONGODB_USER`, `VECDSL_MONGODB_PASSWORD` | `user`, `passwordEnv`, `timeoutSeconds` |
| OpenSearch | `vecdsl:opensearch:http://<host>:<port>` | `VECDSL_OPENSEARCH_PASSWORD` | `user`, `passwordEnv`, `timeoutSeconds` |
| Oracle | `vecdsl:oracledb:<host>:<port>/<service>` | `VECDSL_ORACLEDB_PASSWORD` | `user`, `passwordEnv`, `timeoutSeconds` |
| pgvector | `vecdsl:pgvector:postgresql://<user>@<host>:<port>/<database>` | `VECDSL_PGVECTOR_PASSWORD` | `passwordEnv` |
| Pinecone | `vecdsl:pinecone:https://api.pinecone.io` | `VECDSL_PINECONE_API_KEY` | `apiKeyEnv`, `timeoutSeconds` |
| Qdrant | `vecdsl:qdrant:http://<host>:6333` | `VECDSL_QDRANT_API_KEY`, if the server needs one | `apiKeyEnv`, `grpcPort` (6334), `timeoutSeconds` |
| Redis | `vecdsl:redis:redis://<host>:6379` | `VECDSL_REDIS_PASSWORD` | `username`, `passwordEnv`, `timeoutSeconds` |
| Vespa | `vecdsl:vespa:http://<host>:<port>` | `VECDSL_VESPA_TOKEN`, if the node needs one | `configUrl`, `tokenEnv`, `timeoutSeconds`, `allowReplace` |
| Weaviate | `vecdsl:weaviate:http://<host>:8080` | `VECDSL_WEAVIATE_API_KEY`, if the server needs one | `grpcPort` (50051), `apiKeyEnv`, `timeoutSeconds` |

The page of the Python driver, for example [Qdrant](../../vdbc-python/drivers/qdrant/README.md), explains the options and
what is special about the engine. These points differ in Java:

- Qdrant uses gRPC, so port 6334 must be reachable too. Its local mode and Milvus Lite exist in Python only.
- The Qdrant and Weaviate drivers cannot be used in one program, because they need different versions of a shared library.
- LanceDB needs `--add-opens=java.base/java.nio=ALL-UNNAMED` on the command line of Java.
- **Vespa: a program that creates or changes a collection replaces the whole application on the node.** Give vecDSL a node of
  its own.
