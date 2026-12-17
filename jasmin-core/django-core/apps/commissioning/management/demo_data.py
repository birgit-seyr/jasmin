"""What ``seed_demo_data`` creates: the data lists of a German vegetable farm
over a whole year.

The farms read these rows as their own data, so the names are German."""

from __future__ import annotations

from dataclasses import dataclass
from decimal import Decimal

from apps.commissioning.models.choices import UnitOptions

CRATE_1 = "Napfkisten 1er"
CRATE_1_5 = "Napfkisten 1,5er"
CRATE_2 = "Napfkisten 2er"
CRATE_3 = "Napfkisten 3er"
CRATE_3_5 = "Napfkisten 3,5er"
CRATE_4 = "Napfkisten 4er"
BIG_CRATE_750 = "Großkisten 0,75er"
BIG_CRATE_1000 = "Großkisten 1er"

WHOLESALER = "Naturkost Großhandel Süd"
MUSHROOM_FARM = "Pilzhof Talmühle"
POTATO_FARM = "Biohof Sonnenacker"

KG = UnitOptions.KG
PCS = UnitOptions.PCS
BUNCH = UnitOptions.BUNCH


@dataclass(frozen=True)
class DemoCrate:
    name: str
    short_name: str
    deposit: Decimal


@dataclass(frozen=True)
class DemoCompany:
    name: str
    address: str
    zip_code: str
    city: str


@dataclass(frozen=True)
class DemoArticle:
    """``per_pu`` is the amount in a crate and ``price`` the net price, both
    per ``unit``; ``weight`` is the kg of one medium piece, or of one medium
    bunch where the unit is a bunch. Resellers get the same crate and amount
    unless ``reseller_crate`` and ``reseller_per_pu`` say otherwise."""

    name: str
    unit: str
    per_pu: str
    price: str
    weight: str | None = None
    crate: str = CRATE_3_5
    reseller_crate: str | None = None
    reseller_per_pu: str | None = None
    pieces_per_bunch: int | None = None
    supplier: str | None = None


CRATES: tuple[DemoCrate, ...] = (
    DemoCrate(CRATE_1, "Napf 1er", Decimal("4.95")),
    DemoCrate(CRATE_1_5, "Napf 1,5er", Decimal("4.95")),
    DemoCrate(CRATE_2, "Napf 2er", Decimal("4.95")),
    DemoCrate(CRATE_3, "Napf 3er", Decimal("4.95")),
    DemoCrate(CRATE_3_5, "Napf 3,5er", Decimal("4.95")),
    DemoCrate(CRATE_4, "Napf 4er", Decimal("4.95")),
    DemoCrate(BIG_CRATE_750, "GK 750", Decimal("4.95")),
    DemoCrate(BIG_CRATE_1000, "GK 1000", Decimal("4.95")),
)

PLOTS: tuple[str, ...] = (
    "Acker Nord",
    "Acker Süd",
    "Hausfeld",
    "Folientunnel 1",
    "Folientunnel 2",
)

SUPPLIERS: tuple[DemoCompany, ...] = (
    DemoCompany(WHOLESALER, "Gewerbestraße 12", "12345", "Musterstadt"),
    DemoCompany(MUSHROOM_FARM, "Mühlenweg 3", "12345", "Musterstadt"),
    DemoCompany(POTATO_FARM, "Feldstraße 1", "12346", "Musterdorf"),
)

CUSTOMERS: tuple[DemoCompany, ...] = (
    DemoCompany("Bioladen Gartenstadt", "Rosenstraße 8", "12345", "Musterstadt"),
    DemoCompany("Hofladen am Bach", "Bachgasse 2", "12346", "Musterdorf"),
    DemoCompany("Kantine Sonnenhof", "Industriestraße 40", "12345", "Musterstadt"),
    DemoCompany("Naturkost Markthalle", "Marktplatz 5", "12345", "Musterstadt"),
)

# Sold to resellers in pieces, at the net price.
EXTRA_ARTICLES: tuple[tuple[str, Decimal], ...] = (
    ("Hofführung", Decimal("80.00")),
    ("Lieferpauschale", Decimal("12.00")),
)

