import secrets
from fastapi import Header, HTTPException
from .config import settings

def require_api_key(x_api_key: str = Header(default="")):
    configured = settings.API_KEY
    if not configured or configured == "change-this-before-deployment":
        raise HTTPException(status_code=503, detail="API_KEY must be set to a private value")
    if not secrets.compare_digest(x_api_key, configured):
        raise HTTPException(status_code=401, detail="Invalid API key")
