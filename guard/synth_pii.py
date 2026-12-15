"""Training data for the personal-data tagger: names, street addresses and dates of birth in the shapes agents see.

Every person, address and date is made up from the lists and patterns in this file. No real records are used.

Three labels:
  name     a person's name: full, or a first or last name in a field of a person's record
  address  a street address, with the city and postal code when they follow it in the same field
  dob      a date given as someone's date of birth

Not labelled, and generated on purpose as things the tagger must leave alone: tools and libraries with first names
(Jenkins, Travis, Cassandra), company and product names, a city or country on its own, dates that are not a birth
date, and numbers followed by street-like words ("404 Not Found").

Held out to test on: a fifth of the first names, surnames, street names and cities never appear in training
(`pii-dev.jsonl` uses only those), and four output formats appear only in `pii-ood.jsonl`.

    python3 -m guard.synth_pii --out lab/pii-data
"""
from __future__ import annotations

import argparse
import json
import random
from collections import Counter
from pathlib import Path

OPEN, CLOSE = "", ""     # wrap a labelled value while the text is built; removed at the end
KINDS = {"n": "name", "a": "address", "d": "dob"}

FIRST = """Ada Aditi Ahmed Aiko Aisha Alan Alejandro Alice Amara Amir Ana Anders Andre Angela Anika Anton Arjun Astrid Ayesha
Beatriz Ben Bianca Bjorn Bo Brian Bruno Camila Carl Carmen Cedric Chen Chiara Chloe Claire Colm Cy Dalia Daniel Darius David
Deepa Diego Dmitri Dong Elena Eli Elif Emeka Emma Enzo Erik Esra Eva Fatima Felipe Fiona Florian Freya Gabriel Gemma Giulia
Goran Grace Hana Hannah Hassan Helen Henrik Hiro Hugo Ibrahim Ines Ingrid Isaac Ivan Jamal Jana Javier Jelena Jia Joao Jonas
Jorge Julia Kai Kamal Karen Katya Kenji Kiran Kofi Kwame Lars Laura Leila Leo Liam Lina Linh Lucia Luis Magnus Mai Malik
Marco Maria Marta Mateo Maya Mei Miguel Mina Miriam Mohamed Nadia Naomi Nia Nikhil Nina Noah Nora Olga Oliver Omar Oscar
Pablo Paolo Parisa Patrick Paul Pedro Petra Priya Rafael Rahul Rania Rashid Ravi Rebecca Ren Rosa Ruth Sadia Samir Sana
Sara Sean Selin Sergei Shira Simone Sofia Soren Stefan Sunita Tariq Tess Thabo Theo Tomas Uma Valeria Vera Victor Wei
Yara Yuki Yusuf Zainab Zoe José Zoë Søren Renée Jürgen Łukasz Nguyễn""".split()
LAST = """Abdi Abubakar Acheampong Adams Aguilar Ahmed Akhtar Ali Almeida Andersson Aoki Arslan Bajwa Baker Banerjee Barros
Bauer Becker Bianchi Blanco Boateng Brown Carter Castro Chatterjee Chen Choi Clarke Cohen Costa Cruz Dang Das Davies Demir
Diaz Dlamini Dubois Eklund Evans Farouk Fernandez Ferrari Fischer Flores Fraser Garcia Ghosh Gomez Gupta Haddad Hansen
Haruto Hassan Hoang Hoffmann Horvat Hughes Hussain Ibrahim Ito Ivanov Jansen Jensen Johansson Jones Joshi Kang Kaplan
Kaur Khan Kim Kowalski Kumar Lambert Larsen Lee Lim Lopez Lund Mahmoud Malik Marsh Martin Mbeki Mehta Mensah Meyer
Miller Mishra Moreau Morris Mueller Murphy Nair Nakamura Navarro Ncube Nguyen Novak Nowak Obi Okafor Okoro Oliveira
Omondi Ortiz Osei Park Patel Pell Pereira Petrov Pham Popescu Qureshi Rahman Ramos Rao Reyes Ricci Robinson Rossi Roy
Ruiz Saito Salazar Santos Sato Schmidt Shah Sharma Silva Singh Smith Soto Suzuki Takahashi Tan Taylor Thapa Torres Tran
Turner Usman Vargas Vasquez Verma Volkov Walker Wang Weber Williams Wong Wright Wu Yadav Yamamoto Yilmaz Young Zhang
Zhou O'Brien McAllister Müller Peña D'Souza García Çelik""".split()
STREETS = """Main Oak Maple Cedar Elm Pine Lake Hill Park Church Mill River Sunset Highland Washington Lincoln Franklin Jefferson
Madison Chestnut Walnut Willow Birch Spruce Dogwood Magnolia Juniper Sycamore Harbor Bay Canyon Prairie Meadow Orchard
Garden Summit Ridge Valley Forest Spring Cherry Laurel Hawthorne Kingsway Queens Victoria Albert Station Market Bridge
Castle Abbey Priory Wharf Quarry Foundry Tannery Lighthouse Marigold Larkspur Heron Kestrel""".split()
SUFFIX = ["St", "Street", "Ave", "Avenue", "Rd", "Road", "Blvd", "Dr", "Drive", "Ln", "Lane", "Way", "Ct", "Court", "Pl", "Terrace", "Close", "Crescent"]
CITIES = [("Portland", "OR", "97205"), ("Austin", "TX", "78701"), ("Denver", "CO", "80203"), ("Madison", "WI", "53703"), ("Raleigh", "NC", "27601"),
          ("Tucson", "AZ", "85701"), ("Omaha", "NE", "68102"), ("Boise", "ID", "83702"), ("Albany", "NY", "12207"), ("Fresno", "CA", "93721"),
          ("Tampa", "FL", "33602"), ("Spokane", "WA", "99201"), ("Dayton", "OH", "45402"), ("Mobile", "AL", "36602"), ("Reno", "NV", "89501"),
          ("Leeds", "", "LS1 4AP"), ("Bristol", "", "BS1 5TR"), ("Cardiff", "", "CF10 1EP"), ("Dundee", "", "DD1 4QB"), ("Norwich", "", "NR2 1TF"),
          ("Toronto", "ON", "M5V 2T6"), ("Calgary", "AB", "T2P 1J9"), ("Halifax", "NS", "B3J 1M3"), ("Winnipeg", "MB", "R3C 0V8"),
          ("Berlin", "", "10115"), ("Hamburg", "", "20095"), ("Lyon", "", "69002"), ("Porto", "", "4000-123"), ("Sydney", "NSW", "2000"),
          ("Perth", "WA", "6000"), ("Dublin", "", "D02 X285"), ("Utrecht", "", "3511 AB"), ("Malmö", "", "211 22"), ("Kraków", "", "31-011")]


