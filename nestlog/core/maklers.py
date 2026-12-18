"""The makler directory: the contact details on each house, gathered into companies and
their people, each with the houses they offer.

There is no makler record of its own: two houses share a makler when their company
names match (ignoring case and spaces), and a person when their names match within it.
"""

import re
from dataclasses import dataclass, field

from nestlog.core.models import House

_PHONE_QUERY = re.compile(r"^[\d\s+/().-]+$")


@dataclass
class Person:
    name: str
    phones: list[str] = field(default_factory=list)
    emails: list[str] = field(default_factory=list)
    houses: list[House] = field(default_factory=list)
    rejected: list[House] = field(default_factory=list)

    @property
    def calls(self) -> list[tuple[str, str]]:
        """(shown, tel: target) for each phone number."""
        return [(phone, tel(phone)) for phone in self.phones]

    def matches(self, words: str, digits: str) -> bool:
        if digits and any(digits in national(phone) for phone in self.phones):
            return True
        return bool(words) and any(words in value.casefold() for value in [self.name, *self.emails])


@dataclass
class Company:
    name: str  # "" for people who named no company
    people: list[Person] = field(default_factory=list)

    @property
    def active(self) -> bool:
        return any(person.houses for person in self.people)


def directory(query: str = "") -> list[Company]:
    """Every makler company with its people, the ones with houses still in play first.
    With a query, only the companies, or within them the people, that match it."""
    companies: dict[str, Company] = {}
    people: dict[tuple[str, str], Person] = {}
    for house in House.objects.order_by("pk"):
        company_name = " ".join(house.contact_company.split())
        name = " ".join(house.contact_person.split())
        phone, email = house.contact_phone.strip(), house.contact_email.strip()
        if not (company_name or name or phone or email):
            continue
        company_key = company_name.casefold()
        company = companies.setdefault(company_key, Company(company_name))
        person_key = name.casefold() or email.casefold() or national(phone)
        person = people.get((company_key, person_key))
        if person is None:
            person = people[(company_key, person_key)] = Person(name)
            company.people.append(person)
        if phone and national(phone) not in {national(p) for p in person.phones}:
            person.phones.append(phone)
        if email and email.casefold() not in {e.casefold() for e in person.emails}:
            person.emails.append(email)
        rejected = house.status == House.Status.REJECTED
        (person.rejected if rejected else person.houses).append(house)

    for company in companies.values():
        company.people.sort(key=lambda p: (not p.name, p.name.casefold()))
        for person in company.people:
            person.houses.sort(key=lambda h: h.title.casefold())
            person.rejected.sort(key=lambda h: h.title.casefold())
    found = sorted(companies.values(), key=lambda c: (not c.name, not c.active, c.name.casefold()))
    return _search(found, query) if query.strip() else found


def _search(companies: list[Company], query: str) -> list[Company]:
    words = " ".join(query.split()).casefold()
    digits = national(query) if _PHONE_QUERY.match(query.strip()) else ""
    if len(re.sub(r"\D", "", digits)) < 3:
        digits = ""
    result = []
    for company in companies:
        if company.name and words in company.name.casefold():
            result.append(company)
            continue
        people = [person for person in company.people if person.matches(words, digits)]
        if people:
            result.append(Company(company.name, people))
    return result


def national(phone: str) -> str:
    """The digits of an Austrian number as dialled at home: "+43 664 …" → "0664…"."""
    digits = re.sub(r"\D", "", phone)
    raw = phone.strip()
    if raw.startswith("+") and digits.startswith("43"):
        return "0" + digits[2:]
    if digits.startswith("0043"):
        return "0" + digits[4:]
    return digits


def tel(phone: str) -> str:
    """A tel: target, international where the number says so."""
    digits = re.sub(r"\D", "", phone)
    raw = phone.strip()
    if raw.startswith("+"):
        return f"+{digits}"
    if digits.startswith("00"):
        return f"+{digits[2:]}"
    return digits
