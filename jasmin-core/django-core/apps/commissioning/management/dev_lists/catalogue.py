"""What ``seed_dev_lists`` plants: the produce of a December week, the
suppliers and reseller customers, and the members of the large station.

The tenant's lists are German, so the produce, the companies and the notes are
German too; every name is looked up before it is created."""

from __future__ import annotations

from dataclasses import dataclass
from decimal import Decimal

from apps.commissioning.models.choices import ShareOptions, UnitOptions

HARVEST_CRATE = "Erntekiste 60x40"
LEAF_CRATE = "Salatkiste flach"

WHOLESALER = "Naturkost Großhandel Süd"
MUSHROOM_FARM = "Pilzhof Talmühle"
BEEKEEPER = "Imkerei Lindenblüte"


@dataclass(frozen=True)
class Produce:
    """One share article and how the week plans it.

    ``small`` and ``large`` are the amounts per share of the smallest
    harvest-share size and of the larger ones, ``add_on`` the amount per fruit
    or honey share; an article without any is ordered by the resellers only.
    ``plot`` indexes the farm's plots, ordered by name.
    """

    name: str
    unit: str
    per_pu: Decimal
    price: Decimal
    share_option: str = ShareOptions.HARVEST_SHARE
    supplier: str | None = None
    small: Decimal | None = None
    large: Decimal | None = None
    add_on: Decimal | None = None
    every_day: bool = False
    washing: bool = False
    cleaning: bool = False
    plot: int | None = None
    bed: int | None = None
    harvest_note: str | None = None
    packing_note: str | None = None
    other_size: str | None = None
    crate: str = HARVEST_CRATE

    @property
    def is_purchased(self) -> bool:
        return self.supplier is not None

    @property
    def in_shares(self) -> bool:
        return any(
            amount is not None for amount in (self.small, self.large, self.add_on)
        )


KG = UnitOptions.KG
PCS = UnitOptions.PCS
BUNCH = UnitOptions.BUNCH
FRUIT = ShareOptions.HARVEST_SHARE_FRUITS_ONLY
HONEY = ShareOptions.HONEY_SHARE


def _amount(value: str) -> Decimal:
    return Decimal(value)