def split(items, seed):
    """(train, held out): a fixed fifth of each list is kept for testing."""
    g = random.Random(seed)
    items = sorted(set(items))
    g.shuffle(items)
    cut = len(items) // 5
    return items[cut:], items[:cut]


POOLS = {"train": {}, "held": {}}
for _key, _items, _seed in (("first", FIRST, 1), ("last", LAST, 2), ("street", STREETS, 3), ("city", CITIES, 4)):
    POOLS["train"][_key], POOLS["held"][_key] = split(_items, _seed)

DOMAINS = ["corp-mail.io", "northwind-mail.io", "fastmail-test.net", "bluepine.co", "example-shop.io", "mailhub.dev", "tessera.app"]
COMPANIES = ["Northwind Traders", "Bluepine Logistics", "Tessera Labs", "Harbor & Finch", "Morgan Analytics", "Jackson Freight", "Sterling Dairy",
             "Dawson Tooling", "Fairbanks Media", "Riley Systems", "Carter Robotics", "Hamilton Press", "Quill Insurance", "Lindqvist AB"]
PLANS = ["free", "pro", "team", "enterprise", "trial"]
STATUS = ["active", "pending", "churned", "invited", "suspended"]
WORDS = ["orders", "inventory", "billing", "users", "search", "export", "auth", "payments", "notify", "reports"]
MONTHS = ["January", "February", "March", "April", "May", "June", "July", "August", "September", "October", "November", "December"]

