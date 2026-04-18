import redis
from functools import lru_cache
from ...config import settings


@lru_cache()
def get_redis_client():
    """
    Return a Redis client that supports:
    - Upstash rediss:// URLs (TLS + disabled certificate verification)
    - Normal redis:// URLs
    - Host + port Redis servers
    """
    host = settings.REDIS_HOST
    port = settings.REDIS_PORT

    print("Initializing Redis client...")
    print(f"REDIS_HOST = {host}")
    print(f"REDIS_PORT = {port}")


    # TLS Redis
    if host.startswith("rediss://"):
        client = redis.from_url(
        host,
        decode_responses=True,
        ssl_cert_reqs=None,
        socket_connect_timeout=60,  # Add timeout to prevent hanging
        socket_timeout=60
    )

        print("Redis client initialized using TLS URL.")

        try:
            # Test the connection
            client.ping()
            print("Redis client initialized and connected successfully using TLS URL.")
            return client
        except Exception as e:
            print(f"Redis connection failed: {str(e)}")
            raise
        

    # Standard redis:// URL
    if host.startswith("redis://"):
        client = redis.from_url(
            host,
            decode_responses=True
        )

        print("Redis client initialized from redis:// URL.")
        return client

    # Host + port configuration
    print(f"Connecting to Redis at {host}:{port}")

    client = redis.Redis(
        host=host,
        port=port,
        decode_responses=True
    )

    print("Redis client initialized using host/port.")
    return client
