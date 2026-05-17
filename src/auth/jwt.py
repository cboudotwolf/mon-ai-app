import logging
from datetime import datetime, timedelta, timezone
from typing import Any
import jwt
from jwt.exceptions import InvalidTokenError, ExpiredSignatureError, ImmatureSignatureError
from fastapi import Depends, HTTPException, status
from fastapi.security import HTTPBearer, HTTPAuthorizationCredentials
from src.core.config import get_settings

settings = get_settings()
security = HTTPBearer()

# SECURITY A09: dedicated logger for auth events (no sensitive data)
logger = logging.getLogger("monai.auth")


def create_access_token(data: dict[str, Any], expires_delta: timedelta | None = None) -> str:
    to_encode = data.copy()
    now = datetime.now(timezone.utc)
    expire = now + (expires_delta or timedelta(minutes=settings.jwt_expiration_minutes))
    to_encode.update({"exp": expire, "iat": now, "nbf": now})  # SECURITY A07: add nbf claim
    return jwt.encode(to_encode, settings.jwt_secret_key, algorithm=settings.jwt_algorithm)


def decode_token(token: str) -> dict[str, Any]:
    try:
        payload = jwt.decode(
            token,
            settings.jwt_secret_key,
            algorithms=[settings.jwt_algorithm],
            options={"require": ["exp", "iat", "nbf"]},  # SECURITY A07: enforce required claims
        )
        return payload
    except ExpiredSignatureError:
        logger.warning("Authentication failed: expired token")  # SECURITY A09
        raise HTTPException(status_code=status.HTTP_401_UNAUTHORIZED, detail="Token expired") from None
    except ImmatureSignatureError:
        logger.warning("Authentication failed: token not yet valid")  # SECURITY A09
        raise HTTPException(status_code=status.HTTP_401_UNAUTHORIZED, detail="Token not yet valid") from None
    except InvalidTokenError as e:
        logger.warning("Authentication failed: invalid token")  # SECURITY A09
        raise HTTPException(status_code=status.HTTP_401_UNAUTHORIZED, detail="Invalid token") from e


async def get_current_user(credentials: HTTPAuthorizationCredentials = Depends(security)) -> dict[str, Any]:
    return decode_token(credentials.credentials)