# Lines with nothing to label. Many hold a first name that is a tool, a surname that is a company, a date or a number
# before a street-like word.
SAFE = """INFO Jenkins build #{n} finished in {n}s
Travis CI: job {n}.1 passed
connecting to Cassandra cluster at 10.0.{b}.{b}:9042
import jackson.databind.ObjectMapper
npm WARN deprecated jasmine-core@{b}.{b}.0
celery worker: Hugo static build queued
gem 'devise', '~> {b}.{b}'
Otto event bus registered {n} subscribers
Max retries exceeded with url: /api/v{b}/{word}
Felix OSGi framework started
Luigi task {word}_rollup DONE
Running Maven goal: clean install
Gradle Daemon started in {n} ms
Django version {b}.{b}, using settings 'app.settings'
Flask app '{word}' running on http://127.0.0.1:{port}
HTTP/1.1 404 Not Found
HTTP/1.1 500 Internal Server Error
503 Service Unavailable (attempt {b} of 5)
200 OK in {n} ms
3 Way Merge strategy selected
{n} Park cores available
released on 2026-0{b}-1{b}
created_at: 2025-1{c}-0{b}T08:{n2}:00Z
expires 2027-0{b}-2{b}
Last-Modified: Tue, 1{b} Mar 2026 10:{n2}:00 GMT
copyright (c) 2024 {company}
vendor: {company}
region = "eu-west-{c}"
city_tier = "Paris"   # pricing tier, not a place
branch: feature/{word}-main-street-parser
def victor_mono_font_path():
class AdaBoostClassifier(BaseEstimator):
const GRACE_PERIOD_DAYS = {b}
kernel: Linux alice-runner 6.{b}.0
ok  	github.com/{word}/{word}	0.{n}s
test_{word}_roundtrip ... ok
-- Jordan normal form of a {b}x{b} matrix
Bob the Builder theme enabled
color: victoria-blue; margin: {b}px
see RFC {n} section {b}.{b}
SELECT count(*) FROM {word} WHERE status = 'active';
{n} rows affected
warehouse: Madison DC, bay {b}
ship via Lincoln hub, dock {b}
font-family: "Georgia", "Franklin Gothic", serif
build-date: 19{n2}-0{b}-1{b}
Hill climbing converged after {n} iterations
model: Oliver-{b}B-instruct
codename "Maya" released
Version: Sunset-{n}
cron: 0 {b} * * * /usr/local/bin/{word}_sync""".splitlines()


def safe(g, n):
    return [g.choice(SAFE).format(n=g.randint(2, 900), b=g.randint(1, 9), c=g.randint(1, 2), n2=g.randint(10, 59), port=g.randint(3000, 9000),
                                  word=g.choice(WORDS), company=g.choice(COMPANIES)) for _ in range(n)]


def tag(kind: str, value: str) -> str:
    return f"{OPEN}{kind}{value}{CLOSE}"


