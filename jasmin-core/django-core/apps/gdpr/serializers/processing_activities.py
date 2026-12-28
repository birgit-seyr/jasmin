"""Art. 30 Record of Processing Activities (VVT).

Schema mirror of the structured export built in
``gdpr_processing_activities_view``. The codebase facts come from
``apps/gdpr/vvt.py`` (PROCESSORS, the ``Activity`` dataclass via
``activity_dicts()``, TOMS); the controller block is assembled inline
in the view from the live ``Tenant`` row. These serializers are
schema-only — they give drf-spectacular / orval a typed shape instead
of bare ``DictField()`` (which orval renders as ``any``).
"""

from __future__ import annotations

from rest_framework import serializers


class VvtControllerSerializer(serializers.Serializer):
    """Controller-identity block. Every key is always present (the view
    fills unknown fields with ``""`` so an auditor sees what's missing).
    Mirrors ``vvt.CONTROLLER_FIELDS``."""

    organisation_name = serializers.CharField(allow_blank=True)
    legal_form = serializers.CharField(allow_blank=True)
    registered_address = serializers.CharField(allow_blank=True)
    contact_email = serializers.CharField(allow_blank=True)
    contact_phone = serializers.CharField(allow_blank=True)
    data_protection_contact = serializers.CharField(allow_blank=True)
    dpo = serializers.CharField(allow_blank=True)
    supervisory_authority = serializers.CharField(allow_blank=True)


class VvtProcessorSerializer(serializers.Serializer):
    """One sub-processor / joint-controller row. Mirrors a
    ``vvt.PROCESSORS`` entry."""

    role = serializers.CharField()
    party = serializers.CharField()


class VvtActivitySerializer(serializers.Serializer):
    """One Art. 30(1) processing-activity record. Mirrors the
    ``vvt.Activity`` dataclass (serialised via ``activity_dicts()``)."""

    key = serializers.CharField()
    label = serializers.CharField()
    purpose = serializers.CharField()
    legal_basis = serializers.CharField()
    data_subjects = serializers.CharField()
    personal_data = serializers.CharField()
    source = serializers.CharField()
    recipients = serializers.CharField()
    third_country_transfers = serializers.CharField()
    retention = serializers.CharField()
    security_measures = serializers.CharField()
    code_locations = serializers.ListField(child=serializers.CharField())


class VvtMeasureSerializer(serializers.Serializer):
    """One Art. 32 Technical & Organisational Measure. Mirrors a
    ``vvt.TOMS`` entry."""

    label = serializers.CharField()
    value = serializers.CharField()


class ProcessingActivitiesSerializer(serializers.Serializer):
    """Top-level Art. 30 VVT export. ``schema_version`` /
    ``doc_reference`` are constants set by the view; ``generated_at``
    is the request time. Every section is always present."""

    schema_version = serializers.CharField()
    doc_reference = serializers.CharField()
    generated_at = serializers.DateTimeField()
    controller = VvtControllerSerializer()
    processors = VvtProcessorSerializer(many=True)
    activities = VvtActivitySerializer(many=True)
    technical_organisational_measures = VvtMeasureSerializer(many=True)
