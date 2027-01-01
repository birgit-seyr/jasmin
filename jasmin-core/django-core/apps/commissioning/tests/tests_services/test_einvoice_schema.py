"""The e-invoice XML the browser generates fits the official EN 16931 schema.

The frontend's ``zugferdUploadContract.test.ts`` holds the sample files to what
its generator writes; here they are checked against the schema the ``factur-x``
package ships. A refused sample means the generator writes an invalid e-invoice.
"""

from __future__ import annotations

from pathlib import Path

import facturx
import pytest
from lxml import etree

# This file lives at apps/commissioning/tests/tests_services/<file>, so
# django-core is four up.
DJANGO_CORE = Path(__file__).resolve().parents[4]
REACT_SRC = DJANGO_CORE.parent / "react-core" / "src"
SAMPLES_FOLDER = REACT_SRC / "features/commissioning/pdfs/__tests__/eInvoiceSamples"
SAMPLES = ["credit-note", "invoice", "minimal", "several-delivery-days"]

# The dev backend container mounts only parts of react-core.
pytestmark = pytest.mark.skipif(
    not (REACT_SRC / "app").is_dir(),
    reason="the frontend source isn't checked out here",
)


def _check(xml: bytes) -> bool:
    return facturx.xml_check_xsd(xml, flavor="factur-x", level="en16931")


def _sample(name: str) -> bytes:
    return (SAMPLES_FOLDER / f"{name}.xml").read_bytes()


def test_the_folder_holds_exactly_the_samples():
    assert sorted(path.stem for path in SAMPLES_FOLDER.glob("*.xml")) == SAMPLES


@pytest.mark.parametrize("name", SAMPLES)
def test_a_sample_fits_the_official_schema(name):
    assert _check(_sample(name)) is True


def test_an_element_in_the_wrong_place_is_refused():
    invoice = etree.fromstring(_sample("invoice"))
    settlement = invoice.find(".//{*}ApplicableHeaderTradeSettlement")
    payment_means = settlement.find("{*}SpecifiedTradeSettlementPaymentMeans")
    last_tax = settlement.findall("{*}ApplicableTradeTax")[-1]
    last_tax.addnext(payment_means)

    with pytest.raises(Exception, match="not valid against the official"):
        _check(etree.tostring(invoice))
