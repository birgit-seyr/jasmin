from rest_framework import serializers


class RenewalKeptStationSerializer(serializers.Serializer):
    """The renewal of a subscription that stays at its station while the
    subscription's following deliveries move to another one."""

    valid_from = serializers.DateField()
    delivery_station_name = serializers.CharField(allow_blank=True)
    delivery_day_number = serializers.IntegerField()
