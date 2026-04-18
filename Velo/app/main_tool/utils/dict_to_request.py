
from fastapi import Request
from typing import Any, Dict, Union
from urllib.parse import urlparse
from starlette.requests import Request as StarletteRequest
from starlette.datastructures import URL


def dict_to_request(request_dict: Dict[str, Any]) -> Request:
    """
    Convert a dictionary to a Starlette Request object.
    """
    from urllib.parse import urlparse
    
    # Parse the URL to get path and other components
    url = request_dict.get('url', '')
    parsed_url = urlparse(url)

        # Create a proper URL object
    url = URL(
        scheme=parsed_url.scheme or 'http',
        netloc=parsed_url.netloc or 'localhost',
        path=parsed_url.path or '/',
        query=parsed_url.query
    )
    
    scope = {
        'type': 'http',
        'method': request_dict.get('method', 'GET'),
        'headers': [
            (k.lower().encode('latin-1'), v.encode('latin-1'))
            for k, v in request_dict.get('headers', {}).items()
            if v is not None  # Skip None values to avoid encode() error
        ],
        'path': parsed_url.path or '/',  # Use the path component
        'query_string': parsed_url.query.encode('latin-1'),
        'client': (request_dict.get('client_host', '127.0.0.1'), 0),
        'server': (parsed_url.hostname or 'localhost', parsed_url.port or 80),
        'scheme': parsed_url.scheme or 'http',
        'root_path': '',
    }
    
    # Create a new Request object
    request = StarletteRequest(scope)
    
    # Set additional attributes that might be needed
    request._url = url
    request._method = request_dict.get('method', 'GET')
    
    return request

