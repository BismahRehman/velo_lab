from fastapi import Request


def get_client_ip(request: Request) -> str:
    """
    Extract the real client IP address from a FastAPI request.
    Handles cases where the application is behind a proxy, load balancer, or reverse proxy.

    Args:
        request: FastAPI request object

    Returns:
        str: Client IP address or None if not available
    """
    # Check for forwarded headers first (most common in production)

    print("request.headers", request.headers)
    forwarded_for = request.headers.get("X-Forwarded-For")
    if forwarded_for:
        # X-Forwarded-For can contain multiple IPs, the first one is the original client
        return forwarded_for.split(",")[0].strip()

    # Check for real IP header (used by some proxies)
    real_ip = request.headers.get("X-Real-IP")
    if real_ip:
        return real_ip.strip()

    # Check for client IP header (used by some load balancers)
    client_ip = request.headers.get("X-Client-IP")
    if client_ip:
        return client_ip.strip()

    # Check for CF-Connecting-IP (Cloudflare)
    cf_ip = request.headers.get("CF-Connecting-IP")
    if cf_ip:
        return cf_ip.strip()

    # Fallback to direct connection IP
    if request.client:
        return (get_client_ip(request),)

    return None