ARTICLES: tuple[DemoArticle, ...] = (
    # Roots and tubers
    DemoArticle("Frühmöhren", KG, "15", "2.60", "0.08"),
    DemoArticle("Gelbe Bete", KG, "8", "2.40", "0.12"),
    DemoArticle("Herbstrüben", KG, "12", "1.80", "0.1"),
    DemoArticle("Herbstrüben", PCS, "25", "0.40", "0.1"),
    DemoArticle("Kartoffeln Anuschka", KG, "13", "1.70", "0.1", CRATE_3),
    DemoArticle("Kartoffeln Bellinda", KG, "13", "1.70", "0.1"),
    DemoArticle("Kartoffeln Simonetta", KG, "13", "1.70", "0.1"),
    DemoArticle("Kartoffeln Früh", KG, "13", "2.40", "0.08"),
    DemoArticle("Knollensellerie", KG, "10", "2.60", "0.7"),
    DemoArticle("Knollensellerie", PCS, "14", "1.80", "0.7"),
    DemoArticle("Kohlrübe", KG, "13", "1.60", "0.2"),
    DemoArticle("Kohlrübe", PCS, "25", "0.60", "0.2"),
    DemoArticle("Mairübe", KG, "8", "2.60", "0.15"),
    DemoArticle("Mairübe", PCS, "40", "0.60", "0.15"),
    DemoArticle("Mairübe Bund", BUNCH, "25", "2.00", "0.4", pieces_per_bunch=4),
    DemoArticle("Mairübe rot Bund", BUNCH, "25", "2.10", "0.4", pieces_per_bunch=4),
    DemoArticle("Möhren", KG, "10", "1.90", "0.1", reseller_crate=CRATE_3),
    DemoArticle("Möhren gewaschen", KG, "14", "2.20", "0.1", CRATE_2),
    DemoArticle("Möhren Früh rot, gelb", KG, "15", "2.90", "0.08"),
    DemoArticle("Möhren Bund", BUNCH, "10", "2.20", "0.8", CRATE_3, pieces_per_bunch=8),
    DemoArticle("Pastinaken", KG, "8", "3.40", "0.15"),
    DemoArticle("Radies", BUNCH, "30", "1.30", "0.1", pieces_per_bunch=10),
    DemoArticle("Radies Eiszapfen", BUNCH, "25", "1.50", "0.1", pieces_per_bunch=8),
    DemoArticle("Radies mit Grün", KG, "3", "6.50"),
    DemoArticle("Rettich", PCS, "30", "0.90", "0.15"),
    DemoArticle("Rettich rot", KG, "10", "2.60", "0.2"),
    DemoArticle("Rettich weiß", KG, "10", "2.40", "0.2"),
    DemoArticle("Rettich weiß", PCS, "10", "1.00", "0.25"),
    DemoArticle("Schwarzer Rettich", KG, "3", "2.60", "0.1"),
    DemoArticle("Schwarzer Rettich", PCS, "25", "0.60", "0.1"),
    DemoArticle("Rote Bete", KG, "8", "1.90", "0.12", reseller_crate=CRATE_3),
    DemoArticle("Rote Bete Bund", BUNCH, "25", "2.20", "0.75", pieces_per_bunch=3),
    DemoArticle("Rote Bete Tondo", KG, "8", "2.60", "0.12"),
    DemoArticle("Schwarzwurzel", KG, "8", "6.20", "0.1"),
    DemoArticle("Wurzelpetersilie", KG, "8", "4.20", "0.15"),
    # Onions, leeks and garlic
    DemoArticle("Frühlingszwiebeln", BUNCH, "30", "1.40", "0.15", pieces_per_bunch=6),
    DemoArticle(
        "Frühlingszwiebeln grün", BUNCH, "30", "1.40", "0.15", pieces_per_bunch=6
    ),
    DemoArticle(
        "Frühlingszwiebeln violett", BUNCH, "30", "1.50", "0.15", pieces_per_bunch=6
    ),
    DemoArticle(
        "Frühlingszwiebeln weiß", BUNCH, "30", "1.40", "0.15", pieces_per_bunch=6
    ),
    DemoArticle("Gemüsezwiebeln", KG, "10", "2.20", "0.2"),
    DemoArticle("Gemüsezwiebeln", PCS, "30", "0.60", "0.25"),
    DemoArticle("Knoblauch", KG, "3", "14.00", "0.05", CRATE_3),
    DemoArticle("Knoblauch", PCS, "50", "0.90", "0.05", reseller_crate=CRATE_1),
    DemoArticle("Knoblauch frisch", PCS, "50", "1.10", "0.05"),
    DemoArticle("Knoblauch Herbst", PCS, "50", "0.90", "0.05"),
    DemoArticle("Lauch", KG, "5", "2.60", "0.15", reseller_crate=CRATE_4),
    DemoArticle("Lauchzwiebeln", BUNCH, "25", "1.40", "0.15", pieces_per_bunch=6),
    # Cabbages
    DemoArticle("Blumenkohl", PCS, "8", "2.60", "0.7", reseller_crate=CRATE_4),
    DemoArticle("Blumenkohl grün", PCS, "8", "2.80", "0.4"),
    DemoArticle("Blumenkohl violett", PCS, "8", "2.90", "0.4"),
    DemoArticle("Blumenkohl weiß", PCS, "8", "2.60", "0.4"),
    DemoArticle("Brokkoli", KG, "5", "4.40", "0.25"),
    DemoArticle("Brokkoli", PCS, "15", "1.40", "0.3"),
    DemoArticle("Chinakohl", KG, "5", "2.40", "0.7"),
    DemoArticle("Chinakohl", PCS, "6", "1.80", "0.7", reseller_crate=CRATE_4),
    DemoArticle("Chinakohl rot", PCS, "6", "1.60", "0.3"),
    DemoArticle("Grünkohl", KG, "4", "4.60"),
    DemoArticle("Grünkohl lila", KG, "4", "4.80"),
    DemoArticle("Grünkohl rot", KG, "4", "4.80"),
    DemoArticle("Kohlrabi", PCS, "20", "1.00", "0.2"),
    DemoArticle("Kohlrabi blau", PCS, "20", "1.00", "0.2"),
    DemoArticle("Kohlrabi grün", PCS, "20", "1.00", "0.2"),
    DemoArticle("Kohlrabi lila", PCS, "20", "1.00", "0.2"),
    DemoArticle("Kohlrabi weiß", PCS, "20", "1.00", "0.2"),
    DemoArticle("Kohlrabi Superschmelz", KG, "10", "2.20", "0.8"),
    DemoArticle(
        "Kohlrabi Superschmelz",
        PCS,
        "100",
        "1.80",
        "0.8",
        BIG_CRATE_1000,
        CRATE_3_5,
        "10",
    ),
    DemoArticle("Pak Choi", KG, "5", "4.20", "0.2"),
    DemoArticle("Pak Choi", PCS, "10", "1.50", "0.3", reseller_crate=CRATE_2),
    DemoArticle("Romanesco", PCS, "8", "2.80", "0.3"),
    DemoArticle("Rosenkohl", KG, "4", "4.80"),
    DemoArticle("Rotkohl", KG, "10", "1.70", "1.3"),
    DemoArticle("Rotkohl", PCS, "8", "2.20", "1.3"),
    DemoArticle("Schwarzkohl", KG, "4", "6.90"),
    DemoArticle("Spitzkohl", KG, "5", "2.30", "0.8"),
    DemoArticle("Spitzkohl", PCS, "8", "1.90", "0.8"),
    DemoArticle("Weißkohl", KG, "10", "1.40", "1.3"),
    DemoArticle("Weißkohl", PCS, "6", "1.90", "1.3"),
    DemoArticle("Wirsing", KG, "8", "2.20", "0.7"),
    DemoArticle("Wirsing", PCS, "8", "1.70", "0.7"),
    # Salads and leafy greens
    DemoArticle("Asiasalate", KG, "4", "12.50", crate=CRATE_1),
    DemoArticle("Batavia grün", PCS, "8", "1.30", "0.2"),
    DemoArticle("Batavia rot", PCS, "8", "1.30", "0.2"),
    DemoArticle("Eichblatt grün", PCS, "8", "1.30", "0.2", reseller_crate=CRATE_2),
    DemoArticle("Eichblatt rot", PCS, "8", "1.30", "0.2", reseller_crate=CRATE_2),
    DemoArticle("Eisbergsalat", PCS, "8", "1.40", "0.3"),
    DemoArticle("Endivie", PCS, "8", "1.60", "0.4"),
    DemoArticle("Feldsalat", KG, "4", "14.00", reseller_crate=CRATE_1_5),
    DemoArticle("Frisée", PCS, "8", "1.50", "0.2"),
    DemoArticle("Kopfsalat", PCS, "8", "1.30", "0.25", reseller_crate=CRATE_2),
    DemoArticle("Kopfsalat grün", PCS, "8", "1.30", "0.25"),
    DemoArticle("Kopfsalat rot", PCS, "8", "1.30", "0.2"),
    DemoArticle("Krul Salat", PCS, "8", "1.30", "0.2"),
    DemoArticle("Krul Salat grün", PCS, "8", "1.30", "0.2"),
    DemoArticle("Krul Salat rot", PCS, "8", "1.30", "0.2"),
    DemoArticle("Lollo bionda", PCS, "8", "1.30", "0.2"),
    DemoArticle("Lollo rosso", PCS, "8", "1.30", "0.2"),
    DemoArticle("Lollo verde", PCS, "8", "1.30", "0.2"),
    DemoArticle("Mangold", KG, "4", "5.40", "0.1"),
    DemoArticle("Mangold bunt", KG, "4", "5.80", "0.1"),
    DemoArticle("Mangold grün", KG, "4", "5.40", "0.1"),
    DemoArticle("Mangold weiß", KG, "4", "5.40", "0.1"),
    DemoArticle("Portulak", KG, "1", "13.00"),
    DemoArticle("Postelein", KG, "4", "12.00", reseller_crate=CRATE_1_5),
    DemoArticle("Radicchio", KG, "3", "5.60", "0.2"),
    DemoArticle("Radicchio", PCS, "15", "1.30", "0.2"),
    DemoArticle("Romana", PCS, "8", "1.40", "0.2"),
    DemoArticle("Rucola", KG, "1", "11.00", crate=CRATE_1),
    DemoArticle("Rucola Bund", BUNCH, "50", "1.30", "0.1"),
    DemoArticle("Salanova", PCS, "8", "1.30", "0.15"),
    DemoArticle("Salanova rot", PCS, "8", "1.30", "0.15"),
    DemoArticle("Salat", PCS, "8", "1.30", "0.2"),
    DemoArticle("Schnittsalat Babyleaf", KG, "4", "12.00"),
    DemoArticle("Spinat", KG, "3", "7.50", reseller_crate=CRATE_2),
    DemoArticle("Zuckerhut", KG, "5", "2.80", "0.7"),
    DemoArticle("Zuckerhut", PCS, "8", "1.90", "0.7"),
    # Summer vegetables
    DemoArticle("Artischocken", PCS, "30", "1.60", "0.1", CRATE_3),
    DemoArticle("Auberginen", KG, "6", "4.90", "0.3"),
    DemoArticle("Auberginen", PCS, "25", "1.50", "0.3"),
    DemoArticle("Buschbohnen", KG, "5", "6.40", reseller_crate=CRATE_2),
    DemoArticle("Chili", PCS, "20", "0.40", "0.01", CRATE_1),
    DemoArticle("Fenchel", KG, "5", "3.60", "0.2"),
    DemoArticle("Fenchel", PCS, "30", "0.90", "0.2"),
    DemoArticle("Gurken", PCS, "25", "1.10", "0.25", CRATE_3),
    DemoArticle("Paprika", PCS, "40", "1.10", "0.2"),
    DemoArticle("Paprika gelb", PCS, "40", "1.10", "0.2"),
    DemoArticle("Paprika orange", PCS, "40", "1.10", "0.2"),
    DemoArticle("Paprika rot", PCS, "40", "1.10", "0.2"),
    DemoArticle("Peperoni", PCS, "60", "0.40", "0.01"),
    DemoArticle("Peperoni Jalapeño grün", PCS, "50", "0.40", "0.01"),
    DemoArticle("Rhabarber", KG, "5", "3.80", "0.08"),
    DemoArticle("Rhabarber", PCS, "50", "0.40", "0.08"),
    DemoArticle("Salattomaten", KG, "5", "4.40", "0.2", CRATE_1),
    DemoArticle("Spargel weiß", KG, "15", "9.50", "0.08"),
    DemoArticle("Spitzpaprika", PCS, "60", "0.70", "0.1"),
    DemoArticle("Spitzpaprika gelb", PCS, "60", "0.70", "0.1"),
    DemoArticle("Spitzpaprika orange", KG, "6", "6.20", "0.08"),
    DemoArticle("Spitzpaprika orange", PCS, "60", "0.70", "0.1"),
    DemoArticle("Spitzpaprika rot", PCS, "60", "0.70", "0.1"),
    DemoArticle("Stangenbohnen", KG, "5", "6.80"),
    DemoArticle("Staudensellerie", PCS, "16", "1.60", "0.2"),
    DemoArticle("Tomaten", KG, "5", "4.20", "0.1", CRATE_1, CRATE_1_5),
    DemoArticle("Tomaten gelb", KG, "5", "4.60", "0.1", CRATE_1),
    DemoArticle("Tomaten rot", KG, "5", "4.20", "0.1", CRATE_1),
    DemoArticle("Tomaten Strauch", KG, "5", "4.60", "0.1", CRATE_1),
    DemoArticle("Tomaten Cherry", KG, "5", "7.20", "0.02", CRATE_1, CRATE_1_5),
    DemoArticle("Tomaten Cherry braun", KG, "5", "7.60", "0.02", CRATE_1),
    DemoArticle("Tomaten Cherry gelb", KG, "5", "7.40", "0.02", CRATE_1),
    DemoArticle("Tomaten Cherry orange", KG, "5", "7.40", "0.02", CRATE_1),
    DemoArticle("Tomaten Cherry rot", KG, "5", "7.20", "0.02", CRATE_1),
    DemoArticle("Tomaten Cocktail", KG, "5", "6.20", "0.04", CRATE_1),
    DemoArticle("Tomaten Cocktail gelb", KG, "5", "6.40", "0.04", CRATE_1),
    DemoArticle("Tomaten Cocktail orange", KG, "5", "6.40", "0.04", CRATE_1),
    DemoArticle("Tomaten Cocktail rot", KG, "5", "6.20", "0.04", CRATE_1),
    DemoArticle("Zucchini", KG, "6", "2.30", "0.3"),
    DemoArticle("Zucchini", PCS, "20", "0.80", "0.4"),
    DemoArticle("Zucchini gelb", KG, "6", "2.50", "0.3"),
    DemoArticle("Zucchini gelb", PCS, "20", "0.90", "0.3"),
    DemoArticle("Zucchini grün", KG, "6", "2.30", "0.3"),
    DemoArticle("Zucchini grün", PCS, "20", "0.80", "0.3"),
    DemoArticle("Zuckermais", PCS, "25", "0.90", "0.2"),
    # Pumpkins
    DemoArticle("Kürbis Butternut", KG, "10", "2.40", "1.5"),
    DemoArticle("Kürbis Butternut", PCS, "8", "3.40", "1.5"),
    DemoArticle("Kürbis Futsu Black", KG, "10", "2.80", "1.5"),
    DemoArticle("Kürbis Futsu Black", PCS, "8", "4.00", "1.5"),
    DemoArticle("Kürbis Hokkaido", KG, "10", "2.20", "1.2"),
    DemoArticle(
        "Kürbis Hokkaido", PCS, "250", "2.60", "1.2", BIG_CRATE_1000, CRATE_3_5, "8"
    ),
    DemoArticle("Kürbis Hokkaido grün", KG, "10", "2.40", "1.2"),
    DemoArticle("Kürbis Hokkaido grün", PCS, "8", "2.80", "1.2"),
    DemoArticle("Kürbis Sweet Dumpling", KG, "10", "2.80", "0.8"),
    DemoArticle("Kürbis Sweet Dumpling", PCS, "8", "2.20", "0.8"),
    # Herbs
    DemoArticle("Basilikum", BUNCH, "50", "1.60", "0.05"),
    DemoArticle("Bohnenkraut", BUNCH, "50", "1.30", "0.03", CRATE_1),
    DemoArticle("Dill", BUNCH, "25", "1.30", "0.03"),
    DemoArticle("Estragon", BUNCH, "25", "1.50", "0.03"),
    DemoArticle("Koriander", BUNCH, "50", "1.40", "0.03"),
    DemoArticle("Koriander", KG, "4", "22.00"),
    DemoArticle("Majoran", BUNCH, "50", "1.40", "0.03"),
    DemoArticle("Minze", BUNCH, "25", "1.40", "0.03", CRATE_1),
    DemoArticle("Oregano", BUNCH, "25", "1.40", "0.03"),
    DemoArticle(
        "Petersilie glatt", BUNCH, "25", "1.20", "0.03", reseller_crate=CRATE_1
    ),
    DemoArticle("Petersilie glatt", KG, "4", "18.00"),
    DemoArticle("Petersilie kraus", BUNCH, "50", "1.20", "0.03"),
    DemoArticle("Rosmarin", BUNCH, "50", "1.50", "0.03"),
    DemoArticle("Salbei", BUNCH, "25", "1.50", "0.03"),
    DemoArticle("Schnittlauch", BUNCH, "25", "1.10", "0.03", reseller_crate=CRATE_1),
    DemoArticle("Thai-Basilikum", BUNCH, "50", "1.70", "0.03"),
    DemoArticle("Thymian", BUNCH, "25", "1.50", "0.03"),
    DemoArticle("Thymian", KG, "4", "28.00"),
    DemoArticle("Ysop", BUNCH, "50", "1.50", "0.03"),
    DemoArticle("Zitronenmelisse", BUNCH, "25", "1.40", "0.03"),
    # Bought in, named as the app names them
    DemoArticle(
        "Champignon 200er Zukauf", PCS, "10", "2.10", "0.2", supplier=MUSHROOM_FARM
    ),
    DemoArticle(
        "Champignon 250er Zukauf", PCS, "10", "2.50", "0.25", supplier=MUSHROOM_FARM
    ),
    DemoArticle(
        "Gurken Zukauf", PCS, "25", "1.00", "0.25", CRATE_3, supplier=WHOLESALER
    ),
    DemoArticle(
        "Kartoffeln Zukauf",
        KG,
        "500",
        "1.50",
        "0.1",
        BIG_CRATE_1000,
        CRATE_3,
        "13",
        supplier=POTATO_FARM,
    ),
    DemoArticle(
        "Kartoffeln Bellinda Zukauf",
        KG,
        "500",
        "1.50",
        "0.1",
        BIG_CRATE_1000,
        CRATE_3,
        "13",
        supplier=POTATO_FARM,
    ),
    DemoArticle(
        "Kartoffeln gewaschen Zukauf",
        KG,
        "14",
        "1.80",
        "0.1",
        CRATE_2,
        supplier=POTATO_FARM,
    ),
    DemoArticle("Kürbis Butternut Zukauf", PCS, "8", "3.20", "1", supplier=WHOLESALER),
    DemoArticle(
        "Möhren Zukauf",
        KG,
        "400",
        "1.60",
        "0.1",
        BIG_CRATE_1000,
        CRATE_3_5,
        "10",
        supplier=WHOLESALER,
    ),
    DemoArticle("Spargel Zukauf", KG, "15", "8.90", "0.08", supplier=WHOLESALER),
    DemoArticle(
        "Zwiebeln gelb Zukauf",
        KG,
        "495",
        "1.50",
        "0.15",
        BIG_CRATE_1000,
        CRATE_3_5,
        "10",
        supplier=WHOLESALER,
    ),
)