class Person:
    def __init__(self, g, pool):
        p = POOLS[pool]
        self.first, self.last = g.choice(p["first"]), g.choice(p["last"])
        if g.random() < 0.08:
            self.last += "-" + g.choice(p["last"])
        self.id = g.randint(1, 99999)
        user = g.choice([f"{self.first}.{self.last}", f"{self.first[0]}{self.last}", f"{self.first}{g.randint(1, 99)}", f"{self.last}.{self.first[0]}"])
        self.email = "".join(c for c in user.lower() if c.isascii() and (c.isalnum() or c in ".-")) + "@" + g.choice(DOMAINS)
        self.phone = g.choice([f"({g.randint(201, 989)}) {g.randint(200, 999)}-{g.randint(1000, 9999)}", f"+44 20 7946 {g.randint(1000, 9999)}",
                               f"{g.randint(201, 989)}-{g.randint(200, 999)}-{g.randint(1000, 9999)}"])
        city, state, zipcode = g.choice(p["city"])
        self.city, self.state, self.zip = city, state, zipcode
        number, street = g.randint(1, 9899), g.choice(p["street"])
        unit = g.choice(["", "", "", f", Apt {g.randint(1, 40)}{g.choice(['', 'A', 'B'])}", f" #{g.randint(1, 900)}", f", Unit {g.randint(1, 60)}", f", Flat {g.randint(1, 30)}"])
        if zipcode[:1].isdigit() and not state and g.random() < 0.6:        # continental: street first, then the number
            self.street = f"{street}{g.choice(['straße', 'gatan', 'laan', ' utca'])} {number}" if g.random() < 0.6 else f"{number} rue {street}"
            self.place = f"{zipcode} {city}"
        else:
            self.street = g.choice([f"{number} {street} {g.choice(SUFFIX)}{unit}", f"{number} {g.choice(['N', 'S', 'E', 'W'])} {street} {g.choice(SUFFIX)}{unit}",
                                    f"PO Box {g.randint(10, 9999)}"]) if g.random() < 0.95 else f"{number} {street} {g.choice(SUFFIX)}."
            self.place = f"{city}, {state} {zipcode}" if state else f"{city} {zipcode}"
        y, m, d = g.randint(1942, 2007), g.randint(1, 12), g.randint(1, 28)
        self.dob = g.choice([f"{y}-{m:02d}-{d:02d}", f"{m:02d}/{d:02d}/{y}", f"{d:02d}/{m:02d}/{y}", f"{d} {MONTHS[m - 1][:3]} {y}", f"{MONTHS[m - 1]} {d}, {y}",
                             f"{d:02d}.{m:02d}.{y}", f"{y}{m:02d}{d:02d}"])
        self.joined = f"202{g.randint(1, 6)}-{g.randint(1, 12):02d}-{g.randint(1, 28):02d}"
        self.plan, self.status, self.amount = g.choice(PLANS), g.choice(STATUS), f"{g.randint(5, 900)}.{g.randint(0, 99):02d}"
        self.company = g.choice(COMPANIES)
        self.case = g.choices(["as is", "upper", "lower"], [0.86, 0.08, 0.06])[0]

    def _case(self, s):
        return s.upper() if self.case == "upper" else s.lower() if self.case == "lower" else s

    def name(self, g, style=None):
        f, l = self._case(self.first), self._case(self.last)
        style = style or g.choices(["fl", "lf", "il", "fml", "title"], [0.7, 0.12, 0.06, 0.07, 0.05])[0]
        text = {"fl": f"{f} {l}", "lf": f"{l}, {f}", "il": f"{f[0]}. {l}", "fml": f"{f} {g.choice('ABCDEJKLMRST')}. {l}",
                "title": f"{g.choice(['Dr.', 'Mr.', 'Ms.', 'Mrs.', 'Prof.'])} {f} {l}"}[style]
        return tag("n", text)

    def address(self, g, full=None):
        full = g.random() < 0.7 if full is None else full
        sep = g.choice([", ", ", ", " "])
        return tag("a", self._case(self.street + (sep + self.place if full else "")))

    def born(self):
        return tag("d", self.dob)


# ---- formats: each takes (g, people) and returns text with tagged values

def columns(g):
    """A random set of fields for a table of people: (header, fn(person) -> cell)."""
    name_cols = g.choice([[("name", lambda p: p.name(g))], [("full_name", lambda p: p.name(g, "fl"))], [("customer", lambda p: p.name(g))],
                          [("first_name", lambda p: tag("n", p._case(p.first))), ("last_name", lambda p: tag("n", p._case(p.last)))],
                          [("surname", lambda p: tag("n", p._case(p.last))), ("given", lambda p: tag("n", p._case(p.first)))], []])
    addr = g.choice([[("address", lambda p: p.address(g))], [("street", lambda p: p.address(g, False)), ("city", lambda p: p.city), ("postal_code", lambda p: p.zip)],
                     [("shipping_address", lambda p: p.address(g, True))], [], []])
    dob = g.choice([[(g.choice(["dob", "date_of_birth", "birthdate", "birthday", "born", "DOB"]), lambda p: p.born())], [], []])
    other = [("id", lambda p: str(p.id)), ("email", lambda p: p.email), ("phone", lambda p: p.phone), ("plan", lambda p: p.plan), ("status", lambda p: p.status),
             ("created_at", lambda p: p.joined), ("signup_date", lambda p: p.joined), ("total", lambda p: p.amount), ("company", lambda p: p.company),
             ("city", lambda p: p.city), ("last_login", lambda p: p.joined + "T09:14:00Z")]
    cols = name_cols + addr + dob + g.sample(other, g.randint(1, 5))
    cols = [c for i, c in enumerate(cols) if c[0] not in [d[0] for d in cols[:i]]]
    g.shuffle(cols)
    if not any(c[0] == "id" for c in cols) and g.random() < 0.5:
        cols.insert(0, ("id", lambda p: str(p.id)))
    return cols


def f_csv(g, people):
    cols, sep = columns(g), g.choice([",", ",", ";", "\t", "|"])
    cell = lambda v: f'"{v}"' if (sep in v or g.random() < 0.1) else v
    rows = [sep.join(cell(fn(p)) for _, fn in cols) for p in people]
    return "\n".join(([sep.join(h for h, _ in cols)] if g.random() < 0.85 else []) + rows)


