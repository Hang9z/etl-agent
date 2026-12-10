"""密码哈希、JWT 令牌签发与 Ed25519 非对称签名工具。"""

import base64
import hashlib
import hmac
import secrets
from datetime import UTC, datetime, timedelta
from typing import Any

import jwt
from cryptography.exceptions import InvalidSignature
from cryptography.hazmat.primitives import serialization
from cryptography.hazmat.primitives.asymmetric.ed25519 import (
    Ed25519PrivateKey,
    Ed25519PublicKey,
)


def hash_password(password: str) -> str:
    """使用标准库 scrypt 生成带随机盐的密码哈希。"""
    salt = secrets.token_bytes(16)
    derived = hashlib.scrypt(
        password.encode("utf-8"),
        salt=salt,
        n=16384,
        r=8,
        p=1,
        dklen=32,
    )
    salt_b64 = base64.b64encode(salt).decode("ascii")
    hash_b64 = base64.b64encode(derived).decode("ascii")
    return f"scrypt$16384$8$1${salt_b64}${hash_b64}"


def verify_password(password: str, stored_hash: str) -> bool:
    """常量时间校验明文密码与存储哈希。"""
    try:
        scheme, n_s, r_s, p_s, salt_b64, hash_b64 = stored_hash.split("$")
        if scheme != "scrypt":
            return False
        salt = base64.b64decode(salt_b64.encode("ascii"))
        expected = base64.b64decode(hash_b64.encode("ascii"))
        actual = hashlib.scrypt(
            password.encode("utf-8"),
            salt=salt,
            n=int(n_s),
            r=int(r_s),
            p=int(p_s),
            dklen=len(expected),
        )
        return hmac.compare_digest(actual, expected)
    except Exception:
        return False


def create_access_token(
    *,
    subject: str,
    username: str,
    secret: str,
    expire_minutes: int,
) -> str:
    """签发 HS256 JWT 访问令牌。"""
    now = datetime.now(UTC)
    payload: dict[str, Any] = {
        "sub": subject,
        "username": username,
        "iat": int(now.timestamp()),
        "exp": int((now + timedelta(minutes=expire_minutes)).timestamp()),
    }
    return jwt.encode(payload, secret, algorithm="HS256")


def decode_access_token(token: str, *, secret: str) -> dict[str, Any]:
    """校验并解码 JWT 访问令牌。"""
    return jwt.decode(token, secret, algorithms=["HS256"])


class Ed25519KeyPair:
    """Ed25519 密钥对封装，用于 Capability 令牌签名与 Evidence Ledger 存证。"""

    def __init__(self, private_key: Ed25519PrivateKey) -> None:
        self._private_key = private_key
        self._public_key: Ed25519PublicKey = private_key.public_key()

    @classmethod
    def from_pem_or_generate(cls, pem_text: str = "") -> "Ed25519KeyPair":
        """从 PEM 字符串加载私钥；未配置时自动生成进程内开发密钥。"""
        stripped = pem_text.strip()
        if not stripped:
            return cls(Ed25519PrivateKey.generate())
        loaded = serialization.load_pem_private_key(
            stripped.replace("\\n", "\n").encode("utf-8"),
            password=None,
        )
        if not isinstance(loaded, Ed25519PrivateKey):
            raise ValueError("提供的私钥不是 Ed25519 类型")
        return cls(loaded)

    def sign(self, message: bytes) -> str:
        """返回 URL 安全的 Base64 编码签名。"""
        sig = self._private_key.sign(message)
        return base64.urlsafe_b64encode(sig).decode("ascii")

    def verify(self, message: bytes, signature_b64: str) -> bool:
        """校验签名是否有效。"""
        try:
            sig = base64.urlsafe_b64decode(signature_b64.encode("ascii"))
            self._public_key.verify(sig, message)
            return True
        except (InvalidSignature, ValueError):
            return False

    def public_key_pem(self) -> str:
        """导出公钥 PEM。"""
        return self._public_key.public_bytes(
            encoding=serialization.Encoding.PEM,
            format=serialization.PublicFormat.SubjectPublicKeyInfo,
        ).decode("ascii")