PRODUCE: tuple[Produce, ...] = (
    # In the harvest shares.
    Produce(
        "Kartoffeln mehligkochend",
        KG,
        _amount("12.5"),
        _amount("1.60"),
        small=_amount("1.0"),
        large=_amount("1.5"),
        every_day=True,
        harvest_note="aus dem Lager, große Knollen aussortieren",
    ),
    Produce(
        "Möhren",
        KG,
        _amount("10"),
        _amount("1.90"),
        small=_amount("0.75"),
        large=_amount("1.0"),
        every_day=True,
        washing=True,
        plot=0,
        bed=4,
    ),
    Produce(
        "Gelbe Bete",
        KG,
        _amount("10"),
        _amount("2.40"),
        small=_amount("0.5"),
        large=_amount("0.75"),
        washing=True,
        plot=0,
        bed=7,
    ),
    Produce(
        "Knollensellerie",
        PCS,
        _amount("12"),
        _amount("1.80"),
        small=_amount("1"),
        large=_amount("1"),
        every_day=True,
        cleaning=True,
        plot=1,
        bed=2,
        other_size="L",
    ),
    Produce(
        "Winterlauch",
        KG,
        _amount("8"),
        _amount("2.60"),
        small=_amount("0.4"),
        large=_amount("0.6"),
        cleaning=True,
        plot=1,
        bed=5,
        harvest_note="äußere Blätter dranlassen",
    ),
    Produce(
        "Hokkaido-Kürbis",
        PCS,
        _amount("10"),
        _amount("2.20"),
        small=_amount("1"),
        large=_amount("1"),
        every_day=True,
        other_size="S",
    ),
    Produce(
        "Rosenkohl",
        KG,
        _amount("5"),
        _amount("4.80"),
        small=_amount("0.25"),
        large=_amount("0.4"),
        cleaning=True,
        plot=2,
        bed=3,
    ),
    Produce(
        "Spinat",
        KG,
        _amount("3"),
        _amount("7.50"),
        small=_amount("0.2"),
        large=_amount("0.3"),
        washing=True,
        plot=4,
        bed=1,
        harvest_note="nur bei trockenem Wetter",
        packing_note="in Tüte packen",
        crate=LEAF_CRATE,
    ),
    Produce(
        "Postelein",
        KG,
        _amount("2"),
        _amount("12.00"),
        small=_amount("0.1"),
        large=_amount("0.15"),
        washing=True,
        plot=4,
        bed=3,
        packing_note="in Tüte packen",
        crate=LEAF_CRATE,
    ),
    Produce(
        "Chinakohl",
        PCS,
        _amount("8"),
        _amount("2.10"),
        small=_amount("1"),
        large=_amount("1"),
        plot=2,
        bed=6,
    ),
    Produce(
        "Petersilie glatt",
        BUNCH,
        _amount("20"),
        _amount("1.20"),
        small=_amount("1"),
        large=_amount("1"),
        every_day=True,
        plot=4,
        bed=5,
        packing_note="mit Gummi bündeln",
        crate=LEAF_CRATE,
    ),
    Produce(
        "Zwiebeln gelb",
        KG,
        _amount("12.5"),
        _amount("1.80"),
        small=_amount("0.5"),
        large=_amount("0.75"),
        every_day=True,
    ),
    Produce(
        "Pak Choi",
        PCS,
        _amount("12"),
        _amount("1.50"),
        small=_amount("1"),
        large=_amount("2"),
        plot=4,
        bed=2,
        crate=LEAF_CRATE,
    ),
    Produce(
        "Schwarzwurzeln",
        KG,
        _amount("10"),
        _amount("6.20"),
        large=_amount("0.5"),
        washing=True,
        plot=1,
        bed=8,
    ),
    Produce(
        "Ingwer Zukauf",
        KG,
        _amount("5"),
        _amount("9.80"),
        supplier=WHOLESALER,
        small=_amount("0.05"),
        large=_amount("0.1"),
    ),
    Produce(
        "Champignons Zukauf",
        KG,
        _amount("3"),
        _amount("8.40"),
        supplier=MUSHROOM_FARM,
        large=_amount("0.25"),
        packing_note="kühl lagern",
    ),
    # In the fruit shares.
    Produce(
        "Äpfel Topaz",
        KG,
        _amount("12"),
        _amount("2.80"),
        share_option=FRUIT,
        add_on=_amount("1.0"),
        every_day=True,
    ),
    Produce(
        "Birnen Conference",
        KG,
        _amount("10"),
        _amount("3.20"),
        share_option=FRUIT,
        add_on=_amount("0.5"),
        plot=3,
        bed=2,
    ),
    Produce(
        "Quitten",
        KG,
        _amount("10"),
        _amount("3.60"),
        share_option=FRUIT,
        add_on=_amount("0.5"),
        plot=3,
        bed=1,
        harvest_note="nur gelbe Früchte",
    ),
    Produce(
        "Zitronen Zukauf",
        KG,
        _amount("5"),
        _amount("4.40"),
        share_option=FRUIT,
        supplier=WHOLESALER,
        add_on=_amount("0.25"),
    ),
    Produce(
        "Orangen Zukauf",
        KG,
        _amount("10"),
        _amount("3.20"),
        share_option=FRUIT,
        supplier=WHOLESALER,
        add_on=_amount("0.75"),
        every_day=True,
    ),
    # In the honey shares.
    Produce(
        "Blütenhonig 500 g Zukauf",
        PCS,
        _amount("12"),
        _amount("6.90"),
        share_option=HONEY,
        supplier=BEEKEEPER,
        add_on=_amount("1"),
        every_day=True,
    ),
    # Ordered by the resellers only. Which customers order an article follows
    # its place here, so a new one goes at the end and earlier orders stay put.
    Produce("Rote Zwiebeln", KG, _amount("12.5"), _amount("2.40")),
    Produce("Schalotten", KG, _amount("5"), _amount("4.90")),
    Produce("Knoblauch", KG, _amount("2"), _amount("14.00")),
    Produce("Rotkohl", KG, _amount("15"), _amount("1.70"), plot=2, bed=2),
    Produce("Weißkohl", KG, _amount("15"), _amount("1.40"), plot=2, bed=7),
    Produce("Wirsing", KG, _amount("10"), _amount("2.20"), plot=2, bed=1),
    Produce(
        "Palmkohl",
        KG,
        _amount("4"),
        _amount("6.90"),
        plot=2,
        bed=4,
        harvest_note="nur die jungen Blätter",
    ),
    Produce("Schwarzkohl", KG, _amount("4"), _amount("7.20"), plot=2, bed=5),
    Produce("Zuckerhut", PCS, _amount("10"), _amount("1.90"), plot=2, bed=8),
    Produce(
        "Radicchio Chioggia",
        KG,
        _amount("4"),
        _amount("5.60"),
        plot=4,
        bed=6,
        crate=LEAF_CRATE,
    ),
    Produce("Endivie", PCS, _amount("12"), _amount("1.60"), plot=4, bed=7),
    Produce(
        "Rucola", KG, _amount("2"), _amount("11.00"), plot=4, bed=4, crate=LEAF_CRATE
    ),
    Produce(
        "Asia-Salat",
        KG,
        _amount("2"),
        _amount("12.50"),
        plot=4,
        bed=8,
        crate=LEAF_CRATE,
    ),
    Produce("Petersilienwurzel", KG, _amount("10"), _amount("4.20"), plot=1, bed=3),
    Produce("Topinambur", KG, _amount("10"), _amount("3.80"), plot=1, bed=9),
    Produce("Steckrüben", KG, _amount("12.5"), _amount("1.60"), plot=0, bed=10),
    Produce("Butternut-Kürbis", KG, _amount("12"), _amount("2.40")),
    Produce("Rettich schwarz", PCS, _amount("15"), _amount("1.30"), plot=0, bed=11),
    Produce("Meerrettich", KG, _amount("2"), _amount("12.00"), plot=1, bed=10),
    Produce("Ringelbete", KG, _amount("10"), _amount("2.60"), plot=0, bed=8),
    Produce("Haferwurzel", KG, _amount("5"), _amount("6.50"), plot=1, bed=11),
    Produce("Bamberger Hörnchen", KG, _amount("12.5"), _amount("3.40")),
    Produce(
        "Mairübchen",
        BUNCH,
        _amount("15"),
        _amount("2.20"),
        plot=4,
        bed=9,
        crate=LEAF_CRATE,
    ),
    Produce(
        "Schnittlauch",
        BUNCH,
        _amount("20"),
        _amount("1.10"),
        plot=4,
        bed=10,
        crate=LEAF_CRATE,
    ),
    Produce(
        "Lauchzwiebeln",
        BUNCH,
        _amount("20"),
        _amount("1.40"),
        plot=4,
        bed=11,
        crate=LEAF_CRATE,
    ),
    Produce("Staudensellerie", PCS, _amount("10"), _amount("2.40"), plot=4, bed=12),
    Produce("Spitzkohl", KG, _amount("10"), _amount("2.30"), plot=2, bed=9),
    Produce(
        "Mangold", KG, _amount("4"), _amount("5.40"), plot=4, bed=13, crate=LEAF_CRATE
    ),
    Produce("Muskatkürbis", KG, _amount("15"), _amount("2.10")),
    Produce("Rettich weiß", PCS, _amount("15"), _amount("1.20"), plot=0, bed=12),
    Produce(
        "Rosmarin",
        BUNCH,
        _amount("20"),
        _amount("1.60"),
        plot=4,
        bed=14,
        crate=LEAF_CRATE,
    ),
    Produce(
        "Salbei",
        BUNCH,
        _amount("20"),
        _amount("1.60"),
        plot=4,
        bed=14,
        crate=LEAF_CRATE,
    ),
)


