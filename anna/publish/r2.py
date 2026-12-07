"""Cloudflare R2 (Free Tier): hospeda a mídia aprovada só pelo tempo da publicação e apaga em seguida.
A Graph API exige URL pública para imagens e vídeos; o r2.dev do bucket fornece essa URL sem custo de saída."""
from __future__ import annotations

import logging
import mimetypes
import os
from pathlib import Path

log = logging.getLogger(__name__)


class R2Error(RuntimeError):
    pass


class R2:
    def __init__(self, client=None, bucket: str | None = None):
        self.bucket = bucket or os.getenv("R2_BUCKET", "anna-media").strip() or "anna-media"
        self.public_base = os.getenv("R2_PUBLIC_BASE_URL", "").strip().rstrip("/")
        self.max_bytes = float(os.getenv("R2_MAX_GB", "8") or 8) * 1e9
        self._client = client

    @property
    def configured(self) -> bool:
        return bool(self._client) or all(os.getenv(k, "").strip() for k in
                                          ("R2_ACCOUNT_ID", "R2_ACCESS_KEY_ID", "R2_SECRET_ACCESS_KEY", "R2_PUBLIC_BASE_URL"))

    @property
    def client(self):
        if self._client is None:
            if not self.configured:
                raise R2Error("R2 não configurado: preencha R2_ACCOUNT_ID, R2_ACCESS_KEY_ID, R2_SECRET_ACCESS_KEY e "
                              "R2_PUBLIC_BASE_URL no .env (guia: docs/05-setup-fase4.md)")
            import boto3
            from botocore.config import Config

            self._client = boto3.client(
                "s3", endpoint_url=f"https://{os.environ['R2_ACCOUNT_ID'].strip()}.r2.cloudflarestorage.com",
                aws_access_key_id=os.environ["R2_ACCESS_KEY_ID"].strip(),
                aws_secret_access_key=os.environ["R2_SECRET_ACCESS_KEY"].strip(),
                region_name="auto", config=Config(signature_version="s3v4", retries={"max_attempts": 4}))
        return self._client

    def used_bytes(self) -> int:
        total, token = 0, None
        while True:
            kw = {"Bucket": self.bucket, **({"ContinuationToken": token} if token else {})}
            page = self.client.list_objects_v2(**kw)
            total += sum(o["Size"] for o in page.get("Contents", []))
            if not page.get("IsTruncated"):
                return total
            token = page["NextContinuationToken"]

    def upload(self, path: Path, key: str) -> str:
        """Sobe o arquivo e devolve a URL pública. Recusa se passar da trava R2_MAX_GB (nunca sai do Free Tier)."""
        size = path.stat().st_size
        if self.used_bytes() + size > self.max_bytes:
            raise R2Error(f"trava do Free Tier: subir {path.name} passaria de {self.max_bytes / 1e9:.0f} GB no R2")
        ctype = mimetypes.guess_type(path.name)[0] or "application/octet-stream"
        self.client.upload_file(str(path), self.bucket, key, ExtraArgs={"ContentType": ctype})
        return f"{self.public_base}/{key}"

    def download(self, key: str, dest: Path) -> bool:
        """Baixa um objeto (estado privado). Devolve False se não existir."""
        from botocore.exceptions import ClientError

        try:
            dest.parent.mkdir(parents=True, exist_ok=True)
            self.client.download_file(self.bucket, key, str(dest))
            return True
        except ClientError as exc:
            if exc.response.get("Error", {}).get("Code") in ("404", "NoSuchKey", "NotFound"):
                return False
            raise

    def put_private(self, path: Path, key: str) -> None:
        self.client.upload_file(str(path), self.bucket, key)

    def delete(self, keys: list[str]) -> None:
        for start in range(0, len(keys), 1000):
            chunk = keys[start:start + 1000]
            if chunk:
                self.client.delete_objects(Bucket=self.bucket, Delete={"Objects": [{"Key": k} for k in chunk], "Quiet": True})

    def sweep(self, older_than_hours: float = 48) -> int:
        """Rede de segurança: apaga qualquer sobra mais antiga que N horas (ex.: publicação que falhou no meio)."""
        from datetime import datetime, timedelta, timezone

        cutoff = datetime.now(timezone.utc) - timedelta(hours=older_than_hours)
        old, token = [], None
        while True:
            kw = {"Bucket": self.bucket, **({"ContinuationToken": token} if token else {})}
            page = self.client.list_objects_v2(**kw)
            old += [o["Key"] for o in page.get("Contents", []) if o["LastModified"] < cutoff]
            if not page.get("IsTruncated"):
                break
            token = page["NextContinuationToken"]
        self.delete(old)
        return len(old)
