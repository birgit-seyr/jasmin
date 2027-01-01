from django.apps import AppConfig


class CommissioningConfig(AppConfig):
    default_auto_field = "django.db.models.BigAutoField"
    name = "apps.commissioning"
    verbose_name = "Commissioning App"

    def ready(self) -> None:
        # Register models with django-auditlog so every create/update/delete
        # is recorded with the acting user.
        from auditlog.registry import auditlog

        # By ``ready()`` time, ``apps.commissioning.models.__init__`` has
        # already imported every submodule — so one consolidated import
        # is safe (no circular-import risk) and keeps this list aligned
        # with the public model surface in ``models/__init__.py``.
        from .models import (
            ConsentDocument,
            ConsentRecord,
            ContactEntity,
            CoopShare,
            CoopShareTransfer,
            CrateContentInvoiceReseller,
            CrateDeliveryNoteContent,
            CrateOrderContent,
            DeliveryNoteContent,
            DeliveryNoteReseller,
            InvoiceReseller,
            InvoiceResellerContent,
            Member,
            Order,
            OrderContent,
            PaymentCycle,
            Reseller,
            ShareDelivery,
            ShareType,
            ShareTypeVariation,
            ShareTypeVariationGrossPrice,
            Subscription,
        )

        # Named here rather than left to ``AUDITLOG_MASK_CALLABLE``: a host
        # application brings its own settings, and auditlog's default mask keeps
        # the second half of each value.
        mask_callable = "apps.shared.pii_masking.mask_for_audit_log"

        # Member: full audit, but mask contact-detail fields so the raw values
        # never leak into the audit log itself.
        auditlog.register(
            Member,
            mask_callable=mask_callable,
            mask_fields=[
                "email",
                "email_2",
                "email_3",
                "address",
                "zip_code",
                "city",
                "pickup_name",
                "note",
                # Free-text reasons routinely hold PII; mask them here and on
                # the member's records below, so the raw value never lands in
                # the forever-retained audit diffs.
                "cancellation_reason",
                "admin_rejection_reason",
                # Statutory date-of-birth (GenG §30): PII erased on deletion,
                # special-category-adjacent. Masked like email so the raw
                # DoB never lands in the forever-retained auditlog change diffs.
                # (first_name/last_name stay unmasked as audit display values.)
                "birth_date",
            ],
        )
        # B2B counterparties. The contact carries the PII (name is an audit
        # display value; iban / email / phone / address are masked).
        # Registering both gives the reseller/contact change
        # history a GoBD/Art.17 trail — and is what makes the
        # ``_scrub_auditlog_entries`` Reseller/ContactEntity scrub on
        # anonymization act on real rows instead of an empty set.
        auditlog.register(
            ContactEntity,
            mask_callable=mask_callable,
            mask_fields=[
                "iban",
                "email",
                "email_2",
                "email_3",
                "order_email",
                "phone",
                "phone_2",
                "phone_3",
                "address",
                "zip_code",
                "city",
            ],
        )
        auditlog.register(
            Reseller,
            mask_callable=mask_callable,
            mask_fields=[
                "invoice_address",
                "invoice_plz",
                "invoice_city",
                "invoice_email",
                "note",
            ],
        )

        auditlog.register(
            CoopShare,
            mask_callable=mask_callable,
            mask_fields=["note", "cancellation_reason", "admin_rejection_reason"],
        )
        auditlog.register(
            CoopShareTransfer, mask_callable=mask_callable, mask_fields=["note"]
        )
        # ``notification_token`` is the credential of an open waiting-list
        # offer; the status and timestamps beside it record the offer.
        auditlog.register(
            Subscription,
            mask_callable=mask_callable,
            mask_fields=["cancellation_reason", "admin_rejection_reason"],
            exclude_fields=["notification_token"],
        )
        # joker_taken changes etc.
        auditlog.register(
            ShareDelivery, mask_callable=mask_callable, mask_fields=["note"]
        )
        auditlog.register(PaymentCycle)
        # A size's capacity, packing, validity and prices decide what members
        # get, pay and the farm packs, so who changed them is worth keeping.
        auditlog.register(ShareType)
        auditlog.register(ShareTypeVariation)
        auditlog.register(ShareTypeVariationGrossPrice)

        # Commercial documents — the highest-priority audit targets.
        # ``document_hash`` is excluded because it's a deterministic
        # function of the other fields; logging both would just duplicate
        # noise on every mutation.
        auditlog.register(InvoiceReseller, exclude_fields=["document_hash"])
        auditlog.register(InvoiceResellerContent)
        auditlog.register(CrateContentInvoiceReseller)
        auditlog.register(DeliveryNoteReseller)
        auditlog.register(DeliveryNoteContent)
        auditlog.register(CrateDeliveryNoteContent)
        auditlog.register(Order)
        auditlog.register(OrderContent)
        auditlog.register(CrateOrderContent)

        # Consent versioning: ConsentRecord is the audit-relevant table.
        # ConsentDocument is append-only by convention; register it too
        # so any post-hoc body edit (which violates the convention) is
        # captured. ``body_sha256`` is excluded — it's derived from
        # ``body`` and would just duplicate the diff line.
        auditlog.register(ConsentDocument, exclude_fields=["body_sha256"])
        auditlog.register(
            ConsentRecord, mask_callable=mask_callable, mask_fields=["revoked_reason"]
        )

        # The tenant payload reports the packing mode the share sizes are
        # packed in, and the tenant settings refuse a stored pure mode that a
        # running or upcoming size contradicts.
        from apps.shared.packing_mode_hooks import (
            set_packing_mode_source,
            set_packing_mode_switch_guard,
        )

        from .services.packing_mode import (
            packing_mode_of_tenant,
            refuse_packing_mode_switch,
        )

        set_packing_mode_source(packing_mode_of_tenant)
        set_packing_mode_switch_guard(refuse_packing_mode_switch)

        # The tenant settings keep the yearly numbering of a kind of document
        # fixed once one exists. ``exists`` is passed uncalled: it queries on
        # each call, in the schema active then.
        from apps.shared.numbering_hooks import register_numbered_documents

        register_numbered_documents(
            "order_numbers_start_new_at_year_change", "orders", Order.objects.exists
        )
        register_numbered_documents(
            "delivery_note_numbers_start_new_at_year_change",
            "delivery notes",
            DeliveryNoteReseller.objects.exists,
        )
        register_numbered_documents(
            "invoice_numbers_start_new_at_year_change",
            "invoices",
            InvoiceReseller.objects.exists,
        )