@dataclass(frozen=True)
class Company:
    name: str
    address: str
    zip_code: str
    city: str
    order_note: str | None = None


SUPPLIERS: tuple[Company, ...] = (
    Company(WHOLESALER, "Gewerbestraße 12", "79108", "Freiburg"),
    Company(MUSHROOM_FARM, "Mühlenweg 3", "77971", "Kippenheim"),
    Company(BEEKEEPER, "Am Bienenhaus 1", "77960", "Seelbach"),
)

CUSTOMERS: tuple[Company, ...] = (
    Company(
        "Bioladen Gartenstadt",
        "Rosenstraße 8",
        "77933",
        "Lahr",
        order_note="Lieferung bitte bis 9 Uhr, Hintereingang",
    ),
    Company("Hofladen am Bach", "Bachgasse 2", "77948", "Friesenheim"),
    Company(
        "Kantine Sonnenhof",
        "Industriestraße 40",
        "77933",
        "Lahr",
        order_note="Rechnung an die Verwaltung",
    ),
    Company("Naturkost Markthalle", "Marktplatz 5", "77652", "Offenburg"),
)

# Notes on some order lines, given in turn to every fifth line.
ORDER_LINE_NOTES: tuple[str, ...] = (
    "bitte kleine Köpfe",
    "gewaschen liefern",
    "lose, ohne Kiste",
    "für das Mittagsmenü am Freitag",
)

