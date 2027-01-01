from __future__ import annotations

from typing import Any

from django.db import transaction

from ..errors import (
    DeliveryStationInUse,
    DeliveryStationReferenced,
    RequiredFieldMissing,
    ResellerInUse,
)
from ..models import (
    ContactEntity,
    DeliveryStation,
    OfferGroup,
    Reseller,
    ShareDelivery,
)
from ..utils.deletion_utils import can_delete_instance
from .station_day_planning import plan_switched_on_station

# What doesn't keep a station's linked reseller from being deleted with the
# unlink: the station itself, and an erasure request's audit row, which
# outlives the reseller.
LINKED_RESELLER_DELETABLE_EXCLUDE = ["DeliveryStation", "DeletionRequest"]


class ResellerAndDeliveryStationService:
    @transaction.atomic
    def create_reseller(self, validated_data: dict[str, Any]) -> Reseller:
        contact_data = self._extract_contact_data(validated_data)
        contact = self._create_contact_from_data(contact_data)

        validated_data["contact"] = contact
        # Transient flag from the serializer — not a model field.
        is_also_delivery_station = validated_data.pop("is_also_delivery_station", False)
        # A reseller sees only its offer group's offers, so one created without
        # a group (a CSV import, an API client) gets the default the office
        # grid pre-selects.
        if validated_data.get("offer_group") is None:
            validated_data["offer_group"] = OfferGroup.get_default()
        reseller = Reseller.objects.create(**validated_data)

        if is_also_delivery_station:
            delivery_station, _ = DeliveryStation.objects.get_or_create(contact=contact)
            delivery_station.linked_reseller = reseller
            delivery_station.is_also_reseller = reseller.is_reseller
            delivery_station.is_also_seller = reseller.is_seller
            delivery_station.save()

        self._apply_invoice_defaults(reseller)

        return reseller

    @transaction.atomic
    def create_delivery_station(
        self, validated_data: dict[str, Any]
    ) -> DeliveryStation:
        contact_data = self._extract_contact_data(validated_data)
        contact = None

        if contact_data:
            contact = self._create_contact_from_data(contact_data)

        validated_data["contact"] = contact
        delivery_station = DeliveryStation.objects.create(**validated_data)

        if (
            delivery_station.is_also_reseller or delivery_station.is_also_seller
        ) and contact:
            reseller, created = Reseller.objects.get_or_create(
                contact=contact, defaults={"offer_group": OfferGroup.get_default()}
            )
            reseller.is_reseller = (
                reseller.is_reseller or delivery_station.is_also_reseller
            )
            reseller.is_seller = reseller.is_seller or delivery_station.is_also_seller
            reseller.save()
            delivery_station.linked_reseller = reseller
            delivery_station.save(update_fields=["linked_reseller"])

        return delivery_station

    @transaction.atomic
    def update_reseller(
        self, instance: Reseller, validated_data: dict[str, Any]
    ) -> Reseller:
        contact_data = self._extract_contact_data(validated_data)

        self._update_contact(instance.contact, contact_data)

        # Transient flag (not a model field) drives auto-link to a
        # ``DeliveryStation``. The link itself lives on the DS side.
        is_also_delivery_station = validated_data.pop("is_also_delivery_station", None)

        for attr, value in validated_data.items():
            setattr(instance, attr, value)
        instance.save()

        if is_also_delivery_station is True:
            # The lists send the flag with every save of a linked row, so only a
            # new link switches the station on.
            delivery_station = DeliveryStation.objects.filter(
                linked_reseller=instance
            ).first()
            switched_on = False
            if delivery_station is None:
                delivery_station, _ = DeliveryStation.objects.get_or_create(
                    contact=instance.contact
                )
                switched_on = not delivery_station.is_active
                delivery_station.is_active = True
                delivery_station.linked_reseller = instance
            delivery_station.is_also_reseller = instance.is_reseller
            delivery_station.is_also_seller = instance.is_seller
            delivery_station.save()
            if switched_on:
                plan_switched_on_station(delivery_station)
        elif is_also_delivery_station is False:
            try:
                delivery_station = DeliveryStation.objects.get(linked_reseller=instance)
                can_delete, _ = can_delete_instance(
                    delivery_station, exclude_models=["Reseller"], include_hidden=True
                )
                if can_delete:
                    delivery_station.delete()
                # Otherwise the DS still has dependants — silently ignore the
                # unlink so we don't orphan it. The frontend mirrors this via
                # ``linked_delivery_station_can_be_deleted`` (disabled checkbox).
            except DeliveryStation.DoesNotExist:
                pass

        self._apply_invoice_defaults(instance)

        return instance

    @staticmethod
    def _apply_invoice_defaults(reseller: Reseller) -> None:
        """Pre-fill ``invoice_*`` fields from the linked contact when
        they're blank — never overwrite an existing value.

        Real-world semantics: a fresh reseller row needs an invoice
        recipient block and an invoice email; the office shouldn't
        have to retype the same address twice on the same form. But
        once the office has customised the invoice block (storefront
        and accounting office at different addresses, for example),
        future edits to the BASE contact must not silently clobber
        that customisation. Hence the strict ``if not getattr(...)``
        guard.

        Mapping:
            invoice_name     <- contact.company_name OR
                                "{first_name} {last_name}"
            invoice_address  <- contact.address
            invoice_plz      <- contact.zip_code
            invoice_city     <- contact.city
            invoice_email    <- contact.email

        ``invoice_name2`` (line 2 / c/o / department), ``invoice_via_
        email``, customer/filial numbers, IBAN, UID, and payment
        conditions are intentionally LEFT alone — they don't have an
        obvious base-field counterpart, and the office types them
        explicitly when they need them.
        """
        contact = reseller.contact
        fallback_name = contact.company_name or (
            f"{contact.first_name or ''} {contact.last_name or ''}".strip()
        )
        mapping = {
            "invoice_name": fallback_name,
            "invoice_address": contact.address,
            "invoice_plz": contact.zip_code,
            "invoice_city": contact.city,
            "invoice_email": contact.email,
        }
        update_fields: list[str] = []
        for field, source_value in mapping.items():
            if not getattr(reseller, field) and source_value:
                setattr(reseller, field, source_value)
                update_fields.append(field)
        if update_fields:
            reseller.save(update_fields=update_fields)

    @transaction.atomic
    def update_delivery_station(
        self, instance: DeliveryStation, validated_data: dict[str, Any]
    ) -> DeliveryStation:
        contact_data = self._extract_contact_data(validated_data)

        self._update_contact(instance.contact, contact_data)

        was_active = instance.is_active
        for attr, value in validated_data.items():
            setattr(instance, attr, value)
        instance.save()

        if (instance.is_also_reseller or instance.is_also_seller) and instance.contact:
            reseller, created = Reseller.objects.get_or_create(
                contact=instance.contact,
                defaults={"offer_group": OfferGroup.get_default()},
            )
            reseller.is_reseller = reseller.is_reseller or instance.is_also_reseller
            reseller.is_seller = reseller.is_seller or instance.is_also_seller
            reseller.save()

            instance.linked_reseller = reseller
            instance.save(update_fields=["linked_reseller"])
        else:
            try:
                reseller = Reseller.objects.get(contact=instance.contact)
                can_delete, _ = can_delete_instance(
                    reseller,
                    exclude_models=LINKED_RESELLER_DELETABLE_EXCLUDE,
                    include_hidden=True,
                )
                if can_delete:
                    reseller.delete()
                    instance.linked_reseller = None
                    instance.save(update_fields=["linked_reseller"])
                else:
                    # Reseller has related objects — keep the link intact
                    instance.is_also_reseller = reseller.is_reseller
                    instance.is_also_seller = reseller.is_seller
                    instance.save(update_fields=["is_also_reseller", "is_also_seller"])
            except Reseller.DoesNotExist:
                pass

        if instance.is_active and not was_active:
            plan_switched_on_station(instance)

        return instance

    @transaction.atomic
    def delete_reseller(self, instance: Reseller, delete_context: str) -> None:
        """Drop ONE of the row's two roles, deleting it if that was the last.

        ``delete_context`` says which role the caller means — ``"sellers"`` or
        ``"resellers"``. It is mandatory: a reseller row that is both a seller
        and a reseller has no single "delete", and defaulting to either would
        silently unset a role the caller never named. The endpoint validates
        the value against the query-param catalogue, so an unknown one here is
        a programmer error rather than client input.
        """
        # Locked before the roles are read, so the branch and the in-use
        # check below see the same row.
        instance = Reseller.objects.select_for_update().get(pk=instance.pk)
        if delete_context == "sellers":
            if instance.is_reseller:
                instance.is_seller = False
                instance.save()
            else:
                self._unlink_and_delete_reseller(instance)

        elif delete_context == "resellers":
            if instance.is_seller:
                instance.is_reseller = False
                instance.save()
            else:
                self._unlink_and_delete_reseller(instance)

        else:
            raise ValueError(
                f"Unknown delete_context {delete_context!r} — "
                "expected 'sellers' or 'resellers'."
            )

    @transaction.atomic
    def delete_delivery_station(self, instance: DeliveryStation) -> None:
        # Locked before the checks, so a pickup day or a delivery added
        # concurrently is either seen or waits for the delete.
        instance = DeliveryStation.objects.select_for_update().get(pk=instance.pk)

        # A station's pickup days CASCADE to ShareDelivery (the billing basis).
        # Refuse to delete while any delivery still hangs off the station —
        # otherwise the delete silently wipes billing/history with no recompute.
        delivery_count = ShareDelivery.objects.filter(
            delivery_station_day__delivery_station=instance
        ).count()
        if delivery_count:
            raise DeliveryStationInUse(station=instance, delivery_count=delivery_count)

        # The rule ``DeliveryStationSerializer.can_be_deleted`` reports, the
        # hidden relations included as on every delete: anything but its own
        # reseller (unlinked below) still pointing at it.
        can_delete, _ = can_delete_instance(
            instance, exclude_models=["Reseller"], include_hidden=True
        )
        if not can_delete:
            raise DeliveryStationReferenced(
                "DeliveryStation is still in use and cannot be deleted.",
                details={"id": str(instance.pk)},
            )

        contact = instance.contact

        # Unlink from reseller if one exists — the OneToOne lives on this side,
        # so deleting ``instance`` (or setting its ``linked_reseller`` to None)
        # is sufficient. Nothing to write on the Reseller.
        instance.delete()

        # Delete orphaned contact
        if contact and not Reseller.objects.filter(contact=contact).exists():
            contact.delete()

    def _unlink_and_delete_reseller(self, instance: Reseller) -> None:
        """Delete the (locked) reseller row and its contact, unless a delivery
        station shares that contact: the station keeps it and drops the roles
        it mirrored.

        Refused while anything points at the row — the rule
        ``ResellerSerializer.can_be_deleted`` reports, the hidden relations
        included as on every delete — so a supplier with purchases or
        certificates on record is not deleted from under them, and a reseller
        its station links to stays (the station's own reseller checkboxes
        unlink it). An erasure request's audit row outlives the reseller.
        """
        can_delete, _ = can_delete_instance(
            instance, exclude_models=["DeletionRequest"], include_hidden=True
        )
        if not can_delete:
            raise ResellerInUse(
                "Reseller is still in use and cannot be deleted.",
                details={"id": str(instance.pk)},
            )
        contact = instance.contact
        delivery_station = DeliveryStation.objects.filter(contact=contact).first()
        if delivery_station is not None:
            delivery_station.is_also_reseller = False
            delivery_station.is_also_seller = False
            delivery_station.save(update_fields=["is_also_reseller", "is_also_seller"])
        instance.delete()
        if delivery_station is None:
            contact.delete()

    def _create_contact_from_data(self, contact_data: dict[str, Any]) -> ContactEntity:
        """Create a fresh ContactEntity from validated data.

        Deliberately a plain ``create`` — NOT ``get_or_create``. There is no
        unique constraint to make an all-fields ``get_or_create`` race-safe, and
        its field-value match can't work single-threaded either (the lookup would
        include the ``EncryptedCharField`` iban, whose ciphertext is never equal
        by value, so any populated bank field guarantees a fresh row anyway).
        Each reseller / delivery-station therefore gets its own
        contact; the supported reseller↔station merge is the within-call
        ``is_also_*`` path (which shares this one contact), not a fragile
        retype-identical-data dedup across separate creates.
        """
        required_fields = ["address", "zip_code", "city"]
        missing_fields = [
            field for field in required_fields if not contact_data.get(field)
        ]

        if missing_fields:
            raise RequiredFieldMissing(
                f"Missing required contact fields: {', '.join(missing_fields)}",
                details={"missing_fields": missing_fields},
            )

        return ContactEntity.objects.create(**contact_data)

    @transaction.atomic
    def _update_contact(
        self,
        contact: ContactEntity | None,
        contact_data: dict[str, Any],
    ) -> None:
        """Update existing contact."""
        if not contact or not contact_data:
            return

        for attr, value in contact_data.items():
            setattr(contact, attr, value)
        contact.save()

    def _extract_contact_data(self, validated_data: dict[str, Any]) -> dict[str, Any]:
        """Extract contact-related fields from validated_data."""
        excluded_fields = {"id"}
        contact_fields = [
            field.name
            for field in ContactEntity._meta.get_fields()
            if (
                not field.many_to_many
                and not field.one_to_many
                and not field.one_to_one
                and field.name not in excluded_fields
            )
        ]

        contact_data: dict[str, Any] = {}
        for field in contact_fields:
            if field in validated_data:
                contact_data[field] = validated_data.pop(field)

        return contact_data
