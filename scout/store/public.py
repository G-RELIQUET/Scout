"""What the public services said: one line for each question, with its last answer."""

import json
from collections.abc import Callable, Collection, Iterable, Mapping
from dataclasses import dataclass
from datetime import date, datetime
from typing import Any, TypeVar

from scout.core.clock import to_text
from scout.core.criteria import Trip
from scout.core.geo import Towns
from scout.core.listing import Facts
from scout.core.market import Sales, towns_to_ask
from scout.core.public import Known, Said, Service
from scout.core.risks import Dangers, place_of
from scout.core.travel import Outline, Reach, questions, reaches
from scout.store.database import Database, decode, unreadable

T = TypeVar("T")


@dataclass(frozen=True, slots=True, kw_only=True)
class Asked:
    """A question, without its answer: some of them are long."""

    tried_at: datetime
    answered_at: datetime | None = None  # None: no answer so far
    dated: date | None = None  # the last day that the answer speaks of. None: ``answered_at``
    problem: str | None = None  # why the last try gave nothing. The answer before it stays


class PublicAnswers:
    def __init__(self, database: Database) -> None:
        self._database = database
        # An answer never changes: once read, it is kept until another takes its place.
        self._read: dict[tuple[Service, str], tuple[str, Any]] = {}

    def asked(self, service: Service, about: Collection[str] | None = None) -> dict[str, Asked]:
        """The questions asked of this service, by their words. ``about``: these ones alone."""
        among = None if about is None else json.dumps(list(about))
        with self._database.read() as connection:
            rows = connection.execute(
                "SELECT about, tried_at, answered_at, dated, problem FROM public_answers"
                " WHERE service = ?1"
                " AND (?2 IS NULL OR about IN (SELECT value FROM json_each(?2)))",
                (service, among),
            ).fetchall()
        return {
            row["about"]: decode(Asked, {k: row[k] for k in row.keys() if k != "about"})  # noqa: SIM118, no dict
            for row in rows
        }

    def problems(self, service: Service, about: Collection[str]) -> dict[str, str]:
        """Why the last try of these questions gave nothing, for those that it gave nothing."""
        asked = self.asked(service, about)
        return {one: line.problem for one, line in asked.items() if line.problem is not None}

    def keep(self, service: Service, said: Mapping[str, Said], now: datetime) -> None:
        """Each answer in the place of the one before. Without an answer, that one stays, with
        the reason why there is no other."""
        self._write(
            service,
            [
                (about, _json(one.answer), one.dated and one.dated.isoformat(), one.problem)
                for about, one in said.items()
            ],
            now,
        )

    def failed(self, service: Service, about: Collection[str], problem: str, now: datetime) -> None:
        """The service said nothing to these questions. ``problem``: French, for the user."""
        self._write(service, [(one, None, None, problem) for one in about], now)

    def forget(self, service: Service, but: Collection[str]) -> None:
        """Every question but these. The address of a trip that no search has any more goes."""
        with self._database.write() as connection:
            connection.execute(
                "DELETE FROM public_answers WHERE service = ?"
                " AND about NOT IN (SELECT value FROM json_each(?))",
                (service, json.dumps(list(but))),
            )
        for kept in [key for key in self._read if key[0] is service and key[1] not in but]:
            self._read.pop(kept, None)

    def answers(
        self, service: Service, about: Collection[str], read: Callable[[Any], T]
    ) -> dict[str, T]:
        """Those that have one, by question. ``read`` turns the JSON into what it means."""
        if not about:
            return {}
        with self._database.read() as connection:
            lines = connection.execute(
                "SELECT about, answered_at FROM public_answers WHERE service = ?"
                " AND answer IS NOT NULL AND about IN (SELECT value FROM json_each(?))",
                (service, json.dumps(list(about))),
            ).fetchall()
            for line in lines:
                key = service, line["about"]
                if self._read.get(key, ("",))[0] != line["answered_at"]:
                    (answer,) = connection.execute(
                        "SELECT answer FROM public_answers WHERE service = ? AND about = ?", key
                    ).fetchone()
                    with unreadable():
                        self._read[key] = line["answered_at"], read(json.loads(answer))
        return {line["about"]: self._read[service, line["about"]][1] for line in lines}

    def about(self, homes: Collection[Facts], trips: Iterable[Trip], towns: Towns) -> Known:
        """All that is known so far around these homes, and of the way to these places."""
        asked = frozenset().union(*(towns_to_ask(home, towns) for home in homes))
        places = {place for home in homes if (place := place_of(home, towns)) is not None}
        return Known(
            sales=self.sales(asked), dangers=self.dangers(places), reaches=self.reaches(trips)
        )

    def sales(self, towns: Collection[str]) -> dict[str, Sales]:
        """By INSEE code, among these."""
        return self.answers(Service.SALES, towns, Sales.from_plain)

    def dangers(self, places: Collection[str]) -> dict[str, Dangers]:
        """By place, among these: see ``risks.place_of``."""
        return self.answers(Service.RISKS, places, lambda said: decode(Dangers, said))

    def reaches(self, trips: Iterable[Trip]) -> dict[str, Reach]:
        """By ``travel.address_of``, for those of these trips that can be measured."""
        trips = tuple(trips)
        asked = {one for trip in trips for one in questions(trip).values()}
        return reaches(trips, self.answers(Service.TRIPS, asked, Outline.of))

    def _write(
        self,
        service: Service,
        lines: Iterable[tuple[str, str | None, str | None, str | None]],
        now: datetime,
    ) -> None:
        moment = to_text(now)
        with self._database.write() as connection:
            connection.executemany(
                "INSERT INTO public_answers"
                " (service, about, answer, dated, problem, answered_at, tried_at)"
                " VALUES (?1, ?2, ?3, ?4, ?5, iif(?3 IS NULL, NULL, ?6), ?6)"
                " ON CONFLICT DO UPDATE SET problem = ?5, tried_at = ?6,"
                " answer = coalesce(?3, answer),"
                " dated = iif(?3 IS NULL, dated, ?4),"
                " answered_at = iif(?3 IS NULL, answered_at, ?6)",
                [(service, *line, moment) for line in lines],
            )


def _json(answer: Any) -> str | None:
    return None if answer is None else json.dumps(answer, separators=(",", ":"))