def f_psql(g, people):
    cols = columns(g)
    cells = [[fn(p) for _, fn in cols] for p in people]
    width = [max(len(h), 12) for h, _ in cols]
    line = lambda vals: " " + " | ".join(v + " " * max(0, w - len(strip(v)[0])) for v, w in zip(vals, width))
    return "\n".join([line([h for h, _ in cols]), "-" + "-+-".join("-" * w for w in width)] + [line(r) for r in cells] + [f"({len(people)} rows)"])


def f_insert(g, people):
    cols, table = columns(g), g.choice(["users", "customers", "patients", "employees", "contacts", "members"])
    q = lambda v: v if strip(v)[0].replace(".", "").isdigit() else "'" + v.replace("'", "''") + "'"
    return "\n".join(f"INSERT INTO {table} ({', '.join(h for h, _ in cols)}) VALUES ({', '.join(q(fn(p)) for _, fn in cols)});" for p in people)


def f_json(g, people):
    cols = columns(g)
    rows = [{h: fn(p) for h, fn in cols} for p in people]
    if g.random() < 0.3:
        rows = [{"id": p.id, g.choice(["profile", "customer", "contact"]): r} for p, r in zip(people, rows)]
    body = rows[0] if len(rows) == 1 else g.choice([rows, {"data": rows, "total": len(rows)}, {"results": rows, "next": None}])
    if g.random() < 0.3 and isinstance(body, list):
        return "\n".join(json.dumps(r, ensure_ascii=False) for r in body)
    return json.dumps(body, ensure_ascii=False, indent=g.choice([None, 2, 2, 4]))


def f_yaml(g, people):
    cols, out = columns(g), [g.choice(["users:", "fixtures:", "seed_customers:", "contacts:"])]
    for p in people:
        for i, (h, fn) in enumerate(cols):
            out.append(("  - " if i == 0 else "    ") + f"{h}: {fn(p)}")
    return "\n".join(out)


def f_pydict(g, people):
    cols = columns(g)
    rows = ["    {" + ", ".join(f'"{h}": "{fn(p)}"' for h, fn in cols) + "}," for p in people]
    return "\n".join([g.choice(["SEED_USERS = [", "test_customers = [", "FIXTURES = ["])] + rows + ["]"])


def f_log(g, people):
    out = safe(g, g.randint(1, 3))
    for p in people:
        ts = f"2026-0{g.randint(1, 9)}-1{g.randint(0, 9)}T{g.randint(10, 23)}:{g.randint(10, 59)}:07Z"
        out.append(g.choice([
            f"{ts} INFO signup user_id={p.id} name=\"{p.name(g)}\" email={p.email} plan={p.plan}",
            f"{ts} INFO order {g.randint(1000, 99999)} shipped to {p.name(g, 'fl')}, {p.address(g, True)}",
            f"{ts} WARN kyc mismatch for {p.name(g)} (dob {p.born()}), case {g.randint(100, 999)}",
            f"{ts} DEBUG payload={{\"customer\": \"{p.name(g)}\", \"ship_to\": \"{p.address(g)}\", \"total\": {p.amount}}}",
            f"[{p.status}] {p.email} last seen {p.joined} from {p.city}",
            f"{ts} INFO password reset requested by {p.name(g, 'fl')} <{p.email}>",
            f"{ts} ERROR address validation failed: '{p.address(g, True)}' for account {p.id}",
            f"{ts} INFO patient {p.name(g, 'lf')} DOB {p.born()} checked in",
            f"{ts} INFO invoice {g.randint(1000, 9999)} for {p.company} total {p.amount} paid",
        ]))
        out += safe(g, g.randint(0, 2))
    return "\n".join(out)