MEMBERS: tuple[tuple[str, str, str], ...] = (
    ("Lena", "Hofmann", "Lindenweg 4"),
    ("Jonas", "Becker", "Schillerstraße 17"),
    ("Mia", "Wagner", "Am Bühl 9"),
    ("Felix", "Schäfer", "Kirchgasse 2"),
    ("Hannah", "Koch", "Talstraße 31"),
    ("Paul", "Richter", "Brunnenweg 6"),
    ("Emilia", "Klein", "Mühlbachstraße 12"),
    ("Leon", "Wolf", "Gartenweg 3"),
    ("Sophie", "Neumann", "Hauptstraße 88"),
    ("Noah", "Schwarz", "Rebenweg 15"),
    ("Clara", "Zimmermann", "Bergstraße 44"),
    ("Elias", "Braun", "Wiesenstraße 7"),
    ("Marie", "Krüger", "Ahornweg 21"),
    ("Ben", "Hartmann", "Schulstraße 5"),
    ("Lina", "Lange", "Eichendorffstraße 19"),
    ("Luis", "Werner", "Bahnhofstraße 60"),
    ("Ida", "Krause", "Am Sonnenhang 8"),
    ("Theo", "Meier", "Friedhofstraße 11"),
    ("Frieda", "Lehmann", "Weinbergweg 2"),
    ("Anton", "Schmitt", "Obere Gasse 14"),
    ("Greta", "Huber", "Kastanienallee 26"),
    ("Jakob", "Schulze", "Rheinstraße 33"),
    ("Mathilda", "Maier", "Grabenstraße 9"),
    ("Karl", "Köhler", "Uhlandstraße 4"),
    ("Ella", "Herrmann", "Burgweg 18"),
    ("Oskar", "König", "Feldstraße 27"),
    ("Luisa", "Walter", "Lessingstraße 13"),
    ("Moritz", "Mayer", "Im Grün 5"),
    ("Pia", "Fuchs", "Dorfstraße 52"),
    ("Henry", "Peters", "Waldstraße 70"),
    ("Charlotte", "Lang", "Schlossweg 1"),
    ("Emil", "Weiß", "Kanalstraße 23"),
    ("Johanna", "Jung", "Kronenstraße 16"),
    ("Fynn", "Hahn", "Vogesenstraße 8"),
    ("Lotta", "Vogel", "Gutenbergstraße 30"),
    ("Valentin", "Keller", "Sternenweg 2"),
)
MEMBER_EMAIL_DOMAIN = "lists.example.com"
MEMBER_CITY = ("77933", "Lahr")
