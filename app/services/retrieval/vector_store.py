"""Vector store on Neon Postgres with the `pgvector` extension.

This replaces Qdrant Cloud. Qdrant now asks for payment details; Neon does not.
Neon is already used for the LangGraph checkpointer, so no new account is needed.

The table holds one row per chunk: the text, its source, and a 1024-dim vector.
Search is cosine distance with an HNSW index.
"""

import uuid

import logfire
import psycopg
from psycopg import sql
from psycopg_pool import ConnectionPool
from tenacity import before_sleep_log, retry, stop_after_attempt, wait_exponential

from app.config import settings
from app.services.retrieval.embeddings import embed_query, get_embedding_dim

_pool: ConnectionPool | None = None


def table_name() -> str:
    """Return the table name. Reject anything that is not a plain identifier."""
    name = settings.VECTOR_TABLE
    if not name or not name.replace("_", "").isalnum() or name[0].isdigit():
        raise ValueError(f"VECTOR_TABLE is not a valid table name: {name!r}")
    return name


def _get_pool() -> ConnectionPool:
    """One small pool per process; Neon closes idle connections, so keep it warm."""
    global _pool
    if _pool is None:
        _pool = ConnectionPool(
            conninfo=settings.postgres_uri,
            min_size=1,
            max_size=4,
            open=True,
            timeout=10,
            check=ConnectionPool.check_connection,
        )
    return _pool


def _to_vector_literal(vector: list[float]) -> str:
    """Build the `[0.1,0.2,...]` text form that pgvector accepts."""
    return "[" + ",".join(f"{v:.9f}" for v in vector) + "]"


def ensure_table(reset: bool = False) -> None:
    """Create the pgvector extension and the chunk table. Optionally drop it first."""
    table = sql.Identifier(table_name())
    dim = get_embedding_dim()

    with _get_pool().connection() as conn, conn.cursor() as cur:
        cur.execute("CREATE EXTENSION IF NOT EXISTS vector")
        if reset:
            cur.execute(sql.SQL("DROP TABLE IF EXISTS {}").format(table))
            logfire.info(f"Dropped table '{table_name()}'.")
        cur.execute(
            sql.SQL(
                "CREATE TABLE IF NOT EXISTS {} ("
                "  id uuid PRIMARY KEY,"
                "  source text NOT NULL,"
                "  source_type text NOT NULL,"
                "  content text NOT NULL,"
                "  embedding vector({}) NOT NULL"
                ")"
            ).format(table, sql.SQL(str(dim)))
        )
        try:
            cur.execute(
                sql.SQL("CREATE INDEX IF NOT EXISTS {} ON {} USING hnsw (embedding vector_cosine_ops)").format(
                    sql.Identifier(f"{table_name()}_embedding_idx"),
                    table,
                )
            )
        except psycopg.Error as e:
            # HNSW is optional. Search still works with a plain scan.
            logfire.warning(f"Could not create the HNSW index: {e}")
        logfire.info(f"Table '{table_name()}' ready ({dim}-dim, cosine).")


def source_exists(source: str) -> bool:
    """True when the table already holds chunks from this file."""
    statement = sql.SQL("SELECT 1 FROM {} WHERE source = %s LIMIT 1").format(sql.Identifier(table_name()))
    with _get_pool().connection() as conn, conn.cursor() as cur:
        cur.execute(statement, (source,))
        return cur.fetchone() is not None


def _clean(text: str) -> str:
    """Postgres text cannot hold NUL bytes, and some PDFs produce them."""
    return text.replace("\x00", "")


def upsert_chunks(chunks: list[str], vectors: list[list[float]], source: str, source_type: str) -> int:
    """Insert chunks and their vectors. Returns the number of rows written."""
    rows = []
    for chunk, vector in zip(chunks, vectors):
        content = _clean(chunk)
        if not content.strip():
            continue
        rows.append((str(uuid.uuid4()), source, source_type, content, _to_vector_literal(vector)))

    if not rows:
        return 0

    statement = sql.SQL(
        "INSERT INTO {} (id, source, source_type, content, embedding) "
        "VALUES (%s, %s, %s, %s, %s::vector) ON CONFLICT (id) DO NOTHING"
    ).format(sql.Identifier(table_name()))

    with _get_pool().connection() as conn, conn.cursor() as cur:
        cur.executemany(statement, rows)
    return len(rows)


@retry(
    stop=stop_after_attempt(3),
    wait=wait_exponential(multiplier=1, min=1, max=5),
    reraise=True,
    before_sleep=before_sleep_log(logfire, "warning"),
)
def _search(query: str, limit: int) -> list[dict]:
    vector = _to_vector_literal(embed_query(query))
    statement = sql.SQL(
        "SELECT source, content, 1 - (embedding <=> %s::vector) AS score "
        "FROM {} ORDER BY embedding <=> %s::vector LIMIT %s"
    ).format(sql.Identifier(table_name()))

    with _get_pool().connection() as conn, conn.cursor() as cur:
        cur.execute(statement, (vector, vector, limit))
        rows = cur.fetchall()

    return [{"content": row[1], "source": row[0], "score": float(row[2])} for row in rows]


def search_enterprise_knowledge(query: str, limit: int = 8) -> list[dict]:
    """Search the knowledge base. Returns an empty list if the store is unavailable."""
    try:
        return _search(query, limit)
    except Exception as e:
        logfire.error(f"❌ Vector search failed after retries: {e}")
        return []
