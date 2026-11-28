"""Runtime switches in the database, so the API process and the worker process see the same fault injection."""

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.models import RuntimeFlag


def get_all(db: Session) -> dict[str, str]:
    return {f.key: f.value for f in db.scalars(select(RuntimeFlag))}


def get(db: Session, key: str) -> str | None:
    flag = db.get(RuntimeFlag, key)
    return flag.value if flag else None


def set_many(db: Session, values: dict[str, str]) -> None:
    for key, value in values.items():
        flag = db.get(RuntimeFlag, key)
        if flag is None:
            db.add(RuntimeFlag(key=key, value=value))
        else:
            flag.value = value
