from rest_framework import serializers


class TripRequestSerializer(serializers.Serializer):
    start = serializers.CharField(max_length=200, trim_whitespace=True,
                                  help_text="'City, ST', ZIP code, or 'lat,lon' in the USA")
    finish = serializers.CharField(max_length=200, trim_whitespace=True,
                                   help_text="'City, ST', ZIP code, or 'lat,lon' in the USA")
    stop_penalty = serializers.FloatField(
        required=False, min_value=0, max_value=100,
        help_text="USD a stop must save to be worth making (default 5; 0 = strictly cheapest plan)",
    )
