"""Async repositories using the caller's session and transaction."""

from collections.abc import Sequence
from datetime import datetime
from uuid import UUID

from sqlalchemy import func, select, update
from sqlalchemy.dialects.postgresql import insert
from sqlalchemy.ext.asyncio import AsyncSession

from app.db.base import UUIDv7TimestampMixin
from app.db.models import Paper, Project, RefreshToken, User, VerifiedClaimCache


class Repository[ModelT: UUIDv7TimestampMixin]:
    """Persistence operations shared by all application models."""

    def __init__(self, session: AsyncSession, model: type[ModelT]) -> None:
        self.session = session
        self.model = model

    async def get(self, row_id: UUID) -> ModelT | None:
        return await self.session.get(self.model, row_id)

    async def add(self, row: ModelT) -> ModelT:
        self.session.add(row)
        await self.session.flush()
        return row

    async def delete(self, row: ModelT) -> None:
        await self.session.delete(row)
        await self.session.flush()


class UserRepository(Repository[User]):
    def __init__(self, session: AsyncSession) -> None:
        super().__init__(session, User)

    async def get_by_email(self, email: str) -> User | None:
        return await self.session.scalar(select(User).where(User.email == email))

    async def get_by_external_sub(self, external_sub: str) -> User | None:
        return await self.session.scalar(select(User).where(User.external_sub == external_sub))


class ProjectRepository(Repository[Project]):
    def __init__(self, session: AsyncSession) -> None:
        super().__init__(session, Project)

    async def get_owned(self, project_id: UUID, owner_id: UUID) -> Project | None:
        return await self.session.scalar(
            select(Project).where(Project.id == project_id, Project.owner_id == owner_id)
        )

    async def list_owned(self, owner_id: UUID) -> Sequence[Project]:
        return (
            await self.session.scalars(
                select(Project)
                .where(Project.owner_id == owner_id)
                .order_by(Project.created_at.desc(), Project.id.desc())
            )
        ).all()


class PaperRepository(Repository[Paper]):
    def __init__(self, session: AsyncSession) -> None:
        super().__init__(session, Paper)

    async def get_by_cite_key(self, project_id: UUID, cite_key: str) -> Paper | None:
        return await self.session.scalar(
            select(Paper).where(Paper.project_id == project_id, Paper.cite_key == cite_key)
        )

    async def get_by_hash(self, project_id: UUID, doc_sha256: str) -> Paper | None:
        return await self.session.scalar(
            select(Paper).where(Paper.project_id == project_id, Paper.doc_sha256 == doc_sha256)
        )


class VerifiedClaimCacheRepository(Repository[VerifiedClaimCache]):
    def __init__(self, session: AsyncSession) -> None:
        super().__init__(session, VerifiedClaimCache)

    async def get_by_fingerprint(
        self, project_id: UUID, claim_fingerprint: str
    ) -> VerifiedClaimCache | None:
        return await self.session.scalar(
            select(VerifiedClaimCache).where(
                VerifiedClaimCache.project_id == project_id,
                VerifiedClaimCache.claim_fingerprint == claim_fingerprint,
            )
        )

    async def upsert(self, row: VerifiedClaimCache) -> VerifiedClaimCache:
        """Atomically replace a verdict when concurrent claims share a fingerprint."""
        statement = insert(VerifiedClaimCache).values(
            project_id=row.project_id,
            claim_fingerprint=row.claim_fingerprint,
            doc_sha256=row.doc_sha256,
            cached_verdict=row.cached_verdict,
        )
        upsert_statement = statement.on_conflict_do_update(
            index_elements=[VerifiedClaimCache.project_id, VerifiedClaimCache.claim_fingerprint],
            set_={
                "doc_sha256": statement.excluded.doc_sha256,
                "cached_verdict": statement.excluded.cached_verdict,
                "verified_at": func.now(),
            },
        ).returning(VerifiedClaimCache)
        result: VerifiedClaimCache | None = await self.session.scalar(upsert_statement)
        assert result is not None
        return result


class RefreshTokenRepository(Repository[RefreshToken]):
    def __init__(self, session: AsyncSession) -> None:
        super().__init__(session, RefreshToken)

    async def get_by_hash(self, token_hash: str) -> RefreshToken | None:
        return await self.session.scalar(
            select(RefreshToken).where(RefreshToken.token_hash == token_hash)
        )

    async def lock_user(self, user_id: UUID) -> None:
        """Serialize all token changes of one user until the transaction ends.

        Without it, revoking all of a user's tokens could run while another
        request rotates one of them or signs in, and miss the token that request inserts.
        FOR NO KEY UPDATE does not block inserts that only reference the user.
        """
        await self.session.execute(
            select(User.id).where(User.id == user_id).with_for_update(key_share=True)
        )

    async def get_by_hash_for_update(self, token_hash: str) -> RefreshToken | None:
        """Lock and re-read the row, after `lock_user`."""
        return await self.session.scalar(
            select(RefreshToken)
            .where(RefreshToken.token_hash == token_hash)
            .with_for_update()
            .execution_options(populate_existing=True)
        )

    async def revoke_all_for_user(self, user_id: UUID, now: datetime) -> None:
        await self.session.execute(
            update(RefreshToken)
            .where(RefreshToken.user_id == user_id, RefreshToken.revoked_at.is_(None))
            .values(revoked_at=now, revoke_reason="reuse")
        )