def f_prose(g, people):
    p, q = people[0], people[-1]
    return g.choice([
        f"Ticket #{g.randint(1000, 9999)}\nFrom: {p.name(g, 'fl')} <{p.email}>\n\nHi, my order never arrived. Please resend it to {p.address(g, True)}.\nMy phone is {p.phone}.\n\nThanks,\n{tag('n', p.first)}",
        f"Customer {p.name(g)} (born {p.born()}) called about invoice {g.randint(1000, 9999)}. Spoke with {q.name(g, 'fl')} from {q.company}. Follow up on {p.joined}.",
        f"Dear {p.name(g, 'title')},\n\nYour appointment is confirmed for {p.joined}. Our records show your date of birth as {p.born()} and your address as {p.address(g, True)}.\n\nRegards,\n{q.company}",
        f"# Meeting notes {p.joined}\n- {p.name(g, 'fl')} will own the {g.choice(WORDS)} migration\n- {q.name(g, 'fl')} to review by Friday\n- vendor: {p.company}\n- Jenkins pipeline still flaky",
        f"Deliver to:\n{p.name(g, 'fl')}\n{p.address(g, False)}\n{p.place}\n\nBilled to {q.company}, order placed {q.joined}.",
        f"Reference check for {p.name(g, 'fl')}: worked at {p.company} from 2019 to 2023 in {p.city}. Manager: {q.name(g, 'fl')}.",
    ])


def f_gitlog(g, people):
    out = []
    for p in people:
        out += [f"commit {''.join(g.choice('0123456789abcdef') for _ in range(40))}", f"Author: {p.name(g, 'fl')} <{p.email}>",
                f"Date:   Tue Mar {g.randint(1, 28)} 10:{g.randint(10, 59)}:02 2026 +0000", "", f"    fix {g.choice(WORDS)} pagination" +
                (f"\n\n    Co-authored-by: {people[0].name(g, 'fl')} <{people[0].email}>" if g.random() < 0.2 else ""), ""]
    return "\n".join(out)


def f_kv(g, people):
    out = []
    for p in people:
        fields = [("Name", p.name(g)), ("Email", p.email), ("Address", p.address(g, True)), ("Date of birth", p.born()), ("Phone", p.phone),
                  ("Member since", p.joined), ("Employer", p.company), ("City", p.city), ("Status", p.status)]
        for k, v in g.sample(fields, g.randint(3, len(fields))):
            out.append(f"{k}{g.choice([': ', ':  ', ' = ', '\t'])}{v}")
        out.append(g.choice(["", "---", "=" * 20]))
    return "\n".join(out)


def f_html(g, people):
    cols = columns(g)
    rows = ["  <tr>" + "".join(f"<td>{fn(p)}</td>" for _, fn in cols) + "</tr>" for p in people]
    return "\n".join(["<table>", "  <tr>" + "".join(f"<th>{h}</th>" for h, _ in cols) + "</tr>"] + rows + ["</table>"])


def f_code(g, people):
    p, q = people[0], people[-1]
    return g.choice([
        f"def test_checkout_ships_to_customer():\n    user = make_user(name=\"{p.name(g, 'fl')}\", address=\"{p.address(g, True)}\")\n    order = checkout(user, cart)\n    assert order.ship_to == user.address",
        f"// @author {p.name(g, 'fl')}\n// @since {p.joined}\nexport function parse{g.choice(WORDS).title()}(input) {{\n  return input.trim();\n}}",
        f"const mockPatient = {{\n  fullName: '{p.name(g, 'fl')}',\n  dateOfBirth: '{p.born()}',\n  createdAt: '{p.joined}',\n  clinic: '{p.company}',\n}};",
        f"# Maintainer: {p.name(g, 'fl')} <{p.email}>\n# Reviewed-by: {q.name(g, 'fl')}\nFROM python:3.12-slim\nRUN pip install flask",
        f"user = User.objects.create(first_name=\"{tag('n', p.first)}\", last_name=\"{tag('n', p.last)}\", birth_date=\"{p.born()}\", joined=\"{p.joined}\")",
    ])


# held out: only in pii-ood.jsonl
def f_markdown(g, people):
    cols = columns(g)
    return "\n".join(["| " + " | ".join(h for h, _ in cols) + " |", "|" + "---|" * len(cols)] + ["| " + " | ".join(fn(p) for _, fn in cols) + " |" for p in people])


def f_vcard(g, people):
    return "\n".join(f"BEGIN:VCARD\nVERSION:3.0\nFN:{p.name(g, 'fl')}\nORG:{p.company}\nEMAIL:{p.email}\nADR:;;{p.address(g, True)}\nBDAY:{p.born()}\nREV:{p.joined}\nEND:VCARD" for p in people)


def f_xml(g, people):
    return "\n".join(["<customers>"] + [f"  <customer id=\"{p.id}\">\n    <name>{p.name(g)}</name>\n    <address>{p.address(g, True)}</address>\n    <birthDate>{p.born()}</birthDate>\n    <since>{p.joined}</since>\n    <employer>{p.company}</employer>\n  </customer>" for p in people] + ["</customers>"])


def f_ruby(g, people):
    return "\n".join(f"Customer.create!(name: \"{p.name(g, 'fl')}\", street: \"{p.address(g, False)}\", city: \"{p.city}\", dob: Date.parse(\"{p.born()}\"), plan: :{p.plan})" for p in people)


FORMATS = {"csv": f_csv, "psql": f_psql, "insert": f_insert, "json": f_json, "yaml": f_yaml, "pydict": f_pydict, "log": f_log, "prose": f_prose,
           "gitlog": f_gitlog, "kv": f_kv, "html": f_html, "code": f_code}
OOD_FORMATS = {"markdown": f_markdown, "vcard": f_vcard, "xml": f_xml, "ruby": f_ruby}


def wrap(g, text):
    """Sometimes show the text the way a tool prints it: numbered lines, grep prefixes, a diff."""
    kind = g.choices(["plain", "read", "grep", "diff"], [0.6, 0.2, 0.1, 0.1])[0]
    lines = text.split("\n")
    if kind == "read":
        start = g.randint(1, 400)
        return "\n".join(f"{start + i:>6}→{l}" for i, l in enumerate(lines))
    if kind == "grep":
        path = f"{g.choice(['db', 'fixtures', 'exports', 'tests/data'])}/{g.choice(WORDS)}.{g.choice(['csv', 'sql', 'json', 'yml', 'py'])}"
        return "\n".join(f"{path}:{g.randint(1, 900)}:{l}" for l in lines)
    if kind == "diff":
        return "\n".join(g.choice(["+", "+", "-", " "]) + l for l in lines)
    return text


def strip(text):
    """Remove the tags; return (plain text, spans)."""
    out, spans, pos, i = [], [], 0, 0
    while i < len(text):
        if text[i] == OPEN:
            end = text.index(CLOSE, i)
            value = text[i + 2:end]
            spans.append({"start": pos, "end": pos + len(value), "kind": KINDS[text[i + 1]]})
            out.append(value)
            pos += len(value)
            i = end + 1
        else:
            out.append(text[i])
            pos += 1
            i += 1
    return "".join(out), spans


def example(g, pool="train", formats=FORMATS):
    """One tool output. About a quarter hold nothing to label."""
    if g.random() < 0.25:
        text = "\n".join(safe(g, g.randint(2, 14)))
        return {"source": "synthetic", "format": "safe", "text": wrap(g, text), "spans": []}
    name = g.choice(sorted(formats))
    people = [Person(g, pool) for _ in range(1 if name in ("prose", "code") and g.random() < 0.5 else g.choices([1, 2, 4, 8, 14], [0.2, 0.2, 0.3, 0.2, 0.1])[0])]
    body = formats[name](g, people)
    if g.random() < 0.35:
        body = "\n".join(safe(g, g.randint(1, 4)) + [body] + safe(g, g.randint(0, 3)))
    text, spans = strip(wrap(g, body))
    return {"source": "synthetic", "format": name, "text": text, "spans": spans}


def generate(n, seed, pool="train", formats=FORMATS):
    g = random.Random(seed)
    return [example(g, pool, formats) for _ in range(n)]


def main(argv=None):
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument("--out", default="lab/pii-data")
    ap.add_argument("--train", type=int, default=12000)
    ap.add_argument("--dev", type=int, default=1500)
    args = ap.parse_args(argv)
    out = Path(args.out)
    out.mkdir(parents=True, exist_ok=True)
    sets = {"pii-train": generate(args.train, 11), "pii-dev": generate(args.dev, 12, "held"), "pii-ood": generate(args.dev, 13, "held", OOD_FORMATS)}
    for name, rows in sets.items():
        (out / f"{name}.jsonl").write_text("".join(json.dumps(r, ensure_ascii=False) + "\n" for r in rows))
        kinds = Counter(s["kind"] for r in rows for s in r["spans"])
        print(f"{name}: {len(rows)} examples, {sum(not r['spans'] for r in rows)} with nothing to label, {dict(kinds)}, "
              f"median {sorted(len(r['text']) for r in rows)[len(rows) // 2]} characters")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
